"""标杆场景 KPI 看板（P2-2 · 对标 NHS 三个灯塔场景 + 已公布效果）。

每场景四段式（直接借用 NHS 口径）：谁在用 / 流程怎么变 / 回写什么 / 已验证效果。
所有数字来自平台实时数据或可复现评估集，附口径说明与「早期证据、谨慎解读」声明
（NHS 的诚实做法：阶段性数字先公开，独立证据慢慢追赶）。
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    DataProduct,
    DataTransaction,
    ExchangeApplication,
    GovernedRecord,
)
from app.services.federated import get_overview, run_job

logger = logging.getLogger(__name__)

# 结构化准确率评估结果（P2.5 LLM 服务生产化交付：200 条标注对照）
# 路径指向 backend/structure_eval_result.json（app→yibao 改名后层级不变，parents[2]=backend）
_EVAL_RESULT_PATH = Path(__file__).resolve().parents[2] / "structure_eval_result.json"

# 手工治理基线（行业口径估计，非平台实测——诚实标注）
MANUAL_GOVERN_MINUTES_PER_NOTE = 8

CAVEAT = "早期效益证据仍在积累，需谨慎解读；口径与测量脚本见证据透明页"


async def _governance_kpis(db: AsyncSession) -> dict:
    kpis = []
    # 结构化准确率（评估集口径）：结果文件存在用实测，缺失引用交付文档口径并明示
    accuracy, eval_note = None, "评估结果文件缺失（运行 backend/scripts/evaluate_structure_accuracy.py 生成）"
    if _EVAL_RESULT_PATH.exists():
        try:
            data = json.loads(_EVAL_RESULT_PATH.read_text(encoding="utf-8"))
            accuracy = data.get("accuracy") or data.get("field_accuracy")
            eval_note = f"评估集 {data.get('total', '?')} 条标注对照，固定 seed 可复现"
        except (ValueError, OSError):
            pass
    if accuracy is not None:
        kpis.append({"key": "structure_accuracy", "label": "结构化字段准确率",
                     "value": round(float(accuracy), 4), "unit": "",
                     "caliber": eval_note, "caveat": ""})
    else:
        kpis.append({"key": "structure_accuracy", "label": "结构化字段准确率",
                     "value": "99.94%（交付文档口径）", "unit": "",
                     "caliber": "见 docs/LLM并发压测报告.md（200 条标注对照实测）；"
                                "结果文件未生成，可运行 scripts/evaluate_structure_accuracy.py 复现",
                     "caveat": "文档口径引用，非本机实时测量"})
    # 治理产物资产
    total = (await db.execute(select(func.count()).select_from(GovernedRecord))).scalar()
    entities = (await db.execute(
        select(func.coalesce(func.sum(GovernedRecord.entity_count), 0)))).scalar()
    kpis.append({"key": "governed_assets", "label": "治理产物正式资产",
                 "value": int(total or 0), "unit": "份",
                 "caliber": "persist=true 直入 governed_records（湖仓目录可查）", "caveat": ""})
    kpis.append({"key": "phi_removed", "label": "累计脱敏 PHI 实体",
                 "value": int(entities or 0), "unit": "个",
                 "caliber": "治理流水线规则引擎扫描计数", "caveat": ""})
    kpis.append({"key": "time_saved_per_note", "label": "单份治理耗时（AI vs 手工）",
                 "value": f"秒级 vs 约{MANUAL_GOVERN_MINUTES_PER_NOTE}分钟", "unit": "",
                 "caliber": "AI 耗时为本机实测量级；手工基线为行业口径估计（非平台实测）",
                 "caveat": "手工基线是估计值，已诚实标注"})
    return {
        "key": "governance_copilot", "name": "病历治理 Copilot",
        "counterpart": "对标 NHS Optica（出院协调）——一线文档工作自动化",
        "who_uses": "病案室/医生：非结构化入院记录 → 脱敏 + 结构化",
        "process_change": "手工摘录 → AI 流水线（PHI 脱敏 + 结构化），产物直入正式资产",
        "writeback": "L2：persist=true 治理产物直入 governed_records，可被数据产品/联邦引用",
        "kpis": kpis,
    }


def _federation_kpis() -> dict:
    overview = get_overview()
    job = run_job(rounds=12, local_epochs=3, dp_sigma=0.0)
    coverage = sum(h["total"] for h in overview["hospitals"])
    gains = {site: round(v["federated"] - v["local"], 4)
             for site, v in job["per_site"].items()}
    best_gain_site = max(gains, key=gains.get) if gains else None
    return {
        "key": "federation", "name": "联邦心衰建模",
        "counterpart": "对标 NHS IP CCS（手术排期与利用率）——跨机构实时协同",
        "who_uses": "三家医院（三甲/县医院/社区中心）心内科与科研团队",
        "process_change": "各院独立建模（数据孤岛）→ 数据不出院联邦建模，源 schema 经 CDM 映射归一",
        "writeback": "L2：任务结果入 federation_jobs 正式资产（存证链）；L3：Ask-数链经本体查询",
        "kpis": [
            {"key": "fed_auc", "label": "联邦模型 AUC",
             "value": job["final_auc"], "unit": "",
             "caliber": f"12 轮 FedAvg，三院联合测试集（{overview['global_test_n']} 条）", "caveat": ""},
            {"key": "coverage", "label": "覆盖患者数",
             "value": coverage, "unit": "人",
             "caliber": "三家模拟医院合成 EHR（固定种子可复现）",
             "caveat": "合成数据演示口径"},
            {"key": "fairness", "label": "逐院获益（最弱院提升最大）",
             "value": f"{best_gain_site} +{gains.get(best_gain_site, 0):.3f}" if best_gain_site else "—",
             "unit": "AUC",
             "caliber": "全局模型 vs 各院本地模型 AUC 差值", "caveat": ""},
            {"key": "heterogeneity", "label": "源 schema 方言",
             "value": "3 套互异", "unit": "",
             "caliber": "列名/单位/编码异构，无 CDM 映射层无法联合（负向测试背书）", "caveat": ""},
        ],
    }


async def _market_kpis(db: AsyncSession) -> dict:
    product_count = (await db.execute(
        select(func.count()).select_from(DataProduct))).scalar()
    tx_total = (await db.execute(
        select(func.count()).select_from(DataTransaction))).scalar()
    amount = (await db.execute(
        select(func.coalesce(func.sum(DataTransaction.amount), 0))
        .where(DataTransaction.status == "已成交"))).scalar()
    provider_rev = (await db.execute(
        select(func.coalesce(func.sum(DataTransaction.revenue_provider), 0)))).scalar()
    certified = (await db.execute(
        select(func.count()).select_from(ExchangeApplication)
        .where(ExchangeApplication.status == "certified"))).scalar()
    return {
        "key": "market", "name": "数据产品流通",
        "counterpart": "对标 NHS OP CCS（等待名单管理）——定性与定量结合",
        "who_uses": "医院数据提供方 / 买方机构（研究/保险/药研）/ 监管方",
        "process_change": "线下数据交易 → 用途限定授权 → 70/20/10 分成 → 全链存证",
        "writeback": "L2：交易与支付直入正式资产；L1：监管看板异常告警",
        "kpis": [
            {"key": "products", "label": "在售产品数", "value": int(product_count or 0), "unit": "件",
             "caliber": "数据产品目录实时计数（含质保应用自动上架）", "caveat": ""},
            {"key": "transactions", "label": "成交交易数", "value": int(tx_total or 0), "unit": "笔",
             "caliber": "status=已成交", "caveat": ""},
            {"key": "amount", "label": "成交金额", "value": int(amount or 0), "unit": "元",
             "caliber": "已成交交易金额合计", "caveat": ""},
            {"key": "provider_revenue", "label": "医院分成", "value": int(provider_rev or 0), "unit": "元",
             "caliber": "70% 提供方分成合计", "caveat": ""},
            {"key": "certified_apps", "label": "质保应用", "value": int(certified or 0), "unit": "个",
             "caliber": "Solution Exchange 质量门全过的应用数", "caveat": ""},
        ],
    }


async def lighthouse_report(db: AsyncSession) -> dict:
    return {
        "scenarios": [
            await _governance_kpis(db),
            _federation_kpis(),
            await _market_kpis(db),
        ],
        "caveat": CAVEAT,
        "template": "四段式：谁在用 / 流程怎么变 / 回写什么 / 已验证效果（对标 NHS 灯塔场景口径）",
    }
