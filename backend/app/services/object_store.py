"""对象存储抽象（存储演进方案 S2）：附件原件出库，库内只留 URI + 元数据。

背景：BodyArchiveFile.content 曾以 EncryptedBinary 直接入库（单文件限 25MB，
整库随 BLOB 膨胀、不可流式读，models.py 注释自认「生产应迁对象存储」）。
本模块提供两个可切换后端：

- LocalFsBackend（默认）：根目录 OBJECT_STORE_DIR（./file_store），
  按 archive/{user_id}/ 两级分片；演示/单机零运维。
- S3Backend：MinIO / 天翼云 ZOS / AWS S3 协议对象存储，boto3 可选依赖
  （未安装时实例化即报错），产品化切换只改配置不改调用方。

加密纪律（等保三级·存储加密）：写入前经 crypto.encrypt_bytes 信封加密
（与列级 EncryptedBinary 同一 YIBAO_DATA_KEY 体系），**落盘/落桶的是密文**——
存储介质泄露不泄露明文，密钥不出应用库。models.py 注释预留的
「生产迁对象存储时沿用同款信封」即此。

URI 约定：local://archive/{user_id}/{stored_name} | s3://{bucket}/{key}
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from app.config import settings
from app.crypto import decrypt_bytes, encrypt_bytes

logger = logging.getLogger(__name__)

_MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024  # 与路由层 25MB 上限一致（body_archive.py）


class LocalFsBackend:
    """本地文件系统后端：密文落盘，key 即相对根目录的分片路径。"""

    def __init__(self, root: str):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        # 防目录穿越：key 只允许 archive/ 段 + 安全文件名字符
        if not key.startswith("archive/") or ".." in key or "\\" in key:
            raise ValueError(f"非法对象 key: {key!r}")
        return self.root / key

    def put(self, key: str, data: bytes) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)  # 先写临时文件再原子改名，避免半截文件
        os.replace(tmp, path)
        return f"local://{key}"

    def get(self, uri: str) -> bytes:
        return self._path(_key_of(uri)).read_bytes()

    def delete(self, uri: str) -> None:
        p = self._path(_key_of(uri))
        if p.exists():
            p.unlink()

    def exists(self, uri: str) -> bool:
        return self._path(_key_of(uri)).exists()


class S3Backend:
    """S3 协议后端（MinIO / 天翼云 ZOS / AWS S3）。boto3 为可选依赖。"""

    def __init__(self, bucket: str, endpoint_url: str, access_key: str, secret_key: str):
        try:
            import boto3  # 可选依赖：requirements 未默认安装
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("S3 后端需要 boto3：pip install boto3") from e
        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key or None,
            aws_secret_access_key=secret_key or None,
        )

    def put(self, key: str, data: bytes) -> str:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)
        return f"s3://{self.bucket}/{key}"

    def get(self, uri: str) -> bytes:
        bucket, key = _s3_split(uri)
        return self.client.get_object(Bucket=bucket, Key=key)["Body"].read()

    def delete(self, uri: str) -> None:
        bucket, key = _s3_split(uri)
        self.client.delete_object(Bucket=bucket, Key=key)

    def exists(self, uri: str) -> bool:
        bucket, key = _s3_split(uri)
        try:
            self.client.head_object(Bucket=bucket, Key=key)
            return True
        except self.client.exceptions.ClientError:
            return False


def _key_of(uri: str) -> str:
    if not uri.startswith("local://"):
        raise ValueError(f"URI 与 LocalFsBackend 不匹配: {uri!r}")
    return uri[len("local://"):]


def _s3_split(uri: str) -> tuple[str, str]:
    rest = uri.removeprefix("s3://")
    bucket, _, key = rest.partition("/")
    return bucket, key


def get_store():
    """按配置实例化后端（每次调用读取，测试可 monkeypatch settings）。"""
    backend = settings.OBJECT_STORE_BACKEND
    if backend == "s3":
        return S3Backend(
            bucket=settings.OBJECT_STORE_S3_BUCKET,
            endpoint_url=settings.OBJECT_STORE_S3_ENDPOINT,
            access_key=settings.OBJECT_STORE_S3_ACCESS_KEY,
            secret_key=settings.OBJECT_STORE_S3_SECRET_KEY,
        )
    return LocalFsBackend(settings.OBJECT_STORE_DIR)


# ── 附件便捷层：加密/解密与 URI 拼装收敛在此，调用方一行 ──────────


def save_attachment(user_id: int, stored_name: str, plain: bytes) -> str:
    """信封加密后落对象存储，返回 storage_uri。"""
    if len(plain) > _MAX_ATTACHMENT_BYTES:
        raise ValueError("附件超过 25MB 上限")
    key = f"archive/{user_id}/{stored_name}"
    return get_store().put(key, encrypt_bytes(plain))


def load_attachment(uri: str) -> bytes:
    """从对象存储取回并解密，返回明文。"""
    return decrypt_bytes(get_store().get(uri))


def delete_attachment(uri: str) -> None:
    get_store().delete(uri)
