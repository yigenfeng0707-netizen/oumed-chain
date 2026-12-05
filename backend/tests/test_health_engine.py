"""健康风险评分引擎测试（P3-3）

覆盖：5维评分/用药相互作用/主动预警/慢病推断/用药中断（购药日期无时区）
"""

import os
import sys
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import crud  # noqa: E402
from app.models import Base, MedicationRecord, User  # noqa: E402
from app.services import health_engine  # noqa: E402


def _profile(name="测试用户", age=60, chronic=None, meds=None, visit_6m=3):
    """构造测试用户画像"""
    return {
        "found": True,
        "user_id": 1,
        "name": name,
        "age": age,
        "chronic_diseases": chronic or [],
        "medications": meds or [],
        "medication_categories": [],
        "visit_count_6m": visit_6m,
        "recent_visits": visit_6m,
        "annual_medical_cost": 5000,
        "annual_medication_cost": 2000,
    }


class TestHealthScore:
    """5 维评分测试"""

    def test_healthy_user_high_score(self):
        """健康用户评分较高"""
        p = _profile(age=30, chronic=[], visit_6m=2)
        r = health_engine.assess(p)
        assert r.health_score >= 75

    def test_chronic_user_lower_score(self):
        """多种慢病用户评分较低"""
        p = _profile(age=70, chronic=["糖尿病", "高血压"], visit_6m=6)
        r = health_engine.assess(p)
        assert r.health_score < 75

    def test_radar_has_5_dimensions(self):
        """雷达图含 5 维"""
        p = _profile()
        r = health_engine.assess(p)
        assert len(r.radar) == 5
        dims = {d["name"] for d in r.radar}
        assert "慢病管理" in dims
        assert "用药规范" in dims

    def test_score_label(self):
        """评分标签正确"""
        p = _profile(age=30, chronic=[])
        r = health_engine.assess(p)
        assert r.score_label in ["优秀", "良好", "一般", "需关注"]


class TestDrugInteraction:
    """用药相互作用检测"""

    def test_aspirin_anticoagulant_high_severity(self):
        """阿司匹林+抗凝药 → high"""
        p = _profile(meds=[
            {"name": "阿司匹林", "category": "心血管药", "is_chronic": True, "date": "2026-06-01"},
            {"name": "华法林", "category": "心血管药", "is_chronic": True, "date": "2026-06-01"},
        ])
        r = health_engine.assess(p)
        assert any(w["severity"] == "high" for w in r.drug_warnings)

    def test_no_interaction_for_safe_combo(self):
        """安全用药组合无警告"""
        p = _profile(meds=[
            {"name": "维生素C", "category": "保健品", "is_chronic": False, "date": "2026-06-01"},
        ])
        r = health_engine.assess(p)
        assert len(r.drug_warnings) == 0


class TestProactiveAlerts:
    """主动预警测试"""

    def test_multi_chronic_triggers_alert(self):
        """多种慢病触发 high 预警"""
        p = _profile(age=70, chronic=["糖尿病", "高血压"])
        alerts = health_engine.scan_proactive_alerts(p)
        assert len(alerts) > 0
        assert any(a["level"] == "high" for a in alerts)

    def test_healthy_user_no_proactive_alert(self):
        """健康年轻用户无主动预警"""
        p = _profile(age=25, chronic=[], visit_6m=2)
        alerts = health_engine.scan_proactive_alerts(p)
        # 应该很少或没有 high/medium
        assert all(a["level"] != "high" for a in alerts)

    def test_alerts_have_evidence(self):
        """预警带 evidence 证据"""
        p = _profile(age=70, chronic=["糖尿病", "高血压"])
        alerts = health_engine.scan_proactive_alerts(p)
        for a in alerts:
            # 至少部分预警带 evidence
            if "evidence" in a:
                assert isinstance(a["evidence"], list)

    def test_frequent_visit_alert(self):
        """频繁就医触发预警"""
        p = _profile(age=50, chronic=["高血压"], visit_6m=10)
        alerts = health_engine.scan_proactive_alerts(p)
        assert any("频繁" in a.get("title", "") or "就医" in a.get("title", "") for a in alerts)


class TestEmptyProfile:
    """空画像兜底"""

    def test_empty_profile_no_crash(self):
        """空画像不崩溃"""
        r = health_engine.assess({"found": False})
        assert r.health_score == 70


def _days_ago(days: int) -> str:
    """crud 实际给出的购药日期格式：DateTime 读回后的 ISO 串，不带时区"""
    d = datetime.now(UTC) - timedelta(days=days)
    return datetime(d.year, d.month, d.day).isoformat()


def _chronic_dim(report) -> int:
    return next(d["value"] for d in report.radar if d["name"] == "慢病管理")


def _med(days: int, name="二甲双胍", chronic=True) -> dict:
    return {"name": name, "category": "降糖药", "is_chronic": chronic, "date": _days_ago(days)}


class TestMedicationGap:
    """用药中断：购药日期是 crud 给出的不带时区的 ISO 串，此前与 now(UTC) 相减抛
    TypeError 被各处 except 吞掉——预警从不触发、评分中断扣分恒为 0、
    用药清单里慢病药状态恒为「正常」。"""

    def test_stale_chronic_med_triggers_gap_alert(self):
        """慢病药超期 120 天 → 用药中断预警，带天数证据与缺席类置信度"""
        alerts = health_engine.scan_proactive_alerts(_profile(chronic=["糖尿病"], meds=[_med(120)]))
        gap = next(a for a in alerts if a["triage_key"] == "med_gap:二甲双胍")
        assert "用药中断" in gap["title"] and gap["level"] == "medium"
        assert gap["evidence"][0]["days_since_last"] >= 120
        assert gap["basis"] == "absence" and gap["confidence"] == 0.35

    def test_recent_purchase_has_no_gap_alert(self):
        """30 天内购药不触发（阈值 45 天）"""
        alerts = health_engine.scan_proactive_alerts(_profile(chronic=["糖尿病"], meds=[_med(30)]))
        assert not any(a["triage_key"].startswith("med_gap:") for a in alerts)

    def test_non_chronic_med_not_checked(self):
        """非慢病药超期不查"""
        alerts = health_engine.scan_proactive_alerts(_profile(meds=[_med(120, chronic=False)]))
        assert not any(a["triage_key"].startswith("med_gap:") for a in alerts)

    def test_gap_lowers_chronic_dimension_by_3_per_drug(self):
        """5 维评分：每种超期慢病药扣 3 分（慢病管理维度），总分随之下降"""
        fresh = health_engine.assess(_profile(chronic=["糖尿病"], meds=[_med(10)]))
        stale = health_engine.assess(_profile(chronic=["糖尿病"], meds=[_med(120)]))
        assert _chronic_dim(fresh) == 75
        assert _chronic_dim(stale) == 72
        assert stale.health_score < fresh.health_score

    def test_gap_count_dedups_by_drug_name(self):
        """中断次数按药名去重：同一药品多条购药记录只计一次"""
        meds = [_med(120), _med(100), _med(20, name="格列美脲"), _med(130, name="阿托伐他汀")]
        assert health_engine._count_medication_gaps(meds) == 2

    def test_stale_chronic_med_flagged_in_medication_list(self):
        """用药清单：超期 60 天以上的慢病药状态为「注意」"""
        report = health_engine.assess(_profile(chronic=["糖尿病"], meds=[
            _med(90, name="二甲双胍"), _med(10, name="维生素C", chronic=False)]))
        assert {m["name"]: m["status"] for m in report.medications} == {
            "二甲双胍": "注意", "维生素C": "正常"}

    def test_aware_iso_date_still_works(self):
        """带时区的 ISO 串（既有用法）行为不变"""
        aware = (datetime.now(UTC) - timedelta(days=120)).isoformat()
        meds = [{"name": "二甲双胍", "is_chronic": True, "date": aware}]
        alerts = health_engine.scan_proactive_alerts(_profile(chronic=["糖尿病"], meds=meds))
        assert any(a["triage_key"] == "med_gap:二甲双胍" for a in alerts)

    def test_malformed_or_missing_date_skipped(self):
        """坏日期 / 空日期 / 非字符串：跳过该条，不中断其余判断"""
        meds = [{"name": "坏日期", "is_chronic": True, "date": "not-a-date"},
                {"name": "空日期", "is_chronic": True, "date": ""},
                {"name": "非字符串", "is_chronic": True, "date": None},
                _med(10)]
        assert health_engine._count_medication_gaps(meds) == 0
        alerts = health_engine.scan_proactive_alerts(_profile(chronic=["糖尿病"], meds=meds))
        assert not any(a["triage_key"].startswith("med_gap:") for a in alerts)

    def test_mixed_naive_and_aware_dates_do_not_crash(self):
        """同一药品混有无时区 / 带时区的日期：排序此前抛未捕获的 TypeError（间隔变长，不触发）"""
        meds = [{"name": "药A", "date": "2026-01-01"},
                {"name": "药A", "date": "2026-01-11T00:00:00+00:00"},
                {"name": "药A", "date": "2026-02-20"}]
        assert health_engine._check_medication_pattern(meds, "张阿姨") is None


@pytest_asyncio.fixture
async def seeded_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_gap_alert_fires_through_real_profile_path(seeded_db):
    """走 crud.get_user_health_profile 的真实路径：SQLite 读回的 DateTime 无时区，
    画像里的日期串因此不带时区——此前只有带时区的手写画像能触发预警，掩盖了线上从不触发。"""
    stale = datetime.now(UTC).date() - timedelta(days=120)
    seeded_db.add(User(id=901, name="测试患者", age=60, gender="女", city="温州",
                       insurance_type="职工医保", employee_status="退休"))
    seeded_db.add(MedicationRecord(user_id=901, date=datetime(stale.year, stale.month, stale.day),
                                   medication_name="二甲双胍", category="降糖药", quantity=1,
                                   unit_price=10.0, is_chronic=True))
    await seeded_db.commit()

    profile = await crud.get_user_health_profile(seeded_db, 901)
    date_str = profile["medications"][0]["date"]
    assert datetime.fromisoformat(date_str).tzinfo is None   # SQLite 读回的 DateTime 无时区
    alerts = health_engine.scan_proactive_alerts(profile)
    assert any(a["triage_key"] == "med_gap:二甲双胍" for a in alerts)
    assert _chronic_dim(health_engine.assess(profile)) == 72
