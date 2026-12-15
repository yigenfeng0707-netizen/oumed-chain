window.HPCV_DATA = {
 "meta": {
  "dataset_version": "GV1.0-S2000V2.1",
  "data_version": "V2.1",
  "data_date": "2026-12-13",
  "built_at": "2026-12-14 09:48",
  "k_anon_min": 10,
  "suppression_rule": "计数 1–9 显示为 '<10'；分母或分子 <10 不出比率（M1 冻结③，config.K_ANON_MIN）",
  "calibers": {
   "c13_cutoff": 4.0,
   "c13_grey": [
    3.8,
    4.2
   ],
   "serum_cutoff_actual": 15.0,
   "serum_cutoff_dict": 4.0,
   "retest_min_interval_days": 14,
   "kappa_threshold": 0.85,
   "kappa_threshold_endoscopy": 0.75,
   "include_age": "18–75 岁",
   "date_precision": "day",
   "s3_require_treatment": false,
   "treatment_cancel_exclude": false
  },
  "calibers_source": "02_数据处理代码/hpcv_pipeline/config.py",
  "endoscopy_report_access": "暂无法提供",
  "sources": {
   "01_数据集/ads_hpcv_gv10.csv": "4d5aff52932ddc407718ea3c7ac240c704913c7e73b8412ad40438ea18a9f349",
   "01_数据集/dim_resident.csv": "d6f476f69930ab77c9f1f782cf56759a6b8ce08f19960aacb271ad0c13ee9eb8",
   "01_数据集/fact_screening_visit.csv": "b15494609a1c5d6f93db9fd47fef22e1c66f42c2f91856954aa84e1726f98dd8",
   "01_数据集/fact_referral.csv": "33573c1f0a019c46ffa6f84e07e9780fe37ec5087adf04f76db9590aac3fb087",
   "01_数据集/fact_endoscopy.csv": "374169b217d1b590e7151db99ad0eaececf45fe6f014a00246e82a6cff1143a3",
   "01_数据集/fact_follow_up.csv": "3a89f72b3101875f9f284bb97ab6f088c0bce0e1bd52fd8d3f861167ec48628f",
   "01_数据集/fact_treatment.csv": "34b9a9d211c50a8314b1d09ab8ddc366e4899af348db61618437b07e411852f2",
   "01_数据集/dim_family.csv": "991dec651dddc940cc77697e8ba08843299fde72ed50f34fb7e55d0077124246",
   "01_数据集/fact_label.csv": "f95a4c35424808102d494cb6f7cd9d50a6f2efb226b2a5eab6f1a80878aa06b9",
   "01_数据集/fact_consent.csv": "43822dcfbdddf37d67ed328a226f2630f7df331278d60bd07c5a06ee3e9f0044",
   "01_数据集/merge_log.csv": "7fcd4c29e82fb2b4c6aa984c3696349fa13ade1ef10b9ad812a24ac9d1df84bc",
   "01_数据集/ods_s1_screen.csv": "0121a62181d8c8eaa94f1d7407b4d03a5408cfb8c5861bb7741d051955d98a00",
   "01_数据集/ods_s5_family.csv": "283853a3112d3fbd5682928cbe7e4189e200d2c95885179c82bd2fd227888545",
   "01_数据集/ods_s0_cohort.csv": "0b6d790c3f7a2d3ff6555175be36dd81c22ccf04dc48d87fc4551c6f8f8a3985",
   "01_数据集/ods_s2_test.csv": "54dbf9bfb0a3cc24d88832e7ad757a3bf9c007b7782572322948f031dda7541e",
   "01_数据集/ods_s3_referral.csv": "c3d4a585ce471526cd2e75668ba7b79eb2fb46e09f558e683b210b9646e2d2aa",
   "01_数据集/ods_s4_visit.csv": "06fb4e29db3217ba2ed7a4f188c8ca3a831970a09090623adba6f89ad91cfa91",
   "01_数据集/ods_s4_endoscopy.csv": "ffa37d24f9bfda5294f15da5577bcacb8dec7a875ca855a9a49701674ad4b886",
   "01_数据集/ods_s5_followup.csv": "6dd7d7afdb7baa7be6830f0569c3066190320e2516a680219c0f2ad55a5b4212",
   "01_数据集/gate_results.csv": "10b630dbd7e13d1d21468fffc5901bfe21b6c073f8b61ca2e57f247681541643",
   "02_数据处理代码/hpcv_pipeline/reports/kappa_result.json": "805bf1b22302128d350c6706fa5419152025115e6fbb8b418630d13d3db0b928",
   "01_数据集/quality_report.md": "18292a526605534d73693fc80694d32fb6bfe49540b771fa6c29acc52cdb71e0",
   "02_数据处理代码/hpcv_pipeline/reports/model_report_real.md": "962b813967a7bcf5f10c6cb96538fa20db3b7866d4c4f33ba8584e279bbde3a7",
   "03_处理流程方案书/HPCV-GV1.0幽门螺杆菌高质量数据集建设方案.docx": "7cc9fd3479d4c33c1167b4e0c4e77d354d6b4d06f4911e7a6be4d69ac10b1f1f",
   "04_可视化大屏/build/facts.json": "d77fad07fec53fab376b7a67729b153c5f015cfc592e69f49c3f16c97572d0b4",
   "02_数据处理代码/hpcv_pipeline/annotation/分歧清单.csv": "810c8a1583092f0f427650f20f1b0f7fe0d6a1a6047ec136303515bcf2acb49d"
  }
 },
 "overview": {
  "kpis": [
   {
    "id": "total",
    "label": "样例总量",
    "value": 2000,
    "unit": "例",
    "sub": "全员 C13 呼气试验 · 2026-01 … 2026-12",
    "source": "01_数据集/ads_hpcv_gv10.csv",
    "note": ""
   },
   {
    "id": "valid",
    "label": "有效人份",
    "value": 1879,
    "unit": "人",
    "sub": "占 94.0%（排除 121 名年龄外人员）",
    "source": "01_数据集/ads_hpcv_gv10.csv.valid_person",
    "note": "纳排口径 18–75 岁；医院 #4 书面确认双口径 1,879 / 2,000"
   },
   {
    "id": "pos",
    "label": "C13 阳性",
    "value": 718,
    "unit": "例",
    "sub": "阳性率 35.9%（分母 2,000）",
    "source": "01_数据集/ads_hpcv_gv10.csv.latest_judge=P",
    "note": ""
   },
   {
    "id": "gray",
    "label": "灰区待复检（S4）",
    "value": 14,
    "unit": "例",
    "sub": "已标记复检 14/14 · 复检窗口未到",
    "source": "01_数据集/ads_hpcv_gv10.csv.infection_state=S4",
    "note": "灰区 [3.8,4.2)；复检间隔 ≥14 天"
   },
   {
    "id": "gates",
    "label": "质量门禁 G0–G5",
    "value": "28 / 3 / 3",
    "unit": "项",
    "sub": "通过 / 已确认局限 / 未通过（共 34 项）",
    "source": "01_数据集/gate_results.csv",
    "note": ""
   },
   {
    "id": "kappa",
    "label": "双标一致性 κ",
    "value": 0.9085,
    "unit": "",
    "sub": "门槛 ≥ 0.85 · 一致率 0.950",
    "source": "02_数据处理代码/hpcv_pipeline/reports/kappa_result.json",
    "note": "κ 只由两位标注人独立结果计算，仲裁不改变 κ"
   },
   {
    "id": "family",
    "label": "家庭档案",
    "value": "130 户 / 210 人",
    "unit": "",
    "sub": "覆盖阳性者 18.1%",
    "source": "01_数据集/dim_family.csv",
    "note": "V2.1 新增"
   },
   {
    "id": "endo",
    "label": "内镜病理",
    "value": 2298,
    "unit": "例",
    "sub": "1179 人 · 病理诊断 1551",
    "source": "01_数据集/fact_endoscopy.csv",
    "note": ""
   }
  ],
  "pipeline": {
   "title": "三层加工链路",
   "source": "01_数据集/数据说明书.md 第二节；行数取自 CSV",
   "ods": [
    {
     "label": "S0 队列",
     "rows": 2000
    },
    {
     "label": "S1 筛查",
     "rows": 2000
    },
    {
     "label": "S2 检测",
     "rows": 2000
    },
    {
     "label": "S3 推流",
     "rows": 718
    },
    {
     "label": "S4 就诊",
     "rows": 8798
    },
    {
     "label": "S4 内镜",
     "rows": 2298
    },
    {
     "label": "S5 随访",
     "rows": 718
    },
    {
     "label": "S5 家庭成员",
     "rows": 210
    }
   ],
   "dwd": {
    "steps": [
     "清洗：列名归一、空值归一、类型转换",
     "居民主索引 R1–R4 校验",
     "标准化映射：C13 双重断言、血清滴度解析、人工双标回写"
    ],
    "merge_count": 0,
    "fields": 193,
    "schema_check": "PASS"
   },
   "ads": {
    "label": "一人一档宽表",
    "rows": 2000,
    "fields": 29,
    "split": {
     "train": 1400,
     "val": 300,
     "test": 300
    }
   },
   "tables": [
    {
     "name": "dim_resident",
     "rows": 2000
    },
    {
     "name": "fact_screening_visit",
     "rows": 2000
    },
    {
     "name": "fact_referral",
     "rows": 718
    },
    {
     "name": "fact_endoscopy",
     "rows": 2298
    },
    {
     "name": "fact_treatment",
     "rows": 395
    },
    {
     "name": "fact_follow_up",
     "rows": 718
    },
    {
     "name": "dim_family",
     "rows": 210
    },
    {
     "name": "fact_label",
     "rows": 4298
    },
    {
     "name": "ads_hpcv_gv10",
     "rows": 2000
    },
    {
     "name": "merge_log",
     "rows": 0
    },
    {
     "name": "fact_consent",
     "rows": 2000
    }
   ]
  },
  "infection_state": {
   "source": "01_数据集/ads_hpcv_gv10.csv.infection_state",
   "center": {
    "label": "有效人份",
    "value": 1879
   },
   "items": [
    {
     "key": "S1",
     "label": "未感染",
     "value": 1268
    },
    {
     "key": "S2",
     "label": "现症感染",
     "value": 579
    },
    {
     "key": "S3",
     "label": "既往感染·复查转阴",
     "value": 139
    },
    {
     "key": "S4",
     "label": "灰区待复检",
     "value": 14
    },
    {
     "key": "S5",
     "label": "无效",
     "value": 0
    }
   ]
  },
  "gates_by_level": {
   "source": "01_数据集/gate_results.csv（不含'补充：'行）",
   "items": [
    {
     "gate": "G0",
     "pass": 3,
     "limited": 0,
     "fail": 0
    },
    {
     "gate": "G1",
     "pass": 7,
     "limited": 0,
     "fail": 0
    },
    {
     "gate": "G2",
     "pass": 9,
     "limited": 2,
     "fail": 0
    },
    {
     "gate": "G3",
     "pass": 1,
     "limited": 1,
     "fail": 0
    },
    {
     "gate": "G4",
     "pass": 4,
     "limited": 0,
     "fail": 3
    },
    {
     "gate": "G5",
     "pass": 4,
     "limited": 0,
     "fail": 0
    }
   ],
   "total": {
    "pass": 28,
    "limited": 3,
    "fail": 3
   }
  },
  "monthly": {
   "source": "01_数据集/ads_hpcv_gv10.csv.first_test_month × latest_judge",
   "items": [
    {
     "month": "2026-01",
     "total": 6,
     "P": 3,
     "N": 3,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-02",
     "total": 5,
     "P": 3,
     "N": 2,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-03",
     "total": 10,
     "P": 5,
     "N": 5,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-04",
     "total": 11,
     "P": 6,
     "N": 5,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-05",
     "total": 9,
     "P": 7,
     "N": 2,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-06",
     "total": 14,
     "P": 10,
     "N": 4,
     "G": 0,
     "pos_rate": 71.4,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-07",
     "total": 13,
     "P": 12,
     "N": 1,
     "G": 0,
     "pos_rate": 92.3,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-08",
     "total": 30,
     "P": 26,
     "N": 3,
     "G": "<10",
     "pos_rate": 86.7,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": 21,
      "S4": "<10",
      "S5": 0
     }
    },
    {
     "month": "2026-09",
     "total": 74,
     "P": 68,
     "N": 6,
     "G": 0,
     "pos_rate": 91.9,
     "states": {
      "S1": "<10",
      "S2": 16,
      "S3": 52,
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-10",
     "total": 569,
     "P": 204,
     "N": 362,
     "G": "<10",
     "pos_rate": 35.9,
     "states": {
      "S1": 362,
      "S2": 170,
      "S3": 34,
      "S4": "<10",
      "S5": 0
     }
    },
    {
     "month": "2026-11",
     "total": 973,
     "P": 274,
     "N": 691,
     "G": "<10",
     "pos_rate": 28.2,
     "states": {
      "S1": 691,
      "S2": 274,
      "S3": 0,
      "S4": "<10",
      "S5": 0
     }
    },
    {
     "month": "2026-12",
     "total": 286,
     "P": 100,
     "N": 184,
     "G": "<10",
     "pos_rate": 35.0,
     "states": {
      "S1": 184,
      "S2": 100,
      "S3": 0,
      "S4": "<10",
      "S5": 0
     }
    }
   ]
  },
  "district": {
   "source": "01_数据集/ads_hpcv_gv10.csv.district_code × latest_judge；码表 build/facts.json.district_map",
   "wenzhou": [
    {
     "group": "wenzhou",
     "name": "鹿城区",
     "count": 543,
     "positive": 214,
     "pos_rate": 39.4
    },
    {
     "group": "wenzhou",
     "name": "永嘉县",
     "count": 486,
     "positive": 163,
     "pos_rate": 33.5
    },
    {
     "group": "wenzhou",
     "name": "瓯海区",
     "count": 60,
     "positive": 18,
     "pos_rate": 30.0
    },
    {
     "group": "wenzhou",
     "name": "苍南县",
     "count": 49,
     "positive": 19,
     "pos_rate": 38.8
    },
    {
     "group": "wenzhou",
     "name": "文成县",
     "count": 33,
     "positive": 11,
     "pos_rate": 33.3
    },
    {
     "group": "wenzhou",
     "name": "平阳县",
     "count": 28,
     "positive": "<10",
     "pos_rate": null
    },
    {
     "group": "wenzhou",
     "name": "泰顺县",
     "count": 25,
     "positive": 10,
     "pos_rate": 40.0
    },
    {
     "group": "wenzhou",
     "name": "龙湾区",
     "count": 19,
     "positive": "<10",
     "pos_rate": null
    },
    {
     "group": "wenzhou",
     "name": "瑞安市",
     "count": 16,
     "positive": "<10",
     "pos_rate": null
    },
    {
     "group": "wenzhou",
     "name": "洞头区",
     "count": 12,
     "positive": "<10",
     "pos_rate": null
    },
    {
     "group": "wenzhou",
     "name": "乐清市",
     "count": 11,
     "positive": "<10",
     "pos_rate": null
    }
   ],
   "legacy": [
    {
     "group": "legacy",
     "name": "历史码 330321",
     "count": 157,
     "positive": 58,
     "pos_rate": 36.9
    },
    {
     "group": "legacy",
     "name": "历史码 330325",
     "count": 74,
     "positive": 26,
     "pos_rate": 35.1
    },
    {
     "group": "legacy",
     "name": "历史码 330323",
     "count": 33,
     "positive": "<10",
     "pos_rate": null
    }
   ],
   "legacy_total": 264,
   "outside": {
    "name": "市外（非 3303 开头）",
    "codes": 221,
    "count": 333
   },
   "excluded": {
    "name": "排除人员（区县为空）",
    "count": 121
   },
   "map_review_number": ""
  },
  "funnel": {
   "source": "01_数据集/fact_referral.csv / fact_follow_up.csv",
   "items": [
    {
     "key": "pos",
     "label": "C13 阳性",
     "value": 718
    },
    {
     "key": "ref",
     "label": "推流",
     "value": 718
    },
    {
     "key": "arr",
     "label": "到诊",
     "value": 291
    },
    {
     "key": "rt",
     "label": "复查",
     "value": 174
    },
    {
     "key": "erad",
     "label": "根除",
     "value": 139
    }
   ]
  },
  "ticker": [
   {
    "level": "待办",
    "text": "双标 5 例分歧仲裁结论已回写；仲裁人签字/日期待医院补签",
    "source": "交付清单.md"
   },
   {
    "level": "待办",
    "text": "内镜 1,201 例 A 类人工判读待启动：原始报告调阅'暂无法提供'，双读安排未答复",
    "source": "交付清单.md"
   },
   {
    "level": "待办",
    "text": "五项工程实施事项（证件校验 / KMS-HSM / 授权链 / 双读 / 产能）对接人未填，转入全量建设",
    "source": "交付清单.md"
   },
   {
    "level": "已裁定",
    "text": "S3 判定口径课题组裁定（12/13）：初筛阳性 + ≥28 天复查转阴，不以治疗记录为前提",
    "source": "交付清单.md"
   },
   {
    "level": "待办",
    "text": "家庭明细覆盖 130/718 阳性者（18.1%），其余 588 户待医院后续导出",
    "source": "01_数据集/数据说明书.md"
   },
   {
    "level": "待办",
    "text": "共同居住者 75/116 未检测，密检推送待落地",
    "source": "01_数据集/quality_report.md"
   }
  ]
 },
 "screening": {
  "kpis": [
   {
    "id": "screened",
    "label": "筛查人数",
    "value": 2000,
    "unit": "例",
    "sub": "全员 C13，1 人 1 次",
    "source": "01_数据集/fact_screening_visit.csv",
    "note": ""
   },
   {
    "id": "pos",
    "label": "C13 阳性",
    "value": 718,
    "unit": "例",
    "sub": "阳性率 35.9%",
    "source": "01_数据集/ads_hpcv_gv10.csv.latest_judge=P",
    "note": ""
   },
   {
    "id": "sev3",
    "label": "重度（grade=3）",
    "value": 603,
    "unit": "例",
    "sub": "占阳性 84.0%",
    "source": "01_数据集/fact_screening_visit.csv.severity_grade",
    "note": ""
   },
   {
    "id": "serum",
    "label": "血清子集",
    "value": 320,
    "unit": "人",
    "sub": "S1 血清抗体辅助参考",
    "source": "01_数据集/ods_s1_screen.csv.SERO_FLAG",
    "note": ""
   },
   {
    "id": "serum_agree",
    "label": "血清×C13 一致",
    "value": 275,
    "unit": "人",
    "sub": "一致率 85.9%",
    "source": "ods_s1_screen.csv × ads.latest_judge",
    "note": ""
   }
  ],
  "age_gender": {
   "source": "01_数据集/ads_hpcv_gv10.csv.age_group/gender/valid_person（排除者按 <18 / >75 单列）",
   "items": [
    {
     "band": "<18",
     "excluded": true,
     "male": 12,
     "female": 22
    },
    {
     "band": "15-19",
     "excluded": false,
     "male": 1,
     "female": 3
    },
    {
     "band": "20-24",
     "excluded": false,
     "male": 21,
     "female": 33
    },
    {
     "band": "25-29",
     "excluded": false,
     "male": 21,
     "female": 26
    },
    {
     "band": "30-34",
     "excluded": false,
     "male": 48,
     "female": 44
    },
    {
     "band": "35-39",
     "excluded": false,
     "male": 66,
     "female": 76
    },
    {
     "band": "40-44",
     "excluded": false,
     "male": 86,
     "female": 89
    },
    {
     "band": "45-49",
     "excluded": false,
     "male": 80,
     "female": 122
    },
    {
     "band": "50-54",
     "excluded": false,
     "male": 109,
     "female": 171
    },
    {
     "band": "55-59",
     "excluded": false,
     "male": 107,
     "female": 132
    },
    {
     "band": "60-64",
     "excluded": false,
     "male": 108,
     "female": 170
    },
    {
     "band": "65-69",
     "excluded": false,
     "male": 92,
     "female": 99
    },
    {
     "band": "70-74",
     "excluded": false,
     "male": 71,
     "female": 87
    },
    {
     "band": "75",
     "excluded": false,
     "male": 7,
     "female": 10
    },
    {
     "band": ">75",
     "excluded": true,
     "male": 44,
     "female": 43
    }
   ],
   "male": 873,
   "female": 1127
  },
  "district": {
   "source": "01_数据集/ads_hpcv_gv10.csv.district_code × latest_judge；码表 build/facts.json.district_map",
   "wenzhou": [
    {
     "group": "wenzhou",
     "name": "鹿城区",
     "count": 543,
     "positive": 214,
     "pos_rate": 39.4
    },
    {
     "group": "wenzhou",
     "name": "永嘉县",
     "count": 486,
     "positive": 163,
     "pos_rate": 33.5
    },
    {
     "group": "wenzhou",
     "name": "瓯海区",
     "count": 60,
     "positive": 18,
     "pos_rate": 30.0
    },
    {
     "group": "wenzhou",
     "name": "苍南县",
     "count": 49,
     "positive": 19,
     "pos_rate": 38.8
    },
    {
     "group": "wenzhou",
     "name": "文成县",
     "count": 33,
     "positive": 11,
     "pos_rate": 33.3
    },
    {
     "group": "wenzhou",
     "name": "平阳县",
     "count": 28,
     "positive": "<10",
     "pos_rate": null
    },
    {
     "group": "wenzhou",
     "name": "泰顺县",
     "count": 25,
     "positive": 10,
     "pos_rate": 40.0
    },
    {
     "group": "wenzhou",
     "name": "龙湾区",
     "count": 19,
     "positive": "<10",
     "pos_rate": null
    },
    {
     "group": "wenzhou",
     "name": "瑞安市",
     "count": 16,
     "positive": "<10",
     "pos_rate": null
    },
    {
     "group": "wenzhou",
     "name": "洞头区",
     "count": 12,
     "positive": "<10",
     "pos_rate": null
    },
    {
     "group": "wenzhou",
     "name": "乐清市",
     "count": 11,
     "positive": "<10",
     "pos_rate": null
    }
   ],
   "legacy": [
    {
     "group": "legacy",
     "name": "历史码 330321",
     "count": 157,
     "positive": 58,
     "pos_rate": 36.9
    },
    {
     "group": "legacy",
     "name": "历史码 330325",
     "count": 74,
     "positive": 26,
     "pos_rate": 35.1
    },
    {
     "group": "legacy",
     "name": "历史码 330323",
     "count": 33,
     "positive": "<10",
     "pos_rate": null
    }
   ],
   "legacy_total": 264,
   "outside": {
    "name": "市外（非 3303 开头）",
    "codes": 221,
    "count": 333
   },
   "excluded": {
    "name": "排除人员（区县为空）",
    "count": 121
   },
   "map_review_number": ""
  },
  "monthly": {
   "source": "01_数据集/ads_hpcv_gv10.csv.first_test_month × latest_judge",
   "items": [
    {
     "month": "2026-01",
     "total": 6,
     "P": 3,
     "N": 3,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-02",
     "total": 5,
     "P": 3,
     "N": 2,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-03",
     "total": 10,
     "P": 5,
     "N": 5,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-04",
     "total": 11,
     "P": 6,
     "N": 5,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-05",
     "total": 9,
     "P": 7,
     "N": 2,
     "G": 0,
     "pos_rate": null,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-06",
     "total": 14,
     "P": 10,
     "N": 4,
     "G": 0,
     "pos_rate": 71.4,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-07",
     "total": 13,
     "P": 12,
     "N": 1,
     "G": 0,
     "pos_rate": 92.3,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": "<10",
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-08",
     "total": 30,
     "P": 26,
     "N": 3,
     "G": "<10",
     "pos_rate": 86.7,
     "states": {
      "S1": "<10",
      "S2": "<10",
      "S3": 21,
      "S4": "<10",
      "S5": 0
     }
    },
    {
     "month": "2026-09",
     "total": 74,
     "P": 68,
     "N": 6,
     "G": 0,
     "pos_rate": 91.9,
     "states": {
      "S1": "<10",
      "S2": 16,
      "S3": 52,
      "S4": 0,
      "S5": 0
     }
    },
    {
     "month": "2026-10",
     "total": 569,
     "P": 204,
     "N": 362,
     "G": "<10",
     "pos_rate": 35.9,
     "states": {
      "S1": 362,
      "S2": 170,
      "S3": 34,
      "S4": "<10",
      "S5": 0
     }
    },
    {
     "month": "2026-11",
     "total": 973,
     "P": 274,
     "N": 691,
     "G": "<10",
     "pos_rate": 28.2,
     "states": {
      "S1": 691,
      "S2": 274,
      "S3": 0,
      "S4": "<10",
      "S5": 0
     }
    },
    {
     "month": "2026-12",
     "total": 286,
     "P": 100,
     "N": 184,
     "G": "<10",
     "pos_rate": 35.0,
     "states": {
      "S1": 184,
      "S2": 100,
      "S3": 0,
      "S4": "<10",
      "S5": 0
     }
    }
   ]
  },
  "dob_hist": {
   "source": "01_数据集/fact_screening_visit.csv.dob_value",
   "bins": [
    {
     "label": "≤3.7",
     "zone": "阴性",
     "value": 1116
    },
    {
     "label": "[3.8,4.2)",
     "zone": "灰区",
     "value": 12
    },
    {
     "label": "[4.2,5.4]",
     "zone": "轻度",
     "value": 34
    },
    {
     "label": "[5.5,6.9]",
     "zone": "中度",
     "value": 36
    },
    {
     "label": "≥7.0",
     "zone": "重度",
     "value": 603
    }
   ],
   "missing": 199,
   "missing_note": "DOB 缺失 199 例源未回传；医院 #6：RESULT 为设备权威判读，缺失不影响结果真实性",
   "lines": {
    "cutoff": 4.0,
    "grey": [
     3.8,
     4.2
    ],
    "mild": [
     4.2,
     5.4
    ],
    "moderate": [
     5.5,
     6.9
    ],
    "severe": 7.0
   }
  },
  "severity": {
   "source": "01_数据集/fact_screening_visit.csv.severity_grade",
   "items": [
    {
     "key": 0,
     "label": "阴性",
     "value": 1130
    },
    {
     "key": 1,
     "label": "轻度",
     "value": 34
    },
    {
     "key": 2,
     "label": "中度",
     "value": 35
    },
    {
     "key": 3,
     "label": "重度",
     "value": 603
    },
    {
     "key": "na",
     "label": "未分级",
     "value": 198
    }
   ],
   "note": "阳性 718 例分级覆盖 672；QC 未通过 46 例无分级（门禁 G4 不通过）"
  },
  "state_by_age": {
   "source": "01_数据集/ads_hpcv_gv10.csv.age_band × infection_state（单元格 <10 抑制）",
   "items": [
    {
     "band": "<18",
     "S1": 29,
     "S1_pct": 85.3,
     "S2": "<10",
     "S2_pct": null,
     "S3": "<10",
     "S3_pct": null,
     "S4": 0,
     "S4_pct": null
    },
    {
     "band": "15-19",
     "S1": "<10",
     "S1_pct": null,
     "S2": "<10",
     "S2_pct": null,
     "S3": 0,
     "S3_pct": null,
     "S4": 0,
     "S4_pct": null
    },
    {
     "band": "20-24",
     "S1": 33,
     "S1_pct": 61.1,
     "S2": 14,
     "S2_pct": 25.9,
     "S3": "<10",
     "S3_pct": null,
     "S4": "<10",
     "S4_pct": null
    },
    {
     "band": "25-29",
     "S1": 35,
     "S1_pct": 74.5,
     "S2": "<10",
     "S2_pct": null,
     "S3": "<10",
     "S3_pct": null,
     "S4": 0,
     "S4_pct": null
    },
    {
     "band": "30-34",
     "S1": 54,
     "S1_pct": 58.7,
     "S2": 29,
     "S2_pct": 31.5,
     "S3": "<10",
     "S3_pct": null,
     "S4": 0,
     "S4_pct": null
    },
    {
     "band": "35-39",
     "S1": 76,
     "S1_pct": 53.5,
     "S2": 51,
     "S2_pct": 35.9,
     "S3": 12,
     "S3_pct": 8.5,
     "S4": "<10",
     "S4_pct": null
    },
    {
     "band": "40-44",
     "S1": 111,
     "S1_pct": 63.4,
     "S2": 53,
     "S2_pct": 30.3,
     "S3": "<10",
     "S3_pct": null,
     "S4": "<10",
     "S4_pct": null
    },
    {
     "band": "45-49",
     "S1": 126,
     "S1_pct": 62.4,
     "S2": 56,
     "S2_pct": 27.7,
     "S3": 19,
     "S3_pct": 9.4,
     "S4": "<10",
     "S4_pct": null
    },
    {
     "band": "50-54",
     "S1": 173,
     "S1_pct": 61.8,
     "S2": 86,
     "S2_pct": 30.7,
     "S3": 21,
     "S3_pct": 7.5,
     "S4": 0,
     "S4_pct": null
    },
    {
     "band": "55-59",
     "S1": 165,
     "S1_pct": 69.0,
     "S2": 61,
     "S2_pct": 25.5,
     "S3": 13,
     "S3_pct": 5.4,
     "S4": 0,
     "S4_pct": null
    },
    {
     "band": "60-64",
     "S1": 177,
     "S1_pct": 63.7,
     "S2": 81,
     "S2_pct": 29.1,
     "S3": 18,
     "S3_pct": 6.5,
     "S4": "<10",
     "S4_pct": null
    },
    {
     "band": "65-69",
     "S1": 113,
     "S1_pct": 59.2,
     "S2": 63,
     "S2_pct": 33.0,
     "S3": 14,
     "S3_pct": 7.3,
     "S4": "<10",
     "S4_pct": null
    },
    {
     "band": "70-74",
     "S1": 111,
     "S1_pct": 70.3,
     "S2": 37,
     "S2_pct": 23.4,
     "S3": "<10",
     "S3_pct": null,
     "S4": "<10",
     "S4_pct": null
    },
    {
     "band": "75",
     "S1": "<10",
     "S1_pct": null,
     "S2": "<10",
     "S2_pct": null,
     "S3": 0,
     "S3_pct": null,
     "S4": "<10",
     "S4_pct": null
    },
    {
     "band": ">75",
     "S1": 55,
     "S1_pct": 63.2,
     "S2": 28,
     "S2_pct": 32.2,
     "S3": "<10",
     "S3_pct": null,
     "S4": "<10",
     "S4_pct": null
    }
   ]
  },
  "risk_scores": {
   "source": "01_数据集/fact_screening_visit.csv.risk_score / symptom_score × ads.infection_state",
   "items": {
    "risk_score": {
     "S1": {
      "n": 1268,
      "missing": 0,
      "min": 5.0,
      "q1": 20.0,
      "median": 32.0,
      "q3": 45.0,
      "max": 70.0,
      "mean": 32.15,
      "outliers": 0
     },
     "S2": {
      "n": 579,
      "missing": 0,
      "min": 5.0,
      "q1": 20.0,
      "median": 40.0,
      "q3": 52.0,
      "max": 75.0,
      "mean": 36.76,
      "outliers": 0
     }
    },
    "symptom_score": {
     "S1": {
      "n": 983,
      "missing": 285,
      "min": 0.0,
      "q1": 0.0,
      "median": 1.0,
      "q3": 1.0,
      "max": 1.0,
      "mean": 0.59,
      "outliers": 0
     },
     "S2": {
      "n": 456,
      "missing": 123,
      "min": 0.0,
      "q1": 0.0,
      "median": 1.0,
      "q3": 1.0,
      "max": 1.0,
      "mean": 0.57,
      "outliers": 0
     }
    }
   }
  },
  "serum_c13": {
   "source": "01_数据集/ods_s1_screen.csv.SERO_FLAG/SERO_RESULT/SERO_TITER × ads.latest_judge",
   "n": 320,
   "cutoff": 15.0,
   "cutoff_note": "字典声明 4.0 AU/mL；医院 2026-12-13 书面确认实际界值 15 AU/mL（阴 <15 / 阳 ≥15），字典下一版更正",
   "matrix": [
    {
     "serum": "阴性",
     "c13": "阴性",
     "value": 170
    },
    {
     "serum": "阴性",
     "c13": "阳性",
     "value": "<10"
    },
    {
     "serum": "阴性",
     "c13": "灰区",
     "value": "<10"
    },
    {
     "serum": "阳性",
     "c13": "阴性",
     "value": 35
    },
    {
     "serum": "阳性",
     "c13": "阳性",
     "value": 105
    },
    {
     "serum": "阳性",
     "c13": "灰区",
     "value": "<10"
    }
   ],
   "agree": 275,
   "discordant": 43,
   "gray": 2,
   "agree_pct": 85.9,
   "agree_definition": "血清阴∧C13 阴性 + 血清阳∧C13 阳性；C13 灰区 2 例不计入一致",
   "censored": {
    "lt5": 59,
    "gt100": 16,
    "note": "按检验科 SOP 直接判阴/阳（医院 #10 确认），不进灰区；血清抗体仅辅助参考"
   }
  },
  "calibers": [
   {
    "k": "主检测",
    "v": "C13 呼气试验 2,000 例（method=1），cutoff 4.0"
   },
   {
    "k": "灰区",
    "v": "C13 DOB [3.8,4.2) 判不确定 → S4，标记复检"
   },
   {
    "k": "血清界值",
    "v": "15 AU/mL（阴 <15 / 阳 ≥15），医院 2026-12-13 书面确认"
   },
   {
    "k": "纳排",
    "v": "18–75 岁；排除 121 人保留全链数据"
   },
   {
    "k": "日期精度",
    "v": "日级（2026-01-05 … 12-09）"
   }
  ],
  "calibers_source": "02_数据处理代码/hpcv_pipeline/config.py"
 },
 "care_loop": {
  "kpis": [
   {
    "id": "ref",
    "label": "推流",
    "value": 718,
    "unit": "例",
    "sub": "全部 C13 阳性，四级推流",
    "source": "01_数据集/fact_referral.csv",
    "note": ""
   },
   {
    "id": "arr",
    "label": "到诊",
    "value": 291,
    "unit": "例",
    "sub": "到诊率 40.5%",
    "source": "01_数据集/fact_referral.csv.arrival_status=3",
    "note": ""
   },
   {
    "id": "timeout",
    "label": "超时",
    "value": 183,
    "unit": "例",
    "sub": "占 25.5%",
    "source": "01_数据集/fact_referral.csv.arrival_status=4",
    "note": ""
   },
   {
    "id": "pending",
    "label": "待推送",
    "value": 244,
    "unit": "例",
    "sub": "占 34.0%",
    "source": "01_数据集/fact_referral.csv.arrival_status=0",
    "note": ""
   },
   {
    "id": "retest",
    "label": "复查",
    "value": 174,
    "unit": "例",
    "sub": "复查率 24.2%",
    "source": "01_数据集/fact_follow_up.csv.retest_date 非空",
    "note": ""
   },
   {
    "id": "erad",
    "label": "根除",
    "value": 139,
    "unit": "例",
    "sub": "占复查 79.9%",
    "source": "01_数据集/fact_follow_up.csv.outcome=1",
    "note": ""
   }
  ],
  "funnel": {
   "source": "01_数据集/fact_referral.csv / fact_treatment.csv / fact_follow_up.csv",
   "items": [
    {
     "key": "pos",
     "label": "C13 阳性",
     "value": 718,
     "demo": false
    },
    {
     "key": "ref",
     "label": "推流",
     "value": 718,
     "demo": false
    },
    {
     "key": "arr",
     "label": "到诊",
     "value": 291,
     "demo": false
    },
    {
     "key": "trt",
     "label": "治疗登记",
     "value": 395,
     "demo": true,
     "note": "处方派生演示字段（医院 #3）：不用于疗效/转归分析，不是真实漏斗层级"
    },
    {
     "key": "rt",
     "label": "复查",
     "value": 174,
     "demo": false
    },
    {
     "key": "erad",
     "label": "根除",
     "value": 139,
     "demo": false
    }
   ]
  },
  "push_arrival": {
   "source": "01_数据集/fact_referral.csv.push_level × arrival_status（单元格 <10 抑制）",
   "items": [
    {
     "level": 1,
     "label": "1 必须（重度）",
     "total": 603,
     "by_arrival": [
      {
       "key": 0,
       "label": "待推送",
       "value": 207
      },
      {
       "key": 3,
       "label": "已就诊",
       "value": 247
      },
      {
       "key": 4,
       "label": "超时",
       "value": 149
      }
     ],
     "arrived_pct": 41.0
    },
    {
     "level": 2,
     "label": "2 建议（中度）",
     "total": 35,
     "by_arrival": [
      {
       "key": 0,
       "label": "待推送",
       "value": 16
      },
      {
       "key": 3,
       "label": "已就诊",
       "value": 12
      },
      {
       "key": 4,
       "label": "超时",
       "value": "<10"
      }
     ],
     "arrived_pct": 34.3
    },
    {
     "level": 3,
     "label": "3 门诊评估（轻度）",
     "total": 34,
     "by_arrival": [
      {
       "key": 0,
       "label": "待推送",
       "value": 13
      },
      {
       "key": 3,
       "label": "已就诊",
       "value": 17
      },
      {
       "key": 4,
       "label": "超时",
       "value": "<10"
      }
     ],
     "arrived_pct": 50.0
    },
    {
     "level": 4,
     "label": "4 定期随访（QC 未通过）",
     "total": 46,
     "by_arrival": [
      {
       "key": 0,
       "label": "待推送",
       "value": "<10"
      },
      {
       "key": 3,
       "label": "已就诊",
       "value": 15
      },
      {
       "key": 4,
       "label": "超时",
       "value": 23
      }
     ],
     "arrived_pct": 32.6
    }
   ]
  },
  "arrival": {
   "source": "01_数据集/fact_referral.csv.arrival_status",
   "items": [
    {
     "key": 0,
     "label": "待推送",
     "value": 244
    },
    {
     "key": 3,
     "label": "已就诊",
     "value": 291
    },
    {
     "key": 4,
     "label": "超时",
     "value": 183
    }
   ]
  },
  "push_reason": {
   "source": "01_数据集/fact_referral.csv.push_reason",
   "items": [
    {
     "label": "DOB>=7.0或溃疡/胃癌史",
     "value": 603
    },
    {
     "label": "质控未通过-建议复核",
     "value": 46
    },
    {
     "label": "DOB5.5-7.0或萎缩",
     "value": 35
    },
    {
     "label": "DOB4.0-5.5轻度",
     "value": 34
    }
   ]
  },
  "retest_interval": {
   "source": "01_数据集/fact_follow_up.csv.retest_date − fact_screening_visit.csv.result_time（日级）",
   "n": 174,
   "min_days": 28,
   "max_days": 329,
   "median_days": 63,
   "below_28": 0,
   "before_earliest": 0,
   "hist": [
    {
     "label": "<28 天",
     "value": 0
    },
    {
     "label": "28–41 天",
     "value": 6
    },
    {
     "label": "42–55 天",
     "value": 59
    },
    {
     "label": "56–89 天",
     "value": 60
    },
    {
     "label": "90–181 天",
     "value": 35
    },
    {
     "label": "≥182 天",
     "value": 14
    }
   ],
   "s3": {
    "n": 139,
    "min": 28,
    "max": 304,
    "median": 62,
    "over_182": 11
   },
   "s3_no_treatment": {
    "n": 111,
    "min": 28,
    "max": 304,
    "median": 63,
    "over_182": 9,
    "note": "报告口径：111 例无治疗记录的 S3，复查间隔 28–304 天、中位 63 天、9 例 >6 个月"
   },
   "window_days": 28
  },
  "outcome": {
   "source": "01_数据集/fact_follow_up.csv.outcome",
   "items": [
    {
     "key": 1,
     "label": "根除",
     "value": 139
    },
    {
     "key": 2,
     "label": "失败",
     "value": 35
    },
    {
     "key": 0,
     "label": "未复查（无转归）",
     "value": 544
    }
   ]
  },
  "gray_retest": {
   "source": "01_数据集/fact_screening_visit.csv.test_judge='G' / retest_flag；ads.infection_state='S4'",
   "n": 14,
   "flagged": 14,
   "result_returned": 0,
   "display": "已标记复检 14/14 · 复检窗口未到",
   "min_interval_days": 14,
   "breakdown": {
    "grey": 12,
    "qc_fail": 2
   },
   "list": [
    {
     "resident_id": "person1016",
     "dob": 3.8,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person1436",
     "dob": 3.9,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person1194",
     "dob": 6.8,
     "retest_flag": 1,
     "reason": "灰区外读数（保守判不确定）"
    },
    {
     "resident_id": "person1191",
     "dob": null,
     "retest_flag": 1,
     "reason": "DOB 缺失（QC 未通过）"
    },
    {
     "resident_id": "person1784",
     "dob": 4.0,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person612",
     "dob": 3.9,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person786",
     "dob": 4.0,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person1144",
     "dob": 3.8,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person409",
     "dob": 4.0,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person172",
     "dob": 4.1,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person1478",
     "dob": 4.1,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person727",
     "dob": 4.0,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person1139",
     "dob": 3.9,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    },
    {
     "resident_id": "person1665",
     "dob": 3.8,
     "retest_flag": 1,
     "reason": "灰区 [3.8,4.2)"
    }
   ],
   "note": "M1 冻结⑤：灰区保持 S4，间隔 ≥14 天复检；逾期不转阳、不推流"
  },
  "state_machine": {
   "source": "01_数据集/fact_referral.csv.arrival_status",
   "nodes": [
    {
     "key": 0,
     "label": "待推送",
     "value": 244
    },
    {
     "key": 3,
     "label": "已就诊",
     "value": 291
    },
    {
     "key": 4,
     "label": "超时",
     "value": 183
    }
   ]
  },
  "treatment": {
   "source": "01_数据集/fact_treatment.csv.treatment_plan / drug_json",
   "demo": true,
   "plans": [
    {
     "key": 3,
     "label": "耐药二线",
     "value": 331
    },
    {
     "key": 1,
     "label": "铋剂四联一线",
     "value": 59
    },
    {
     "key": 2,
     "label": "青霉素过敏方案",
     "value": 5
    }
   ],
   "rows": 395,
   "has_cancel_field": 395,
   "with_cancelled_order": 367,
   "only_cancelled": 352,
   "mixed": 15,
   "only_valid_orders": 28,
   "only_valid_by_state": {
    "S1": 14,
    "S2": 12,
    "S3": 2,
    "S4": 0
   },
   "negative_coded_rows": 166,
   "negative_coded_persons": 166,
   "gray_coded_persons": 5
  },
  "warnings": [
   {
    "level": "警示",
    "text": "治疗登记 395 条均带取消医嘱标记字段（医院 #3：处方派生演示字段）；其中 367 条含取消医嘱、28 条仅含未取消医嘱——整体不用于疗效/转归分析",
    "source": "01_数据集/fact_treatment.csv.drug_json；01_数据集/quality_report.md 问题池 #3 / #8"
   },
   {
    "level": "警示",
    "text": "171 例 C13 非阳性者（阴性 166 + 灰区 5）被编码 HP 治疗方案——治疗字段不得计入治疗率/根除率分母",
    "source": "01_数据集/fact_treatment.csv × ads.latest_judge；quality_report.md 问题池 #3"
   },
   {
    "level": "提示",
    "text": "NOTIFY_TIME / NOTIFY_CHANNEL、DEPT_CODE 未导出，718 例推流的通知与分诊时效不可分析",
    "source": "01_数据集/quality_report.md 问题池 #14"
   }
  ]
 },
 "endoscopy": {
  "kpis": [
   {
    "id": "rows",
    "label": "内镜记录",
    "value": 2298,
    "unit": "例",
    "sub": "1179 人；与 ENDOSCOPY_FLAG=1 严格 1:1",
    "source": "01_数据集/fact_endoscopy.csv",
    "note": ""
   },
   {
    "id": "gast",
    "label": "胃镜",
    "value": 1201,
    "unit": "例",
    "sub": "A 类人工待判（E1–E5 胃萎缩分级）",
    "source": "01_数据集/fact_endoscopy.csv.endo_diagnosis_code 含'胃'",
    "note": ""
   },
   {
    "id": "colon",
    "label": "肠镜",
    "value": 1097,
    "unit": "例",
    "sub": "不适用胃萎缩分级",
    "source": "01_数据集/fact_endoscopy.csv.endo_diagnosis_code 含'肠'",
    "note": ""
   },
   {
    "id": "dx",
    "label": "病理诊断",
    "value": 1551,
    "unit": "例",
    "sub": "病理号 2190",
    "source": "01_数据集/fact_endoscopy.csv.path_dx_code",
    "note": ""
   },
   {
    "id": "hp",
    "label": "病理 HP",
    "value": 407,
    "unit": "例",
    "sub": "与 C13 一致率 91.9%",
    "source": "01_数据集/fact_endoscopy.csv.path_hp",
    "note": ""
   },
   {
    "id": "ca",
    "label": "CA 癌·可疑癌",
    "value": 29,
    "unit": "例",
    "sub": "16 人 · C13 阳性 12 / 阴性 16 / 灰区 1",
    "source": "01_数据集/fact_endoscopy.csv.cancer_flag × ads.latest_judge",
    "note": "报告原文称'CA 29 例全 C13 阴性'，与交付数据不符，待课题组核实（见 data/数字核对表.md 第二节）"
   }
  ],
  "exam_types": {
   "source": "01_数据集/fact_endoscopy.csv.exam_type",
   "items": [
    {
     "label": "胃肠镜",
     "value": 2225
    },
    {
     "label": "胃镜",
     "value": 50
    },
    {
     "label": "肠镜",
     "value": 23
    }
   ]
  },
  "exam_names": {
   "source": "01_数据集/fact_endoscopy.csv.endo_diagnosis_code（检查名称，非诊断）",
   "items": [
    {
     "label": "无痛胃镜",
     "value": 1143,
     "scope": "胃镜"
    },
    {
     "label": "无痛肠镜",
     "value": 1060,
     "scope": "肠镜"
    },
    {
     "label": "电子胃镜",
     "value": 26,
     "scope": "胃镜"
    },
    {
     "label": "电子胃镜（非活检）",
     "value": 14,
     "scope": "胃镜"
    },
    {
     "label": "无痛肠镜(不含导泻药)",
     "value": 14,
     "scope": "肠镜"
    },
    {
     "label": "电子肠镜（不含导泻药）",
     "value": 10,
     "scope": "肠镜"
    },
    {
     "label": "电子肠镜",
     "value": 8,
     "scope": "肠镜"
    },
    {
     "label": "电子胃镜（胃ESD）",
     "value": 7,
     "scope": "胃镜"
    },
    {
     "label": "无痛胃镜(非活检)",
     "value": 6,
     "scope": "胃镜"
    },
    {
     "label": "电子肠镜（肠ESD）",
     "value": 5,
     "scope": "肠镜"
    },
    {
     "label": "电子胃镜+hp培养",
     "value": 2,
     "scope": "胃镜"
    },
    {
     "label": "无痛胃镜(精查)",
     "value": 1,
     "scope": "胃镜"
    },
    {
     "label": "电子胃镜（食道ESD）",
     "value": 1,
     "scope": "胃镜"
    },
    {
     "label": "无痛胃镜+hp培养",
     "value": 1,
     "scope": "胃镜"
    }
   ]
  },
  "path_dx": {
   "source": "01_数据集/fact_endoscopy.csv.path_dx_code",
   "items": [
    {
     "key": "DYS",
     "label": "DYS 异型增生",
     "value": 1443
    },
    {
     "key": "INF",
     "label": "INF 慢性炎症",
     "value": 77
    },
    {
     "key": "CA",
     "label": "CA 癌·可疑癌",
     "value": 29
    },
    {
     "key": "ATR",
     "label": "ATR 萎缩",
     "value": "<10"
    }
   ],
   "codebook": "DYS 异型增生 / INF 慢性炎症 / CA 癌·可疑癌 / ATR 萎缩；院内简化分类，非 ICD-10（医院 #1）"
  },
  "hp_vs_c13": {
   "source": "01_数据集/fact_endoscopy.csv.path_hp × ads.latest_judge",
   "n": 407,
   "matrix": [
    {
     "hp": "阴性",
     "c13": "阴性",
     "value": 275
    },
    {
     "hp": "阴性",
     "c13": "灰区",
     "value": 0
    },
    {
     "hp": "阴性",
     "c13": "阳性",
     "value": 17
    },
    {
     "hp": "阳性",
     "c13": "阴性",
     "value": 14
    },
    {
     "hp": "阳性",
     "c13": "灰区",
     "value": "<10"
    },
    {
     "hp": "阳性",
     "c13": "阳性",
     "value": 99
    }
   ],
   "agree": 374,
   "agree_pct": 91.9,
   "c13_neg_hp_pos": 16,
   "c13_pos_hp_neg": 17,
   "definition": "一致 = 病理阴∧C13 阴性或灰区 + 病理阳∧C13 阳性（与报告口径一致：374 / 407）",
   "note": "PATH_HP 为病理金标准对照，非独立验证集"
  },
  "ca_profile": {
   "source": "01_数据集/fact_endoscopy.csv.cancer_flag × ads",
   "rows": 29,
   "persons": 16,
   "persons_valid": 16,
   "ads_cancer_persons": 14,
   "c13_positive_rows": 12,
   "by_age": [
    {
     "band": "40-44",
     "value": "<10"
    },
    {
     "band": "45-49",
     "value": "<10"
    },
    {
     "band": "55-59",
     "value": "<10"
    },
    {
     "band": "60-64",
     "value": "<10"
    },
    {
     "band": "65-69",
     "value": 10
    },
    {
     "band": "70-74",
     "value": "<10"
    }
   ],
   "by_gender": [
    {
     "label": "男",
     "value": 21
    },
    {
     "label": "女",
     "value": "<10"
    }
   ],
   "by_state": [
    {
     "label": "未感染",
     "value": 16
    },
    {
     "label": "现症感染",
     "value": 12
    },
    {
     "label": "灰区待复检",
     "value": "<10"
    }
   ],
   "note": "CA 与 C13 现症结论不必然一致，须结合治疗史解读（医院 #2 复核临床成立）"
  },
  "e1e5": {
   "source": "01_数据集/fact_label.csv.label_type='内镜分级'",
   "pending": 1201,
   "judged": 0,
   "na": 1097,
   "hospital": [
    {
     "item": "判读范围（胃镜 1,201 + 肠镜 1,097）",
     "status": "已确认"
    },
    {
     "item": "原始内镜报告调阅",
     "status": "暂无法提供"
    },
    {
     "item": "E2–E4 双读安排（κ≥0.75）",
     "status": "未答复"
    }
   ],
   "rule": "报告未描述萎缩不得默认归 E1；E1–E5 为胃萎缩分级，仅适用胃镜"
  },
  "field_readiness": {
   "source": "01_数据集/fact_endoscopy.csv 字段非空计数",
   "items": [
    {
     "field": "image_id",
     "filled": 2298,
     "total": 2298,
     "ready": true
    },
    {
     "field": "image_count",
     "filled": 2251,
     "total": 2298,
     "ready": false
    },
    {
     "field": "image_quality",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "lesion_site",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "lesion_size_mm",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "ai_flag",
     "filled": 2298,
     "total": 2298,
     "ready": true
    },
    {
     "field": "ai_score",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "atrophy_type",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "intestinal_metaplasia",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "endo_class",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "endo_time",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "hospital_code",
     "filled": 0,
     "total": 2298,
     "ready": false
    },
    {
     "field": "booking_flag",
     "filled": 0,
     "total": 2298,
     "ready": false
    }
   ],
   "note": "LESION_* / IMAGE_QUALITY / AI_SCORE 全空：本批报告未结构化、AI 未启用（医院 #9），三期影像模型预留"
  },
  "roles": {
   "source": "01_数据集/fact_label.csv.label_role（label_type='内镜分级'）",
   "items": [
    {
     "label": "A类人工待判",
     "value": 1201
    },
    {
     "label": "不适用-肠镜",
     "value": 1097
    }
   ]
  }
 },
 "family": {
  "kpis": [
   {
    "id": "house",
    "label": "家庭档案",
    "value": "130 户 / 210 人",
    "unit": "",
    "sub": "索引人全部 C13 阳性",
    "source": "01_数据集/dim_family.csv",
    "note": ""
   },
   {
    "id": "cover",
    "label": "覆盖阳性者",
    "value": "18.1%",
    "unit": "",
    "sub": "130 / 718（其余 588 户待医院导出）",
    "source": "01_数据集/dim_family.csv × ads",
    "note": ""
   },
   {
    "id": "cohabit",
    "label": "共同居住",
    "value": 116,
    "unit": "人",
    "sub": "标准 L1：共同居住者 100% 建档",
    "source": "01_数据集/dim_family.csv.cohabit",
    "note": ""
   },
   {
    "id": "untested",
    "label": "共同居住未检测",
    "value": 75,
    "unit": "人",
    "sub": "密检推送重点",
    "source": "01_数据集/dim_family.csv.cohabit ∧ screen_status!=2",
    "note": ""
   },
   {
    "id": "pos",
    "label": "成员阳性",
    "value": 17,
    "unit": "人",
    "sub": "提示家庭内传播链",
    "source": "01_数据集/dim_family.csv.member_result=1",
    "note": ""
   },
   {
    "id": "high",
    "label": "高风险家庭",
    "value": 17,
    "unit": "",
    "sub": "派生草案规则",
    "source": "01_数据集/dim_family.csv.family_risk",
    "note": "草案，规则待全量建设阶段确认"
   }
  ],
  "relation": {
   "source": "01_数据集/dim_family.csv.relation",
   "items": [
    {
     "label": "配偶",
     "value": 42
    },
    {
     "label": "子女",
     "value": 99
    },
    {
     "label": "父母",
     "value": 69
    }
   ],
   "codebook": "1=配偶 / 2=子女 / 3=父母（医院 2026-12-13 书面确认）"
  },
  "screen_status": {
   "source": "01_数据集/dim_family.csv.screen_status",
   "items": [
    {
     "key": 2,
     "label": "已检测",
     "value": 76
    },
    {
     "key": 1,
     "label": "已预约",
     "value": 38
    },
    {
     "key": 0,
     "label": "未筛查",
     "value": 74
    },
    {
     "key": 3,
     "label": "拒绝",
     "value": 22
    }
   ]
  },
  "member_result": {
   "source": "01_数据集/dim_family.csv.member_result（仅已检测者有值）",
   "items": [
    {
     "key": 0,
     "label": "阴性",
     "value": 55
    },
    {
     "key": 1,
     "label": "阳性",
     "value": 17
    },
    {
     "key": 2,
     "label": "不确定",
     "value": "<10"
    }
   ],
   "not_tested": 134
  },
  "risk": {
   "source": "01_数据集/dim_family.csv.family_risk",
   "draft": true,
   "items": [
    {
     "key": "高",
     "label": "高",
     "value": 17
    },
    {
     "key": "中",
     "label": "中",
     "value": 38
    },
    {
     "key": "低",
     "label": "低",
     "value": 155
    }
   ],
   "rule": "高 = 成员检测阳性或胃癌家族史；中 = 共同居住且未筛查；低 = 其余（config.py 注释，派生草案）",
   "rule_source": "02_数据处理代码/hpcv_pipeline/config.py"
  },
  "cohabit_matrix": {
   "source": "01_数据集/dim_family.csv.cohabit × screen_status（单元格 <10 抑制）",
   "items": [
    {
     "cohabit": "共同居住",
     "total": 116,
     "cells": [
      {
       "status": 0,
       "label": "未筛查",
       "value": 38
      },
      {
       "status": 1,
       "label": "已预约",
       "value": 22
      },
      {
       "status": 2,
       "label": "已检测",
       "value": 41
      },
      {
       "status": 3,
       "label": "拒绝",
       "value": 15
      }
     ]
    },
    {
     "cohabit": "非共同居住",
     "total": 76,
     "cells": [
      {
       "status": 0,
       "label": "未筛查",
       "value": 30
      },
      {
       "status": 1,
       "label": "已预约",
       "value": 14
      },
      {
       "status": 2,
       "label": "已检测",
       "value": 27
      },
      {
       "status": 3,
       "label": "拒绝",
       "value": "<10"
      }
     ]
    },
    {
     "cohabit": "未知",
     "total": 18,
     "cells": [
      {
       "status": 0,
       "label": "未筛查",
       "value": "<10"
      },
      {
       "status": 1,
       "label": "已预约",
       "value": "<10"
      },
      {
       "status": 2,
       "label": "已检测",
       "value": "<10"
      },
      {
       "status": 3,
       "label": "拒绝",
       "value": "<10"
      }
     ]
    }
   ]
  },
  "untested_breakdown": {
   "source": "01_数据集/dim_family.csv（共同居住且 screen_status!=2）",
   "items": [
    {
     "key": 0,
     "label": "未筛查",
     "value": 38
    },
    {
     "key": 1,
     "label": "已预约",
     "value": 22
    },
    {
     "key": 3,
     "label": "拒绝",
     "value": 15
    }
   ],
   "total": 75
  },
  "todo_list": {
   "source": "01_数据集/dim_family.csv（去标识化，仅哈希 ID）",
   "items": [
    {
     "family_id": "FAM00649",
     "index_person_id": "person1186",
     "member_id": "MEMBER0002",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00089",
     "index_person_id": "person1933",
     "member_id": "MEMBER0005",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00343",
     "index_person_id": "person223",
     "member_id": "MEMBER0006",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00709",
     "index_person_id": "person892",
     "member_id": "MEMBER0007",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00508",
     "index_person_id": "person1366",
     "member_id": "MEMBER0009",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00467",
     "index_person_id": "person1164",
     "member_id": "MEMBER0011",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00184",
     "index_person_id": "person254",
     "member_id": "MEMBER0013",
     "relation": "子女",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00021",
     "index_person_id": "person670",
     "member_id": "MEMBER0015",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00210",
     "index_person_id": "person730",
     "member_id": "MEMBER0024",
     "relation": "配偶",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00137",
     "index_person_id": "person1746",
     "member_id": "MEMBER0026",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00133",
     "index_person_id": "person155",
     "member_id": "MEMBER0028",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00092",
     "index_person_id": "person1789",
     "member_id": "MEMBER0033",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00533",
     "index_person_id": "person257",
     "member_id": "MEMBER0034",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00533",
     "index_person_id": "person257",
     "member_id": "MEMBER0035",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00011",
     "index_person_id": "person1277",
     "member_id": "MEMBER0036",
     "relation": "配偶",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00011",
     "index_person_id": "person1277",
     "member_id": "MEMBER0037",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00643",
     "index_person_id": "person1788",
     "member_id": "MEMBER0038",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00510",
     "index_person_id": "person558",
     "member_id": "MEMBER0039",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00469",
     "index_person_id": "person1165",
     "member_id": "MEMBER0040",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00201",
     "index_person_id": "person1743",
     "member_id": "MEMBER0044",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00201",
     "index_person_id": "person1743",
     "member_id": "MEMBER0045",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00303",
     "index_person_id": "person1563",
     "member_id": "MEMBER0046",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00303",
     "index_person_id": "person1563",
     "member_id": "MEMBER0047",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00411",
     "index_person_id": "person1940",
     "member_id": "MEMBER0053",
     "relation": "子女",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00677",
     "index_person_id": "person1507",
     "member_id": "MEMBER0056",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00375",
     "index_person_id": "person937",
     "member_id": "MEMBER0066",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00676",
     "index_person_id": "person1591",
     "member_id": "MEMBER0087",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00286",
     "index_person_id": "person1646",
     "member_id": "MEMBER0089",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00669",
     "index_person_id": "person210",
     "member_id": "MEMBER0090",
     "relation": "子女",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00491",
     "index_person_id": "person633",
     "member_id": "MEMBER0094",
     "relation": "配偶",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00398",
     "index_person_id": "person617",
     "member_id": "MEMBER0095",
     "relation": "配偶",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00525",
     "index_person_id": "person1090",
     "member_id": "MEMBER0097",
     "relation": "配偶",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00692",
     "index_person_id": "person219",
     "member_id": "MEMBER0099",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00350",
     "index_person_id": "person160",
     "member_id": "MEMBER0100",
     "relation": "子女",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00350",
     "index_person_id": "person160",
     "member_id": "MEMBER0101",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00077",
     "index_person_id": "person1222",
     "member_id": "MEMBER0102",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00439",
     "index_person_id": "person141",
     "member_id": "MEMBER0105",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00031",
     "index_person_id": "person15",
     "member_id": "MEMBER0109",
     "relation": "配偶",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00277",
     "index_person_id": "person1696",
     "member_id": "MEMBER0111",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00631",
     "index_person_id": "person1877",
     "member_id": "MEMBER0112",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00631",
     "index_person_id": "person1877",
     "member_id": "MEMBER0113",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00259",
     "index_person_id": "person1341",
     "member_id": "MEMBER0117",
     "relation": "子女",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00485",
     "index_person_id": "person824",
     "member_id": "MEMBER0118",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00391",
     "index_person_id": "person1760",
     "member_id": "MEMBER0119",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00313",
     "index_person_id": "person1868",
     "member_id": "MEMBER0121",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00313",
     "index_person_id": "person1868",
     "member_id": "MEMBER0122",
     "relation": "配偶",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00442",
     "index_person_id": "person1965",
     "member_id": "MEMBER0130",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00295",
     "index_person_id": "person927",
     "member_id": "MEMBER0136",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00053",
     "index_person_id": "person313",
     "member_id": "MEMBER0138",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00358",
     "index_person_id": "person318",
     "member_id": "MEMBER0139",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00542",
     "index_person_id": "person235",
     "member_id": "MEMBER0143",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00718",
     "index_person_id": "person1757",
     "member_id": "MEMBER0144",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00440",
     "index_person_id": "person694",
     "member_id": "MEMBER0146",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00365",
     "index_person_id": "person1954",
     "member_id": "MEMBER0151",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00509",
     "index_person_id": "person58",
     "member_id": "MEMBER0154",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00170",
     "index_person_id": "person304",
     "member_id": "MEMBER0156",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00685",
     "index_person_id": "person644",
     "member_id": "MEMBER0159",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00294",
     "index_person_id": "person1059",
     "member_id": "MEMBER0161",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00693",
     "index_person_id": "person1800",
     "member_id": "MEMBER0172",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00543",
     "index_person_id": "person402",
     "member_id": "MEMBER0175",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00312",
     "index_person_id": "person329",
     "member_id": "MEMBER0177",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00018",
     "index_person_id": "person1487",
     "member_id": "MEMBER0181",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00183",
     "index_person_id": "person1770",
     "member_id": "MEMBER0182",
     "relation": "配偶",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00183",
     "index_person_id": "person1770",
     "member_id": "MEMBER0183",
     "relation": "子女",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00107",
     "index_person_id": "person855",
     "member_id": "MEMBER0184",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00381",
     "index_person_id": "person726",
     "member_id": "MEMBER0192",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00334",
     "index_person_id": "person1008",
     "member_id": "MEMBER0195",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00679",
     "index_person_id": "person882",
     "member_id": "MEMBER0198",
     "relation": "子女",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00456",
     "index_person_id": "person1520",
     "member_id": "MEMBER0203",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00261",
     "index_person_id": "person695",
     "member_id": "MEMBER0204",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00208",
     "index_person_id": "person117",
     "member_id": "MEMBER0205",
     "relation": "子女",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00690",
     "index_person_id": "person23",
     "member_id": "MEMBER0206",
     "relation": "子女",
     "screen_status": "拒绝",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00690",
     "index_person_id": "person23",
     "member_id": "MEMBER0207",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    },
    {
     "family_id": "FAM00584",
     "index_person_id": "person935",
     "member_id": "MEMBER0209",
     "relation": "配偶",
     "screen_status": "未筛查",
     "family_risk": "中"
    },
    {
     "family_id": "FAM00441",
     "index_person_id": "person1077",
     "member_id": "MEMBER0210",
     "relation": "子女",
     "screen_status": "已预约",
     "family_risk": "低"
    }
   ],
   "count": 75
  },
  "household": {
   "source": "01_数据集/dim_family.csv 按 family_id 计数",
   "items": [
    {
     "label": "1 人户",
     "value": 50
    },
    {
     "label": "2 人户",
     "value": 80
    }
   ]
  },
  "member_age": {
   "source": "01_数据集/ods_s5_family.csv.MEMBER_AGE",
   "n": 210,
   "min": 1,
   "max": 100,
   "median": 40.0,
   "lt18": 25,
   "gt75": 42,
   "note": "家庭接触者不受纳排约束"
  }
 },
 "quality": {
  "kpis": [
   {
    "id": "gates",
    "label": "门禁校验",
    "value": "28 / 3 / 3",
    "unit": "项",
    "sub": "通过 / 已确认局限 / 未通过（共 34 项）",
    "source": "01_数据集/gate_results.csv",
    "note": ""
   },
   {
    "id": "issues",
    "label": "问题池",
    "value": 17,
    "unit": "条",
    "sub": "随数据集披露，不阻断入集",
    "source": "01_数据集/quality_report.md 第四节",
    "note": ""
   },
   {
    "id": "kappa",
    "label": "双标 κ",
    "value": 0.9085,
    "unit": "",
    "sub": "门槛 ≥ 0.85（G5 通过）",
    "source": "02_数据处理代码/hpcv_pipeline/reports/kappa_result.json",
    "note": ""
   },
   {
    "id": "agree",
    "label": "双标一致率",
    "value": "0.950",
    "unit": "",
    "sub": "n = 100/100",
    "source": "02_数据处理代码/hpcv_pipeline/reports/kappa_result.json",
    "note": ""
   },
   {
    "id": "arb",
    "label": "仲裁闭环",
    "value": "5/5",
    "unit": "例",
    "sub": "结论与规则预标一致 5/5，已回写 fact_label",
    "source": "02_数据处理代码/hpcv_pipeline/reports/kappa_result.json",
    "note": ""
   }
  ],
  "gates": {
   "source": "01_数据集/gate_results.csv",
   "items": [
    {
     "gate": "G0",
     "check": "八表齐全（S0–S5 + S4_ENDOSCOPY + S5家庭成员）",
     "status": "通过",
     "detail": "S0=2000 S1=2000 S2=2000 S3=718 S4=8798 S4_ENDOSCOPY=2298 S5=718 S5家庭成员=210",
     "supplementary": false
    },
    {
     "gate": "G0",
     "check": "人员全链覆盖",
     "status": "通过",
     "detail": "S1/S4_VISIT/S4_ENDOSCOPY/S5/家庭明细 人员均为 S0 子集（S2/S3 经键关联）",
     "supplementary": false
    },
    {
     "gate": "G0",
     "check": "关键键 1:1（S2↔S1、S4_ENDOSCOPY↔ENDOSCOPY_FLAG=1）",
     "status": "通过",
     "detail": "S1↔S2 各 2000；ENDOSCOPY_FLAG=1 2298 = S4_ENDOSCOPY 2298",
     "supplementary": false
    },
    {
     "gate": "G1",
     "check": "person_id 唯一",
     "status": "通过",
     "detail": "2000/2000",
     "supplementary": false
    },
    {
     "gate": "G1",
     "check": "visit_id 唯一",
     "status": "通过",
     "detail": "2000/2000",
     "supplementary": false
    },
    {
     "gate": "G1",
     "check": "referral_id 唯一",
     "status": "通过",
     "detail": "718/718",
     "supplementary": false
    },
    {
     "gate": "G1",
     "check": "endoscopy_id 唯一",
     "status": "通过",
     "detail": "2298/2298",
     "supplementary": false
    },
    {
     "gate": "G1",
     "check": "treat_id 唯一",
     "status": "通过",
     "detail": "395/395",
     "supplementary": false
    },
    {
     "gate": "G1",
     "check": "follow_id 唯一",
     "status": "通过",
     "detail": "718/718",
     "supplementary": false
    },
    {
     "gate": "G1",
     "check": "label_id 唯一",
     "status": "通过",
     "detail": "4298/4298",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "核心字段完整（键/方法/判读/结果时间/授权标志）",
     "status": "通过",
     "detail": "fact_screening_visit 核心列 0 缺失",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "C13 原始读数（DOB）完整",
     "status": "已确认局限",
     "detail": "1801/2000（199 例源未回传；医院确认 #6：RESULT 为设备判读直接回传、不依赖 DOB 重算，缺失不影响结果真实性，仅不可复核定量阈值）",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "内镜所见条件必填（flag=1 → finding）",
     "status": "通过",
     "detail": "0 例缺失（V2 2298 例全部有值；内容为检查名称，病灶级信息见问题池）",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "家庭成员结果条件必填（status=2 → result）",
     "status": "通过",
     "detail": "0 例缺失（V2.1 家庭明细 210 行：已检测 76 例结果配对 100%，旧版 718 行'本人'占位记录已作废）",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "家庭索引人全阳性（标准：索引人=首个阳性成员）",
     "status": "通过",
     "detail": "130/130 户索引人 C13 阳性（与标准定义一致，家庭密检入口可靠）",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "共同居住者 100% 建档（标准 L1 家庭密检链路）",
     "status": "通过",
     "detail": "共同居住 116/116 人全部建档；其中未检测 75 人（未筛查 38/已预约 22/拒绝 15），密检推送待落地见问题池",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "family_risk 派生域合法（高/中/低）",
     "status": "通过",
     "detail": "{'低': 155, '中': 38, '高': 17}（派生草案规则；relation 码表已获医院书面确认 2026-12-13：1=配偶/2=子女/3=父母）",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "到诊时间条件必填（status=3 → time）",
     "status": "通过",
     "detail": "0 例缺失",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "不确定须复检（灰区 [3.8,4.2) → RETEST_FLAG=1）",
     "status": "通过",
     "detail": "0 例未标记（不确定 14 例，V2 已落实标准口径）",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "治疗-复查链完整（stop_date vs 治疗人数）",
     "status": "已确认局限",
     "detail": "stop_date 填充 58 例 vs 治疗登记 395 例；医院确认 #3：TREATMENT_PLAN 为处方派生演示字段（395/395 全带取消医嘱标记），不用于疗效/转归分析，根除治疗认定以 S5 复查结果与完整处方为准（174 例复查均有 retest_date 支撑）——列为已确认局限，正式版剔除取消医嘱后重建",
     "supplementary": false
    },
    {
     "gate": "G2",
     "check": "复查结果与复查日期配对",
     "status": "通过",
     "detail": "0 例不配对（V2 复查 174 例全部有日期支撑）",
     "supplementary": false
    },
    {
     "gate": "G3",
     "check": "授权字段齐备率",
     "status": "已确认局限",
     "detail": "0/2000；医院确认 #5：本批为回顾性数据、无前瞻性知情流程，授权字段不可事后补录，按空值保留不做推断——列为已确认局限；fact_consent 以'待确认'落地，前瞻性队列在采集端补录（M1 授权台账 KMS/HSM 托管 HMAC）",
     "supplementary": false
    },
    {
     "gate": "G3",
     "check": "授权台账覆盖",
     "status": "通过",
     "detail": "fact_consent 2000/2000",
     "supplementary": false
    },
    {
     "gate": "G4",
     "check": "结果取值合法（1/2/3）",
     "status": "通过",
     "detail": "{'2': 1268, '1': 718, '3': 14}",
     "supplementary": false
    },
    {
     "gate": "G4",
     "check": "阳性必有严重程度",
     "status": "不通过",
     "detail": "阳性 718 例分级覆盖 672（QC 未通过 46 例无分级）",
     "supplementary": false
    },
    {
     "gate": "G4",
     "check": "判定阈值符合方法域",
     "status": "通过",
     "detail": "{('1', '4'): 2000}（全员 C13，cutoff=4.0 随方法自动带出；灰区 [3.8,4.2) 判不确定与标准一致）",
     "supplementary": false
    },
    {
     "gate": "G4",
     "check": "C13 结果/分级与 DOB 读数一致",
     "status": "通过",
     "detail": "结果-DOB 矛盾 0、分级区间矛盾 0（阴 ≤3.7 / 阳 ≥4.2；轻 [4.2,5.4] / 中 [5.5,6.9] / 重 ≥7.0）",
     "supplementary": false
    },
    {
     "gate": "G4",
     "check": "检测日不早于筛查日",
     "status": "通过",
     "detail": "0 例违规（日级可核验，DATE_PRECISION=day）",
     "supplementary": false
    },
    {
     "gate": "G4",
     "check": "试剂效期覆盖检测日",
     "status": "不通过",
     "detail": "reagent_expiry 填充 0/2000",
     "supplementary": false
    },
    {
     "gate": "G4",
     "check": "设备/试剂批号可溯",
     "status": "不通过",
     "detail": "device_id/reagent_lot 填充 0/2000",
     "supplementary": false
    },
    {
     "gate": "G5",
     "check": "感染状态标注全覆盖",
     "status": "通过",
     "detail": "2000/2000",
     "supplementary": false
    },
    {
     "gate": "G5",
     "check": "规则预标覆盖与 S3 裁定闭环",
     "status": "通过",
     "detail": "100% 有规则预标（LB1.0）；标注角色：终版 94（含医院仲裁 5）、课题组裁定 111（2026-12-13 裁定：S3=复查转阴、不以治疗记录为前提；6 例人工异议维持 S3，旧待裁定角色残留 0 条）、规则预标 1795；裁定依据见 reports/S3裁定证据核查.md（医院双要素标准在本导出内仅 2/139 可满足、医院 #10 否定治疗字段用于疗效分析、R-S2 要件与复查转阴矛盾）",
     "supplementary": false
    },
    {
     "gate": "G5",
     "check": "标注分布合理性",
     "status": "通过",
     "detail": "{'S1': 1268, 'S2': 579, 'S3': 139, 'S4': 14}",
     "supplementary": false
    },
    {
     "gate": "G5",
     "check": "双标一致性 κ（感染状态）",
     "status": "通过",
     "detail": "n=100/100 一致率 0.950 κ=0.9085（门槛 0.85，κ 只由两位标注人独立结果计算、仲裁不改变 κ）；分歧 5 例已仲裁 5 例（闭环率 100%，仲裁结论与规则预标一致 5 例）、已回写 fact_label 5/5；两处医院书面结论互核：工作簿仲裁列 5 例、回复件 5 例、重合 5 例",
     "supplementary": false
    },
    {
     "gate": "G5",
     "check": "补充：规则—LLM 双轨一致（星辰，不计入门禁）",
     "status": "通过",
     "detail": "n=100 双轨一致率 100.0%（独立复核轨，仅补充信号，不替代双人标注 κ）",
     "supplementary": true
    },
    {
     "gate": "G5",
     "check": "补充：LLM 复核轨方法学——单字段翻转对照（不计入门禁）",
     "status": "通过",
     "detail": "n=20 组翻转正确 20（跨灰区/转归/灰区翻转；置信度校准与采信门控见 reports/复核轨方法学报告.md）",
     "supplementary": true
    },
    {
     "gate": "G5",
     "check": "补充：规则—LLM 双轨一致（全量 2000 例，不计入门禁）",
     "status": "通过",
     "detail": "n=2000/2000 双轨一致率 99.95%，分歧 1 例进仲裁池（全量复核，独立补充信号）",
     "supplementary": true
    }
   ],
   "total": 34,
   "supplementary": 3,
   "by_level": [
    {
     "gate": "G0",
     "pass": 3,
     "limited": 0,
     "fail": 0
    },
    {
     "gate": "G1",
     "pass": 7,
     "limited": 0,
     "fail": 0
    },
    {
     "gate": "G2",
     "pass": 9,
     "limited": 2,
     "fail": 0
    },
    {
     "gate": "G3",
     "pass": 1,
     "limited": 1,
     "fail": 0
    },
    {
     "gate": "G4",
     "pass": 4,
     "limited": 0,
     "fail": 3
    },
    {
     "gate": "G5",
     "pass": 4,
     "limited": 0,
     "fail": 0
    }
   ]
  },
  "monthly_six": {
   "source": "03_处理流程方案书 7.2 月度质量看板六项指标；实际值来源见各项",
   "items": [
    {
     "key": "consent",
     "name": "授权齐备率",
     "target": "100%",
     "actual": "0%",
     "actual_value": 0.0,
     "status": "已确认局限",
     "source": "01_数据集/gate_results.csv G3 授权字段齐备率",
     "note": "回顾性数据无前瞻知情流程，授权字段不可补录（医院 #5）"
    },
    {
     "key": "unique",
     "name": "主索引唯一率",
     "target": "≥99.5%",
     "actual": "100.0%",
     "actual_value": 100.0,
     "status": "通过",
     "source": "01_数据集/dim_resident.csv.resident_id 去重 / 行数"
    },
    {
     "key": "return",
     "name": "结果回传率",
     "target": "—",
     "actual": "100.0%",
     "actual_value": 100.0,
     "status": "通过",
     "source": "01_数据集/fact_screening_visit.csv.result_time 非空占比",
     "note": "源 RETURN_TIME 全为导出日（问题池 #14），该比率不具区分度"
    },
    {
     "key": "core",
     "name": "关键字段完整率",
     "target": "≥99%",
     "actual": "100%",
     "actual_value": 100.0,
     "status": "通过",
     "source": "01_数据集/gate_results.csv G2 核心字段完整"
    },
    {
     "key": "gray",
     "name": "灰区复检闭环率",
     "target": "≥90%",
     "actual": "已标记复检 14/14，窗口未到",
     "actual_value": null,
     "status": "窗口未到",
     "source": "01_数据集/fact_screening_visit.csv.retest_flag（S4）",
     "note": "14 例复检结果 0 回传系窗口未到期，不折算比率"
    },
    {
     "key": "kappa",
     "name": "标注 Kappa",
     "target": "≥0.85",
     "actual": "0.9085",
     "actual_value": 0.9085,
     "status": "通过",
     "source": "02_数据处理代码/hpcv_pipeline/reports/kappa_result.json"
    }
   ]
  },
  "kappa": {
   "source": "02_数据处理代码/hpcv_pipeline/reports/kappa_result.json",
   "result": {
    "task": "感染状态双标（D6–D7）",
    "generated_at": "2026-12-13 23:37",
    "n_sample": 100,
    "n_filled": 100,
    "agree_rate": 0.95,
    "pe_rounded": 0.4535,
    "kappa": 0.9085,
    "threshold": 0.85,
    "pass": true,
    "n_disagree": 5,
    "disagree_file": "annotation/分歧清单.csv",
    "n_arbitrated": 5,
    "arbitrate_closed": true,
    "arbitrate_agree_prelabel": 5,
    "arbitrate_sources": "工作簿仲裁结论列（医院 2026-12-11 回传时已填）+ 仲裁结论_医院回复_20261213.csv（医院确认单_收尾批次_医院回复.docx）",
    "arbitrate_sources_consistent": true,
    "arbitrate_sources_detail": "工作簿仲裁列 5 例、回复件 5 例、重合 5 例",
    "n_objection": 6,
    "objection_file": "annotation/人工异议清单.csv",
    "objection_ruling": "2026-12-13 课题组裁定：维持预标 S3（异议不成立），依据 reports/S3裁定证据核查.md"
   },
   "strata": {
    "S1": 60,
    "S2": 28,
    "S3": 7,
    "S4": 5
   },
   "strata_source": "02_数据处理代码/hpcv_pipeline/config.py DOUBLE_ANNOT_SAMPLE",
   "disagreements": [
    {
     "seq": 59,
     "resident_id": "person1056",
     "pre": "S1",
     "a": "S1",
     "b": "S4",
     "arbitration": "S1",
     "agree_pre": "一致"
    },
    {
     "seq": 61,
     "resident_id": "person806",
     "pre": "S1",
     "a": "S1",
     "b": "S4",
     "arbitration": "S1",
     "agree_pre": "一致"
    },
    {
     "seq": 74,
     "resident_id": "person1158",
     "pre": "S1",
     "a": "S1",
     "b": "S4",
     "arbitration": "S1",
     "agree_pre": "一致"
    },
    {
     "seq": 92,
     "resident_id": "person977",
     "pre": "S2",
     "a": "S2",
     "b": "S3",
     "arbitration": "S2",
     "agree_pre": "一致"
    },
    {
     "seq": 98,
     "resident_id": "person1345",
     "pre": "S1",
     "a": "S4",
     "b": "S1",
     "arbitration": "S1",
     "agree_pre": "一致"
    }
   ],
   "disagreement_source": "02_数据处理代码/hpcv_pipeline/annotation/分歧清单.csv",
   "objections": {
    "n": 6,
    "ruling": "2026-12-13 课题组裁定：维持预标 S3（异议不成立），依据 reports/S3裁定证据核查.md"
   }
  },
  "roles": {
   "source": "01_数据集/fact_label.csv.label_role",
   "infection": [
    {
     "label": "规则预标",
     "value": 1795
    },
    {
     "label": "课题组裁定",
     "value": 111
    },
    {
     "label": "终版",
     "value": 94
    }
   ],
   "endoscopy": [
    {
     "label": "A类人工待判",
     "value": 1201
    },
    {
     "label": "不适用-肠镜",
     "value": 1097
    }
   ]
  },
  "s3_ruling": {
   "date": "2026-12-13",
   "rule": "S3 = 初筛 C13 阳性 + ≥28 天复查转阴，不以治疗记录为前提",
   "evidence": [
    "139 例 S3 中仅 2 例在导出内存在有效（未取消）处方明细——医院 #3 双要素标准对 137/139 不可满足",
    "111 例无任何 DRUG_JSON 处方明细；28 例'有治疗记录'者 26 例处方全为取消医嘱",
    "医院 #10 书面否定 TREATMENT_PLAN 用于疗效/转归分析；R-S2 要件（最新有效 UBT 阳性）与复查转阴矛盾",
    "6 例双标人工异议裁定不成立，维持 S3"
   ],
   "residual": "初筛假阳性（从未感染）无法从导出内排除；与'已根除'当前均阴性、处置一致，随数据集披露",
   "switch": "全量建设阶段若医院补齐完整处方，config.S3_REQUIRE_TREATMENT=True 可切换重跑",
   "source": "02_数据处理代码/hpcv_pipeline/reports/S3裁定证据核查.md"
  },
  "llm_track": {
   "source": "gate_results.csv 补充行 + facts.json.llm_track",
   "not_in_gate": true,
   "vendor": "电信星辰",
   "first_round_agree_pct": {
    "value": 90.0,
    "text": "V2 首轮 90%（10 例证据歧义）",
    "source": "交付清单.md"
   },
   "second_round": {
    "n": 100,
    "agree": 100,
    "text": "澄清手册后二轮 100/100",
    "source": "交付清单.md"
   },
   "ece": {
    "value": 0.003,
    "text": "期望校准误差 ECE ≈ 0.003",
    "source": "02_数据处理代码/hpcv_pipeline/reports/复核轨方法学报告.md"
   },
   "auto_accept_pct": {
    "value": 100.0,
    "text": "本轮自动采信率：100.0%",
    "source": "02_数据处理代码/hpcv_pipeline/reports/复核轨方法学报告.md"
   },
   "confidence_gate": {
    "value": 80,
    "text": "LLM confidence ≥ 80 且与规则预标一致 → 自动采信",
    "source": "02_数据处理代码/hpcv_pipeline/config.py"
   },
   "full": {
    "n_agree": 1999,
    "n": 2000,
    "agree_pct": 99.95,
    "to_pool": 1,
    "source": "01_数据集/gate_results.csv 补充行"
   },
   "flip": {
    "n": 20,
    "correct": 20,
    "source": "01_数据集/gate_results.csv 补充行"
   }
  },
  "issue_pool": {
   "source": "01_数据集/quality_report.md 第四节",
   "items": [
    {
     "no": 1,
     "text": "C13 DOB 缺失 199 例仍有判定结果（46 阳/152 阴/1 不确定），管线不重算、以医院结果为准——医院书面确认（V2新增10项 #6），列为已确认局限",
     "category": "缺项",
     "status": "医院已确认（已确认局限）",
     "ref": "V2 新增十项 #6"
    },
    {
     "no": 2,
     "text": "内镜病灶级信息缺：ENDO_DIAGNOSIS 为检查名称（无痛胃镜等 14 种），LESION_SITE/SIZE_MM、IMAGE_QUALITY、AI_SCORE 全空（医院 #9：本批报告未结构化、AI 未启用，为三期影像模型预留），E1–E5 分级：检查名称含'胃'的 1,201 例转 A 类人工待判，含'肠'的 1,097 条肠镜记录不适用胃萎缩分级（标'不适用-肠镜'；其中 6 人仅有肠镜、无胃镜记录）；医院 2026-12-13 确认判读范围无误、6 人确无胃镜记录，原始内镜报告调阅答复'暂无法提供'——A 类判读暂不能启动，判读科室/人力与启动时间未填",
     "category": "缺项",
     "status": "待办：A 类判读待启动",
     "ref": "医院 #9 / 收尾批次②"
    },
    {
     "no": 3,
     "text": "治疗字段为处方派生演示字段（医院 #3 书面确认）：395/395 全带 source_cancel_flag=1、171 例 C13 阴性者被编码治疗；样例版保留披露（config.TREATMENT_CANCEL_EXCLUDE=False），正式版须剔除",
     "category": "无效",
     "status": "医院已确认（演示字段）",
     "ref": "医院 #3"
    },
    {
     "no": 4,
     "text": "V2 未导出授权字段（CONSENT_STATUS/CONSENT_FLAGS 全空），医院书面确认不可补录（V2新增10项 #5）；fact_consent 以'待确认'落地，M1 授权台账（KMS/HSM 托管 HMAC）待实施",
     "category": "未授权",
     "status": "医院已确认（不可补录）",
     "ref": "V2 新增十项 #5"
    },
    {
     "no": 5,
     "text": "阳性 718 例中 46 例 QC_FLAG=0 未通过无分级（推流级别 4'质控未通过-建议复核'），分级覆盖 672/718",
     "category": "无效",
     "status": "待办：QC 未通过 46 例",
     "ref": ""
    },
    {
     "no": 6,
     "text": "REAGENT_EXPIRY 全空，试剂效期不可核验（匿名化局限，降级为披露项）",
     "category": "缺项",
     "status": "已确认局限（匿名化）",
     "ref": "门禁 G4 未通过"
    },
    {
     "no": 7,
     "text": "DEVICE_ID/REAGENT_LOT 全空（V2 较 V1 的 ANON 进一步省略），设备与试剂溯源不可核验",
     "category": "缺项",
     "status": "已确认局限（匿名化）",
     "ref": "门禁 G4 未通过"
    },
    {
     "no": 8,
     "text": "治疗字段为处方派生演示字段（医院 #3 书面确认）：395/395 全带 source_cancel_flag=1（取消医嘱）、171 例 C13 阴性者编码了 HP 治疗方案；不用于疗效/转归分析，正式版须剔除（config.TREATMENT_CANCEL_EXCLUDE 可切换）",
     "category": "无效",
     "status": "与第 3 条重复记载",
     "ref": "医院 #3"
    },
    {
     "no": 9,
     "text": "家庭明细覆盖 130/718 阳性者（18.1%）：其余 588 户仅有随访任务、无家庭成员明细，随医院后续导出扩展；relation 码表已获医院书面确认（2026-12-13：1=配偶/2=子女/3=父母，与原按年龄分布的推断一致）；cohabit 未知 18 例；family_risk 为派生草案（高17/中38/低155，规则待全量建设阶段确认；不在 M1 五项内）",
     "category": "已确认事项",
     "status": "待扩展：家庭明细 18.1%",
     "ref": "收尾批次⑤"
    },
    {
     "no": 10,
     "text": "共同居住者 116 人中 75 人未检测（未筛查 38/已预约 22/拒绝 15）——标准 L1'共同居住者 100% 建档并推送筛查建议'的建档已达成，筛查推送待落地",
     "category": "已确认事项",
     "status": "待办：密检推送待落地",
     "ref": "标准 L1"
    },
    {
     "no": 11,
     "text": "CA（胃癌）29 例全部 C13 阴性：医院消化科/病理科复核确认临床成立（含既往胃癌术后、限时活检已根除、肿瘤相关黏膜改变等非现症感染），不改数据；CA 与 C13 现症结论不必然一致，须结合治疗史解读（医院 #2）",
     "category": "已确认事项",
     "status": "医院已确认（复核临床成立）",
     "ref": "医院 #2"
    },
    {
     "no": 12,
     "text": "PATH_DX 码表已由医院提供（V2.1）：DYS=异型增生/上皮内瘤变、INF=慢性炎症、CA=癌/可疑癌、ATR=萎缩，院内简化分类、非 ICD-10/O，正式数据字典将在下一版补 ICD 映射（医院 #1）",
     "category": "已确认事项",
     "status": "医院已确认（码表已提供）",
     "ref": "医院 #1"
    },
    {
     "no": 13,
     "text": "血清删失 '<5'×59、'>100'×16 按检验科 SOP 直接判阴/阳（医院 #10 确认），不进医学灰区（灰区仅适用 C13 DOB [3.8,4.2)）；血清抗体仅辅助参考，不用于现症感染确诊；实际界值 = 15 AU/mL（阴性 < 15、阳性 ≥ 15）已获医院书面确认（2026-12-13），字典 cutoff 4 下一版更正",
     "category": "已确认事项",
     "status": "医院已确认（界值 15 AU/mL）",
     "ref": "医院 #10 / 收尾批次④"
    },
    {
     "no": 14,
     "text": "NOTIFY_TIME/NOTIFY_CHANNEL、DEPT_CODE 全空（718 例推流的通知与分诊信息未导出）；RETURN_TIME 全为导出日 2026-12-09",
     "category": "缺项",
     "status": "未导出",
     "ref": ""
    },
    {
     "no": 15,
     "text": "排除 121 人（年龄外 <18 或 >75）保留 S1–S5 全链数据：有效人份 1879（纳排口径，医院 #4 书面确认），全量参考 2000（双口径披露）",
     "category": "口径说明",
     "status": "医院已确认（双口径）",
     "ref": "医院 #4"
    },
    {
     "no": 16,
     "text": "MED_PPI_DAYS 86 例全部=1（医院 2026-12-13 确认为真实用药天数记录，非编码默认值）；FASTING_HOURS 全空；HX_FAMILY_GC、HX_ERADICATION 全空；家庭成员中 25 名 <18 岁、42 名 >75 岁（家庭接触者不受纳排约束，分析时注意）",
     "category": "已确认事项",
     "status": "医院已确认（真实记录）",
     "ref": "收尾批次⑤"
    },
    {
     "no": 17,
     "text": "S3 判定口径（2026-12-13 课题组自主裁定，不再提请医院）：S3 = 初筛 C13 阳性 + ≥28 天复查转阴，不以治疗记录为前提（S3=139 例不变）。依据：①医院 #3 双要素标准（复查结果 + 完整处方）在本导出内仅 2/139 可满足——139 例 S3 的 DRUG_JSON 处方明细中仅 2 例有未取消处方、28 例\"有治疗记录\"者 26 例全为取消医嘱、111 例连处方明细都没有；②医院 #10 书面否定 TREATMENT_PLAN 用于疗效/转归分析，判 S2 所依字段被医院自己否定；③R-S2 要求\"最新有效 UBT 阳性\"，复查转阴者无一满足 S2 字面要件；④共识仅证相容：28–304 天、中位 63 天，全部 ≥28 天复查窗（其中 9 例 >6 个月）。6 例双标人工异议裁定不成立（维持 S3）。残留局限：初筛假阳性（从未感染）无法从导出内排除，与\"已根除\"当前均阴性、处置一致，随数据集披露；全量建设阶段若医院补齐完整处方可切 S3_REQUIRE_TREATMENT 重跑（当前 False）。逐例证据见 reports/S3裁定证据核查.md",
     "category": "标注分歧",
     "status": "课题组已裁定",
     "ref": "reports/S3裁定证据核查.md"
    }
   ],
   "by_category": [
    {
     "category": "缺项",
     "count": 5,
     "items": [
      1,
      2,
      6,
      7,
      14
     ]
    },
    {
     "category": "无效",
     "count": 3,
     "items": [
      3,
      5,
      8
     ]
    },
    {
     "category": "未授权",
     "count": 1,
     "items": [
      4
     ]
    },
    {
     "category": "已确认事项",
     "count": 6,
     "items": [
      9,
      10,
      11,
      12,
      13,
      16
     ]
    },
    {
     "category": "口径说明",
     "count": 1,
     "items": [
      15
     ]
    },
    {
     "category": "标注分歧",
     "count": 1,
     "items": [
      17
     ]
    }
   ]
  },
  "hospital_closure": {
   "source": "01_数据集/quality_report.md 第六节",
   "items": [
    {
     "name": "旧六项确认（12/08）",
     "done": 6,
     "total": 6,
     "date": "2026-12-08",
     "source": "01_数据集/quality_report.md"
    },
    {
     "name": "V2 新十项书面答复",
     "done": 10,
     "total": 10,
     "date": "2026-12-11",
     "source": "01_数据集/quality_report.md"
    },
    {
     "name": "M1 五项口径裁决书面冻结",
     "done": 5,
     "total": 5,
     "date": "2026-12-11",
     "source": "01_数据集/quality_report.md"
    },
    {
     "name": "收尾批次书面回复",
     "done": 5,
     "total": 5,
     "date": "2026-12-13",
     "source": "01_数据集/quality_report.md"
    }
   ],
   "pending": [
    "仲裁人签字/日期（回复件签字栏为空）",
    "内镜判读人力与启动时间、E2–E4 双读安排（原始报告暂无法调阅）",
    "五项工程事项（D2/C3/C4/A2/产能）责任对接"
   ]
  },
  "consent": {
   "source": "01_数据集/fact_consent.csv.auth_type",
   "rows": 2000,
   "status": {
    "待确认（V2 未导出授权字段：CONSENT_STATUS/CONSENT_FLAGS 全空，M1 fact_consent 落地）": 2000
   }
  },
  "discrepancies": {
   "source": "build/build_dashboard_data.py 对账结果；大屏按数据显示",
   "items": [
    {
     "id": "D1",
     "severity": "高",
     "topic": "CA 病例的 C13 状态",
     "report": "CA 29 例全 C13 阴性，经医院 #2 复核临床成立（交付清单；数据说明书第五节 7；质量报告问题池 #11）",
     "data": "fact_endoscopy.cancer_flag='是' 共 29 行 / 16 人：C13 阳性 12 行、阴性 16 行、灰区 1 行（fact_screening_visit.test_judge 与 ads.latest_judge 两处一致）",
     "impact": "V2 新十项 #2'CA 全阴临床成立'的前提与数据不符；问题池 #11'须结合治疗史解读'的结论需重估",
     "action": "课题组核实：重跑统计并更正说明书 / 质量报告 / 医院确认单对应条目，或确认医院复核所依据的口径"
    },
    {
     "id": "D2",
     "severity": "中",
     "topic": "ads.cancer_flag 人数",
     "report": "CA 14 人（PATH_DX=CA，29 行）（数据说明书第三节）",
     "data": "fact_endoscopy 中 cancer_flag='是' 涉及 16 人（均为有效人份）；ads.cancer_flag='是' 仅 14 人，person1192、person523 未在 ads 标记",
     "impact": "一人一档宽表的癌症标志少标 2 人",
     "action": "核查 run_pipeline 中 ads.cancer_flag 的派生逻辑"
    },
    {
     "id": "D3",
     "severity": "中",
     "topic": "治疗登记取消医嘱的范围",
     "report": "395/395 全带取消医嘱标记（source_cancel_flag=1）（数据说明书第六节；config.py 注释）",
     "data": "395 条均带标记字段；含取消医嘱 367 条（仅取消 352、混合 15）；仅含未取消医嘱 28 条（S1 14 / S2 12 / S3 2）。S3 组'28 例中 26 例全为取消医嘱、2 例有有效处方'与数据一致",
     "impact": "TREATMENT_CANCEL_EXCLUDE 正式版剔除逻辑的适用范围需按'含取消医嘱的记录'而非'全部记录'表述",
     "action": "更正措辞为'395 条均带取消医嘱标记字段，其中 367 条含取消医嘱'"
    },
    {
     "id": "D4",
     "severity": "低",
     "topic": "'171 例 C13 阴性者被编码治疗'",
     "report": "171 例 C13 阴性者被编码治疗（数据说明书第六节；问题池 #3）",
     "data": "171 = C13 阴性 166 人 + 灰区 5 人",
     "impact": "无实质影响，措辞应为'C13 非阳性者'",
     "action": "更正措辞"
    },
    {
     "id": "D5",
     "severity": "低",
     "topic": "问题池重复条目",
     "report": "质量报告第四节 #3 与 #8 记载同一事项（治疗字段为演示字段）",
     "data": "两条正文实质相同",
     "impact": "问题池 17 条中有 1 条重复",
     "action": "合并或在 #8 注明'同 #3'"
    }
   ]
  }
 },
 "model_route": {
  "auc": {
   "source": "02_数据处理代码/hpcv_pipeline/reports/model_report_real.md 实验结果表",
   "items": [
    {
     "model": "逻辑回归",
     "exp": "A",
     "features": "年龄、性别、症状、C13 DOB 检测值",
     "auc": 0.997,
     "std": 0.001
    },
    {
     "model": "梯度提升树",
     "exp": "A",
     "features": "同上",
     "auc": 0.997,
     "std": 0.001
    },
    {
     "model": "逻辑回归",
     "exp": "B",
     "features": "仅筛查前信息（症状/风险评分，不含检测值）",
     "auc": 0.588,
     "std": 0.026
    },
    {
     "model": "梯度提升树",
     "exp": "B",
     "features": "同上",
     "auc": 0.587,
     "std": 0.023
    }
   ],
   "n": 1847,
   "task": "感染状态二分类（S2 vs S1），分层五折交叉验证"
  },
  "features": {
   "source": "02_数据处理代码/hpcv_pipeline/reports/model_report_real.md 特征贡献表（实验 B）",
   "items": [
    {
     "feature": "risk_score",
     "lr_coef": 0.686,
     "gbt_importance": 0.396
    },
    {
     "feature": "risk_level",
     "lr_coef": -0.352,
     "gbt_importance": 0.019
    },
    {
     "feature": "age_num",
     "lr_coef": -0.167,
     "gbt_importance": 0.413
    },
    {
     "feature": "symptom_score",
     "lr_coef": -0.103,
     "gbt_importance": 0.084
    },
    {
     "feature": "gender",
     "lr_coef": -0.098,
     "gbt_importance": 0.033
    },
    {
     "feature": "alarm_flag",
     "lr_coef": -0.023,
     "gbt_importance": 0.055
    }
   ]
  },
  "split": {
   "source": "01_数据集/ads_hpcv_gv10.csv.split_group",
   "items": [
    {
     "key": "train",
     "value": 1400
    },
    {
     "key": "val",
     "value": 300
    },
    {
     "key": "test",
     "value": 300
    }
   ],
   "seed": 42,
   "ratio": [
    0.7,
    0.15,
    0.15
   ]
  },
  "conclusion": {
   "text": "症状分诊不能替代检测、普筛不可省略",
   "sub": "仅凭症状/风险评分的模型 AUC 0.588，仅略高于随机；临床使用前需医院侧前瞻验证",
   "source": "02_数据处理代码/hpcv_pipeline/reports/model_report_real.md"
  },
  "acceptance": {
   "source": "03_处理流程方案书 表 4；现状值取自本数据集",
   "items": [
    {
     "category": "规模",
     "indicator": "有效入集人份",
     "target": "10 万人份",
     "actual": "样例 2000（有效 1879）",
     "status": "样例阶段"
    },
    {
     "category": "结构",
     "indicator": "七表字段齐备率",
     "target": "100%",
     "actual": "100%（check_schema PASS，193 字段 / 12 表）",
     "status": "达标"
    },
    {
     "category": "唯一性",
     "indicator": "主索引唯一率",
     "target": "≥ 99.5%",
     "actual": "100.0%",
     "status": "达标"
    },
    {
     "category": "完整性",
     "indicator": "核心字段完整率 / 一般字段",
     "target": "≥ 99% / ≥ 95%",
     "actual": "100%（核心列 0 缺失）",
     "status": "达标"
    },
    {
     "category": "合规",
     "indicator": "四项授权齐备率（入集记录）",
     "target": "100%",
     "actual": "0%（已确认局限，医院 #5）",
     "status": "已确认局限"
    },
    {
     "category": "质量",
     "indicator": "灰区复检闭环率",
     "target": "≥ 90%",
     "actual": "已标记复检 14/14，窗口未到",
     "status": "窗口未到"
    },
    {
     "category": "标注",
     "indicator": "双人一致率 / Kappa（感染状态 A 类）",
     "target": "≥ 95% / ≥ 0.85（M1 冻结）",
     "actual": "95.0% / 0.9085",
     "status": "达标"
    },
    {
     "category": "标注",
     "indicator": "仲裁闭环率",
     "target": "100%",
     "actual": "5/5（100%）",
     "status": "达标"
    },
    {
     "category": "进度",
     "indicator": "GV1.0 发布",
     "target": "第 12 个月",
     "actual": "样例版 GV1.0-S2000V2.1 已交付；全量建设按十二个月里程碑推进",
     "status": "进行中"
    }
   ]
  },
  "plan_10d": {
   "source": "03_处理流程方案书 表 15；状态按构建日期推算",
   "today": "2026-12-14",
   "items": [
    {
     "phase": "项目需求整理",
     "time": "D1–D2（12/9–12/10）",
     "work": "解读医院数据字典与 V1 样例数据；确认六项口径；S0–S6 → 十二表字段映射",
     "deliver": "需求口径确认单；字段映射表",
     "status": "已完成"
    },
    {
     "phase": "研发测试总结",
     "time": "D3–D9（12/11–12/17）",
     "work": "数据处理代码开发；数据集加工与门禁测试；处理流程方案书；成果总结",
     "deliver": "代码可一键复现；门禁全通过；方案书成稿",
     "status": "进行中"
    },
    {
     "phase": "汇报",
     "time": "D10（12/18）",
     "work": "课题汇报（≤15 分钟）+ 成果提交",
     "deliver": "数据集 + 数据处理代码 + 处理流程方案书",
     "status": "未开始"
    }
   ]
  },
  "milestones": {
   "source": "03_处理流程方案书 表 16",
   "items": [
    {
     "phase": "标准冻结",
     "time": "M1 至 M2",
     "deliver": "字段字典 V1.0、标注手册 V1.0、门禁规则 V1.0",
     "criteria": "医院质控中心与数据集团队会签",
     "status": "未开始"
    },
    {
     "phase": "试点试跑",
     "time": "M3 至 M6",
     "deliver": "首个社区全流程试跑；试标 1,000 份；预标覆盖率评估",
     "criteria": "预标覆盖率 ≥ 80%，试标 Kappa ≥ 0.9",
     "status": "未开始"
    },
    {
     "phase": "批量加工",
     "time": "M7 至 M10",
     "deliver": "五源批量归集；全量标注；月度门禁报告",
     "criteria": "六门逐批通过，问题池闭环 ≥ 95%",
     "status": "未开始"
    },
    {
     "phase": "封装评估",
     "time": "M11",
     "deliver": "GV1.0 封装；质量评估报告；发布评审",
     "criteria": "发布包五件套齐备",
     "status": "未开始"
    },
    {
     "phase": "正式发布",
     "time": "M12",
     "deliver": "GV1.0 发布，供给数据集团队",
     "criteria": "发布评审通过",
     "status": "未开始"
    }
   ]
  },
  "deliverables": [
   {
    "no": "①",
    "name": "数据集",
    "path": "01_数据集/",
    "note": "V1.3 十二业务表 + ODS 贴源八表（20 个 CSV）+ 说明书 / 质量报告 / 门禁结果",
    "source": "交付清单.md"
   },
   {
    "no": "②",
    "name": "数据处理代码",
    "path": "02_数据处理代码/",
    "note": "hpcv_pipeline 管线与工具脚本 + 42 项单元测试 + annotation / reports",
    "source": "交付清单.md"
   },
   {
    "no": "③",
    "name": "处理流程方案书",
    "path": "03_处理流程方案书/",
    "note": "建设方案 docx + PDF（26 页）",
    "source": "交付清单.md"
   },
   {
    "no": "④",
    "name": "可视化大屏",
    "path": "04_可视化大屏/",
    "note": "本大屏（SPEC + 数据聚合层 + 页面）",
    "source": "04_可视化大屏/docs/HPCV大屏_SPEC_v0.2.md"
   }
  ]
 }
};
