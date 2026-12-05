"""浙江电信·医疗数链平台 · 可演化治理规则路由（P2 · 对标 SAGEAgent 规则「提出-检查-淘汰」）

GET  /api/governance/rules                  —— 规则目录（代码默认值 + 当前生效参数/来源/版本）
GET  /api/governance/rules/history          —— 版本历史（含被拒提案；可按 rule_key 过滤）
POST /api/governance/rules/replay           —— 回放预览（不落库）
POST /api/governance/rules/propose          —— 提案（自动附回放报告；劣化即拒并留痕）
POST /api/governance/rules/{id}/activate    —— 上线（复验通过才生效；存量对象受影响闭包入传播链）
POST /api/governance/rules/{id}/retire      —— 淘汰（回落代码默认值；同样过回放门）

权限：提案 operator / regulator，上线与淘汰仅 regulator——提案与上线分离；
查看对治理相关角色开放；member 无权（生产模式 403 落越权审计）。
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import require_roles
from app.services import rule_evolution

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/governance/rules", tags=["可演化治理规则"])

# 调用方错误（422）；其余为生命周期冲突（409，如回放劣化、状态不符）
_CLIENT_CODES = {"unknown_rule", "note_required", "invalid_source", "invalid_params"}


class ProposeRequest(BaseModel):
    rule_key: str = Field(description="规则键，见规则目录")
    params: dict = Field(description="新参数（结构校验 + 金标回放）")
    note: str = Field(min_length=1, max_length=500, description="为什么改（入版本行存证链）")
    source: str = Field(default="manual", pattern="^(manual|reflection)$",
                        description="manual=人工提出 / reflection=从复核经验反思得出")


class ReplayRequest(BaseModel):
    rule_key: str
    params: dict


def _fail(e: rule_evolution.RuleError) -> None:
    raise HTTPException(
        status_code=422 if e.code in _CLIENT_CODES else 409,
        detail={"code": e.code, "detail": e.detail, "replay": e.report})


@router.get("")
async def rule_catalog(db: AsyncSession = Depends(get_db),
                       _actor: dict = Depends(require_roles(
                           "regulator", "operator", "hospital_admin"))):
    """规则目录：每条规则的代码默认值与当前生效参数（source=rule 表示规则表版本在生效）。"""
    return await rule_evolution.catalog(db)


@router.get("/history")
async def rule_history(rule_key: str | None = None,
                       db: AsyncSession = Depends(get_db),
                       _actor: dict = Depends(require_roles(
                           "regulator", "operator", "hospital_admin"))):
    """版本历史：谁/何时/为什么改，含被拒提案与回放报告；附存证链校验。"""
    rows = (await rule_evolution.history(db, rule_key))
    return {"rule_key": rule_key, "items": rows}


@router.post("/replay")
async def replay_rule(req: ReplayRequest, db: AsyncSession = Depends(get_db),
                      _actor: dict = Depends(require_roles("operator", "regulator"))):
    """回放预览（不落库）：金标指标（放行门）+ 存量数据翻转预览。"""
    try:
        return await rule_evolution.replay(db, req.rule_key, req.params)
    except rule_evolution.RuleError as e:
        _fail(e)


@router.post("/propose")
async def propose_rule(req: ProposeRequest, db: AsyncSession = Depends(get_db),
                       actor: dict = Depends(require_roles("operator", "regulator"))):
    """提出规则变更：结构校验 → 金标回放 → 版本行入存证链。

    回放劣化的提案同样入库留痕（status=rejected，附报告），不可上线。
    """
    try:
        row = await rule_evolution.propose(
            db, rule_key=req.rule_key, raw_params=req.params, note=req.note,
            proposed_by=actor.get("public_id") or "proposer", source=req.source)
    except rule_evolution.RuleError as e:
        _fail(e)
    return rule_evolution.rule_to_dict(row)


@router.post("/{rule_id}/activate")
async def activate_rule(rule_id: str, db: AsyncSession = Depends(get_db),
                        actor: dict = Depends(require_roles("regulator"))):
    """提案上线：复验回放通过才生效；替换当前版本，存量对象受影响闭包入传播事件链。"""
    try:
        row = await rule_evolution.activate(
            db, rule_id, actor=actor.get("public_id") or "regulator")
    except rule_evolution.RuleError as e:
        _fail(e)
    return rule_evolution.rule_to_dict(row)


@router.post("/{rule_id}/retire")
async def retire_rule(rule_id: str, db: AsyncSession = Depends(get_db),
                      actor: dict = Depends(require_roles("regulator"))):
    """淘汰生效中的规则版本：回落代码默认值（默认值不得劣于现行版本，否则 409）。"""
    try:
        row = await rule_evolution.retire(
            db, rule_id, actor=actor.get("public_id") or "regulator")
    except rule_evolution.RuleError as e:
        _fail(e)
    return rule_evolution.rule_to_dict(row)
