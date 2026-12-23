# -*- coding: utf-8 -*-
"""本体 schema 锁：校验/更新 data/ontology/schema.lock.json（Spec §3.2）。

用法（在 backend 目录，项目 venv）：
    python scripts/ontology_lock.py --check   # CI 门禁：不一致退出码 1
    python scripts/ontology_lock.py --write   # 开发辅助：按流程更新锁文件

--write 的流程约束（Spec §3.2.5）：仅当指纹相对锁文件发生变化，且
SCHEMA_VERSION 相对锁文件版本发生变化、SCHEMA_CHANGELOG 末尾存在与当前版本
对应的条目时才允许写入——防止"改了定义不升版本/不记变更"的静默漂移。
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.ontology.schema import SCHEMA_CHANGELOG, SCHEMA_VERSION, schema_fingerprint

LOCK_PATH = Path(__file__).resolve().parents[2] / "data" / "ontology" / "schema.lock.json"


def _load_lock() -> dict:
    if not LOCK_PATH.exists():
        raise SystemExit(f"锁文件不存在：{LOCK_PATH}（首次可用 --write 生成）")
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def cmd_check() -> int:
    lock = _load_lock()
    problems = []
    if lock.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"版本不一致：锁 {lock.get('schema_version')!r} vs 当前 {SCHEMA_VERSION!r}")
    current_fp = schema_fingerprint()
    if lock.get("fingerprint") != current_fp:
        problems.append(f"指纹不一致：锁 {lock.get('fingerprint')} vs 当前 {current_fp}")
    if problems:
        print("schema 锁校验失败：")
        for p in problems:
            print(f"  - {p}")
        print("处理：按流程升 SCHEMA_VERSION + SCHEMA_CHANGELOG 条目后再 --write")
        return 1
    print(f"schema 锁校验通过：v{SCHEMA_VERSION} {lock['fingerprint']}")
    return 0


def cmd_write() -> int:
    current_fp = schema_fingerprint()
    if LOCK_PATH.exists():
        lock = _load_lock()
        if lock.get("fingerprint") == current_fp and lock.get("schema_version") == SCHEMA_VERSION:
            print("锁文件已与当前定义一致，无需更新")
            return 0
        if lock.get("schema_version") == SCHEMA_VERSION:
            print("拒绝写入：指纹变化但 SCHEMA_VERSION 未变——"
                  "定义变更必须升版本并在 SCHEMA_CHANGELOG 记录（Spec §3.2.5）")
            return 1
        if not SCHEMA_CHANGELOG or SCHEMA_CHANGELOG[-1][0] != SCHEMA_VERSION:
            print("拒绝写入：SCHEMA_CHANGELOG 末尾缺少当前版本条目——"
                  "请先在 SCHEMA_CHANGELOG 追加变更说明")
            return 1
    payload = {
        "schema_version": SCHEMA_VERSION,
        "fingerprint": current_fp,
        "updated_at": date.today().isoformat(),
    }
    LOCK_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"锁文件已更新：{LOCK_PATH}")
    print(f"  schema_version={SCHEMA_VERSION}")
    print(f"  fingerprint={current_fp}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="本体 schema 锁校验/更新")
    parser.add_argument("--check", action="store_true", help="校验锁文件与当前定义一致（CI 门禁）")
    parser.add_argument("--write", action="store_true", help="按流程更新锁文件（开发辅助）")
    args = parser.parse_args()
    if args.check and args.write:
        parser.error("--check 与 --write 不可同时使用")
    if not args.check and not args.write:
        parser.error("必须指定 --check 或 --write")
    sys.exit(cmd_check() if args.check else cmd_write())


if __name__ == "__main__":
    main()
