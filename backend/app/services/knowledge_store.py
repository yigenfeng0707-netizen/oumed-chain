"""知识库文档仓（医疗知识库一期）：SQLite FTS5 全文索引 + 原文存储。

设计（SAG-Wiki 实测启发，docs/医疗知识库完整方案.md）：
- 建索引用 FTS5（trigram 分词，中文/药名/专名友好），全程不调模型——
  索引是衍生物，百篇级秒建，可随时重建
- chunk 携带 chunk_id（doc_id + 段落定位）——检索命中后可回读原文整段
  （文章最大教训：检索给的是「准但碎」的段落，0.99 与 0.84 的差距全在
  回原文补读）
- 独立 knowledge.db：与业务库分离（知识是 level-1 公开数据，独立生命周期；
  重建索引不碰业务库、不进 alembic）

并发语义：单写多读（与业务库同款 SQLite 语义）；写入走 WAL + busy_timeout。
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from app.config import settings

logger = logging.getLogger(__name__)

# 查询词最短长度（trigram 需要 ≥3 字符才可命中；2 字词走 LIKE 兜底）
_MIN_TERM_LEN = 2


def content_hash(text: str) -> str:
    """正文指纹（语料去重用）：去掉全部空白后 SHA-256 前 32 位。"""
    norm = re.sub(r"\s+", "", text or "")
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


class KnowledgeStore:
    """知识库文档仓：docs（原文）+ chunks（段落）+ FTS5 全文索引。"""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # WAL + busy_timeout：与业务库同款并发语义（多线程检索/重建不互斥）
        self._con = sqlite3.connect(str(self.db_path), check_same_thread=False,
                                    timeout=15)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=wal")
        self._con.execute("PRAGMA busy_timeout=15000")
        self._con.execute("PRAGMA synchronous=NORMAL")
        self._synonyms: dict[str, str] = {}  # synonym -> 规范名（查询扩展用）
        self._ensure_schema()

    def close(self) -> None:
        self._con.close()

    # ------------------------------------------------------------------
    # schema 与重建
    # ------------------------------------------------------------------

    # 语料管线（三期）增量列：过期日期 / 版本 / 正文指纹（去重）。
    # 旧库通过 PRAGMA table_info 检查后 ALTER TABLE 补齐，不破坏现有数据。
    _DOC_EXTRA_COLUMNS = {
        "expire_date": "TEXT DEFAULT ''",
        "version": "TEXT DEFAULT ''",
        "content_hash": "TEXT DEFAULT ''",
    }

    def _ensure_schema(self) -> None:
        self._con.executescript(
            """
            CREATE TABLE IF NOT EXISTS knowledge_docs (
                doc_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                category TEXT DEFAULT '',
                source TEXT DEFAULT '',
                publish_date TEXT DEFAULT '',
                effective_date TEXT DEFAULT '',
                expire_date TEXT DEFAULT '',
                version TEXT DEFAULT '',
                content_hash TEXT DEFAULT '',
                content TEXT NOT NULL,
                indexed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS knowledge_chunks (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                heading TEXT DEFAULT '',
                text TEXT NOT NULL,
                chunk_type TEXT DEFAULT ''
            );
            """
        )
        existing_cols = {
            r[1] for r in self._con.execute("PRAGMA table_info(knowledge_docs)").fetchall()
        }
        for col, ddl in self._DOC_EXTRA_COLUMNS.items():
            if col not in existing_cols:
                self._con.execute(
                    f"ALTER TABLE knowledge_docs ADD COLUMN {col} {ddl}")
        # 历史库 content_hash 为空：打开时回填，否则语料去重对旧文档失效
        missing = self._con.execute(
            "SELECT doc_id, content FROM knowledge_docs "
            "WHERE content_hash IS NULL OR content_hash = ''"
        ).fetchall()
        if missing:
            with self._con:
                for r in missing:
                    self._con.execute(
                        "UPDATE knowledge_docs SET content_hash = ? WHERE doc_id = ?",
                        (content_hash(r["content"]), r["doc_id"]))
        # 自包含 FTS5 表（chunk_id 作 UNINDEXED 列）：不用 external content——
        # 外部内容表要求内容表具备全部索引列，错配会让 FTS 查询静默失败
        # （实测：chunks 缺 title 列 → 所有 MATCH 报 no such column）。
        # 分词：入库/查询均用 jieba 预分词（空格切分 → unicode61），
        # trigram 对中文词边界错位召回失效（「举报骗保有奖励吗」的滑窗
        # 对不上文档「举报欺诈骗保」的词边界），分词才是正解
        # 坑（已修）：曾经无条件 DROP + 重建 knowledge_fts → 每次进程启动后
        # FTS 为空而 chunks 仍在（doc_count != 0 不触发播种），检索静默退化成
        # LIKE 兜底。FTS 是派生索引：表不存在才建；建完为空但 chunks 非空
        # 则从 chunks 幂等回填。
        self._con.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5("
            "text, heading, title, chunk_id UNINDEXED, tokenize='unicode61')")
        self._con.commit()
        if self.fts_count() == 0 and self.chunk_count() > 0:
            n = self._reindex_fts_from_chunks()
            logger.info("知识库 FTS 索引为空，已从 %d 个段落回填", n)

    def fts_count(self) -> int:
        return self._con.execute("SELECT COUNT(*) FROM knowledge_fts").fetchone()[0]

    def _reindex_fts_from_chunks(self) -> int:
        """从 knowledge_chunks + knowledge_docs 幂等重建 FTS 行（派生索引可重建）。"""
        rows = self._con.execute(
            "SELECT c.chunk_id, c.text, c.heading, c.chunk_type, d.title "
            "FROM knowledge_chunks c JOIN knowledge_docs d ON d.doc_id = c.doc_id"
        ).fetchall()
        with self._con:
            self._con.execute("DELETE FROM knowledge_fts")
            for r in rows:
                heading = r["heading"] or r["chunk_type"] or ""
                self._con.execute(
                    "INSERT INTO knowledge_fts (text, heading, title, chunk_id) "
                    "VALUES (?,?,?,?)",
                    (self._tokenize(r["text"] or ""),
                     self._tokenize(heading),
                     self._tokenize(r["title"] or ""),
                     r["chunk_id"]),
                )
        return len(rows)

    def doc_count(self) -> int:
        return self._con.execute("SELECT COUNT(*) FROM knowledge_docs").fetchone()[0]

    def chunk_count(self) -> int:
        return self._con.execute("SELECT COUNT(*) FROM knowledge_chunks").fetchone()[0]

    def _insert_doc(self, doc: dict, split_fn) -> None:
        """写入单篇文档及其 chunks / FTS 行（调用方负责事务与旧数据清理）。"""
        doc_id = doc.get("id", "unknown")
        self._con.execute(
            "INSERT OR REPLACE INTO knowledge_docs "
            "(doc_id, title, category, source, publish_date, effective_date, "
            " expire_date, version, content_hash, content, indexed_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (doc_id, doc.get("title", ""), doc.get("category", ""),
             doc.get("source", ""), doc.get("publish_date", ""),
             doc.get("effective_date", ""), doc.get("expire_date", ""),
             doc.get("version", ""),
             doc.get("content_hash") or content_hash(doc.get("content", "")),
             doc.get("content", ""), datetime.now(UTC).isoformat()),
        )
        for chunk in split_fn(doc):
            meta = chunk.get("metadata", {})
            # heading 列实际存 chunk_type（content/key_point/summary），
            # 与 _reindex_fts_from_chunks 回填逻辑保持一致
            heading = meta.get("chunk_type", "")
            self._con.execute(
                "INSERT INTO knowledge_chunks (chunk_id, doc_id, heading, text, chunk_type) "
                "VALUES (?,?,?,?,?)",
                (chunk.get("id", ""), doc_id, heading,
                 chunk.get("content", ""), heading),
            )
            self._con.execute(
                "INSERT INTO knowledge_fts (text, heading, title, chunk_id) "
                "VALUES (?,?,?,?)",
                (self._tokenize(chunk.get("content", "")),
                 self._tokenize(heading),
                 self._tokenize(meta.get("title", "")),
                 chunk.get("id", "")),
            )

    def rebuild(self, documents: list[dict], split_fn) -> int:
        """全量重建（幂等）：清空 → 写 docs/chunks/FTS。split_fn: doc -> [chunk dict]。

        chunk dict 需含 id/content/metadata(doc_id,title,category,source,...)，
        与 KnowledgeBase._split_document 的输出对齐。
        """
        n_docs = 0
        with self._con:  # 事务
            self._con.execute("DELETE FROM knowledge_fts")
            self._con.execute("DELETE FROM knowledge_chunks")
            self._con.execute("DELETE FROM knowledge_docs")
            for doc in documents:
                self._insert_doc(doc, split_fn)
                n_docs += 1
        logger.info("知识库文档仓重建完成：%d 篇文档 / %d 段落", n_docs, self.chunk_count())
        return n_docs

    def upsert_documents(self, documents: list[dict], split_fn) -> int:
        """增量写入（语料扩充管线，三期）：按 doc_id 替换，不触碰其他文档。

        删除该 doc 的旧 chunks/FTS 行后再写入——文档修订变短时不会残留
        已不存在的旧段落（rebuild 是全量语义，不能用于增量入库）。
        """
        n = 0
        with self._con:
            for doc in documents:
                doc_id = doc.get("id", "unknown")
                self._con.execute(
                    "DELETE FROM knowledge_fts WHERE chunk_id IN "
                    "(SELECT chunk_id FROM knowledge_chunks WHERE doc_id = ?)",
                    (doc_id,))
                self._con.execute(
                    "DELETE FROM knowledge_chunks WHERE doc_id = ?", (doc_id,))
                self._insert_doc(doc, split_fn)
                n += 1
        logger.info("知识库文档仓增量写入 %d 篇文档（当前共 %d 篇 / %d 段落）",
                    n, self.doc_count(), self.chunk_count())
        return n

    def update_expire_date(self, doc_id: str, expire_date: str) -> bool:
        """更新文档过期日期（版本取代：新政策生效后旧政策标注过期降权）。"""
        with self._con:
            cur = self._con.execute(
                "UPDATE knowledge_docs SET expire_date = ? WHERE doc_id = ?",
                (expire_date, doc_id))
        return cur.rowcount > 0

    def list_doc_meta(self) -> list[dict]:
        """列出全部文档元数据（不含正文）：语料去重 / 版本管理用。"""
        rows = self._con.execute(
            "SELECT doc_id, title, category, source, publish_date, effective_date, "
            "       expire_date, version, content_hash FROM knowledge_docs ORDER BY doc_id"
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # 查询扩展（医疗同义词）
    # ------------------------------------------------------------------

    def set_synonyms(self, mapping: dict[str, str]) -> None:
        """注入同义词表（synonym -> 规范名），来自 P3 术语表。"""
        self._synonyms = dict(mapping or {})

    def tokenize(self, text: str) -> str:
        """jieba 预分词（公开给调用方：索引与查询必须共用同一分词器）。"""
        import jieba

        return " ".join(w for w in jieba.cut(text) if w.strip())

    def _tokenize(self, text: str) -> str:
        return self.tokenize(text)

    def expand_terms(self, query: str) -> list[str]:
        """查询词扩展：原词分词 + 命中同义词的规范名。

        医疗同义词（胃痛→上腹痛、心衰→心力衰竭）比 SAG 的段落选词扩展
        更便宜更准——结构化术语表是医疗领域独有的优势。
        """
        terms = [t for t in re.split(r"[\s，。？！、；：,.?!;:]+", query) if t]
        extra: list[str] = []
        for syn, display in self._synonyms.items():
            if syn in query and display not in terms and display not in extra:
                extra.append(display)
        return [t for t in terms + extra if len(t) >= _MIN_TERM_LEN]

    # ------------------------------------------------------------------
    # 检索与回读
    # ------------------------------------------------------------------

    def fts_search(self, query: str, limit: int = 10,
                   category: str | None = None) -> list[dict]:
        """FTS5 全文检索，返回按 bm25 排序的段落列表。

        失败兜底：FTS5 语法错误（特殊字符）→ 逐词 LIKE 兜底；空结果不报错。
        """
        terms = self.expand_terms(query)
        if not terms:
            return []
        rows = self._fts_match(terms, limit, category)
        if not rows:
            rows = self._like_fallback(terms, limit, category)
        out = []
        for i, r in enumerate(rows):
            out.append({
                "chunk_id": r["chunk_id"],
                "doc_id": r["doc_id"],
                "title": r["title"],
                "heading": r["heading"],
                "text": r["text"],
                "category": r["category"],
                "source": r["source"],
                "publish_date": r["publish_date"],
                "effective_date": r["effective_date"],
                "expire_date": r["expire_date"],
                "version": r["version"],
                # 分数语义：命中即 0.6 起，按位次衰减（RRF 决定最终顺序，
                # 这里只是兼容 0-1 score 的 min_score 过滤）
                "score": round(0.9 - 0.3 * i / max(1, len(rows)), 4),
            })
        return out

    def _fts_match(self, terms: list[str], limit: int,
                   category: str | None) -> list[sqlite3.Row]:
        """构造 FTS5 MATCH 查询（自包含 FTS 表，chunk_id 列直取）。

        中文查询无空格分词（「异地就医怎么备案」是一个 8 字 term），整句短语
        匹配在 trigram 下必空（原文不会出现连续同串）。策略：
        - 短语精确：term 原样加引号（len≥3 时 trigram 短语可命中）
        - trigram OR：len≥4 的长词切出全部 3 字滑窗，OR 召回（bm25 的 idf
          会把稀有三字串顶上去，与 SAG 的「关键词召回 + 严格判证据」同思路）
        """
        base_sql = (
            "SELECT f.chunk_id AS chunk_id, d.doc_id, c.heading, c.text, "
            "       d.title, d.category, d.source, d.publish_date, d.effective_date, "
            "       d.expire_date, d.version "
            "FROM knowledge_fts f "
            "JOIN knowledge_chunks c ON c.chunk_id = f.chunk_id "
            "JOIN knowledge_docs d ON d.doc_id = c.doc_id "
            "WHERE knowledge_fts MATCH ?"
        )
        params: list = []
        if category:
            base_sql += " AND d.category = ?"
            params.append(category)
        base_sql += " ORDER BY rank LIMIT ?"
        params.append(limit)

        tokens: list[str] = []
        for t in terms:
            tokens += [tok for tok in self._tokenize(t).split() if len(tok) >= 2]
        # 去重保序
        seen: set = set()
        tokens = [t for t in tokens if not (t in seen or seen.add(t))]
        if not tokens:
            return []
        # 单条 OR 查询（unicode61 下引号 token 整词匹配）
        match_queries = ["(" + " OR ".join('"' + t + '"' for t in tokens[:24]) + ")"]

        all_rows: dict[str, sqlite3.Row] = {}
        for mq in match_queries:
            try:
                for r in self._con.execute(base_sql, [mq, *params]):
                    all_rows[r["chunk_id"]] = r
            except sqlite3.OperationalError as exc:
                logger.debug("FTS MATCH 失败（query=%s）：%s", mq, exc)
        rows = sorted(all_rows.values(), key=lambda r: r["chunk_id"])
        return rows[:limit]

    def _like_fallback(self, terms: list[str], limit: int,
                       category: str | None) -> list[sqlite3.Row]:
        """LIKE 兜底：FTS 不可用/无命中时按子串匹配（长词切 3 字滑窗）。"""
        sql = (
            "SELECT c.chunk_id, c.doc_id, c.heading, c.text, "
            "       d.title, d.category, d.source, d.publish_date, d.effective_date, "
            "       d.expire_date, d.version "
            "FROM knowledge_chunks c JOIN knowledge_docs d ON d.doc_id = c.doc_id "
            "WHERE 1=1"
        )
        params: list = []
        like_terms: list[str] = []
        for t in terms:
            like_terms += [tok for tok in self._tokenize(t).split() if len(tok) >= 2]
        for t in like_terms[:6]:
            sql += " AND (c.text LIKE ? OR d.title LIKE ?)"
            params += [f"%{t}%", f"%{t}%"]
        if category:
            sql += " AND d.category = ?"
            params.append(category)
        sql += " LIMIT ?"
        params.append(limit)
        try:
            return self._con.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            return []

    def read_original(self, doc_id: str) -> dict | None:
        """回读原文整篇（文章最大教训：检索命中后必须回原文补读）。"""
        row = self._con.execute(
            "SELECT doc_id, title, category, source, publish_date, effective_date, "
            "       expire_date, version, content_hash, content, indexed_at "
            "FROM knowledge_docs WHERE doc_id = ?",
            (doc_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "doc_id": row[0], "title": row[1], "category": row[2],
            "source": row[3], "publish_date": row[4], "effective_date": row[5],
            "expire_date": row[6], "version": row[7], "content_hash": row[8],
            "content": row[9], "indexed_at": row[10],
        }
