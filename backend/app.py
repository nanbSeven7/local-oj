"""Flask 应用工厂与全局配置。

运行入口是项目根目录的 run.py；测试可以使用 create_app({...}) 注入临时数据库、
临时工作目录和指定的 g++ 路径。
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from . import constants as C
from .db import close_db, init_db
from .judge import JudgeEngine

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_or_create_secret(data_dir: Path) -> str:
    """读取 data/.secret_key；不存在时生成一个。

    这样重启服务后管理员登录状态不会立刻失效。也可以通过 OJ_SECRET_KEY 覆盖。
    """
    env_secret = os.environ.get("OJ_SECRET_KEY")
    if env_secret:
        return env_secret
    data_dir.mkdir(parents=True, exist_ok=True)
    secret_path = data_dir / ".secret_key"
    try:
        value = secret_path.read_text(encoding="utf-8").strip()
        if value:
            return value
    except FileNotFoundError:
        pass
    value = secrets.token_hex(32)
    secret_path.write_text(value, encoding="utf-8")
    return value


def _candidate_gxx_paths() -> list[str]:
    """常见的 Windows g++ 安装位置，按优先级排列。

    最推荐的方式仍是把 g++ 加入 PATH，或设置 OJ_GXX。这里的自动探测只是
    为了减少初学者的配置步骤。
    """
    home = Path.home()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
    return [
        str(home / "AppData" / "Local" / "w64devkit" / "bin" / "g++.exe"),
        str(local_app_data / "msys64" / "ucrt64" / "bin" / "g++.exe"),
        r"C:\msys64\ucrt64\bin\g++.exe",
        r"C:\msys64\mingw64\bin\g++.exe",
        r"C:\msys64\mingw32\bin\g++.exe",
        r"C:\MinGW\bin\g++.exe",
        r"C:\ProgramData\mingw64\mingw64\bin\g++.exe",
        r"C:\ProgramData\chocolatey\bin\g++.exe",
        r"C:\Strawberry\c\bin\g++.exe",
        str(home / "scoop" / "apps" / "gcc" / "current" / "bin" / "g++.exe"),
    ]


def _resolve_executable(value: str | None) -> str | None:
    if not value:
        return None
    value = os.path.expandvars(os.path.expanduser(value.strip().strip('"')))
    path = Path(value)
    if path.is_file():
        return str(path.resolve())
    found = shutil.which(value)
    return str(Path(found).resolve()) if found else None


def find_gxx() -> str | None:
    """按 OJ_GXX -> PATH -> 常见安装目录的顺序寻找 g++。"""
    env_value = os.environ.get("OJ_GXX")
    resolved = _resolve_executable(env_value)
    if resolved:
        return resolved
    resolved = _resolve_executable("g++") or _resolve_executable("g++.exe")
    if resolved:
        return resolved
    for candidate in _candidate_gxx_paths():
        resolved = _resolve_executable(candidate)
        if resolved:
            return resolved
    return None


def create_app(test_config: dict | None = None) -> Flask:
    """创建 Flask 应用。

    test_config 会覆盖默认配置，测试脚本用它指定临时 SQLite 路径和 g++。
    """
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "frontend" / "templates"),
        static_folder=str(BASE_DIR / "frontend" / "static"),
    )

    default_database = os.environ.get("OJ_DATABASE", str(BASE_DIR / "data" / "oj.sqlite3"))
    data_dir = Path(default_database).resolve().parent
    default_work_dir = os.environ.get(
        "OJ_JUDGE_WORK_DIR", str(data_dir / "work")
    )

    app.config.from_mapping(
        SECRET_KEY=_load_or_create_secret(data_dir),
        DATABASE=str(Path(default_database).resolve()),
        JUDGE_WORK_DIR=str(Path(default_work_dir).resolve()),
        GXX=find_gxx(),
        ADMIN_USERNAME=os.environ.get("OJ_ADMIN_USERNAME", "admin"),
        ADMIN_PASSWORD=os.environ.get("OJ_ADMIN_PASSWORD", "admin123"),
        COMPILE_TIMEOUT_SECONDS=int(os.environ.get("OJ_COMPILE_TIMEOUT", "20")),
        START_JUDGE_WORKER=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=4 * 1024 * 1024,  # 4 MiB，足够提交代码和表单
    )

    if test_config:
        app.config.update(test_config)

    # 数据库与临时目录
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["JUDGE_WORK_DIR"]).mkdir(parents=True, exist_ok=True)
    init_db(app.config["DATABASE"])

    # 中文 JSON 不转义，方便调试
    app.json.ensure_ascii = False

    # 判题线程池（单线程串行判题）
    judge = JudgeEngine(
        db_path=app.config["DATABASE"],
        gxx=app.config["GXX"],
        work_dir=app.config["JUDGE_WORK_DIR"],
        compile_timeout_seconds=app.config["COMPILE_TIMEOUT_SECONDS"],
    )
    app.extensions["judge"] = judge

    # 数据库连接生命周期
    app.teardown_appcontext(close_db)

    # 注册路由
    from .admin import admin_bp
    from .api import api_bp
    from .views import public_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    # 模板过滤器与全局变量
    @app.template_filter("dt")
    def format_datetime(value: str | None) -> str:
        if not value:
            return "—"
        try:
            return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            return str(value)

    @app.template_filter("status_label")
    def status_label(value: str) -> str:
        return C.STATUS_LABELS.get(value, value)

    @app.template_filter("tag_list")
    def tag_list(value) -> list[str]:
        """把数据库 GROUP_CONCAT 的标签串或 Python 列表统一成列表。"""
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value if str(item).strip()]
        return [item.strip() for item in re.split(r"[,，]", str(value)) if item.strip()]

    @app.context_processor
    def inject_globals() -> dict:
        return {
            "is_admin": _is_admin_session(),
            "gxx_ready": bool(app.config.get("GXX")),
            "gxx_path": app.config.get("GXX"),
            "status_labels": C.STATUS_LABELS,
            "status_order": C.STATUS_ORDER,
            "running_statuses": C.RUNNING_STATUSES,
            "app_name": "Local OJ",
        }

    @app.errorhandler(404)
    def not_found(_error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "资源不存在"}), 404
        return render_template("404.html"), 404

    @app.errorhandler(413)
    def payload_too_large(_error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "提交内容过大（上限 4 MiB）"}), 413
        return "请求内容过大（上限 4 MiB）", 413

    # 启动时恢复上次被中断的判题任务
    if app.config.get("START_JUDGE_WORKER") and not app.config.get("TESTING"):
        recovered = judge.recover_unfinished()
        if recovered:
            app.logger.info("已重新排队 %s 个未完成提交", recovered)

    if not app.config.get("GXX"):
        app.logger.warning(
            "未找到 g++！提交会返回 SE。请安装 MinGW-w64 或设置 OJ_GXX 环境变量。"
        )
    if app.config.get("ADMIN_PASSWORD") == "admin123":
        app.logger.warning(
            "管理员正在使用默认密码 admin123。请通过环境变量 OJ_ADMIN_PASSWORD 修改。"
        )

    return app


def _is_admin_session() -> bool:
    """延迟导入 session，避免 app.py 顶部出现不必要的循环依赖。"""
    from flask import session

    return session.get("is_admin") is True
