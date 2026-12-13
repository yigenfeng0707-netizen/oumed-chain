# -*- coding: utf-8 -*-
"""种子账号：管理员 + 医生 + 测试账号（幂等，可重复执行）。

- admin@oumed.cn   / Oumed@2026  （hospital_admin，可进 /admin 治理台）
- doctor@oumed.cn  / Doctor@2026 （doctor，挂第一所医院，呼吸与危重症医学科）
- test@oumed.cn    / Test@2026   （member，普通患者账号）
- demo@oumed.cn    / Demo@2026   （member，演示账号）

生产/全量环境通过环境变量覆盖密码（SEED_ADMIN_PASSWORD / SEED_DOCTOR_PASSWORD /
SEED_TEST_PASSWORD），演示环境用默认值。账号邮箱为确定性加密存储（等保三级）。
演示模式注册邀请码见 app.routers.auth（OUMED-DOCTOR-2026 / OUMED-ADMIN-2026）。
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select

from app.database import async_session
from app.models import Hospital, User
from app.auth import hash_password

ADMIN_EMAIL = "admin@oumed.cn"
DOCTOR_EMAIL = "doctor@oumed.cn"
TEST_EMAIL = "test@oumed.cn"
DEMO_EMAIL = "demo@oumed.cn"
ADMIN_PASSWORD = os.environ.get("SEED_ADMIN_PASSWORD", "Oumed@2026")
DOCTOR_PASSWORD = os.environ.get("SEED_DOCTOR_PASSWORD", "Doctor@2026")
TEST_PASSWORD = os.environ.get("SEED_TEST_PASSWORD", "Test@2026")
DEMO_PASSWORD = os.environ.get("SEED_DEMO_PASSWORD", "Demo@2026")

SEED_HOSPITAL_NAME = "温州医科大学附属第一医院"
SEED_HOSPITAL_CODE = "wz-fy1"


async def ensure_hospital(db) -> int:
    """确保种子医院存在，返回 hospital_id（医生账号的租户归属）。"""
    existing = (await db.execute(
        select(Hospital).where(Hospital.code == SEED_HOSPITAL_CODE))).scalar_one_or_none()
    if existing is not None:
        return existing.id
    hospital = Hospital(name=SEED_HOSPITAL_NAME, code=SEED_HOSPITAL_CODE)
    db.add(hospital)
    await db.flush()
    await db.commit()  # 独立提交：医院记录不因后续账号 upsert 失败而一并回滚
    print(f"医院种子已创建: {SEED_HOSPITAL_NAME} (id={hospital.id})")
    return hospital.id


async def upsert_user(db, email: str, password: str, name: str, role: str,
                      **extra) -> str:
    """按邮箱 upsert：存在则确保角色正确，不存在则创建。返回动作。"""
    existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is None:
        db.add(User(
            name=name, age=0, gender="未填写", city="温州",
            insurance_type="未参保", employee_status="未填写",
            email=email, password_hash=hash_password(password), role=role,
            **extra,
        ))
        await db.commit()
        return "created"
    if existing.role != role:
        existing.role = role
        await db.commit()
        return "role_updated"
    return "exists"


async def main() -> None:
    async with async_session() as db:
        hospital_id = await ensure_hospital(db)
        admin_action = await upsert_user(db, ADMIN_EMAIL, ADMIN_PASSWORD,
                                         "平台管理员", "hospital_admin")
        doctor_action = await upsert_user(db, DOCTOR_EMAIL, DOCTOR_PASSWORD,
                                          "陈医生", "doctor",
                                          hospital_id=hospital_id,
                                          department="呼吸与危重症医学科",
                                          title="主任医师",
                                          license_no="DEMO-LIC-0001")
        test_action = await upsert_user(db, TEST_EMAIL, TEST_PASSWORD,
                                        "测试用户", "member")
        demo_action = await upsert_user(db, DEMO_EMAIL, DEMO_PASSWORD,
                                        "演示用户", "member")
    print("── 种子账号 ──────────────────────────────")
    print(f"管理员  {ADMIN_EMAIL}  / {ADMIN_PASSWORD}  ({admin_action}, role=hospital_admin)")
    print(f"医生    {DOCTOR_EMAIL} / {DOCTOR_PASSWORD} ({doctor_action}, role=doctor, 医院id={hospital_id})")
    print(f"测试    {TEST_EMAIL}  / {TEST_PASSWORD}  ({test_action}, role=member)")
    print(f"演示    {DEMO_EMAIL}  / {DEMO_PASSWORD}  ({demo_action}, role=member)")
    print("──────────────────────────────────────────")


if __name__ == "__main__":
    asyncio.run(main())
