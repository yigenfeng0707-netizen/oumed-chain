"""存量无审核人 certified 标签对账清理测试（备份先行、只清模拟、幂等）。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings
from app.models import Base, HpcvCohortRecord, HpcvLabel
from app.services.hpcv.label_reconcile import reconcile_unattested_certified


@pytest_asyncio.fixture
async def file_factory(tmp_path, monkeypatch):
    db_file = tmp_path / "legacy_labels.db"
    monkeypatch.setattr(settings, "BACKUP_DIR", str(tmp_path / "backups"))
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with factory() as session:
        session.add(HpcvCohortRecord(id="HPCV000001", infection_state="S1", endoscopy_class="E3"))
        # 旧模拟 certified：RULE 直标、arbiter 空，label_value 与 pre_label 一致
        session.add(HpcvLabel(
            id="L000001", resident_id="HPCV000001", label_type="感染状态",
            label_value="S1", pre_label="S1", annotator_1="RULE", annotator_2="",
            status="certified", arbiter="", arbitrate_result="", label_class="C",
        ))
        # 旧模拟 certified：曾把不同终值同步进 ADS，回退时 ADS 应一并回到 pre_label
        session.add(HpcvLabel(
            id="L000002", resident_id="HPCV000001", label_type="内镜分级",
            label_value="E3", pre_label="E2", annotator_1="E3", annotator_2="E3",
            status="certified", arbiter="", arbitrate_result="", label_class="B",
        ))
        # 真实人工仲裁 certified：有 arbiter，必须保留不动
        session.add(HpcvLabel(
            id="L000003", resident_id="HPCV000002", label_type="感染状态",
            label_value="S1", pre_label="S2", annotator_1="S2", annotator_2="S3",
            status="certified", arbiter="doctor-public-01", arbitrate_result="S1",
            label_class="A",
        ))
        # 仲裁中的模拟分歧行：非 certified，不动
        session.add(HpcvLabel(
            id="L000004", resident_id="HPCV000003", label_type="感染状态",
            label_value="S1", pre_label="S1", annotator_1="S1", annotator_2="S2",
            disagree=True, status="arbitrating", arbiter="AR-01",
            arbitrate_result="S1", label_class="A",
        ))
        await session.commit()

    yield factory, db_file, tmp_path / "backups"
    await engine.dispose()


@pytest.mark.asyncio
async def test_only_unattested_certified_reset_and_backup_preserved(file_factory):
    factory, db_file, backup_dir = file_factory
    async with factory() as session:
        result = await reconcile_unattested_certified(session)

    assert result["matched"] == 2 and result["reset"] == 2
    assert result["ads_reverted"] == 1
    assert result["backup_path"] and Path(result["backup_path"]).exists()

    # 备份完整性 + 备份内仍是清理前的原始状态
    con = sqlite3.connect(result["backup_path"])
    try:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        statuses = dict(con.execute("SELECT id, status FROM hpcv_labels").fetchall())
        assert statuses == {
            "L000001": "certified", "L000002": "certified",
            "L000003": "certified", "L000004": "arbitrating",
        }
    finally:
        con.close()

    async with factory() as session:
        rows = {r.id: r for r in (await session.execute(select(HpcvLabel))).scalars().all()}
        assert rows["L000001"].status == "prelabel"
        assert rows["L000001"].label_value == "S1"
        assert rows["L000002"].status == "prelabel"
        assert rows["L000002"].label_value == "E2"
        assert rows["L000002"].annotator_2 == "E3"  # 审计痕迹保留
        assert rows["L000003"].status == "certified"
        assert rows["L000003"].arbiter == "doctor-public-01"
        assert rows["L000003"].label_value == "S1"
        assert rows["L000004"].status == "arbitrating"
        record = await session.get(HpcvCohortRecord, "HPCV000001")
        assert record.endoscopy_class == "E2"


@pytest.mark.asyncio
async def test_reconcile_is_idempotent_and_clean_db_writes_no_backup(file_factory):
    factory, _, backup_dir = file_factory
    async with factory() as session:
        first = await reconcile_unattested_certified(session)
        second = await reconcile_unattested_certified(session)
    assert first["reset"] == 2
    assert second["matched"] == 0 and second["backup_path"] is None
    backups = list(backup_dir.glob("*.db"))
    assert len(backups) == 1


@pytest.mark.asyncio
async def test_backup_failure_aborts_without_modifying_rows(file_factory, monkeypatch):
    factory, _, _ = file_factory

    def _boom(**kwargs):
        raise RuntimeError("simulated backup failure")

    monkeypatch.setattr(
        "app.services.hpcv.label_reconcile.run_backup", _boom
    )
    async with factory() as session:
        with pytest.raises(RuntimeError, match="simulated backup failure"):
            await reconcile_unattested_certified(session)
        await session.rollback()
        n_reset = len((await session.execute(
            select(HpcvLabel).where(HpcvLabel.status == "prelabel")
        )).scalars().all())
    assert n_reset == 0
