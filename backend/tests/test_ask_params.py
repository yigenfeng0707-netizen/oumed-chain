"""P0-2 Schema 参数抽取测试（对标 Xing4.0「category + args」统一协议）：

验收标准（Agent分层决策升级计划 P0-2）：
- 规则层：枚举值/中文别名/患者姓名子串匹配（确定性，llm=None 也能抽）；
- LLM Schema 层：规则未命中时增强抽取（mock）；坏 JSON/不可用降级为默认；
- 绑定安全：注入用例（参数含 SQL 片段）被字符白名单拦截，查询不中断；
- 绑定正确性：参数化查询结果与手写对照一致（过滤生效）；
- 自 scope 优先：本人查询提到他人姓名不扩权；
- trace：params 字段进可解释面板数据。
"""

import os
import sys
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Base, MedicalRecord, User  # noqa: E402
from app.services.ontology import ask as ask_module  # noqa: E402
from app.services.ontology.ask import (  # noqa: E402
    ONTOLOGY_QUERIES,
    _bind_filters,
    _extract_params,
    _parse_param_json,
    _validate_param_value,
    ask_chain,
)

PATIENTS = ["张阿姨", "李大爷", "王先生"]


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(engine, class_=AsyncSession,
                                 expire_on_commit=False)()
    for i, name in enumerate(PATIENTS, start=1):
        session.add(User(id=i, name=name, age=60,
                         gender="女" if "阿姨" in name or "女士" in name else "男",
                         city="温州", insurance_type="职工医保", employee_status="退休"))
    session.add(MedicalRecord(id=1, user_id=1, diagnosis="高血压",
                              date=datetime(2026, 11, 1), department="心内科",
                              hospital="A_三甲医院", visit_type="门诊",
                              total_cost=100.0, reimbursed_amount=50.0))
    session.add(MedicalRecord(id=2, user_id=2, diagnosis="糖尿病",
                              date=datetime(2026, 11, 2), department="内分泌科",
                              hospital="B_县人民医院", visit_type="门诊",
                              total_cost=200.0, reimbursed_amount=80.0))
    await session.commit()
    yield session
    await session.close()
    await engine.dispose()


def _q(key: str):
    return next(x for x in ONTOLOGY_QUERIES if x.key == key)


class _FakeLLM:
    def __init__(self, reply: str):
        self.reply = reply
        self.calls = 0

    async def chat(self, messages, temperature=0.0):
        self.calls += 1
        return self.reply


# ---------------------------------------------------------------------------
# 规则层抽取
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_enum_rule_extraction(db):
    """枚举值子串匹配（中文值域直接命中）。"""
    args = await _extract_params(db, _q("market_flow"), "已成交的数据产品有哪些", None)
    assert args == {"status": "已成交"}


@pytest.mark.asyncio
async def test_enum_alias_extraction(db):
    """中文别名 → 英文枚举值（「已完成」→ done）。"""
    args = await _extract_params(db, _q("federation_history"), "已完成的联邦任务有哪些", None)
    assert args == {"status": "done"}


@pytest.mark.asyncio
async def test_patient_name_rule_extraction(db):
    """患者姓名与 users 表值域匹配。"""
    args = await _extract_params(db, _q("patient_journey"), "查一下张阿姨的就诊轨迹", None)
    assert args == {"patient": "张阿姨"}


@pytest.mark.asyncio
async def test_patient_name_unknown_not_extracted(db):
    """不在值域的姓名不抽取（留空走默认口径；LLM 层可补救）。"""
    args = await _extract_params(db, _q("patient_journey"), "查一下王小明的就诊轨迹", None)
    assert args == {}


@pytest.mark.asyncio
async def test_no_params_extracted_empty(db):
    """不涉及参数的问题 → 空参数（按默认口径执行）。"""
    args = await _extract_params(db, _q("market_flow"), "数据产品的交易情况", None)
    assert args == {}


# ---------------------------------------------------------------------------
# LLM Schema 层（增强）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_llm_extraction_enhancement(db):
    """规则未命中（姓名不在 users 表）→ LLM Schema 抽取补位（mock 返回合法参数）。"""
    llm = _FakeLLM('{"patient": "王小明"}')
    args = await _extract_params(db, _q("patient_journey"), "帮我看看王小明的情况", llm)
    assert args == {"patient": "王小明"}
    assert llm.calls == 1


@pytest.mark.asyncio
async def test_llm_extraction_invalid_value_dropped(db):
    """LLM 返回非法值（不在值域/不过白名单）→ 丢弃。"""
    llm = _FakeLLM('{"status": "已签收"}')  # 不在 market_flow 枚举
    args = await _extract_params(db, _q("market_flow"), "数据产品的交易情况", llm)
    assert args == {}


@pytest.mark.asyncio
async def test_llm_bad_json_degrades(db):
    """LLM 坏 JSON → 降级为规则层结果（空 dict，查询不中断）。"""
    llm = _FakeLLM("我觉得你说得对")
    args = await _extract_params(db, _q("market_flow"), "数据产品的交易情况", llm)
    assert args == {}


def test_parse_param_json_tolerant():
    """容错解析：包裹文本/代码块均可提取 JSON。"""
    assert _parse_param_json('前置说明 {"patient": "张阿姨"} 后缀') == {"patient": "张阿姨"}
    assert _parse_param_json("完全没有 JSON") == {}
    assert _parse_param_json('{"a": 1') == {}


def test_validate_param_value_whitelist():
    """patient_name 字符白名单：中文/字母/数字/间隔号通过，SQL 元字符拒绝。"""
    spec = _q("patient_journey").params[0]
    assert _validate_param_value(spec, "张阿姨") == "张阿姨"
    assert _validate_param_value(spec, "O'Brien") is None
    assert _validate_param_value(spec, "a'; DROP TABLE users;--") is None
    assert _validate_param_value(spec, "张" * 30) is None  # 超长


# ---------------------------------------------------------------------------
# 绑定安全与正确性
# ---------------------------------------------------------------------------

def test_bind_filters_injection_dropped():
    """注入用例：参数含 SQL 片段 → 校验拒绝，绑定空 WHERE。"""
    q = _q("patient_journey")
    assert _bind_filters(q, {"patient": "a'; DROP TABLE users;--"}) == ""
    assert _bind_filters(q, {"patient": "张"}) == "WHERE u.name LIKE '%张%' "


def test_bind_filters_enum():
    q = _q("market_flow")
    assert _bind_filters(q, {"status": "已成交"}) == "WHERE t.status = '已成交' "
    assert _bind_filters(q, {"status": "已签收"}) == ""  # 越界值不绑定


@pytest.mark.asyncio
async def test_param_query_filters_results(db):
    """参数化查询结果与手写对照：只返回被指名患者的行。"""
    result = await ask_chain(db, "查一下张阿姨的就诊轨迹", llm=None, elevated=True)
    trace = result["ontology_trace"]
    assert trace["params"] == {"patient": "张阿姨"}
    rows = result["result_table"]["rows"]
    assert len(rows) == 1 and rows[0][0] == "张阿姨"
    assert "已按 patient=张阿姨 过滤" in result["answer_summary"]


@pytest.mark.asyncio
async def test_param_injection_query_still_runs(db):
    """注入参数被丢弃后查询按默认口径执行（不报错、不中断）。"""
    result = await ask_chain(db, "查一下张阿姨'; DROP TABLE users;-- 的轨迹",
                             llm=None, elevated=True)
    assert "error" not in result.get("answer_summary", "").lower() or "失败" not in result["answer_summary"]
    assert result["ontology_trace"].get("params", {}) == {}


@pytest.mark.asyncio
async def test_self_scope_precedence_over_param(db):
    """自 scope 优先：本人查询提到他人姓名，仍只看本人数据（不扩权）。"""
    result = await ask_chain(db, "查一下李大爷的就诊轨迹", llm=None,
                             user_id="user_001", elevated=False)
    trace = result["ontology_trace"]
    assert trace.get("self_scoped") is True
    rows = result["result_table"]["rows"]
    assert len(rows) == 1 and rows[0][0] == "张阿姨"  # user_001 = 张阿姨本人
