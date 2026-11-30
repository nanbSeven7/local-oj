"""本地启动入口。

用法：
    python run.py

默认只监听 127.0.0.1:5000，不对局域网/公网开放。判题功能没有安全沙箱，
因此请不要修改为 0.0.0.0，更不要把端口转发到公网。
"""

from __future__ import annotations

import os
import sys

from backend.app import create_app

app = create_app()


def _is_loopback(host: str) -> bool:
    return host in {"127.0.0.1", "localhost", "::1"}


def main() -> None:
    host = os.environ.get("OJ_HOST", "127.0.0.1").strip() or "127.0.0.1"
    try:
        port = int(os.environ.get("OJ_PORT", "5000"))
    except ValueError:
        raise SystemExit("OJ_PORT 必须是整数，例如 5000。") from None

    if not _is_loopback(host) and os.environ.get("OJ_ALLOW_PUBLIC") != "1":
        print(
            "拒绝启动：OJ_HOST 不是本机回环地址。\n"
            "这个项目没有判题沙箱，禁止暴露到公网。\n"
            "如果确实要在受控的局域网测试，请显式设置 OJ_ALLOW_PUBLIC=1，"
            "并自行承担安全风险。",
            file=sys.stderr,
        )
        raise SystemExit(2)

    print("=" * 62)
    print(" Local OJ 已启动")
    print(f" 访问地址 : http://{host if _is_loopback(host) else '127.0.0.1'}:{port}")
    print(f" 管理员   : {app.config['ADMIN_USERNAME']}（密码来自 OJ_ADMIN_PASSWORD）")
    if app.config["ADMIN_PASSWORD"] == "admin123":
        print(" 警告     : 正在使用默认密码 admin123，请尽快修改！")
    print(f" 数据库   : {app.config['DATABASE']}")
    print(f" 编译器   : {app.config['GXX'] or '未找到 g++（提交会返回 SE）'}")
    print(" 安全提示 : 无沙箱隔离，仅限本机学习使用，禁止公网暴露。")
    print(" 停止服务 : 按 Ctrl+C")
    print("=" * 62)

    app.run(
        host=host,
        port=port,
        debug=False,
        threaded=True,
        use_reloader=False,  # 避免 reloader 启动两份判题线程池
    )


if __name__ == "__main__":
    main()
