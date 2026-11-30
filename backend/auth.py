"""管理员会话校验装饰器。

项目只有一种管理员账号，用户名/密码来自环境变量，不存数据库。
适合本机单人使用，不实现多用户权限体系。
"""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import jsonify, redirect, request, session, url_for


def is_admin() -> bool:
    """当前会话是否是已登录管理员。"""
    return session.get("is_admin") is True


def admin_required(view: Callable[..., Any]) -> Callable[..., Any]:
    """未登录时：API 返回 401，普通页面跳转到管理员登录页。"""

    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if is_admin():
            return view(*args, **kwargs)
        if request.path.startswith("/api/"):
            return jsonify({"error": "需要管理员登录"}), 401
        return redirect(url_for("admin.login"))

    return wrapped
