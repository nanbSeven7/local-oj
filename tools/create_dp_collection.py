"""创建/刷新“动态规划”合集：把全部带动态规划标签的可见题目加入合集。"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.db import connect_db  # noqa: E402

DB = ROOT / "data" / "oj.sqlite3"


def main() -> int:
    conn = connect_db(DB)
    try:
        tag = conn.execute(
            "SELECT id FROM tags WHERE name = '动态规划' COLLATE NOCASE"
        ).fetchone()
        if tag is None:
            print("没有找到“动态规划”标签。")
            return 1

        ids = [
            row["id"]
            for row in conn.execute(
                """
                SELECT DISTINCT p.id
                  FROM problems p
                  JOIN problem_tags pt ON pt.problem_id = p.id
                 WHERE pt.tag_id = ? AND p.is_visible = 1
                 ORDER BY p.id
                """,
                (tag["id"],),
            )
        ]
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        description = "动态规划专题合集：线性、网格、字符串、背包、区间、树形、DAG、状压、数位与优化。"

        with conn:
            existing = conn.execute(
                "SELECT id FROM collections WHERE name = '动态规划'"
            ).fetchone()
            if existing:
                collection_id = int(existing["id"])
                conn.execute(
                    "UPDATE collections SET description = ?, is_visible = 1, updated_at = ? WHERE id = ?",
                    (description, now, collection_id),
                )
                conn.execute(
                    "DELETE FROM collection_problems WHERE collection_id = ?",
                    (collection_id,),
                )
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO collections (name, description, is_visible, created_at, updated_at)
                    VALUES ('动态规划', ?, 1, ?, ?)
                    """,
                    (description, now, now),
                )
                collection_id = int(cursor.lastrowid)

            for position, problem_id in enumerate(ids):
                conn.execute(
                    """
                    INSERT INTO collection_problems (collection_id, problem_id, position)
                    VALUES (?, ?, ?)
                    """,
                    (collection_id, problem_id, position),
                )

        print(f"动态规划合集 id={collection_id}，共 {len(ids)} 道题。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
