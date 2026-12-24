"""
浙江电信·医疗数链平台 - 政策知识库服务

基于 ChromaDB 的向量检索知识库，支持：
- 文档分块索引（按 key_points 和 content 分段）
- OpenAI 兼容 API 生成嵌入向量（支持 DeepSeek 等）
- 混合检索（向量相似度 + 关键词匹配）
- 元数据过滤与来源引用
"""

import asyncio
import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class SearchResult:
    """检索结果数据类"""
    content: str                    # 匹配的文档片段内容
    source: str                     # 来源机构
    title: str                      # 文档标题
    category: str                   # 政策分类
    score: float                    # 相关度得分（0-1）
    metadata: dict = field(default_factory=dict)  # 额外元数据


# 医疗知识库回答三约束（方案 §1.3 / §2.4）：可溯源 + 不确定明说 + 免责声明
KB_DISCLAIMER = "以上内容仅供参考，具体以医保经办机构及定点医疗机构解释为准，不构成医疗建议。"
KB_NOT_COVERED = "知识库未覆盖该问题，建议咨询医保经办机构或主治医生。"


# 过期知识降权系数（过期文档仍可检索，但 RRF 排序乘该系数并标注）
EXPIRED_DOC_PENALTY = 0.5
EXPIRED_CITATION_NOTE = "（已过期，请核对最新政策）"


def is_expired(expire_date: str, today: date | None = None) -> bool:
    """文档是否已过期：expire_date（YYYY-MM-DD）早于今天。缺省/非法日期视为未过期。"""
    if not expire_date:
        return False
    try:
        exp = date.fromisoformat(str(expire_date)[:10])
    except ValueError:
        return False
    return exp < (today or date.today())


def format_citation(r: SearchResult) -> str:
    """引用溯源格式：《标题》（发布日期）· 来源（过期文档附过期标注）。"""
    citation = f"《{r.title}》"
    meta = r.metadata or {}
    if meta.get("publish_date"):
        citation += f"（{meta['publish_date']}）"
    if r.source:
        citation += f" · {r.source}"
    if meta.get("expired") or is_expired(meta.get("expire_date", "")):
        citation += EXPIRED_CITATION_NOTE
    return citation


def ensure_disclaimer(answer: str) -> str:
    """回答末尾固化免责声明（已包含则不重复追加）。"""
    if KB_DISCLAIMER in answer:
        return answer
    return f"{answer.rstrip()}\n\n{KB_DISCLAIMER}"


def serialize_result(r: SearchResult, max_chars: int = 600) -> dict:
    """检索结果 → 前端可展示的证据对象（统一引用/定位/截断规则）。

    - citation 走 format_citation（含发布日期、来源、过期标注）；
    - doc_id 供「回读原文」入口，chunk_id 供证据定位；
    - content 截断到 max_chars，避免整篇原文塞进列表响应。
    """
    meta = r.metadata or {}
    content = (r.content or "").strip()
    if max_chars > 0 and len(content) > max_chars:
        content = content[:max_chars].rstrip() + "…"
    return {
        "title": r.title,
        "category": r.category,
        "publish_date": meta.get("publish_date", ""),
        "source": r.source,
        "score": round(float(r.score or 0.0), 4),
        "citation": format_citation(r),
        "doc_id": meta.get("doc_id", ""),
        "chunk_id": meta.get("chunk_id", ""),
        "content": content,
    }


class KnowledgeBase:
    """医保政策知识库服务

    使用 ChromaDB 存储文档向量，支持混合检索。
    嵌入向量通过 OpenAI 兼容 API 生成（可对接 DeepSeek 等）。
    """

    # 集合名称
    COLLECTION_NAME = "yibao_policy"

    # 分块参数
    CHUNK_MAX_LENGTH = 800    # 每个分块最大字符数
    CHUNK_OVERLAP = 100       # 分块重叠字符数

    def __init__(
        self,
        embedding_api_key: str = "",
        embedding_base_url: str = "https://api.openai.com/v1",
        embedding_model: str = "text-embedding-3-small",
    ):
        """初始化知识库

        Args:
            embedding_api_key: OpenAI 兼容 API 密钥
            embedding_base_url: API 基础地址（支持 DeepSeek 等）
            embedding_model: 嵌入模型名称
        """
        self._embedding_api_key = embedding_api_key
        self._embedding_base_url = embedding_base_url.rstrip("/")
        self._embedding_model = embedding_model

        self._client: chromadb.ClientAPI | None = None
        self._collection = None
        self._openai_client = None
        self._initialized = False
        # 迭代（医疗知识库一期）：FTS5 文档仓（独立 knowledge.db，与业务库分离）
        self._store = None
        # 语料同步诊断：最近一次嵌入/Chroma 写入失败原因（供 /api/kb/stats 观测）
        self._last_upsert_error = ""
        self._last_embed_error = ""
        # 默认 ONNX 嵌入模型线程安全（查询与后台同步可能并发调用）
        self._embed_lock = threading.Lock()
        # chromadb 默认嵌入函数是否已确认不可用（tokenizers 版本不兼容等）
        self._default_ef_broken = False
        # 内置 ONNX 推理会话缓存（tokenizer/session/输入名）
        self._onnx_state: dict = {"tokenizer": None, "session": None, "input_names": set()}

    # ------------------------------------------------------------------
    # 初始化
    # ------------------------------------------------------------------

    async def initialize(self, persist_dir: str = None) -> None:
        """初始化 ChromaDB 客户端与集合

        Args:
            persist_dir: 持久化目录，为 None 时使用内存模式
        """
        try:
            if persist_dir:
                # 持久化模式：数据保存到磁盘
                os.makedirs(persist_dir, exist_ok=True)
                self._client = chromadb.PersistentClient(
                    path=persist_dir,
                    settings=ChromaSettings(anonymized_telemetry=False),
                )
                logger.info("知识库持久化模式，目录: %s", persist_dir)
            else:
                # 内存模式：适合测试
                self._client = chromadb.Client(
                    settings=ChromaSettings(anonymized_telemetry=False),
                )
                logger.info("知识库内存模式")

            # 获取或创建集合
            self._collection = self._client.get_or_create_collection(
                name=self.COLLECTION_NAME,
                metadata={"description": "医保政策知识库"},
            )
            logger.info("集合 '%s' 就绪，现有文档 %d 条", self.COLLECTION_NAME, self._collection.count())

            # 初始化 OpenAI 客户端用于生成嵌入
            self._init_openai_client()

            self._initialized = True
        except Exception as e:
            logger.error("知识库初始化失败: %s", e)
            raise

        # 迭代（医疗知识库一期）：FTS5 文档仓初始化 + 空库播种 + 同义词加载。
        # 失败不阻断（检索降级为纯向量），与 Chroma 主路径解耦。
        try:
            await self._init_store()
        except Exception as e:
            logger.warning("FTS5 文档仓初始化失败（检索降级为纯向量）: %s", e)
            self._store = None

    def _knowledge_db_path(self) -> Path:
        """knowledge.db 路径：显式配置优先；否则跟随 Chroma 持久目录的父级
        （平台上 Chroma 在 /mnt/workspace/chroma_data，knowledge.db 落持久卷）。"""
        explicit = getattr(settings, "KNOWLEDGE_DB_PATH", "")
        if explicit:
            return Path(explicit)
        if settings.CHROMA_PERSIST_DIR:
            return Path(settings.CHROMA_PERSIST_DIR).parent / "knowledge.db"
        return Path("./knowledge.db")

    async def _init_store(self) -> None:
        from app.services.knowledge_store import KnowledgeStore

        self._store = await asyncio.to_thread(KnowledgeStore, self._knowledge_db_path())
        if await asyncio.to_thread(self._store.doc_count) == 0:
            seed = self._find_seed_json()
            if seed:
                documents = json.loads(Path(seed).read_text(encoding="utf-8"))
                await asyncio.to_thread(self._store.rebuild, documents, self._split_document)
                logger.info("知识库文档仓已从 %s 播种（%d 篇）", seed, len(documents))
        await self._load_synonyms()

    @staticmethod
    def _find_seed_json() -> str | None:
        candidates = [
            "../data/policy_knowledge.json",       # 开发：backend/ 运行
            "/app/data/policy_knowledge.json",     # 容器：Dockerfile COPY data/
            "data/policy_knowledge.json",
        ]
        for c in candidates:
            if Path(c).exists():
                return c
        return None

    async def _load_synonyms(self) -> None:
        """加载 P3 术语同义词表（synonym -> 规范名），查询扩展用。失败跳过。"""
        try:
            from sqlalchemy import select

            from app.database import async_session
            from app.models import Concept, ConceptSynonym

            async with async_session() as db:
                rows = (await db.execute(
                    select(ConceptSynonym.synonym, Concept.display)
                    .join(Concept, Concept.id == ConceptSynonym.concept_id)
                )).all()
            await asyncio.to_thread(self._store.set_synonyms, dict(rows))
            logger.info("知识库同义词扩展已启用（%d 条）", len(rows))
        except Exception as e:  # noqa: BLE001
            logger.warning("同义词加载失败（查询扩展跳过）: %s", e)

    async def read_original(self, doc_id: str) -> dict | None:
        """回读原文整篇（文章最大教训：检索命中后必须回原文补读）。"""
        if self._store is None:
            return None
        return await asyncio.to_thread(self._store.read_original, doc_id)

    # ------------------------------------------------------------------
    # 慢路检索：决策模型判证据 + 多跳（医疗知识库二期）
    # ------------------------------------------------------------------

    # 慢路候选池上限（文档块数，按 RRF 排序截断后整体交决策模型一次批量判别）：
    # 实测换说法题的证据段常排在快路第 31–60 名（如「转移接续期间看病报销」
    # 对应要点排第 47），30 条候选会把真正证据挡在池外；80 条覆盖全库约六成，
    # 判别提示词约 8K 字符，关闭思考后单次判别 1–2s，延迟可控。
    EVIDENCE_CANDIDATE_POOL = 80

    # 单次证据判别的超时预算（秒）：关闭思考后判别正常 0.3-0.6s（长尾 1-2s），
    # 4s 留足 6-8 倍余量；网关偶发长尾（实测出现过单次 56s）时按「慢路绝不
    # 阻塞」约束降级快路候选。超时上限取 4s 是为保证两轮判别都命中长尾时
    # 总延迟仍约 2.4s 检索 + 8s 超时 ≈ 10s，不击穿 P95 ≤ 10s 预算。
    EVIDENCE_JUDGE_TIMEOUT = 4.0

    EVIDENCE_PROMPT = """你是医疗知识库的证据判别器。给定一个用户问题和若干候选段落（编号），
判断每个段落是否为回答该问题的【必要证据】。

判定标准：
- 必要证据：段落本身提供了回答问题所需的关键信息（政策规定、办理流程、待遇标准、
  适用条件等），缺了它答案就不完整；
- 用户可能用口语或近义说法提问（如「瘫痪在床、照护费用」对应「失能人员、长期护理保险」，
  「药店买药」对应「定点零售药店」，「来不及备案」对应「急诊抢救视同已备案」），
  请按语义判断，不要因为段落没有出现问题原词就排除；
- 仅话题相关、只是背景介绍、或与其他段落重复的，不算必要证据；
- 多个段落都提供所需信息时（如要点段落与正文段落）一并选出；
  确实没有能回答问题的段落时返回空数组。

问题：{query}

候选段落：
{numbered}

只输出如下 JSON（不要其他内容）：{{"evidence": [段落编号, ...]}}"""

    async def search_evidence(self, query: str, top_k: int = 8,
                              category: str | None = None, llm=None,
                              hops: int = 1) -> dict:
        """慢路检索（医疗知识库二期）：快路召回 → 决策模型判证据 → 多跳扩展。

        对齐 SAG-Wiki 实测结论：检索给的是「准但碎」的段落，快路（0.84 档）
        靠判证据 + 多跳补到 0.99 档。判别失败/无 LLM 时降级为快路结果，
        绝不阻塞。

        Returns:
            {"results": [SearchResult...], "hops": 实际多跳轮数, "judged": 判别候选数,
             "degraded": 是否发生降级（无 LLM / 判别调用失败 → 返回未判别的快路候选）}
        """
        # 坑（已修）：候选池不能套快路的「同文档最多 2 chunk」分散约束——
        # 同一政策的申请流程/报销比例等证据段会被挡在候选池外，决策模型
        # 只看得到背景段，判不出必要证据。候选池 per_doc_limit=0。
        candidates = await self.search(
            query, top_k=self.EVIDENCE_CANDIDATE_POOL, category=category,
            min_score=0.0, per_doc_limit=0)
        if not candidates:
            return {"results": [], "hops": 0, "judged": 0, "degraded": False}

        evidence, degraded = await self._judge_evidence(query, candidates, llm)
        if degraded:
            # 降级为快路候选时剔除零相关近邻（向量相似度被截断为 0 且无 FTS
            # 命中的纯兜底结果）：离题问题（如「今天天气怎么样」）不应拿 0 分
            # 段落充当知识库证据作答，应保持「知识库未覆盖」/ 目录兜底。
            evidence = [r for r in evidence if r.score > 0.0]
        hops_used = 0
        seen = {c.metadata.get("chunk_id") for c in evidence}
        hop_evidence: list[SearchResult] = []

        # 首轮证据按 RRF 有效排序分（含过期降权）排序：原始 score 是各路
        # 异构分（FTS 位次分 vs 余弦相似度）量纲不同，混排会让过期/低 RRF 段
        # 靠原始分反超
        evidence.sort(
            key=lambda r: (r.metadata.get("rrf_rank", 0.0), r.score), reverse=True)

        # 多跳：从证据段落提取扩展词（不在原问题里的高频信息词）再召回一轮，
        # 新候选单独判证据后作为「补充证据」追加在首轮证据之后。
        for _ in range(max(0, hops)):
            if not evidence:
                break
            hop_query = self._hop_query(query, evidence[:3])
            if not hop_query:
                break
            # 多跳候选只取前 30：扩展词召回是「补充证据」，不需要全池重判，
            # 控制第二轮判别提示词体积与延迟（P95 ≤ 10s 预算）
            hop_candidates = await self.search(
                hop_query, top_k=30, category=category,
                min_score=0.0, per_doc_limit=0)
            hop_new = [c for c in hop_candidates
                       if c.metadata.get("chunk_id") not in seen]
            if not hop_new:
                break
            hop_judged, hop_degraded = await self._judge_evidence(hop_query, hop_new, llm)
            degraded = degraded or hop_degraded
            # 坑（已修）：两轮召回的 rrf_rank 来自不同候选池（80 vs 30），
            # 绝对分不可比——若把多跳证据与首轮证据直接按 rrf_rank 混排，
            # 第二轮的高分段落会反超首轮已判定的必要证据（实测把
            # 「困难群体大病倾斜政策」顶成医疗救助、「定点药店报销」顶成
            # 双通道）。因此多跳证据只在轮内排序后追加，首轮必要证据优先。
            hop_judged.sort(
                key=lambda r: (r.metadata.get("rrf_rank", 0.0), r.score), reverse=True)
            for c in hop_judged:
                seen.add(c.metadata.get("chunk_id"))
                hop_evidence.append(c)
            hops_used += 1

        return {"results": (evidence + hop_evidence)[:top_k], "hops": hops_used,
                "judged": len(candidates), "degraded": degraded}

    async def _judge_evidence(self, query: str, candidates: list, llm) -> tuple[list, bool]:
        """决策模型批量判证据：一次调用判全部候选（比逐条省一个量级调用）。

        判别失败/无 LLM → 降级返回全部候选（快路语义）。
        Returns: (保留的候选列表, 是否降级)
        """
        if not candidates:
            return candidates, False
        if llm is None:
            return candidates, True
        # 段落截断放宽到 320 字：政策 chunk 可达数百字，160 字会把后半段的
        # 证据（申请流程/报销比例）截掉，决策模型因看不到证据而误判无必要证据
        numbered = "\n".join(
            f"[{i}] {r.title}｜{r.content[:320]}"
            for i, r in enumerate(candidates, start=1))
        prompt = self.EVIDENCE_PROMPT.format(query=query, numbered=numbered)
        # 证据判别是分类任务，不需要推理模型的长思考：TeleAI xing4.1-preview
        # 默认思考会让单次判别 4s→60s 波动，还可能耗尽 max_tokens 返回空内容
        # 触发降级；通过 extra_body 关闭思考（不支持该参数的网关自动去掉重试）
        from app.services.llm_service import disable_thinking_kwargs

        chat_kwargs = disable_thinking_kwargs(llm.chat, temperature=0.0)
        timeout = self.EVIDENCE_JUDGE_TIMEOUT
        try:
            resp = await asyncio.wait_for(
                llm.chat([{"role": "user", "content": prompt}], **chat_kwargs),
                timeout=timeout,
            )
            data = json.loads(self._extract_json(resp))
            ids = {int(x) for x in data.get("evidence", [])}
            picked = [r for i, r in enumerate(candidates, start=1) if i in ids]
            logger.info("证据判别：%d/%d 段落被判为必要证据", len(picked), len(candidates))
            return picked, False
        except (asyncio.TimeoutError, TimeoutError):
            logger.warning("证据判别超时（>%.1fs，降级返回快路候选）", timeout)
            return candidates, True
        except Exception as e:  # noqa: BLE001
            logger.warning("证据判别失败（降级返回快路候选）: %s", e)
            return candidates, True

    @staticmethod
    def _extract_json(resp: str) -> str:
        """从 LLM 回复中提取 JSON（容忍 ```json 围栏与前后杂文本）。"""
        text = resp.strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.S)
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1:
            return text[start:end + 1]
        return text

    def _hop_query(self, query: str, evidence: list) -> str:
        """多跳扩展词：证据段落里的高频信息词（不在原问题中），取 top-5。"""
        if self._store is None:
            return ""
        from collections import Counter

        query_tokens = set(self._store.tokenize(query).split())
        tokens: list[str] = []
        for r in evidence:
            tokens += [t for t in self._store.tokenize(r.content).split()
                       if len(t) >= 2 and t not in query_tokens]
        if not tokens:
            return ""
        top = [t for t, _ in Counter(tokens).most_common(5)]
        return query + " " + " ".join(top)

    def _init_openai_client(self):
        """懒加载 OpenAI 客户端"""
        try:
            from openai import OpenAI
            self._openai_client = OpenAI(
                api_key=self._embedding_api_key or "dummy",
                base_url=self._embedding_base_url,
            )
            logger.info("OpenAI 兼容客户端初始化成功 (base_url=%s)", self._embedding_base_url)
        except ImportError:
            logger.warning("openai 库未安装，将使用 ChromaDB 默认嵌入")
            self._openai_client = None
        except Exception as e:
            logger.warning("OpenAI 客户端初始化失败: %s，将使用默认嵌入", e)
            self._openai_client = None

    # ------------------------------------------------------------------
    # 嵌入向量生成
    # ------------------------------------------------------------------

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """公共嵌入入口：API 优先，失败回退本地 ONNX 默认嵌入（零网络）。

        供知识库以外的语义匹配复用（如 Ask-数链本体目录的向量召回）。
        """
        return self._generate_embeddings(texts)

    def _generate_embeddings(self, texts: list[str]) -> list[list[float]]:
        """为文本列表生成嵌入向量

        优先使用 OpenAI 兼容 API，失败时回退到 ChromaDB 默认嵌入函数。
        """
        if not texts:
            return []

        # 尝试使用 OpenAI 兼容 API（仅当显式配置了 key 才走此路径；
        # key 为空时客户端用 dummy key 调用必失败，白等一次连接超时再回退，拖慢每次检索）
        if self._openai_client is not None and self._embedding_api_key:
            try:
                response = self._openai_client.embeddings.create(
                    input=texts,
                    model=self._embedding_model,
                )
                embeddings = [item.embedding for item in response.data]
                logger.debug("通过 API 生成 %d 条嵌入向量", len(embeddings))
                return embeddings
            except Exception as e:
                logger.warning("API 嵌入生成失败: %s，回退到默认嵌入", e)

        # 回退：使用 ChromaDB 默认嵌入（sentence-transformers）
        if not self._default_ef_broken:
            try:
                from chromadb.utils import embedding_functions
                self._ensure_onnx_cache(embedding_functions)
                ef = embedding_functions.DefaultEmbeddingFunction()
                with self._embed_lock:
                    embeddings = ef(texts)
                self._last_embed_error = ""
                logger.debug("通过默认嵌入函数生成 %d 条嵌入向量", len(embeddings))
                return embeddings
            except Exception as e:  # noqa: BLE001
                # 新版/特定版本 tokenizers 与 chromadb ONNX 包装不兼容
                # （如 'Tokenizer' object has no attribute 'enable_truncation'）：
                # 标记后走下方自实现 ONNX 推理（同一预置模型，绕过其 tokenizer 包装）
                self._default_ef_broken = True
                logger.warning("默认嵌入函数不可用（%s），改走内置 ONNX 推理", e)

        try:
            with self._embed_lock:
                embeddings = self._onnx_embed(texts)
            self._last_embed_error = ""
            logger.debug("通过内置 ONNX 推理生成 %d 条嵌入向量", len(embeddings))
            return embeddings
        except Exception as e:
            self._last_embed_error = f"{type(e).__name__}: {e}"[:300]
            logger.error("内置 ONNX 嵌入也失败: %s", e)
            raise RuntimeError(f"无法生成嵌入向量: {e}") from e

    @staticmethod
    def _resolve_onnx_dir() -> Path | None:
        """定位预置 all-MiniLM-L6-v2 ONNX 模型目录（含 model.onnx + vocab.txt/tokenizer.json）。"""
        candidates: list[Path] = []
        env_dir = os.environ.get("CHROMA_ONNX_MODEL_DIR", "").strip()
        if env_dir:
            candidates.append(Path(env_dir))
        try:
            from chromadb.utils import embedding_functions
            candidates.append(
                Path(str(embedding_functions.ONNXMiniLM_L6_V2.DOWNLOAD_PATH)) / "onnx")
        except Exception:  # noqa: BLE001
            pass
        candidates += [
            Path("/root/.cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx"),
            Path("/app/.cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx"),
            Path(os.path.expanduser("~")) / ".cache/chroma/onnx_models/all-MiniLM-L6-v2/onnx",
        ]
        for cand in candidates:
            if (cand / "model.onnx").is_file() and (
                (cand / "vocab.txt").is_file() or (cand / "tokenizer.json").is_file()
            ):
                return cand
        return None

    @staticmethod
    def _ensure_onnx_cache(embedding_functions) -> None:
        """确保默认 ONNX 嵌入模型缓存路径可用。

        镜像构建时模型预置在 /root/.cache/chroma/onnx_models/...；运行时若
        HOME 与构建期不同（Path.home() 指向别处），默认路径找不到模型会尝试
        从海外 S3 下载，容器内通常不可达。这里探测候选路径里已存在的模型
        目录并改写 ONNXMiniLM_L6_V2.DOWNLOAD_PATH，纯本地文件探测。
        """
        try:
            onnx_cls = embedding_functions.ONNXMiniLM_L6_V2
            cur = Path(str(onnx_cls.DOWNLOAD_PATH))
            if (cur / "onnx" / "model.onnx").is_file():
                return
            found = KnowledgeBase._resolve_onnx_dir()
            if found is not None:
                onnx_cls.DOWNLOAD_PATH = found.parent
                logger.info("ONNX 嵌入模型缓存路径修正为 %s", found.parent)
        except Exception as e:  # noqa: BLE001
            logger.debug("ONNX 缓存路径探测失败（忽略）: %s", e)

    @staticmethod
    def _is_chinese_char(cp: int) -> bool:
        return (
            0x4E00 <= cp <= 0x9FFF
            or 0x3400 <= cp <= 0x4DBF
            or 0x20000 <= cp <= 0x2A6DF
            or 0x2A700 <= cp <= 0x2B73F
            or 0x2B740 <= cp <= 0x2B81F
            or 0x2B820 <= cp <= 0x2CEAF
            or 0xF900 <= cp <= 0xFAFF
            or 0x2F800 <= cp <= 0x2FA1F
        )

    @classmethod
    def _bert_tokenize(cls, text: str, vocab: dict[str, int], max_tokens: int = 256) -> list[int]:
        """BERT uncased WordPiece 分词（纯 Python，对齐 all-MiniLM-L6-v2）。

        不依赖 tokenizers 库（其各版本 Python API 变动会导致在线环境
        encode/enable_truncation 缺失）；只用镜像预置的 vocab.txt。
        """
        import unicodedata

        def is_ws(ch: str) -> bool:
            if ch in (" ", "\t", "\n", "\r"):
                return True
            return unicodedata.category(ch) == "Zs"

        def is_control(ch: str) -> bool:
            if ch in ("\t", "\n", "\r"):
                return False
            return unicodedata.category(ch).startswith("C")

        def is_punct(ch: str) -> bool:
            cp = ord(ch)
            if (33 <= cp <= 47) or (58 <= cp <= 64) or (91 <= cp <= 96) or (123 <= cp <= 126):
                return True
            return unicodedata.category(ch).startswith("P")

        def strip_accents(s: str) -> str:
            s = unicodedata.normalize("NFD", s)
            return "".join(c for c in s if unicodedata.category(c) != "Mn")

        cleaned = []
        for ch in text or "":
            cp = ord(ch)
            if cp == 0 or cp == 0xFFFD or is_control(ch):
                continue
            if is_ws(ch):
                cleaned.append(" ")
            elif cls._is_chinese_char(cp):
                cleaned.append(" " + ch + " ")
            else:
                cleaned.append(ch)
        basic_tokens: list[str] = []
        for token in "".join(cleaned).split():
            token = strip_accents(token.lower())
            buf: list[str] = []
            for ch in token:
                if is_punct(ch):
                    if buf:
                        basic_tokens.append("".join(buf))
                        buf = []
                    basic_tokens.append(ch)
                else:
                    buf.append(ch)
            if buf:
                basic_tokens.append("".join(buf))

        ids: list[int] = [101]  # [CLS]
        unk = vocab.get("[UNK]", 100)
        for token in basic_tokens:
            if len(token) > 100:
                ids.append(unk)
                continue
            start = 0
            while start < len(token):
                end = len(token)
                piece_id = None
                while start < end:
                    piece = token[start:end]
                    if start > 0:
                        piece = "##" + piece
                    if piece in vocab:
                        piece_id = vocab[piece]
                        break
                    end -= 1
                if piece_id is None:
                    ids.append(unk)
                    break
                ids.append(piece_id)
                start = end
        ids.append(102)  # [SEP]
        if len(ids) > max_tokens:
            ids = ids[: max_tokens - 1] + [102]
        return ids

    def _onnx_embed(self, texts: list[str]) -> list[list[float]]:
        """自实现 ONNX 嵌入（all-MiniLM-L6-v2，mean pooling + L2 归一化）。

        不依赖 chromadb 的 tokenizer 包装与 tokenizers 库（各版本 API 变动
        会导致在线环境 encode/enable_truncation 缺失）；使用纯 Python BERT
        WordPiece（vocab.txt）+ onnxruntime.InferenceSession。模型文件来自镜像预置。
        """
        import numpy as np
        import onnxruntime as ort

        state = self._onnx_state
        if state.get("session") is None:
            model_dir = self._resolve_onnx_dir()
            if model_dir is None:
                raise RuntimeError("未找到预置 ONNX 嵌入模型文件（model.onnx/vocab.txt）")
            vocab: dict[str, int] = {}
            vocab_path = model_dir / "vocab.txt"
            if vocab_path.is_file():
                for i, line in enumerate(
                    vocab_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                ):
                    vocab[line.strip()] = i
            if not vocab:
                raise RuntimeError("预置 ONNX 模型缺少 vocab.txt，无法分词")
            so = ort.SessionOptions()
            so.log_severity_level = 3
            so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            sess = ort.InferenceSession(
                str(model_dir / "model.onnx"),
                sess_options=so,
                providers=ort.get_available_providers(),
            )
            state["vocab"] = vocab
            state["session"] = sess
            state["input_names"] = {i.name for i in sess.get_inputs()}
            logger.info("内置 ONNX 嵌入模型已加载: %s（词表 %d）", model_dir, len(vocab))

        sess = state["session"]
        vocab = state["vocab"]
        input_names = state["input_names"]
        out: list[list[float]] = []
        max_tokens = 256
        batch_size = 16
        for start in range(0, len(texts), batch_size):
            batch = texts[start:start + batch_size]
            id_lists = [self._bert_tokenize(t or " ", vocab, max_tokens) for t in batch]
            maxlen = max((len(x) for x in id_lists), default=1) or 1
            input_ids = np.zeros((len(batch), maxlen), dtype=np.int64)
            attention = np.zeros((len(batch), maxlen), dtype=np.int64)
            for r, ids in enumerate(id_lists):
                input_ids[r, :len(ids)] = ids
                attention[r, :len(ids)] = 1
            feeds = {
                "input_ids": input_ids,
                "attention_mask": attention,
                "token_type_ids": np.zeros_like(input_ids),
            }
            feeds = {k: v for k, v in feeds.items() if k in input_names}
            hidden = sess.run(None, feeds)[0]
            mask = attention[..., None].astype(np.float32)
            summed = (hidden * mask).sum(axis=1)
            counts = np.clip(mask.sum(axis=1), 1e-9, None)
            vecs = summed / counts
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            norms[norms == 0] = 1e-12
            vecs = vecs / norms
            out.extend(v.astype(float).tolist() for v in vecs)
        return out

    # ------------------------------------------------------------------
    # 文档分块
    # ------------------------------------------------------------------

    def _split_document(self, doc: dict) -> list[dict]:
        """将一篇政策文档拆分为多个可检索的文本块

        分块策略：
        1. 每个 key_point 作为一个独立块
        2. content 按段落/小节分割，超长段落按字符数切分
        3. 每个块都携带完整的元数据（标题、分类、来源等）
        """
        chunks: list[dict] = []
        doc_id = doc.get("id", "unknown")
        title = doc.get("title", "")
        category = doc.get("category", "")
        source = doc.get("source", "")
        publish_date = doc.get("publish_date", "")
        effective_date = doc.get("effective_date", "")
        expire_date = doc.get("expire_date", "")
        version = doc.get("version", "")
        tags = doc.get("tags", [])
        applicable_to = doc.get("applicable_to", "")

        # 基础元数据，每个块都会携带
        base_metadata = {
            "doc_id": doc_id,
            "title": title,
            "category": category,
            "source": source,
            "publish_date": publish_date,
            "effective_date": effective_date,
            "expire_date": expire_date,
            "version": version,
            "tags": ",".join(tags) if isinstance(tags, list) else str(tags),
            "applicable_to": applicable_to,
        }

        # ---- 块类型 1：摘要块 ----
        summary = doc.get("summary", "").strip()
        if summary:
            chunks.append({
                "id": f"{doc_id}_summary",
                "content": f"【摘要】{title}\n{summary}",
                "metadata": {**base_metadata, "chunk_type": "summary"},
            })

        # ---- 块类型 2：要点块 ----
        key_points = doc.get("key_points", [])
        for i, point in enumerate(key_points):
            point_text = point.strip()
            if point_text:
                chunks.append({
                    "id": f"{doc_id}_kp_{i}",
                    "content": f"【要点】{title}\n{point_text}",
                    "metadata": {**base_metadata, "chunk_type": "key_point", "point_index": i},
                })

        # ---- 块类型 3：正文内容块 ----
        content = doc.get("content", "").strip()
        if content:
            # 先按段落（一、二、三... 或 1. 2. 3. 等编号）分割
            sections = self._split_by_sections(content)
            for i, section in enumerate(sections):
                section = section.strip()
                if not section:
                    continue
                # 如果段落过长，进一步按字符数切分
                if len(section) > self.CHUNK_MAX_LENGTH:
                    sub_chunks = self._split_by_length(section, self.CHUNK_MAX_LENGTH, self.CHUNK_OVERLAP)
                    for j, sub in enumerate(sub_chunks):
                        chunks.append({
                            "id": f"{doc_id}_content_{i}_{j}",
                            "content": f"【正文】{title}\n{sub}",
                            "metadata": {**base_metadata, "chunk_type": "content", "section_index": i},
                        })
                else:
                    chunks.append({
                        "id": f"{doc_id}_content_{i}",
                        "content": f"【正文】{title}\n{section}",
                        "metadata": {**base_metadata, "chunk_type": "content", "section_index": i},
                    })

        logger.debug("文档 '%s' 拆分为 %d 个块", title, len(chunks))
        return chunks

    @staticmethod
    def _split_by_sections(text: str) -> list[str]:
        """按中文编号段落（一、二、三… 或 1. 2. 3.）分割正文"""
        # 匹配 "一、" "二、" 等中文序号 或 "1." "2." 阿拉伯数字序号
        pattern = r"(?=^[一二三四五六七八九十]+、|^\d+\.)"
        sections = re.split(pattern, text, flags=re.MULTILINE)
        # 过滤空段
        return [s for s in sections if s.strip()]

    @staticmethod
    def _split_by_length(text: str, max_length: int, overlap: int) -> list[str]:
        """按固定长度切分文本，保留重叠部分以保持上下文连贯"""
        chunks: list[str] = []
        start = 0
        while start < len(text):
            end = start + max_length
            chunks.append(text[start:end])
            start = end - overlap
        return chunks

    # ------------------------------------------------------------------
    # 文档索引
    # ------------------------------------------------------------------

    async def index_documents(self, documents: list[dict]) -> int:
        """将文档列表索引到知识库

        Args:
            documents: 政策文档列表，每篇包含 id/title/category/content 等字段

        Returns:
            索引的文本块总数
        """
        if not self._initialized:
            raise RuntimeError("知识库未初始化，请先调用 initialize()")

        all_chunks: list[dict] = []
        for doc in documents:
            chunks = self._split_document(doc)
            all_chunks.extend(chunks)

        if not all_chunks:
            logger.warning("没有可索引的文档块")
            return 0

        # 分批处理嵌入生成（每批最多 100 条，避免 API 限流）
        batch_size = 100
        total_indexed = 0

        for batch_start in range(0, len(all_chunks), batch_size):
            batch = all_chunks[batch_start:batch_start + batch_size]
            texts = [c["content"] for c in batch]
            ids = [c["id"] for c in batch]
            metadatas = [c["metadata"] for c in batch]

            try:
                # 生成嵌入向量
                embeddings = self._generate_embeddings(texts)

                # 写入 ChromaDB（upsert 模式，重复 ID 会覆盖）
                self._collection.upsert(
                    ids=ids,
                    documents=texts,
                    embeddings=embeddings,
                    metadatas=metadatas,
                )
                total_indexed += len(batch)
                logger.info("已索引第 %d-%d 块（共 %d 块）", batch_start + 1, batch_start + len(batch), len(all_chunks))
            except Exception as e:
                logger.error("索引批次 %d-%d 失败: %s", batch_start + 1, batch_start + len(batch), e)
                # 尝试逐条索引以跳过问题数据
                for chunk in batch:
                    try:
                        emb = self._generate_embeddings([chunk["content"]])
                        self._collection.upsert(
                            ids=[chunk["id"]],
                            documents=[chunk["content"]],
                            embeddings=emb,
                            metadatas=[chunk["metadata"]],
                        )
                        total_indexed += 1
                    except Exception as inner_e:
                        logger.error("单条索引失败 (%s): %s", chunk["id"], inner_e)

        logger.info("文档索引完成，共索引 %d 个文本块", total_indexed)

        # 迭代（医疗知识库一期）：双写 FTS5 文档仓（全量重建语义——
        # index_documents 只被全量语料调用）。失败不影响 Chroma 主路径。
        if self._store is not None:
            try:
                await asyncio.to_thread(self._store.rebuild, documents, self._split_document)
            except Exception as e:  # noqa: BLE001
                logger.warning("FTS5 文档仓写入失败（检索降级纯向量）: %s", e)

        return total_indexed

    async def mark_expired(self, doc_id: str, expire_date: str) -> bool:
        """把文档标为过期（版本取代，三期）：同步更新 FTS 文档仓与 Chroma 元数据。

        不重建 chunks——保留原文/要点段落，只在检索时降权并给引用加过期标注。
        """
        changed = False
        if self._store is not None:
            changed = await asyncio.to_thread(
                self._store.update_expire_date, doc_id, expire_date)
        if self._initialized and self._collection is not None:
            try:
                res = self._collection.get(where={"doc_id": doc_id}, include=["metadatas"])
                ids = res.get("ids") or []
                metas = res.get("metadatas") or []
                if ids:
                    new_metas = [{**(m or {}), "expire_date": expire_date} for m in metas]
                    self._collection.update(ids=ids, metadatas=new_metas)
                    changed = True
            except Exception as e:  # noqa: BLE001
                logger.warning("Chroma 过期标记更新失败 (doc_id=%s): %s", doc_id, e)
        return changed

    def _upsert_chroma_chunks(self, documents: list[dict]) -> int:
        """把文档块写入 Chroma（同步实现，由 upsert_documents 放线程池执行）。

        嵌入推理（ONNX，单篇数秒）必须离开事件循环，否则后台语料同步会把
        整个 FastAPI 服务卡住数分钟（健康探活失败/请求超时）。
        写入顺序：先为整篇生成全部向量（失败则跳过该篇、保留旧向量），成功
        后再删旧块并 upsert——避免嵌入失败时先把旧向量删掉导致索引丢失。
        失败原因记录到 self._last_upsert_error 供诊断。
        """
        total_indexed = 0
        for doc in documents:
            chunks = self._split_document(doc)
            if not chunks:
                continue
            doc_id = doc.get("id", "unknown")
            texts = [c["content"] for c in chunks]
            ids = [c["id"] for c in chunks]
            metadatas = [c["metadata"] for c in chunks]
            batch_size = 100

            embeddings: list[list[float]] = []
            try:
                for batch_start in range(0, len(texts), batch_size):
                    batch_texts = texts[batch_start:batch_start + batch_size]
                    embeddings.extend(self._generate_embeddings(batch_texts))
                if len(embeddings) != len(texts):
                    raise RuntimeError(
                        f"嵌入数量不匹配：{len(embeddings)} != {len(texts)}")
            except Exception as e:  # noqa: BLE001
                if not self._last_upsert_error:
                    self._last_upsert_error = f"{type(e).__name__}: {e}"[:300]
                logger.error("文档向量化失败 (doc_id=%s)，保留其旧向量: %s", doc_id, e)
                continue

            try:
                existing = self._collection.get(where={"doc_id": doc_id}, include=[])
                old_ids = [i for i in (existing.get("ids") or []) if i not in set(ids)]
                if old_ids:
                    self._collection.delete(ids=old_ids)
            except Exception as e:  # noqa: BLE001
                logger.warning("清理旧 chunk 失败 (doc_id=%s): %s", doc_id, e)

            for batch_start in range(0, len(ids), batch_size):
                sl = slice(batch_start, batch_start + batch_size)
                try:
                    self._collection.upsert(
                        ids=ids[sl], documents=texts[sl],
                        embeddings=embeddings[sl], metadatas=metadatas[sl])
                    total_indexed += len(ids[sl])
                except Exception as e:  # noqa: BLE001
                    if not self._last_upsert_error:
                        self._last_upsert_error = f"{type(e).__name__}: {e}"[:300]
                    logger.error("增量索引批次失败 (doc_id=%s): %s，逐条重试", doc_id, e)
                    for i in range(batch_start, min(batch_start + batch_size, len(ids))):
                        try:
                            self._collection.upsert(
                                ids=[ids[i]], documents=[texts[i]],
                                embeddings=[embeddings[i]], metadatas=[metadatas[i]])
                            total_indexed += 1
                        except Exception as inner_e:  # noqa: BLE001
                            if not self._last_upsert_error:
                                self._last_upsert_error = (
                                    f"{type(inner_e).__name__}: {inner_e}"[:300])
                            logger.error("单条增量索引失败 (%s): %s", ids[i], inner_e)
        return total_indexed

    async def upsert_documents(self, documents: list[dict]) -> int:
        """增量入库（语料扩充管线，三期）：按 doc_id 替换，不重建全库。

        - Chroma：先删该 doc_id 的旧 chunk（避免修订变短后残留），再 upsert 新 chunk；
        - FTS5 文档仓：走 store.upsert_documents 按 doc_id 替换；
        - 语义：新语料 / 文档修订版本 / 被 supersedes 的旧文档更新（expire_date）
          都走这里；失败的批逐条重试跳过坏数据，不拖垮整批。

        Returns: 成功写入 Chroma 的文本块数
        """
        if not self._initialized:
            raise RuntimeError("知识库未初始化，请先调用 initialize()")

        self._last_upsert_error = ""
        total_indexed = await asyncio.to_thread(self._upsert_chroma_chunks, documents)

        if self._store is not None:
            try:
                await asyncio.to_thread(
                    self._store.upsert_documents, documents, self._split_document)
            except Exception as e:  # noqa: BLE001
                logger.warning("FTS5 文档仓增量写入失败（检索降级纯向量）: %s", e)

        logger.info("增量入库完成：%d 篇文档 / %d 个文本块", len(documents), total_indexed)
        return total_indexed

    # ------------------------------------------------------------------
    # 检索
    # ------------------------------------------------------------------

    async def search(
        self,
        query: str,
        top_k: int = 5,
        category: str = None,
        min_score: float = 0.5,
        per_doc_limit: int = 2,
    ) -> list[SearchResult]:
        """混合检索：FTS5 全文（同义词扩展）+ 向量相似度 + 关键词，RRF 三路融合

        Args:
            query: 用户查询文本
            top_k: 返回最相关的 K 条结果
            category: 按政策分类过滤（如 "门诊慢病政策"）
            min_score: 最低相关度阈值（0-1），低于此值的结果被过滤
            per_doc_limit: 同一文档最多保留的 chunk 数（0 = 不限）。
                快路用默认 2（文档分散防单文档占满 top-k）；慢路候选池必须传 0，
                否则同一政策的其他段落（真正的证据段）进不了候选池。

        Returns:
            按 RRF 融合序排列的 SearchResult 列表（metadata 带 chunk_id/doc_id，
            供回读原文与引用溯源）
        """
        if not self._initialized:
            raise RuntimeError("知识库未初始化，请先调用 initialize()")

        # 1. FTS5 全文检索（医疗知识库一期）：同义词扩展 + trigram 中文匹配。
        # 嵌入生成（首次含 ONNX 模型下载）是重同步 IO，必须放线程池，
        # 否则会阻塞事件循环（曾引发线上 chat 504）。
        fts_results: list[SearchResult] = []
        if self._store is not None:
            try:
                raw = await asyncio.to_thread(
                    self._store.fts_search, query, top_k * 2, category
                )
                fts_results = [self._store_row_to_result(r) for r in raw]
            except Exception as e:  # noqa: BLE001
                logger.warning("FTS5 检索失败（降级纯向量）: %s", e)

        # 2. 查询嵌入只算一次：向量路与关键词路（Chroma where_document 查询）
        #    共用。默认 ONNX 嵌入单次约 0.8-1s，旧实现对关键词每个词各调一次
        #    query_texts（多跳查询含 5 个扩展词时嵌 6-7 次），把单次 search
        #    从 ~1s 拖到 7-9s，直接击穿慢路 P95 ≤ 10s 预算。
        query_embedding: list[float] | None = None
        if self._collection is not None:
            try:
                query_embedding = (await asyncio.to_thread(
                    self._generate_embeddings, [query]))[0]
            except Exception as e:  # noqa: BLE001
                logger.error("查询嵌入生成失败: %s", e)

        # 3. 向量相似度检索
        vector_results = await asyncio.to_thread(
            self._vector_search, query, top_k * 2, category, query_embedding
        )

        # 4. 关键词检索（放到线程池，避免同步 Chroma 查询阻塞事件循环）
        keyword_results = await asyncio.to_thread(
            self._keyword_search, query, top_k * 2, category, query_embedding
        )

        # 5. RRF 三路融合（Reciprocal Rank Fusion：各路名次倒数求和，
        #    无需把异构分数拉到同一量纲——文章 SAG 同款融合思路）
        merged = self._rrf_fuse([fts_results, vector_results, keyword_results])

        # 6. 过滤低分结果（score 保留各路原始 0-1 分）
        candidates = [r for r in merged if r.score >= min_score]

        # 7. 文档分散：同一文档最多 2 个 chunk 进 top-k——避免单文档多段
        #    占满名额（SAG-Wiki 教训：R@K 是文档级指标，chunk 级堆叠会假性
        #    挤掉其他相关文档）
        final: list[SearchResult] = []
        per_doc: dict[str, int] = {}
        for r in candidates:
            doc_id = r.metadata.get("doc_id", r.title)
            if per_doc_limit and per_doc.get(doc_id, 0) >= per_doc_limit:
                continue
            per_doc[doc_id] = per_doc.get(doc_id, 0) + 1
            final.append(r)
            if len(final) >= top_k:
                break

        return final

    @staticmethod
    def _store_row_to_result(r: dict) -> SearchResult:
        """文档仓段落 → SearchResult（metadata 带 chunk_id 供回读原文）。"""
        return SearchResult(
            content=r.get("text", ""),
            source=r.get("source", ""),
            title=r.get("title", ""),
            category=r.get("category", ""),
            score=r.get("score", 0.5),
            metadata={
                "doc_id": r.get("doc_id", ""),
                "chunk_id": r.get("chunk_id", ""),
                "heading": r.get("heading", ""),
                "publish_date": r.get("publish_date", ""),
                "effective_date": r.get("effective_date", ""),
                "expire_date": r.get("expire_date", ""),
                "version": r.get("version", ""),
                "expired": is_expired(r.get("expire_date", "")),
                "score_type": "fts",
            },
        )

    @staticmethod
    def _rrf_fuse(result_lists: list[list[SearchResult]], k: int = 60) -> list[SearchResult]:
        """Reciprocal Rank Fusion：score = Σ 1/(k + rank_i)。

        各路检索的分数量纲不同（bm25 / 余弦距离 / 关键词加分），RRF 只用
        名次融合，鲁棒且无需调参。同条结果以分量分最高者作代表（min_score
        过滤仍按原始分语义）。
        """
        rrf_scores: dict[str, float] = {}
        best: dict[str, SearchResult] = {}
        for results in result_lists:
            for rank, r in enumerate(results, start=1):
                key = r.metadata.get("chunk_id") or f"{r.title}:{r.content[:50]}"
                rrf_scores[key] = rrf_scores.get(key, 0.0) + 1.0 / (k + rank)
                if key not in best or r.score > best[key].score:
                    best[key] = r
        # 过期知识降权（三期）：过期/被取代文档仍保留（历史问题可能仍问旧政策），
        # 但排序乘 EXPIRED_DOC_PENALTY 并打 expired 标记供引用标注
        def _rank_score(item) -> float:
            r = best[item[0]]
            if r.metadata.get("expired") or is_expired(r.metadata.get("expire_date", "")):
                r.metadata["expired"] = True
                return item[1] * EXPIRED_DOC_PENALTY
            return item[1]

        ordered = sorted(rrf_scores.items(), key=_rank_score, reverse=True)
        out: list[SearchResult] = []
        for key, rrf in ordered:
            r = best[key]
            r.metadata["rrf"] = round(rrf, 6)
            # 含过期降权的有效排序分（慢路多跳合并后按它重排，避免混用原始分）
            r.metadata["rrf_rank"] = round(_rank_score((key, rrf)), 6)
            out.append(r)
        return out

    async def prewarm(self) -> bool:
        """冷启动预热：强制完成嵌入模型的下载/加载（P2.5 生产化）。

        默认嵌入走 ChromaDB 自带 sentence-transformers（ONNX），模型在
        首次 _generate_embeddings 时才下载并载入内存（10-30s 级冷启动），
        若由首个用户请求承担会造成首条消息超长延迟。启动时由编排器在
        后台任务调用本方法提前预热；失败不影响功能（首次检索会再加载）。
        """
        if not self._initialized:
            return False
        try:
            await asyncio.to_thread(self._generate_embeddings, ["浙江电信·医疗数链平台知识库预热"])
            logger.info("知识库嵌入模型预热完成（ONNX 已载入内存）")
            return True
        except Exception as e:  # noqa: BLE001 —— 预热失败只告警，不阻断启动
            logger.warning("知识库预热失败（首次检索时会再尝试加载）: %s", e)
            return False

    def _vector_search(self, query: str, n_results: int, category: str = None,
                       query_embedding: list[float] | None = None) -> list[SearchResult]:
        """向量相似度检索（query_embedding 可由 search 预计算后复用）"""
        if query_embedding is None:
            if self._collection is None:
                return []
            try:
                query_embedding = self._generate_embeddings([query])[0]
            except Exception as e:
                logger.error("查询嵌入生成失败: %s", e)
                return []

        where_filter = None
        if category:
            where_filter = {"category": category}

        try:
            results = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=n_results,
                where=where_filter,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as e:
            logger.error("向量检索失败: %s", e)
            return []

        return self._parse_chroma_results(results, score_type="vector")

    def _keyword_search(self, query: str, n_results: int, category: str = None,
                        query_embedding: list[float] | None = None) -> list[SearchResult]:
        """关键词检索（利用 ChromaDB 的 where_document 过滤）

        query_embedding 由 search 传入时直接用 query_embeddings 查询（Chroma
        仍按查询向量相似度排序），不再为每个关键词单独调 query_texts 重新嵌入。
        """
        if self._collection is None:
            return []
        # 提取查询中的关键词（简单分词：去除停用词，按字/词切分）
        keywords = self._extract_keywords(query)
        if not keywords:
            return []

        where_filter = None
        if category:
            where_filter = {"category": category}

        search_results: list[SearchResult] = []

        for kw in keywords:
            try:
                doc_filter = {"$contains": kw}
                combined_where = where_filter
                if where_filter:
                    combined_where = {"$and": [where_filter, {"document": doc_filter}]}
                if query_embedding is not None:
                    embed_kwargs = {"query_embeddings": [query_embedding]}
                else:
                    # 查询嵌入生成失败的兜底：仅嵌一次原查询，不逐词重嵌
                    embed_kwargs = {"query_texts": [query]}

                results = self._collection.query(
                    n_results=n_results,
                    where=combined_where,
                    where_document={"$contains": kw},
                    include=["documents", "metadatas", "distances"],
                    **embed_kwargs,
                )
                search_results.extend(self._parse_chroma_results(results, score_type="keyword"))
            except Exception as e:
                logger.debug("关键词 '%s' 检索失败: %s", kw, e)

        return search_results

    @staticmethod
    def _extract_keywords(query: str) -> list[str]:
        """从查询中提取关键词

        简单策略：去除常见停用词，保留 2-4 字的词组。
        生产环境建议使用 jieba 等分词工具。
        """
        # 医保领域常见停用词
        stopwords = {"的", "了", "是", "在", "有", "和", "与", "或", "吗", "呢", "啊",
                      "怎么", "什么", "如何", "哪些", "多少", "能不能", "可以", "是否",
                      "我", "你", "他", "她", "它", "这", "那", "个", "一", "不"}

        # 简单按标点和空格切分
        parts = re.split(r"[，。？！、\s]+", query)
        keywords = []
        for part in parts:
            part = part.strip()
            if part and part not in stopwords and len(part) >= 2:
                keywords.append(part)

        # 如果没有提取到关键词，退回原始查询
        return keywords if keywords else [query]

    @staticmethod
    def _parse_chroma_results(results: dict, score_type: str = "vector") -> list[SearchResult]:
        """解析 ChromaDB 查询结果为 SearchResult 列表"""
        search_results: list[SearchResult] = []

        if not results or not results.get("documents"):
            return search_results

        documents = results["documents"][0] if results["documents"] else []
        metadatas = results["metadatas"][0] if results["metadatas"] else []
        distances = results["distances"][0] if results["distances"] else []
        # chunk_id 就是 Chroma 的文档 ID（索引时 ids=chunk["id"]）：
        # 补进 metadata 才能与 FTS 路 / RRF 融合正确去重、供回读定位
        ids = results.get("ids")[0] if results.get("ids") else []

        for i, doc in enumerate(documents):
            meta = metadatas[i] if i < len(metadatas) else {}
            dist = distances[i] if i < len(distances) else 1.0

            # 将距离转换为 0-1 的相似度分数
            # ChromaDB 默认使用余弦距离，范围 0-2，0 表示完全相同
            score = max(0.0, 1.0 - dist)

            # 关键词匹配的结果给予适当加分
            if score_type == "keyword":
                score = min(1.0, score + 0.1)

            search_results.append(SearchResult(
                content=doc,
                source=meta.get("source", ""),
                title=meta.get("title", ""),
                category=meta.get("category", ""),
                score=round(score, 4),
                metadata={
                    "doc_id": meta.get("doc_id", ""),
                    "chunk_id": ids[i] if i < len(ids) else "",
                    "chunk_type": meta.get("chunk_type", ""),
                    "tags": meta.get("tags", ""),
                    "publish_date": meta.get("publish_date", ""),
                    "effective_date": meta.get("effective_date", ""),
                    "expire_date": meta.get("expire_date", ""),
                    "version": meta.get("version", ""),
                    "expired": is_expired(meta.get("expire_date", "")),
                    "applicable_to": meta.get("applicable_to", ""),
                    "score_type": score_type,
                },
            ))

        return search_results

    @staticmethod
    def _merge_results(
        vector_results: list[SearchResult],
        keyword_results: list[SearchResult],
        query: str,
    ) -> list[SearchResult]:
        """融合向量检索和关键词检索的结果

        策略：以 chunk_id (doc_id + chunk_type + content前20字) 去重，
        同时出现在两种检索中的结果获得加权提升。
        """
        merged_map: dict[str, SearchResult] = {}

        def _make_key(r: SearchResult) -> str:
            return f"{r.metadata.get('doc_id', '')}_{r.metadata.get('chunk_type', '')}_{r.content[:20]}"

        # 向量检索结果（权重 0.7）
        for r in vector_results:
            key = _make_key(r)
            r.score = r.score * 0.7
            merged_map[key] = r

        # 关键词检索结果（权重 0.3），重复的叠加分数
        for r in keyword_results:
            key = _make_key(r)
            if key in merged_map:
                # 同时出现在两种检索中，给予额外提升
                merged_map[key].score += r.score * 0.3 + 0.05
                merged_map[key].metadata["score_type"] = "hybrid"
            else:
                r.score = r.score * 0.3
                merged_map[key] = r

        return list(merged_map.values())

    # ------------------------------------------------------------------
    # 单文档查询与分类
    # ------------------------------------------------------------------

    async def get_document(self, doc_id: str) -> dict:
        """根据文档 ID 获取该文档的所有文本块

        Args:
            doc_id: 文档 ID（如 "policy_001"）

        Returns:
            包含文档信息和所有文本块的字典
        """
        if not self._initialized:
            raise RuntimeError("知识库未初始化，请先调用 initialize()")

        try:
            results = self._collection.get(
                where={"doc_id": doc_id},
                include=["documents", "metadatas"],
            )
        except Exception as e:
            logger.error("获取文档失败 (%s): %s", doc_id, e)
            return {}

        if not results or not results.get("documents"):
            return {}

        # 聚合文本块信息
        metadatas = results["metadatas"] if results["metadatas"] else []
        documents = results["documents"] if results["documents"] else []

        doc_info = {
            "doc_id": doc_id,
            "title": metadatas[0].get("title", "") if metadatas else "",
            "category": metadatas[0].get("category", "") if metadatas else "",
            "source": metadatas[0].get("source", "") if metadatas else "",
            "chunk_count": len(documents),
            "chunks": [],
        }

        for i, doc in enumerate(documents):
            meta = metadatas[i] if i < len(metadatas) else {}
            doc_info["chunks"].append({
                "content": doc,
                "chunk_type": meta.get("chunk_type", ""),
            })

        return doc_info

    async def get_categories(self) -> list[str]:
        """获取知识库中所有政策分类

        Returns:
            去重后的分类列表
        """
        if not self._initialized:
            raise RuntimeError("知识库未初始化，请先调用 initialize()")

        try:
            # 从所有文档的元数据中提取 category 字段
            results = self._collection.get(
                include=["metadatas"],
            )
            metadatas = results.get("metadatas", [])
            categories = list({m.get("category", "") for m in metadatas if m.get("category")})
            return sorted(categories)
        except Exception as e:
            logger.error("获取分类列表失败: %s", e)
            return []

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------

    async def get_stats(self) -> dict:
        """获取知识库统计信息"""
        if not self._initialized:
            return {"status": "未初始化"}

        try:
            count = self._collection.count()
            categories = await self.get_categories()
            # 原文篇数取 SQLite 知识存储的文档数（容器/本地同源）；存储缺失时退化为 0
            total_docs = 0
            if self._store is not None:
                try:
                    total_docs = int(self._store.doc_count())
                except Exception:  # noqa: BLE001
                    total_docs = 0
            return {
                "status": "已初始化",
                "total_chunks": count,
                "total_documents": total_docs,
                "categories": categories,
                "category_count": len(categories),
            }
        except Exception as e:
            return {"status": f"错误: {e}"}

    async def load_from_json(self, json_path: str) -> int:
        """从 JSON 文件加载并索引文档

        Args:
            json_path: policy_knowledge.json 文件路径

        Returns:
            索引的文本块总数
        """
        path = Path(json_path)
        if not path.exists():
            raise FileNotFoundError(f"政策知识文件不存在: {json_path}")

        with open(path, encoding="utf-8") as f:
            documents = json.load(f)

        logger.info("从 %s 加载了 %d 篇政策文档", json_path, len(documents))
        return await self.index_documents(documents)
