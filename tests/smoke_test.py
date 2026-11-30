"""端到端冒烟测试：真编译、真运行，覆盖 AC/WA/CE/TLE/RE。

前置条件：
    * 已安装 Flask；
    * 本机有 g++，或者设置 OJ_GXX 指向 g++.exe；
    * 在项目根目录运行：python tests/smoke_test.py

脚本使用临时数据库和临时工作目录，不会污染 data/oj.sqlite3。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

# 允许从项目根目录直接运行
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app import create_app, find_gxx  # noqa: E402
from backend.db import connect_db  # noqa: E402
from backend.judge import normalize_output, outputs_match  # noqa: E402


def wait_for(client, submission_id: int, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        response = client.get(f"/api/submissions/{submission_id}")
        assert response.status_code == 200, response.data
        last = response.get_json()
        if last.get("finished"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"提交 #{submission_id} 在 {timeout}s 内未判完，最后状态：{last}")


def submit(client, source: str, username: str = "tester") -> dict:
    response = client.post(
        "/api/submissions",
        json={"problem_id": 1, "username": username, "source_code": source},
    )
    assert response.status_code == 202, response.get_data(as_text=True)
    payload = response.get_json()
    assert payload["status"] == "PENDING"
    return wait_for(client, payload["id"])


def main() -> int:
    gxx = find_gxx()
    if not gxx:
        print("未找到 g++，无法运行端到端测试。请设置 OJ_GXX。", file=sys.stderr)
        return 2

    print(f"使用编译器：{gxx}")
    temp_root = Path(tempfile.mkdtemp(prefix="local_oj_test_"))
    db_path = temp_root / "test.sqlite3"
    work_dir = temp_root / "work"

    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "smoke-test-secret",
            "DATABASE": str(db_path),
            "JUDGE_WORK_DIR": str(work_dir),
            "GXX": gxx,
            "ADMIN_USERNAME": "admin",
            "ADMIN_PASSWORD": "smoke-test-password",
            "START_JUDGE_WORKER": False,
        }
    )
    client = app.test_client()
    judge = app.extensions["judge"]

    try:
        # 建一道 A+B 题，时间限制 500ms
        conn = connect_db(db_path)
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO problems
                    (title, description, input_format, output_format,
                     sample_input, sample_output, hint, time_limit_ms,
                     is_visible, created_at, updated_at)
                VALUES ('A+B', '计算 a+b', '两个整数', '一个整数',
                        '1 2', '3', '', 500, 1,
                        '2026-01-01T00:00:00+08:00', '2026-01-01T00:00:00+08:00')
                """
            )
            problem_id = int(cursor.lastrowid)
            conn.execute(
                """
                INSERT INTO test_cases
                    (problem_id, position, input_data, expected_output, created_at)
                VALUES (?, 1, '1 2\n', '3\n', '2026-01-01T00:00:00+08:00')
                """,
                (problem_id,),
            )
        conn.close()
        assert problem_id == 1

        # 输出规范化单元测试
        assert normalize_output("3   \r\n\r\n") == "3"
        assert outputs_match("3  \n\n", "3\n")
        assert not outputs_match("3 4\n", "3\n")

        # 1) AC：故意在行末加空格和空行，仍然应该通过
        ac_code = r"""
#include <bits/stdc++.h>
using namespace std;
int main() {
    long long a, b;
    cin >> a >> b;
    cout << a + b << "   \n\n";
    return 0;
}
"""
        result = submit(client, ac_code)
        print("AC =>", result["status"], result["message"])
        assert result["status"] == "AC"
        assert result["passed_cases"] == 1
        assert result["cases"][0]["status"] == "AC"
        assert "actual_output" not in result["cases"][0]

        # 1.1) 首页进度：tester 已经有 AC
        progress = client.get("/api/progress?username=tester").get_json()
        assert progress["problems"]["1"]["accepted"] is True
        assert progress["problems"]["1"]["attempted"] is True
        print("PROGRESS => accepted=True")

        # 1.2) 提交前调试：自定义输入运行成功，且不写入提交记录
        response = client.post(
            "/api/debug",
            json={"problem_id": 1, "source_code": ac_code, "input": "1 2\n"},
        )
        debug = response.get_json()
        assert response.status_code == 200, debug
        assert debug["status"] == "OK", debug
        assert "3" in debug["stdout"], debug
        print("DEBUG =>", debug["status"], debug["time_ms"], "ms")

        # 2) WA：输出 a-b
        wa_code = r"""
#include <bits/stdc++.h>
using namespace std;
int main() {
    long long a, b;
    cin >> a >> b;
    cout << a - b << "\n";
    return 0;
}
"""
        result = submit(client, wa_code)
        print("WA =>", result["status"], result["message"])
        assert result["status"] == "WA"
        assert result["passed_cases"] == 0

        # 3) CE：语法错误
        ce_code = "int main( { this is not c++ }\n"
        result = submit(client, ce_code)
        print("CE =>", result["status"], result["message"])
        assert result["status"] == "CE"
        assert result["compile_output"]

        # 4) TLE：死循环
        tle_code = r"""
int main() {
    volatile unsigned long long x = 0;
    while (true) { x++; }
    return 0;
}
"""
        result = submit(client, tle_code)
        print("TLE =>", result["status"], result["message"])
        assert result["status"] == "TLE"

        # 5) RE：非零退出码
        re_code = "int main() { return 3; }\n"
        result = submit(client, re_code)
        print("RE =>", result["status"], result["message"])
        assert result["status"] == "RE"

        # 6) 参数校验
        response = client.post(
            "/api/submissions", json={"problem_id": 9999, "source_code": "int main(){}"}
        )
        assert response.status_code == 404, response.get_data(as_text=True)

        # 7) 管理员登录 + 创建题目
        response = client.post(
            "/admin/login",
            data={"username": "admin", "password": "wrong"},
        )
        assert response.status_code == 401
        response = client.post(
            "/admin/login",
            data={"username": "admin", "password": "smoke-test-password"},
            follow_redirects=False,
        )
        assert response.status_code == 302

        response = client.post(
            "/admin/problems/new",
            data={
                "title": "管理员创建的题目",
                "description": "测试管理员表单",
                "input_format": "无",
                "output_format": "无",
                "sample_input": "",
                "sample_output": "",
                "hint": "",
                "time_limit_ms": "1000",
                "is_visible": "1",
                "tags": "测试标签, 数组",
                "case_input": ["", "abc\n"],
                "case_output": ["", "abc\n"],
            },
            follow_redirects=True,
        )
        assert response.status_code == 200, response.get_data(as_text=True)
        assert "管理员创建的题目" in response.get_data(as_text=True)

        conn = connect_db(db_path)
        created = conn.execute(
            "SELECT id, time_limit_ms FROM problems WHERE title = '管理员创建的题目'"
        ).fetchone()
        assert created is not None
        case_count = conn.execute(
            "SELECT COUNT(*) AS n FROM test_cases WHERE problem_id = ?",
            (created["id"],),
        ).fetchone()["n"]
        tag_names = {
            row["name"]
            for row in conn.execute(
                """
                SELECT t.name
                  FROM problem_tags pt
                  JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.problem_id = ?
                """,
                (created["id"],),
            ).fetchall()
        }
        conn.close()
        assert created["time_limit_ms"] == 1000
        assert case_count == 2
        assert tag_names == {"测试标签", "数组"}, tag_names

        # 8) 标签筛选和搜索
        response = client.get("/?tag=数组")
        assert response.status_code == 200
        assert "管理员创建的题目" in response.get_data(as_text=True)
        response = client.get("/?q=测试标签")
        assert response.status_code == 200
        assert "管理员创建的题目" in response.get_data(as_text=True)

        print("\n全部测试通过：AC / WA / CE / TLE / RE / 调试 / 标签 / 管理员建题")
        return 0
    finally:
        judge.shutdown(wait=True)
        shutil.rmtree(temp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
