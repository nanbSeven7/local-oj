"""初始化 SQLite 数据库，可选地写入演示题目。

用法：
    python init_db.py            # 只建表
    python init_db.py --demo     # 建表；如果题库为空，写入两道演示题

数据库默认位于 data/oj.sqlite3，可以用 OJ_DATABASE 或 --database 指定其他路径。
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime
from pathlib import Path
from textwrap import dedent

from backend.db import connect_db, init_db, set_problem_tags

DEFAULT_DATABASE = Path(
    os.environ.get("OJ_DATABASE", str(Path(__file__).resolve().parent / "data" / "oj.sqlite3"))
)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


DEMO_PROBLEMS = [
    {
        "title": "A+B Problem",
        "description": dedent(
            """
            给定两个整数 a 和 b，计算并输出它们的和。

            这是一道用于验证本地 OJ 判题流程的入门题。
            """
        ).strip(),
        "input_format": dedent(
            """
            一行两个整数 a 和 b，用空格分隔。

            数据范围：-10^18 ≤ a, b ≤ 10^18。
            """
        ).strip(),
        "output_format": "输出一个整数，表示 a + b 的值。",
        "sample_input": "1 2\n",
        "sample_output": "3\n",
        "hint": "注意使用 long long；a + b 可能超过 32 位整数范围。",
        "time_limit_ms": 1000,
        "tags": ["基础", "输入输出"],
        "cases": [
            ("1 2\n", "3\n"),
            ("1000000000 2000000000\n", "3000000000\n"),
            ("-5 8\n", "3\n"),
            ("0 0\n", "0\n"),
        ],
    },
    {
        "title": "区间和",
        "description": dedent(
            """
            给定一个长度为 n 的整数序列，进行 q 次询问。

            每次询问给出 l 和 r，请输出序列中第 l 个到第 r 个数的和（下标从 1 开始）。
            """
        ).strip(),
        "input_format": dedent(
            """
            第一行两个整数 n 和 q（1 ≤ n, q ≤ 200000）。

            第二行包含 n 个整数，表示序列。

            接下来 q 行，每行两个整数 l 和 r（1 ≤ l ≤ r ≤ n）。
            """
        ).strip(),
        "output_format": "对每次询问输出一行，表示区间 [l, r] 的元素之和。",
        "sample_input": "3 3\n1 2 3\n1 3\n2 2\n1 1\n",
        "sample_output": "6\n2\n1\n",
        "hint": "使用前缀和数组把每次询问降到 O(1)。注意答案可能超过 32 位整数范围。",
        "time_limit_ms": 1000,
        "tags": ["前缀和", "数组"],
        "cases": [
            ("3 3\n1 2 3\n1 3\n2 2\n1 1\n", "6\n2\n1\n"),
            ("5 2\n10 -3 5 7 0\n1 5\n2 4\n", "19\n9\n"),
        ],
    },
]


def seed_demo(db_path: str | Path) -> int:
    """题库为空时写入演示题目。返回写入的题目数量。"""
    conn = connect_db(db_path)
    try:
        count = conn.execute("SELECT COUNT(*) AS n FROM problems").fetchone()["n"]
        if count:
            print(f"题库已有 {count} 道题，跳过演示数据。")
            return 0

        now = _now()
        created = 0
        with conn:
            for problem in DEMO_PROBLEMS:
                cursor = conn.execute(
                    """
                    INSERT INTO problems
                        (title, description, input_format, output_format,
                         sample_input, sample_output, hint, time_limit_ms,
                         is_visible, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        problem["title"],
                        problem["description"],
                        problem["input_format"],
                        problem["output_format"],
                        problem["sample_input"],
                        problem["sample_output"],
                        problem["hint"],
                        problem["time_limit_ms"],
                        now,
                        now,
                    ),
                )
                problem_id = int(cursor.lastrowid)
                for position, (case_input, case_output) in enumerate(
                    problem["cases"], start=1
                ):
                    conn.execute(
                        """
                        INSERT INTO test_cases
                            (problem_id, position, input_data, expected_output, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (problem_id, position, case_input, case_output, now),
                    )
                set_problem_tags(conn, problem_id, problem.get("tags", []), now)
                created += 1
                print(f"已创建演示题目 #{problem_id}：{problem['title']}")
        return created
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="初始化 Local OJ 的 SQLite 数据库")
    parser.add_argument(
        "--database",
        default=str(DEFAULT_DATABASE),
        help="SQLite 文件路径（默认 data/oj.sqlite3，也可用 OJ_DATABASE）",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="如果题库为空，写入两道演示题目",
    )
    args = parser.parse_args()

    db_path = Path(args.database).expanduser().resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    init_db(db_path)
    print(f"数据库已初始化：{db_path}")

    if args.demo:
        seed_demo(db_path)
        print("演示数据写入完成。")
    else:
        print("未写入演示题目。可加 --demo 添加示例题。")


if __name__ == "__main__":
    main()
