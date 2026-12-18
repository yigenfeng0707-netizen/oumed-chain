"""pytest 全局夹具：测试环境关闭定时锚定调度 + 严格权限测试夹具。

避免 TestClient 触发 lifespan 时向真实 TSA（freetsa.org）发起网络请求。
生产默认 24h 由 config.py 提供；此处仅测试态覆盖。

权限测试约定（任务清单 T0 / Spec §4.0）：
- `settings.DEMO_MODE` 默认 True 时 `require_roles`/`require_session`/`SessionDep`
  会直接放行并返回演示身份；因此 401/403/200 的权限断言必须在
  `DEMO_MODE=false` 下验证（使用 `strict_mode` 夹具并签发真实用户 token）。
"""

import os

import pytest

os.environ.setdefault("CHAIN_ANCHOR_INTERVAL_HOURS", "0")


@pytest.fixture
def strict_mode(monkeypatch):
    """临时关闭演示模式（DEMO_MODE=false）——权限测试专用，测试后自动恢复。"""
    from app.config import settings

    monkeypatch.setattr(settings, "DEMO_MODE", False)
    return settings


@pytest.fixture
def make_user_token():
    """签发测试用户 token（角色与租户写入 HMAC payload，与登录接口同源）。"""
    from app.auth import issue_user_token

    def _make(role: str = "member", uid: int = 1, hospital_id: int | None = None,
              ttl: int = 3600) -> str:
        return issue_user_token(uid, ttl=ttl, role=role, hospital_id=hospital_id)

    return _make
