"""存量无审核人 ``certified`` 标签对账清理（WP6 前旧模拟快照收口）。

背景：WP6 防伪造落地之前，旧管线以 ``simulate_double=True`` 生成过 ``certified``
（纯 ``RULE`` 直标或模拟第二标注员 ``S1``/``E3`` 自填双标）。ModelScope 演示库持久化在
``/mnt/workspace``，代码部署不会改写既有数据行。

安全边界：
- WP6 之后真实人工认证的**唯一**写入入口是 ``arbitrate_label(action="approve")``，
  它必定写入非空 ``arbiter = token.public_id``；
- 因此本模块只清理 ``status='certified' AND (arbiter IS NULL OR arbiter='')`` 的行，
  凡带审核人身份的 ``certified`` 行一律视为真实人工认证、绝不触碰；
- 写库前对当前会话绑定的 SQLite 库做在线一致性备份（密文原样备份，不导出明文）
  并执行 ``PRAGMA integrity_check``，备份失败则整体抛错、不改动任何行；
- 非 SQLite 后端若遇到此类存量行，同样拒绝在无备份情况下改写，报错交由上层记录；
- 谓词天然幂等：清理完成后不再匹配，后续真实人工仲裁行（有 ``arbiter``）永不匹配。
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import HpcvCohortRecord, HpcvLabel
from app.services.backup_service import run_backup

logger = logging.getLogger(__name__)

ADS_FIELD_BY_LABEL_TYPE = {"感染状态": "infection_state", "内镜分级": "endoscopy_class"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


async def reconcile_unattested_certified(db: AsyncSession) -> dict:
    """把无审核人身份的存量 ``certified`` 回退为 ``prelabel``，先备份后写入。

    返回 ``{matched, reset, ads_reverted, backup_path, backup_sha256}``。
    若无匹配行立即返回，不产生备份文件、不写事务。
    """
    rows = (
        await db.execute(
            select(HpcvLabel).where(
                HpcvLabel.status == "certified",
                or_(HpcvLabel.arbiter.is_(None), HpcvLabel.arbiter == ""),
            )
        )
    ).scalars().all()

    if not rows:
        return {
            "matched": 0, "reset": 0, "ads_reverted": 0,
            "backup_path": None, "backup_sha256": None,
        }

    bind = db.sync_session.get_bind()
    backend = bind.url.get_backend_name()
    if backend != "sqlite":
        raise RuntimeError(
            f"发现 {len(rows)} 条无审核人 certified 标签，但当前库为非 SQLite（{backend}），"
            "为避免无备份改写已安全中止，请先做数据库快照后人工处理"
        )
    db_path = Path(bind.url.database or "").resolve()
    if not db_path.exists():
        raise FileNotFoundError(f"待清理 SQLite 数据库文件不存在：{db_path}")

    import asyncio

    backup_path = await asyncio.to_thread(
        run_backup,
        db_path=db_path,
        out_dir=Path(settings.BACKUP_DIR).resolve(),
        keep=20,
        verify=True,
        include_files=False,
    )
    backup_sha = await asyncio.to_thread(_sha256, Path(backup_path))

    ads_reverted = 0
    for label in rows:
        old_value = label.label_value
        label.status = "prelabel"
        label.label_value = label.pre_label
        label.arbitrate_result = ""
        # 若旧模拟 certified 曾把非预标值同步进 ADS，则仅在 ADS 仍等于该旧值时回退，
        # 避免覆盖同一居民同类型其他真实人工认证写入的结果。
        field = ADS_FIELD_BY_LABEL_TYPE.get(label.label_type)
        if field and old_value != label.pre_label:
            record = await db.get(HpcvCohortRecord, label.resident_id)
            if record is not None and getattr(record, field) == old_value:
                setattr(record, field, label.pre_label)
                ads_reverted += 1

    await db.commit()
    logger.warning(
        "HPCV 标签口径对账完成：%d 条无审核人 certified 已回退为 prelabel"
        "（带 arbiter 的人工认证保留不动；ADS 回退 %d 处）；事前备份=%s sha256=%s",
        len(rows), ads_reverted, backup_path, backup_sha,
    )
    return {
        "matched": len(rows),
        "reset": len(rows),
        "ads_reverted": ads_reverted,
        "backup_path": str(backup_path),
        "backup_sha256": backup_sha,
    }
