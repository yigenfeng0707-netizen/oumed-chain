"""S2 对象存储测试：LocalFs 后端往返 / 上传出库 / 旧行兼容读。

全部离线（临时目录 + 内存库），覆盖：
- save_attachment/load_attachment 信封往返（密文落盘、明文不落盘）
- API 上传 → 库内 storage_uri 有值、content 为空、下载逐字节一致
- 历史 BLOB 行（storage_uri 为空）下载回落兼容
- 非法 key 目录穿越防护
"""

import io
import sys
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.database import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, BodyArchiveFile, User  # noqa: E402
from app.services.object_store import LocalFsBackend, load_attachment, save_attachment  # noqa: E402


@pytest.fixture
def store_root(tmp_path, monkeypatch):
    root = tmp_path / "file_store"
    monkeypatch.setattr(settings, "OBJECT_STORE_DIR", str(root))
    monkeypatch.setattr(settings, "OBJECT_STORE_BACKEND", "local")
    # 启用信封加密（默认空 = 明文兼容模式），并清空密钥缓存使其生效
    import app.crypto as crypto

    monkeypatch.setattr(settings, "YIBAO_DATA_KEY", "a" * 44)  # 32 字节 base64
    monkeypatch.setattr(crypto, "_key_cache", None)
    yield root
    crypto._key_cache = None


@pytest.fixture
async def db():
    engine = create_engine = None  # noqa: F841  (占位避免误用)
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        session.add(User(id=1, name="张阿姨", age=62, gender="女", city="杭州",
                         insurance_type="职工医保", employee_status="退休"))
        await session.commit()
        yield session
    await engine.dispose()


@pytest.fixture
async def client(db):
    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


def test_roundtrip_encrypts_at_rest(store_root):
    plain = b"PDF-PK-%fakedata-" + b"x" * 1024
    uri = save_attachment(7, "user_007-test.pdf", plain)
    assert uri == "local://archive/7/user_007-test.pdf"
    # 落盘的是密文：原始字节不出现在文件里
    raw = (store_root / "archive" / "7" / "user_007-test.pdf").read_bytes()
    assert plain[:15] not in raw
    assert load_attachment(uri) == plain


def test_local_backend_rejects_path_traversal(store_root):
    backend = LocalFsBackend(str(store_root))
    with pytest.raises(ValueError):
        backend.put("archive/../secret.bin", b"x")
    with pytest.raises(ValueError):
        backend.put("other/seg.bin", b"x")


def test_missing_object_raises(store_root):
    with pytest.raises(Exception):
        load_attachment("local://archive/999/not-exist.bin")


async def test_upload_download_roundtrip_via_api(store_root, client, db):
    payload = b"CSV,header\nrow,1\n"
    files = {"file": ("report.csv", io.BytesIO(payload), "text/csv")}
    up = await client.post("/api/body-archive/patients/1/files", files=files)
    assert up.status_code == 200
    stored = up.json()["file"]["stored_name"]

    # 库内行：storage_uri 有值；content 为 b""（兼容存量库 NOT NULL，见路由注释）
    row = (await db.execute(select(BodyArchiveFile).where(BodyArchiveFile.stored_name == stored))).scalar_one()
    assert row.storage_uri and row.storage_uri.startswith("local://archive/1/")
    assert row.content == b""

    # 下载逐字节一致
    down = await client.get(f"/api/body-archive/patients/1/files/{stored}")
    assert down.status_code == 200
    assert down.content == payload


async def test_legacy_blob_row_still_downloadable(store_root, client, db):
    """S2 前的存量行（content 有值、storage_uri 为空）必须兼容读。"""
    legacy = b"legacy-blob-bytes"
    db.add(BodyArchiveFile(
        user_id=1, stored_name="user_001-legacy.bin", filename="legacy.bin",
        mime_type="application/octet-stream", size_bytes=len(legacy), content=legacy,
    ))
    await db.commit()

    down = await client.get("/api/body-archive/patients/1/files/user_001-legacy.bin")
    assert down.status_code == 200
    assert down.content == legacy
