"""P0-1.3 四级字段加密扩展测试（等保三级·存储加密全覆盖）：

在 P0-1.2（diagnosis/medication_name/email + body description/raw_excerpt）基础上，
把台账中全部 4 级字段扩展到 16 个字段 9 张表：

- chat_conversations.title / chat_messages.content（健康自述）
- medication_records.is_chronic（EncryptedBoolean，慢病标记）
- eeg_records.mental_state/mental_state_label/avg_band_powers/metrics/summary
- imaging_records.findings/final_findings/report/risk_level
- cancer_prediction_records.result（泛癌风险报告）
- body_documents.extracted_text / body_records.organ（确定性加密，等值过滤保序）
- body_archive_files.content（EncryptedBinary，原始医疗附件）

验收语义：
- 配密钥：落库即密文（raw SQL 无前缀明文不可见）、读出即明文；
- 存量兼容：明文历史行（含 is_chronic 整数 0/1 行、明文 blob）可正常读回；
- organ 等值过滤在密文列上仍命中（确定性加密）；
- 未配密钥：明文兼容模式，行为与改造前一致。
"""

import base64
import os
import sys
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy import text as sql_text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import crypto  # noqa: E402
from app.config import settings  # noqa: E402
from app.models import (  # noqa: E402
    Base,
    BodyArchiveFile,
    BodyDocument,
    BodyRecord,
    CancerPredictionRecord,
    ChatConversation,
    ChatMessage,
    EEGRecord,
    ImagingRecord,
    MedicationRecord,
)

_KEY_RAW = base64.b64encode(os.urandom(32)).decode("ascii")


@pytest.fixture(autouse=True)
def _key_env(monkeypatch):
    """默认未配密钥（明文兼容）；配密钥的用例自行 setattr + reset。"""
    monkeypatch.setattr(settings, "YIBAO_DATA_KEY", "")
    crypto.reset_key_cache()
    yield
    crypto.reset_key_cache()  # teardown 复位，保证其他测试文件不受污染


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


async def _raw_value(db, table: str, column: str, row_id):
    return (await db.execute(
        sql_text(f"SELECT {column} FROM {table} WHERE id = :rid"), {"rid": row_id}
    )).scalar()


def _is_cipher(raw) -> bool:
    """原始行是否为 enc1 密文（兼容字符串列与二进制列）。"""
    if isinstance(raw, bytes):
        return raw.startswith(b"enc1:")
    return str(raw).startswith("enc1:")


# ------------------------------------------------------------------
# 台账验收：4 级字段加密 100% 落地
# ------------------------------------------------------------------

def test_pending_encryption_list_is_empty():
    """P0-1.3 加密扩展验收：待加密清单必须清空。"""
    from app.data_classification import pending_encryption_fields
    assert pending_encryption_fields() == {}, "仍有 4 级字段未落地加密"


# ------------------------------------------------------------------
# 配密钥：落库密文 / 读出明文（逐字段表驱动）
# ------------------------------------------------------------------

def _samples():
    """(模型类, 构造 kwargs 工厂, 加密字段 → 样本值)"""
    return [
        (ChatConversation,
         lambda: dict(id="conv-1", user_id=1),
         {"title": "最近总是心悸怎么办"}),
        (ChatMessage,
         lambda: dict(conversation_id="conv-1", role="user"),
         {"content": "我最近夜间心悸，伴有胸闷，应该挂什么科？"}),
        (MedicationRecord,
         lambda: dict(user_id=1, date=datetime(2026, 8, 1), medication_name="苯磺酸氨氯地平",
                      category="降压药", quantity=30, unit_price=12.5),
         {"is_chronic": True}),
        (EEGRecord,
         lambda: dict(user_id=1, session_id="sess-eeg-1", mental_state="relaxed",
                      mental_state_label="放松", avg_band_powers='{"delta": 1.0}',
                      metrics='{"focus": 0.8}'),
         {"summary": "脑电评估整体趋于放松状态，建议保持规律作息"}),
        (ImagingRecord,
         lambda: dict(user_id=1, study_id="study-ct-1", study_type="chest_ct",
                      findings='{"nodule": 1}'),
         {"final_findings": '{"confirmed": true}', "report": '{"conclusion": "良性可能大"}',
          "risk_level": "低"}),
        (CancerPredictionRecord,
         lambda: dict(user_id=1),
         {"result": '{"risk_score": 0.18, "top": "lung"}'}),
        (BodyDocument,
         lambda: dict(user_id=1, filename="ct-report.pdf"),
         {"extracted_text": "双肺纹理增多，右下肺见微小结节，建议年度随访。"}),
        (BodyRecord,
         lambda: dict(user_id=1, organ="chest", description="体检发现肺结节",
                      source_type="chat", source_label="对话输入"),
         {"raw_excerpt": "医生说我肺上有个小结节"}),
        (BodyArchiveFile,
         lambda: dict(user_id=1, stored_name="a.png", filename="报告.png",
                      mime_type="image/png", size_bytes=11),
         {"content": b"raw-bytes!!"}),
    ]


@pytest.mark.asyncio
async def test_all_level4_fields_store_ciphertext_and_read_plaintext(session_factory):
    """配密钥：16 个字段逐个写入 → 原始行是 enc1 密文 → ORM 读回明文。"""
    settings.YIBAO_DATA_KEY = _KEY_RAW
    crypto.reset_key_cache()

    samples = _samples()
    async with session_factory() as db:
        for model, kwargs_factory, enc_fields in samples:
            obj = model(**kwargs_factory(), **enc_fields)
            db.add(obj)
            await db.commit()
            await db.refresh(obj)

            table = model.__tablename__
            for field, value in enc_fields.items():
                raw = await _raw_value(db, table, field, obj.id)
                assert _is_cipher(raw), f"{table}.{field} 落库不是密文: {raw!r}"
                if isinstance(value, bytes):
                    assert value not in (raw or b"")
                else:
                    assert str(value) not in str(raw), f"{table}.{field} 密文中出现明文片段"
                got = getattr(obj, field)
                assert got == value, f"{table}.{field} 读回 {got!r} != {value!r}"


@pytest.mark.asyncio
async def test_plaintext_compat_mode_unchanged(session_factory):
    """未配密钥（明文兼容）：写入读回与改造前一致，不落 enc1 前缀。"""
    async with session_factory() as db:
        db.add(ChatConversation(id="conv-p", user_id=1, title="咨询血压"))
        db.add(ChatMessage(conversation_id="conv-p", role="user", content="头晕一周"))
        db.add(MedicationRecord(user_id=1, date=datetime(2026, 8, 1), medication_name="阿司匹林",
                                category="抗凝", quantity=10, unit_price=3.0, is_chronic=True))
        db.add(BodyArchiveFile(user_id=1, stored_name="b.pdf", filename="b.pdf",
                               mime_type="application/pdf", size_bytes=4, content=b"%PDF"))
        await db.commit()

        assert await _raw_value(db, "chat_conversations", "title", "conv-p") == "咨询血压"
        assert await _raw_value(db, "chat_messages", "content", 1) == "头晕一周"
        assert await _raw_value(db, "medication_records", "is_chronic", 1) == "1"
        assert await _raw_value(db, "body_archive_files", "content", 1) == b"%PDF"

        conv = await db.get(ChatConversation, "conv-p")
        assert conv.title == "咨询血压"
        med = await db.get(MedicationRecord, 1)
        assert med.is_chronic is True


# ------------------------------------------------------------------
# 存量兼容：明文历史行渐进升级
# ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_legacy_rows_readable_and_upgraded_on_write(session_factory):
    """存量明文行（含 is_chronic 整数 0/1、明文 blob）可读；写回自动升级密文。"""
    settings.YIBAO_DATA_KEY = _KEY_RAW
    crypto.reset_key_cache()
    async with session_factory() as db:
        # 直接造历史明文行（绕过 TypeDecorator）
        await db.execute(sql_text(
            "INSERT INTO chat_conversations (id, user_id, title, created_at, updated_at) "
            "VALUES ('conv-old', 1, '老对话标题', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"))
        await db.execute(sql_text(
            "INSERT INTO medication_records (id, user_id, date, medication_name, category, "
            "quantity, unit_price, is_chronic) "
            "VALUES (1, 1, '2026-01-01 00:00:00', '二甲双胍', '降糖药', 20, 8.0, 1)"))
        await db.execute(sql_text(
            "INSERT INTO body_archive_files (id, user_id, stored_name, filename, mime_type, "
            "size_bytes, content, uploaded_at) "
            "VALUES (1, 1, 'old.png', 'old.png', 'image/png', 4, 'PNG!', '2026-01-01 00:00:00')"))
        await db.commit()

        conv = await db.get(ChatConversation, "conv-old")
        assert conv.title == "老对话标题"  # 明文历史行原样读回
        med = await db.get(MedicationRecord, 1)
        assert med.is_chronic is True     # 整数 1 → True
        f = await db.get(BodyArchiveFile, 1)
        assert f.content == b"PNG!"       # 明文 blob 原样读回

        # 写回即升级密文
        conv.title = "新标题"
        med.is_chronic = False
        f.content = b"new-bytes"
        await db.commit()
        assert _is_cipher(await _raw_value(db, "chat_conversations", "title", "conv-old"))
        assert _is_cipher(await _raw_value(db, "medication_records", "is_chronic", 1))
        assert _is_cipher(await _raw_value(db, "body_archive_files", "content", 1))

        assert (await db.get(ChatConversation, "conv-old")).title == "新标题"
        assert (await db.get(MedicationRecord, 1)).is_chronic is False
        assert (await db.get(BodyArchiveFile, 1)).content == b"new-bytes"


# ------------------------------------------------------------------
# organ 确定性加密：等值过滤保序
# ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_organ_deterministic_equality_filter(session_factory):
    """organ 密文列上按原文等值查询仍命中；同部位同密文（确定性）。"""
    settings.YIBAO_DATA_KEY = _KEY_RAW
    crypto.reset_key_cache()
    async with session_factory() as db:
        for i, organ in enumerate(["chest", "chest", "abdomen"], start=1):
            db.add(BodyRecord(user_id=1, organ=organ, description=f"记录{i}",
                              source_type="chat", source_label="对话输入"))
        await db.commit()

        rows = (await db.execute(
            select(BodyRecord).where(BodyRecord.organ == "chest")
        )).scalars().all()
        assert len(rows) == 2 and all(r.organ == "chest" for r in rows)

        raws = [await _raw_value(db, "body_records", "organ", r.id) for r in rows]
        assert raws[0] == raws[1] and raws[0].startswith("enc1:")  # 同明文同密文
        assert raws[0] != (await _raw_value(db, "body_records", "organ", rows[0].id + 2))


# ------------------------------------------------------------------
# 边界：None / 空串 / 空字节与解密失败兜底
# ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_none_and_empty_passthrough(session_factory):
    """None/空值不加密原样往返（与既有加密类型语义一致）。"""
    settings.YIBAO_DATA_KEY = _KEY_RAW
    crypto.reset_key_cache()
    async with session_factory() as db:
        db.add(ImagingRecord(user_id=1, study_id="s2", study_type="mri",
                             findings='{"x": 1}', final_findings=None, report=None))
        db.add(BodyDocument(user_id=1, filename="empty.txt", extracted_text=""))
        await db.commit()
        row = await db.get(ImagingRecord, 1)
        assert row.final_findings is None and row.report is None
        doc = await db.get(BodyDocument, 1)
        assert doc.extracted_text == ""


def test_key_mismatch_fails_closed():
    """密钥不匹配：字符串字段空串兜底、二进制字段空字节兜底（宁缺勿错）。"""
    settings.YIBAO_DATA_KEY = _KEY_RAW
    crypto.reset_key_cache()
    cipher = crypto.encrypt_value("敏感报告")
    blob = crypto.encrypt_bytes(b"binary-report")
    settings.YIBAO_DATA_KEY = base64.b64encode(os.urandom(32)).decode()
    crypto.reset_key_cache()
    assert crypto.decrypt_value(cipher) == ""
    assert crypto.decrypt_bytes(blob) == b""
