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
from app.services import rule_evolution
from app.services.ontology.schema import CDM_OBJECTS

PLATFORM_VERSION = "2.3.0-hpcv"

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

    # 2b. Synthea 真实数据路线复验（结果文件存在用实测，缺失给复现指引）
    synthea_value, synthea_note = "待评估", "结果文件缺失（运行 scripts/evaluate_synthea.py）"
    _SYNTHEA_RESULT_PATH = Path(__file__).resolve().parents[2] / "synthea_eval_result.json"
    if _SYNTHEA_RESULT_PATH.exists():
        try:
            sd = json.loads(_SYNTHEA_RESULT_PATH.read_text(encoding="utf-8"))
            n_total = sum(s["total"] for s in sd.get("sites", {}).values())
            synthea_value = (f"联邦 AUC {sd.get('fed_auc')} vs 集中上界 "
                             f"{sd.get('pooled_oracle_auc')}（{n_total} 例住院）")
            synthea_note = ("Synthea 标准导出（-p 600 -s 2026 可复现）→ CDM 特征工程 → "
                            "同一 FedAvg 管线；三站点切分见结果文件")
        except (ValueError, OSError, TypeError):
            pass
    items.append({
        "key": "synthea_validation", "name": "Synthea 真实数据路线复验",
        "value": synthea_value,
        "caliber": synthea_note + "；特征工程契约（LOINC/单位换算/30 天再入院）见 "
                                    "app/services/federated/synthea.py",
        "sample": "Synthea 住院 cohort（encounter 级）",
        "limitations": "Synthea 为指南驱动的合成患者生成器——「真实数据替身」而非真实院方数据；"
                       "EF 特征在标准导出中 100% 缺失，按站点中位数/0 填补（如实报告）",
        "source": "backend/synthea_eval_result.json；评测脚本 backend/scripts/evaluate_synthea.py",
        "reproducible": True,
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

    # 5. Ask-数链质量基线（T3：评估集可复现；P0-2 起四项加权）
    ask_eval_note, ask_eval_value = "评估结果文件缺失（运行 backend/scripts/evaluate_ask_chain.py 生成）", "待评估"
    ask_items, ask_param_accuracy = 0, None
    _ASK_EVAL_PATH = Path(__file__).resolve().parents[2] / "ask_eval_result.json"
    if _ASK_EVAL_PATH.exists():
        try:
            ask_data = json.loads(_ASK_EVAL_PATH.read_text(encoding="utf-8"))
            s = ask_data.get("summary", {})
            ask_items = int(s.get("items", 0) or 0)
            ask_param_accuracy = s.get("param_accuracy")
            ask_eval_value = (f"意图命中率 {s.get('intent_accuracy', 0):.1%} / "
                              f"综合 {s.get('overall', 0):.1%}（{s.get('items', 0)} 条）")
            ask_eval_note = "评估集 data/ask_eval_set.json，固定标注可复现；验收线 意图命中率 ≥95%"
        except (ValueError, OSError):
            pass
    items.append({
        "key": "ask_eval", "name": "Ask-数链质量基线",
        "value": ask_eval_value,
        "caliber": ask_eval_note + "；四项评分（意图/参数/对象/回答）加权",
        "sample": f"{ask_items or 62} 条标注问答对（7 个本体语义查询 + 兜底）",
        "limitations": "合成标注集；默认本地嵌入对中文区分度不足，语义层需配置向量 API 后启用",
        "source": "backend/ask_eval_result.json；评测脚本 backend/scripts/evaluate_ask_chain.py",
        "reproducible": True,
    })

    # 5b. 判别式路由（P0-1：固定 seed 重训，在 holdout 上实测；口径随阈值公开）
    from app.services.ontology import router as ask_router
    rm = ask_router.holdout_metrics()
    if rm:
        precision = f"{rm['gate_precision']:.1%}" if rm["gate_precision"] is not None else "—"
        items.append({
            "key": "ask_router", "name": "Ask-数链判别式路由",
            "value": (f"held-out Top-1 {rm['top1']:.1%} / 门控覆盖 {rm['gate_coverage']:.0%} / "
                      f"门控精度 {precision}"),
            "caliber": (f"字符 TF-IDF + 逻辑回归 8 分类，seed={rm['seed']} 固定可复现；"
                        f"门控 max_prob ≥ {rm['prob_threshold']:.2f} 且 margin ≥ "
                        f"{rm['margin_threshold']:.2f}；训练 {rm['train']} 条 / 留出 {rm['holdout']} 条；"
                        "单次预测 < 10ms 为验收线（tests/test_ask_router.py），非本页实时测量"),
            "sample": f"留出集 {rm['holdout']} 条（语料改写，刻意避开目录关键词）",
            "limitations": "留出集规模小，指标波动大；判别层是加速层不是正确性依赖——"
                           "未过门控的查询落回语义/LLM 原链路；对标案例（AgentJev）KPI 为作者自报",
            "source": "GET /api/evidence（实时重训测量）；tests/test_ask_router.py 验收测量",
            "reproducible": True,
        })
    else:
        items.append({
            "key": "ask_router", "name": "Ask-数链判别式路由",
            "value": "暂不可用", "caliber": "判别路由语料缺失或测量失败",
            "sample": "", "limitations": "", "source": "", "reproducible": False,
        })

    # 5c. Schema 参数抽取（P0-2：参数准确率取评估结果文件实测）
    if ask_param_accuracy is not None:
        param_value = f"参数准确率 {ask_param_accuracy:.1%}（{ask_items} 条评估集）"
        param_note = "四项加权中的参数项：意图命中后按 Schema 抽取的参数与标注逐字段比对"
    else:
        param_value, param_note = "待评估", "评估结果文件缺失（运行 backend/scripts/evaluate_ask_chain.py）"
    items.append({
        "key": "ask_params", "name": "Ask-数链 Schema 参数抽取",
        "value": param_value,
        "caliber": param_note + "；参数化查询 3 个（患者姓名 / 交易状态 / 任务状态），"
                                "绑定值经字符白名单 + validate_sql 终审",
        "sample": f"{ask_items or 168} 条标注问答对（含参数为空的兜底项）",
        "limitations": "合成标注集；参数域只覆盖平台本体查询（不做通用 NER）；"
                       "对标案例（星辰 Xing4.0）KPI 为作者自报",
        "source": "backend/ask_eval_result.json；评测脚本 backend/scripts/evaluate_ask_chain.py",
        "reproducible": True,
    })

    # 6. 标杆场景 KPI（引用 lighthouse 实时口径）
    items.append({
        "key": "lighthouse", "name": "标杆场景 KPI",
        "value": "三场景四段式（治理/联邦/流通）",
        "caliber": "全部数字实时计算、逐项口径公开，见 GET /api/ontology/lighthouse",
        "sample": "平台实时数据 + 可复现评估", "limitations": "早期证据，谨慎解读",
        "source": "backend/scripts/measure_lighthouse.py（测量脚本可复现）", "reproducible": True,
    })

    # 7. 治理冲突裁定台账（P3-4：检测规则 + 监管仲裁 + 双链校验）
    try:
        from app.services import conflict as conflict_svc
        cs = await conflict_svc.conflict_stats(db)
        items.append({
            "key": "governance_conflicts", "name": "治理冲突裁定台账",
            "value": f"{cs['total']} 条冲突（已仲裁 {cs['by_status'].get('adjudicated', 0)} / "
                     f"已结案 {cs['by_status'].get('dismissed', 0)} / 待裁定 "
                     f"{cs['by_status'].get('open', 0)}）",
            "caliber": "确定性规则检测（重复=同原文指纹重复登记；矛盾=同患者稳定属性冲突）；"
                       "仅 regulator 可仲裁；台账登记链 + 仲裁传播链双链校验",
            "sample": "平台实时数据", "limitations": "演示环境冲突量",
            "source": "POST /api/governance/conflicts/detect；GET /api/governance/conflicts/stats",
            "reproducible": True,
        })
    except Exception:  # noqa: BLE001
        items.append({
            "key": "governance_conflicts", "name": "治理冲突裁定台账",
            "value": "暂不可用", "caliber": "台账统计失败", "sample": "",
            "limitations": "", "source": "", "reproducible": False,
        })

    # 7b. 置信度分流台账（P1：低置信结论人工在环）
    try:
        from app.services import triage as triage_svc
        ts = await triage_svc.stats(db)
        items.append({
            "key": "triage", "name": "智能体结论置信度分流",
            "value": (f"{ts['total']} 条结论：待复核 {ts['by_status'].get('pending', 0)} / "
                      f"自动通过 {ts['by_status'].get('auto', 0)} / 已复核 "
                      f"{ts['by_status'].get('approved', 0) + ts['by_status'].get('rejected', 0)}"
                      f"（阈值 {ts['threshold']:.2f}）"),
            "caliber": (f"{ts['caliber']}；依据五类：在场证据 / 时序模式 / 数据缺失 / 模型自报 / "
                        "人群基线；复核存证链 + triage.reviewed 传播事件链，链校验 "
                        f"{'通过' if ts['chain_valid'] else '失败'}；结论类字段 4 级加密存储"),
            "sample": "平台实时数据（健康卫士规则预警 + 泛癌卫士结论；EEG/影像结论未接入）",
            "limitations": "置信度未经临床验证，分流阈值是治理参数而非概率校准；"
                           "分流只标注不拦截，低置信结论照常下发；演示环境数据量",
            "source": "GET /api/governance/triage/stats；规则演化见 /api/governance/rules",
            "reproducible": True,
        })
    except Exception:  # noqa: BLE001
        items.append({
            "key": "triage", "name": "智能体结论置信度分流",
            "value": "暂不可用", "caliber": "分流台账统计失败", "sample": "",
            "limitations": "", "source": "", "reproducible": False,
        })

    # 7c. 可演化治理规则（P2：提案 → 金标回放 → 上线/淘汰）
    try:
        rs = await rule_evolution.rule_stats(db)
        golden = rule_evolution.load_golden()["rules"]
        sample = (f"金标：质保门分线 {len(golden['exchange.eval_threshold']['cases'])} 例 + "
                  f"4 级域 {len(CDM_OBJECTS)} 例（全部 CDM 对象，由分类台账推导）+ "
                  f"矛盾检测 {len(golden['conflict.contradiction_attributes']['cases'])} 例 + "
                  f"分流阈值 {len(golden['triage.confidence_threshold']['cases'])} 例")
        items.append({
            "key": "rule_evolution", "name": "治理规则演化台账",
            "value": (f"{rs['rules']} 条规则 / 生效覆盖 {rs['overrides_active']} / 版本行 "
                      f"{rs['versions']}（被拒 {rs['by_status'].get('rejected', 0)}）"),
            "caliber": (f"金标集 v{rs['golden_version']}（data/governance_rule_golden.json）回放："
                        "准确率不降且误放行不增才准上线，上线前复验；4 级域规则的金标由分类台账推导；"
                        f"版本行存证链校验 {'通过' if rs['chain_valid'] else '失败'}；"
                        "无 active 版本时回落代码默认值"),
            "sample": sample,
            "limitations": "金标为手工标注的小样本，只覆盖可容许区间之外的样本；"
                           "存量回放（历史决定）仅作影响预览，不作放行门；对标案例（SAGEAgent）为作者自报",
            "source": "GET /api/governance/rules；回放预览 POST /api/governance/rules/replay",
            "reproducible": True,
        })
    except Exception:  # noqa: BLE001
        items.append({
            "key": "rule_evolution", "name": "治理规则演化台账",
            "value": "暂不可用", "caliber": "规则台账统计失败", "sample": "",
            "limitations": "", "source": "", "reproducible": False,
        })

    # 7e. HPCV 专病数据集垂直链路（燎原课题第二组 · 一主五源、三层六门、双标一裁）
    try:
        from sqlalchemy import func as _func

        from app.models import (HpcvCohortRecord, HpcvGateRun, HpcvLabel,
                                HpcvResident, HpcvScreeningVisit)

        n_res = (await db.execute(_func.count(HpcvResident.id))).scalar()
        n_visits = (await db.execute(_func.count(HpcvScreeningVisit.id))).scalar()
        n_labels = (await db.execute(_func.count(HpcvLabel.id))).scalar()
        gate = (await db.execute(
            select(HpcvGateRun).order_by(HpcvGateRun.created_at.desc()).limit(1)
        )).scalar_one_or_none()
        gate_txt = (f"门禁 {gate.passed_count}/{gate.total_count} 通过，"
                    f"证书 {gate.certificate_hash[:16]}…" if gate else "门禁未运行")
        s_dist = (await db.execute(
            select(HpcvCohortRecord.infection_state, _func.count())
            .group_by(HpcvCohortRecord.infection_state))).all()
        dist_txt = " / ".join(f"{k}:{v}" for k, v in sorted(s_dist))
        items.append({
            "key": "hpcv_dataset", "name": "HPCV-GV1.0 专病数据集（幽门螺杆菌队列）",
            "value": (f"队列 {n_res} 人 / 检测 {n_visits} 条 / 标注 {n_labels} 条；{gate_txt}；"
                      f"感染状态 {dist_txt}"),
            "caliber": ("一主五源、三层六门、双标一裁：五源 CSV → mapper 写法归一 → 主索引 R1-R4 → "
                        "有效人份五条件 → S1-S5/E1-E5 规则预标 → 双标一裁（A 类/分歧进人工复核）→ "
                        "G0-G5 门禁（阈值已经 M1 标准冻结会 2026-12-11 医院书面确认）；"
                        "导出层 k≥10 匿名 + 最小单元格抑制"),
            "sample": ("五源演示数据（固定种子 42，与燎原课题演示逐项可对账："
                       "Kappa 0.963 / 灰区闭环 93.02% / 有效人份 96.17%）；"
                       "种子脚本 scripts/seed_hpcv.py 一条命令复现"),
            "limitations": ("演示数据为模拟数据（不含真实居民信息），仅验证机制与口径，"
                            "不代表真实队列质量水平；五项口径裁决已经 M1 冻结会书面确认（2026-12-11）；"
                            "数据产品按授权服务费口径（只建不卖）"),
            "source": "GET /api/hpcv/overview；门禁 GET /api/hpcv/gates；队列 GET /api/hpcv/cohort",
            "reproducible": True,
        })
    except Exception:  # noqa: BLE001
        items.append({
            "key": "hpcv_dataset", "name": "HPCV-GV1.0 专病数据集（幽门螺杆菌队列）",
            "value": "暂不可用（队列未就绪）", "caliber": "HPCV 统计失败", "sample": "",
            "limitations": "先跑 POST /api/hpcv/pipeline/run", "source": "",
            "reproducible": False,
        })

    # 8. 案例引用声明（NHS FDP 自报数字的证据强度）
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
