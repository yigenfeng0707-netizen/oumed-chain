"""用户认证 API（邮箱注册/登录，分角色）。

提供：
- POST /api/auth/register  分角色注册：患者(member)自助 / 医生(doctor)需医院+执业信息 /
  管理者(hospital_admin)需邀请码；regulator/operator 由平台指派不开放自助
- POST /api/auth/login     邮箱登录 → 校验密码，返回 token + 用户画像
- GET  /api/auth/me        携带 X-User-Token 获取当前登录用户画像
- GET  /api/auth/hospitals 公开医院列表（id+name，供医生注册选择租户）

设计（与项目"Demo 友好 + 降级"原则一致）：
- 演示用户（user-switcher 切换的 10 个画像）无邮箱/密码，不受影响；
- 注册用户走 users 表同一行（email/password_hash 可空），全站数据联动；
- token 无状态（HMAC 签名，见 app/auth.py），重启后仍有效，换 YIBAO_SESSION_SECRET 即全量失效；
- 医生/管理者注册采用邀请码制（双模）：生产环境必须配置 YIBAO_DOCTOR_INVITE_CODE /
  YIBAO_ADMIN_INVITE_CODE，未配置则拒绝该类注册；演示模式启用内置演示码保证零摩擦。
"""

import hmac
import logging
import re

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import crud
from app.auth import (
    ROLES,
    USER_TOKEN_TTL,
    hash_password,
    issue_user_token,
    parse_user_token,
    verify_password,
)
from app.config import settings
from app.database import get_db
from app.models import Hospital, User
from app.services import login_guard

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["用户认证"])

# 简单邮箱格式校验（避免引入 email-validator 依赖）
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# 可自助注册的角色；regulator/operator 由平台指派（超管 PUT /api/admin/users/{id}/role）
SELF_SERVICE_ROLES = ("member", "doctor", "hospital_admin")

# 演示模式内置邀请码（生产环境通过 env 覆盖；未配置且非演示模式 → 拒绝该类注册）
DEMO_DOCTOR_INVITE_CODE = "OUMED-DOCTOR-2026"
DEMO_ADMIN_INVITE_CODE = "OUMED-ADMIN-2026"


def _expected_invite_code(role: str) -> str:
    """该角色当前有效的邀请码；空串表示未开放此类自助注册。

    优先取环境变量配置；未配置时演示模式回退内置演示码，生产模式保持拒绝。
    """
    if role == "doctor":
        return settings.YIBAO_DOCTOR_INVITE_CODE or (
            DEMO_DOCTOR_INVITE_CODE if settings.DEMO_MODE else "")
    if role == "hospital_admin":
        return settings.YIBAO_ADMIN_INVITE_CODE or (
            DEMO_ADMIN_INVITE_CODE if settings.DEMO_MODE else "")
    return ""


class RegisterRequest(BaseModel):
    email: str
    password: str
    name: str = ""
    role: str = "member"
    hospital_id: int | None = None
    department: str = ""
    title: str = ""
    license_no: str = ""
    invite_code: str = ""

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL_RE.match(v):
            raise ValueError("邮箱格式不正确")
        return v

    @field_validator("password")
    @classmethod
    def _check_password(cls, v: str) -> str:
        if len(v) < 8 or len(v) > 64:
            raise ValueError("密码长度需为 8-64 位")
        return v

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        return v.strip()[:50]

    @field_validator("role")
    @classmethod
    def _check_role(cls, v: str) -> str:
        v = v.strip()
        if v not in ROLES:
            raise ValueError("角色不合法")
        return v  # regulator/operator 等非自助角色由 register 处理器统一 403

    @field_validator("department", "title", "license_no")
    @classmethod
    def _check_profile_text(cls, v: str) -> str:
        return v.strip()[:50]

    @field_validator("invite_code")
    @classmethod
    def _check_invite(cls, v: str) -> str:
        return v.strip()


class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        return v.strip().lower()


def _user_payload(user: User) -> dict:
    """与 /api/users 的用户画像结构对齐，前端可直接切换。"""
    return {
        "id": user.id,
        "public_id": f"user_{user.id:03d}",
        "name": user.name,
        "email": user.email,
        "age": user.age,
        "gender": user.gender,
        "city": user.city,
        "insurance_type": user.insurance_type,
        "employee_status": user.employee_status,
        "role": user.role or "member",
        "hospital_id": user.hospital_id,
        "department": user.department,
        "title": user.title,
        "license_no": user.license_no,
        "conditions": [],
        "registered": bool(user.email and user.password_hash),
    }


async def _get_user_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def _auth_response(db: AsyncSession, user: User) -> dict:
    return {
        "token": issue_user_token(user.id, role=user.role or "member",
                                  hospital_id=user.hospital_id),
        "user": _user_payload(user),
        "expires_in": USER_TOKEN_TTL,
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)):
    """分角色注册：患者自助；医生需医院+执业信息；管理者需邀请码。

    - regulator/operator 不开放自助注册（由平台超管指派）；
    - 医生/管理者邀请码双模：生产必须配置对应 env，未配置则拒绝；
      演示模式回退内置演示码（见 _expected_invite_code）。
    """
    role = payload.role
    if role not in SELF_SERVICE_ROLES:  # 双保险（validator 已拦截）
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="该角色不支持自助注册，请联系平台运营")

    # 医生执业信息必填 + 医院租户有效性
    if role == "doctor":
        missing = [f for f, v in (("医院", payload.hospital_id),
                                  ("科室", payload.department),
                                  ("执业证号", payload.license_no)) if not v]
        if missing:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"医生注册需补全：{'、'.join(missing)}")
        hospital = (await db.execute(
            select(Hospital).where(Hospital.id == payload.hospital_id))).scalar_one_or_none()
        if hospital is None or hospital.status != "active":
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="所选医院不存在或已停用")

    # 邀请码校验（患者无需邀请码；空串=未开放该角色注册）
    expected = _expected_invite_code(role)
    if role in ("doctor", "hospital_admin"):
        if not expected:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                                detail="当前未开放该角色注册，请联系平台运营")
        if not hmac.compare_digest(payload.invite_code, expected):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="邀请码错误")

    if await _get_user_by_email(db, payload.email):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该邮箱已注册，请直接登录")

    user = await crud.create_user(
        db,
        name=payload.name or payload.email.split("@", 1)[0],
        age=0,
        gender="未填写",
        city="未填写",
        insurance_type="未参保",
        employee_status="未填写",
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=role,
        hospital_id=payload.hospital_id if role == "doctor" else None,
        department=payload.department or None,
        title=payload.title or None,
        license_no=payload.license_no or None,
    )
    logger.info("新用户注册: %s (uid=%s, role=%s)", payload.email, user.id, role)
    return await _auth_response(db, user)


@router.get("/hospitals")
async def list_hospitals(db: AsyncSession = Depends(get_db)):
    """公开医院列表（仅 id+name，供医生注册选择所属租户）。"""
    rows = await db.execute(
        select(Hospital).where(Hospital.status == "active").order_by(Hospital.id))
    return {"hospitals": [{"id": h.id, "name": h.name} for h in rows.scalars()]}


@router.post("/login")
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    """邮箱登录：校验密码（PBKDF2），签发 HMAC token。

    等保三级·入侵防范（P0-1.2）：生产模式启用账号级失败锁定（指数退避，
    连续失败 5 次锁 30s 起翻倍封顶 15min）；演示模式跳过保持零摩擦。
    """
    guard_key = f"user:{payload.email}"
    if not settings.DEMO_MODE:
        remain = login_guard.is_locked(guard_key)
        if remain > 0:
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=f"登录失败次数过多，账号已临时锁定，请 {remain} 秒后重试",
            )
    user = await _get_user_by_email(db, payload.email)
    # 统一返回"邮箱或密码错误"，不区分账号不存在/密码错误（防枚举）
    if user is None or not verify_password(payload.password, user.password_hash):
        if not settings.DEMO_MODE:
            login_guard.record_failure(guard_key)  # 账号不存在同样计数（防爆破）
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="邮箱或密码错误")
    if not settings.DEMO_MODE:
        login_guard.record_success(guard_key)
    return await _auth_response(db, user)


@router.get("/me")
async def me(
    x_user_token: str | None = Header(None, alias="X-User-Token"),
    db: AsyncSession = Depends(get_db),
):
    """获取当前登录用户画像（X-User-Token 校验）。"""
    user_id = parse_user_token(x_user_token)
    if user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录或登录已过期")
    user = await crud.get_user(db, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在")
    return {"user": _user_payload(user)}
