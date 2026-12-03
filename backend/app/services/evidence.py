"""证据透明报告（P3-2 · 对标 NHS 独立评估与「证据追赶部署」）。

全部对外 KPI 的口径/样本/局限/版本集中公开：每个对外数字可在此找到
口径与证据链接，结果变更随版本留痕。对案例引用（NHS FDP 自报 KPI）
同样标注证据强度——本平台自身数字坚持固定种子可复现 + 口径公开，
证据标准不低于案例方。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DataTransaction, GovernedRecord

PLATFORM_VERSION = "2.1.0-fdp"

_EVAL_RESULT_PATH = Path(__file__).resolve().parents[3] / "structure_eval_result.json"


async def evidence_report(db: AsyncSession) -> dict:
    items: list[dict] = []

    # 1. 联邦基准（进程内仿真口径）
    try:
        from app.services.federated import get_benchmark
        bench = get_benchmark()
        items.append({
            "key": "federation_benchmark", "name": "联邦学习基准（合成三院）",
            "value": f"联邦 AUC {bench['fed_auc']} vs 集中上界 {bench['pooled_oracle_auc']}",
            "caliber": "12 轮 FedAvg，固定 seed=2026/42/7 可复现；三院合成 EHR 7700 例",
            "sample": f"训练 {sum(c['n'] for c in []) or '7700'} 例（合成）；测试集见 /api/federation/benchmark",
            "limitations": "合成数据演示口径；真实数据需经 P1.5 真实数据验证流程",
            "source": "GET /api/federation/benchmark（种子固定）", "reproducible": True,
        })
    except Exception:  # noqa: BLE001
        items.append({"key": "federation_benchmark", "name": "联邦学习基准",
                      "value": "暂不可用", "caliber": "数据集初始化失败",
                      "sample": "", "limitations": "", "source": "", "reproducible": False})

    # 2. UCI 真实数据集复验（文档口径引用）
    items.append({
        "key": "uci_validation", "name": "UCI 真实数据集复验",
        "value": "AUC 0.9091，追平集中训练上界",
        "caliber": "UCI 心衰公开数据集复验（固定划分），报告见 docs/真实数据集复验报告.md",
        "sample": "UCI 公开数据集", "limitations": "单数据集复验，非前瞻性临床验证",
        "source": "docs/真实数据集复验报告.md", "reproducible": True,
    })

    # 3. 病历结构化准确率（结果文件存在用实测，缺失引用交付文档口径并明示）
    accuracy, eval_note = None, "评估结果文件缺失"
    if _EVAL_RESULT_PATH.exists():
        try:
            data = json.loads(_EVAL_RESULT_PATH.read_text(encoding="utf-8"))
            accuracy = data.get("accuracy") or data.get("field_accuracy")
            eval_note = f"评估集 {data.get('total', '?')} 条标注对照（固定 seed 可复现）"
        except (ValueError, OSError):
            pass
    if accuracy is not None:
        acc_value, acc_caveat = f"{accuracy:.2%}", ""
    else:
        acc_value = "99.94%（交付文档口径）"
        acc_caveat = "文档口径引用，非本机实时测量；可运行评测脚本复现"
    items.append({
        "key": "structure_accuracy", "name": "病历结构化字段准确率",
        "value": acc_value,
        "caliber": eval_note + "；验收线 ≥95%",
        "sample": "200 条合成入院记录 + 字段级标注",
        "limitations": "合成标注集；唯一失分边界案例为现病史/既往史归段。" + acc_caveat,
        "source": "docs/LLM并发压测报告.md；评测脚本 backend/scripts/evaluate_structure_accuracy.py",
        "reproducible": True,
    })

    # 4. 治理产物与市场实时计数
    governed = (await db.execute(select(func.count()).select_from(GovernedRecord))).scalar()
    tx_amount = (await db.execute(
        select(func.coalesce(func.sum(DataTransaction.amount), 0))
        .where(DataTransaction.status == "已成交"))).scalar()
    items.append({
        "key": "governed_assets", "name": "治理产物正式资产",
        "value": int(governed or 0), "unit": "份",
        "caliber": "persist=true 直入 governed_records 实时计数（湖仓目录可查）",
        "sample": "平台实时数据", "limitations": "演示环境计数",
        "source": "GET /api/governance/records", "reproducible": True,
    })
    items.append({
        "key": "market_volume", "name": "市场成交金额",
        "value": int(tx_amount or 0), "unit": "元",
        "caliber": "status=已成交的交易金额合计（实时）",
        "sample": "平台实时数据", "limitations": "演示环境交易",
        "source": "GET /api/marketplace/regulatory", "reproducible": True,
    })

    # 5. 标杆场景 KPI（引用 lighthouse 实时口径）
    items.append({
        "key": "lighthouse", "name": "标杆场景 KPI",
        "value": "三场景四段式（治理/联邦/流通）",
        "caliber": "全部数字实时计算、逐项口径公开，见 GET /api/ontology/lighthouse",
        "sample": "平台实时数据 + 可复现评估", "limitations": "早期证据，谨慎解读",
        "source": "backend/scripts/measure_lighthouse.py（测量脚本可复现）", "reproducible": True,
    })

    # 6. 案例引用声明（NHS FDP 自报数字的证据强度）
    items.append({
        "key": "nhs_case_citation", "name": "NHS FDP 案例引用声明",
        "value": "Optica -28% / IP CCS +6.6% 为 NHS England 自报口径",
        "caliber": "引用自公众号「AI风起兮」2026-11 文章（一手来源 Inside FDP part 2）；"
                   "独立三年评估 2026-03 启动、2029 年出结论",
        "sample": "案例方自报，非本平台数据",
        "limitations": "案例自报 KPI；本平台对外材料引用时同步标注此声明",
        "source": "https://mp.weixin.qq.com/s/19w8IeUU71gkfgTpnrdfAQ", "reproducible": False,
    })

    return {
        "version": PLATFORM_VERSION,
        "updated_at": datetime.now(UTC).isoformat(),
        "principles": [
            "每个对外数字可在此页找到口径与证据链接",
            "平台自身数字坚持固定种子可复现 + 口径公开",
            "案例引用标注证据强度（自报/独立评估状态）",
            "结果变更随版本留痕",
        ],
        "items": items,
    }
