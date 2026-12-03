"""P2-2 标杆场景 KPI 看板测试（app/services/lighthouse.py）：

验收标准（对标 docs/FDP对标升级改造计划.md P2-2）：
- 三场景四段式结构完整（谁在用/流程怎么变/回写什么/已验证效果）；
- KPI 全部带口径说明；诚实声明（早期证据 caveat）在场；
- 数字与数据源一致（治理产物计数、市场金额精确一致）；
- 测量脚本可运行并产出机器可读报告。
"""

import os
import subprocess
import sys

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Base, DataProduct, DataTransaction, GovernedRecord  # noqa: E402
from app.services import lighthouse  # noqa: E402


async def _fresh_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, class_=AsyncSession,
                              expire_on_commit=False)(), engine


@pytest_asyncio.fixture
async def db():
    session, engine = await _fresh_db()
    session.add(GovernedRecord(id="g1", source_note_hash="a" * 64,
                               structured="{}", entity_count=3, engine="rule"))
    session.add(DataProduct(id="p1", name="心衰队列", provider="A_三甲医院",
                            data_type="数据集", price=120000))
    session.add(DataTransaction(id="t1", product_id="p1", product_name="心衰队列",
                                buyer="研究机构", amount=120000, status="已成交",
                                revenue_provider=84000, revenue_platform=24000,
                                revenue_contributor=12000))
    await session.commit()
    yield session
    await session.close()
    await engine.dispose()


@pytest.mark.asyncio
async def test_three_scenarios_four_part_structure(db):
    report = await lighthouse.lighthouse_report(db)
    assert [s["key"] for s in report["scenarios"]] == ["governance_copilot", "federation", "market"]
    for s in report["scenarios"]:
        assert s["who_uses"] and s["process_change"] and s["writeback"], \
            f"{s['key']} 四段式缺段落"
        assert s["kpis"], f"{s['key']} 无 KPI"
        for k in s["kpis"]:
            assert k["caliber"], f"{s['key']}.{k['key']} 缺口径说明"
    assert "谨慎解读" in report["caveat"]


@pytest.mark.asyncio
async def test_governance_kpis_consistent(db):
    report = await lighthouse.lighthouse_report(db)
    gov = report["scenarios"][0]
    kpis = {k["key"]: k for k in gov["kpis"]}
    assert kpis["governed_assets"]["value"] == 1
    assert kpis["phi_removed"]["value"] == 3
    assert "手工" in kpis["time_saved_per_note"]["caliber"]
    assert "估计" in kpis["time_saved_per_note"]["caveat"]


@pytest.mark.asyncio
async def test_federation_kpis_real_run(db):
    report = await lighthouse.lighthouse_report(db)
    fed = report["scenarios"][1]
    kpis = {k["key"]: k for k in fed["kpis"]}
    assert 0.5 < kpis["fed_auc"]["value"] <= 1.0
    assert kpis["coverage"]["value"] == 7700
    assert kpis["heterogeneity"]["value"] == "3 套互异"


@pytest.mark.asyncio
async def test_market_kpis_consistent(db):
    report = await lighthouse.lighthouse_report(db)
    market = report["scenarios"][2]
    kpis = {k["key"]: k for k in market["kpis"]}
    assert kpis["products"]["value"] == 1
    assert kpis["transactions"]["value"] == 1
    assert kpis["amount"]["value"] == 120000
    assert kpis["provider_revenue"]["value"] == 84000


def test_measure_script_runs():
    """测量脚本可运行并产出机器可读报告（可复现验收）。"""
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = os.path.join(backend_dir, "scripts", "measure_lighthouse.py")
    result = subprocess.run(
        [sys.executable, script], capture_output=True, text=True, timeout=180,
        cwd=backend_dir,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    out_path = os.path.join(backend_dir, "lighthouse_report.json")
    assert os.path.exists(out_path)
    import json
    with open(out_path, encoding="utf-8") as f:
        report = json.load(f)
    assert len(report["scenarios"]) == 3


# ---------------------------------------------------------------------------
# 路由层（回归保护：端点函数名不得遮蔽 services.lighthouse 模块）
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def client(db):
    from fastapi.testclient import TestClient

    from app.database import get_db
    from app.main import app

    async def override_get_db():
        yield db

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_router_lighthouse_endpoint(client):
    """GET /api/ontology/lighthouse 返回 200 与三场景（回归：函数名遮蔽模块导入）。"""
    resp = client.get("/api/ontology/lighthouse")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [s["key"] for s in body["scenarios"]] == ["governance_copilot", "federation", "market"]
    assert body["caveat"]
