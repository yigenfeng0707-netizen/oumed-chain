"""S3 迁移收口场景验证：新库 / 古董库收编 / 二次幂等（每场景独立子进程）。

用法：python scripts/verify_s3_migration.py
每场景输出一行结论，任一失败退出码 1。
"""
import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, inspect, text

USER_COLS = {"department", "title", "license_no"}


def cols(db):
    insp = inspect(create_engine(f"sqlite:///{db}"))
    users = {c["name"] for c in insp.get_columns("users")} if insp.has_table("users") else set()
    return users, insp.has_table("alembic_version")


def scenario(kind: str, db: str) -> bool:
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db}"

    if kind == "legacy":
        # 古董库模拟：按当前 models 全量结构建 users，再剔除「后来新增」的列
        # （真实古董库 = 某个历史时点的 create_all 产物，非空列都在，缺的只是
        # 之后新增的可空列——故意造缺 age 的稀疏表不是真实场景）
        from app.models import Base

        late = {"department", "title", "license_no", "storage_uri"}
        users_tbl = Base.metadata.tables["users"]
        kept = [c for c in users_tbl.columns if c.name not in late]
        cols_sql = ", ".join(
            f'"{c.name}" {c.type.compile()}'
            + ("" if c.nullable else " NOT NULL")
            for c in kept
        ) + ', PRIMARY KEY ("id")'
        eng = create_engine(f"sqlite:///{db}")
        with eng.begin() as c:
            c.execute(text(f'CREATE TABLE "users" ({cols_sql})'))
            c.execute(text(
                "INSERT INTO users (id, name, age, gender, city, insurance_type, employee_status, role) "
                "VALUES (1, '古董用户', 60, '女', '温州', '居民医保', '退休', 'member')"
            ))
        eng.dispose()

    async def run_init():
        from app.database import init_db

        await init_db()

    asyncio.run(run_init())
    if kind == "legacy":
        asyncio.run(run_init())  # 二次幂等

    users, has_av = cols(db)
    ok = USER_COLS <= users and has_av
    print(f"{'PASS' if ok else 'FAIL'} 场景{kind}: users 三列={USER_COLS <= users} alembic_version={has_av}")
    return ok


def main() -> int:
    tmp = tempfile.mkdtemp()
    results = []
    for kind in ("fresh", "legacy"):
        # 每场景独立子进程：app.database 的引擎在导入时绑定连接串，
        # 进程内切换 env 不会生效（生产为单库单进程，无此问题）
        r = subprocess.run(
            [sys.executable, __file__, kind, os.path.join(tmp, f"{kind}.db")],
            capture_output=True, text=True, timeout=300,
        )
        print(r.stdout.strip())
        if r.returncode != 0:
            print(r.stderr[-800:])
        results.append(r.returncode == 0 and "PASS" in r.stdout)
    print("=" * 40)
    print("S3 迁移收口场景验证:", "全部通过" if all(results) else "存在失败")
    return 0 if all(results) else 1


if __name__ == "__main__":
    if len(sys.argv) == 3:
        sys.exit(0 if scenario(sys.argv[1], sys.argv[2]) else 1)
    sys.exit(main())
