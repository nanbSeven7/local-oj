"""SQLite 数据访问层。

这个文件只负责数据库连接、建表和通用的查询辅助函数，不包含 Flask 路由。
判题线程和 Web 请求线程都会各自创建独立的连接，避免 SQLite 连接跨线程使用。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

from flask import current_app, g

# ---------------------------------------------------------------------------
# 表结构
# ---------------------------------------------------------------------------
# 说明：
# * 题目的隐藏测试点保存在 test_cases 表里，input_data/expected_output 均为纯文本。
# * submissions 保存一次提交的总体结果；submission_cases 保存每个测试点的明细。
# * 状态值：
#   PENDING/JUDGING      排队中/判题中
#   AC                   通过
#   WA                   答案错误
#   CE                   编译错误
#   TLE                  超时
#   RE                   运行错误（非零退出码或崩溃）
#   SE                   系统错误（例如找不到 g++、判题器内部异常）
SCHEMA = """
CREATE TABLE IF NOT EXISTS problems (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT    NOT NULL,
    description     TEXT    NOT NULL DEFAULT '',
    input_format    TEXT    NOT NULL DEFAULT '',
    output_format   TEXT    NOT NULL DEFAULT '',
    sample_input    TEXT    NOT NULL DEFAULT '',
    sample_output   TEXT    NOT NULL DEFAULT '',
    hint            TEXT    NOT NULL DEFAULT '',
    time_limit_ms   INTEGER NOT NULL DEFAULT 1000,
    is_visible      INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS test_cases (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id      INTEGER NOT NULL,
    position        INTEGER NOT NULL,
    input_data      TEXT    NOT NULL DEFAULT '',
    expected_output TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL,
    FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE,
    UNIQUE (problem_id, position)
);

CREATE INDEX IF NOT EXISTS idx_test_cases_problem
    ON test_cases(problem_id, position);

CREATE TABLE IF NOT EXISTS submissions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id      INTEGER NOT NULL,
    username        TEXT    NOT NULL,
    language        TEXT    NOT NULL DEFAULT 'C++',
    source_code     TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'PENDING'
                            CHECK (status IN ('PENDING','JUDGING','AC','WA','CE','TLE','RE','SE')),
    passed_cases    INTEGER NOT NULL DEFAULT 0,
    total_cases     INTEGER NOT NULL DEFAULT 0,
    time_ms         INTEGER,
    message         TEXT    NOT NULL DEFAULT '',
    compile_output  TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL,
    judged_at       TEXT,
    contest_id      INTEGER,
    score           INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE,
    FOREIGN KEY (contest_id) REFERENCES contests(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_submissions_problem
    ON submissions(problem_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_submissions_status
    ON submissions(status, id DESC);

CREATE TABLE IF NOT EXISTS submission_cases (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id   INTEGER NOT NULL,
    case_no         INTEGER NOT NULL,
    status          TEXT    NOT NULL,
    time_ms         INTEGER,
    message         TEXT    NOT NULL DEFAULT '',
    actual_output   TEXT    NOT NULL DEFAULT '',
    FOREIGN KEY (submission_id) REFERENCES submissions(id) ON DELETE CASCADE,
    UNIQUE (submission_id, case_no)
);

CREATE INDEX IF NOT EXISTS idx_submission_cases_submission
    ON submission_cases(submission_id, case_no);

-- 标签与题目的多对多关系。标签名不区分大小写去重。
CREATE TABLE IF NOT EXISTS tags (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL COLLATE NOCASE UNIQUE,
    created_at      TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS problem_tags (
    problem_id      INTEGER NOT NULL,
    tag_id          INTEGER NOT NULL,
    PRIMARY KEY (problem_id, tag_id),
    FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_problem_tags_tag
    ON problem_tags(tag_id, problem_id);

-- 合集：题目可以同时出现在多个合集中，首页仍然完整显示。
CREATE TABLE IF NOT EXISTS collections (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL COLLATE NOCASE UNIQUE,
    description     TEXT    NOT NULL DEFAULT '',
    is_visible      INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS collection_problems (
    collection_id   INTEGER NOT NULL,
    problem_id      INTEGER NOT NULL,
    position        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (collection_id, problem_id),
    FOREIGN KEY (collection_id) REFERENCES collections(id) ON DELETE CASCADE,
    FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_collection_problems_collection
    ON collection_problems(collection_id, position, problem_id);

-- 模拟比赛：支持 ACM 与蓝桥杯两种赛制。
-- is_tbd = 1 表示“时间待定”：比赛题目已经准备好，但还没有确定什么时候办，
-- 此时 start_at / end_at 存空字符串，等管理员有空时再排期。
CREATE TABLE IF NOT EXISTS contests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT    NOT NULL,
    description     TEXT    NOT NULL DEFAULT '',
    start_at        TEXT    NOT NULL DEFAULT '',
    end_at          TEXT    NOT NULL DEFAULT '',
    duration_minutes INTEGER NOT NULL DEFAULT 120,
    format          TEXT    NOT NULL DEFAULT 'ACM'
                            CHECK (format IN ('ACM','LANQIAO')),
    is_visible      INTEGER NOT NULL DEFAULT 1,
    is_tbd          INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS contest_problems (
    contest_id      INTEGER NOT NULL,
    problem_id      INTEGER NOT NULL,
    position        INTEGER NOT NULL DEFAULT 0,
    score           INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (contest_id, problem_id),
    FOREIGN KEY (contest_id) REFERENCES contests(id) ON DELETE CASCADE,
    FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS contest_case_scores (
    contest_id      INTEGER NOT NULL,
    problem_id      INTEGER NOT NULL,
    case_no         INTEGER NOT NULL,
    score           INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (contest_id, problem_id, case_no),
    FOREIGN KEY (contest_id) REFERENCES contests(id) ON DELETE CASCADE,
    FOREIGN KEY (problem_id) REFERENCES problems(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_contest_problems
    ON contest_problems(contest_id, position);
"""


def connect_db(db_path: str | Path) -> sqlite3.Connection:
    """创建一个启用外键和 WAL 的 SQLite 连接。

    每个 Web 请求和每个判题任务都会使用自己的连接。WAL 模式允许判题线程写库时，
    Web 线程仍能读取提交列表。
    """
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def get_db() -> sqlite3.Connection:
    """获取当前 Flask 请求上下文中的数据库连接。"""
    if "db" not in g:
        g.db = connect_db(current_app.config["DATABASE"])
    return g.db


def close_db(_exc: BaseException | None = None) -> None:
    """请求结束时关闭数据库连接，由 app.teardown_appcontext 调用。"""
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(db_path: str | Path) -> None:
    """建表（幂等）。程序每次启动都会调用一次。"""
    conn = connect_db(db_path)
    try:
        conn.executescript(SCHEMA)
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(submissions)").fetchall()
        }
        if "contest_id" not in columns:
            conn.execute("ALTER TABLE submissions ADD COLUMN contest_id INTEGER")
        if "score" not in columns:
            conn.execute(
                "ALTER TABLE submissions ADD COLUMN score INTEGER NOT NULL DEFAULT 0"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_submissions_contest "
            "ON submissions(contest_id, id DESC)"
        )
        # 旧库升级：比赛支持“时间待定”，需要补 is_tbd 列。
        contest_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(contests)").fetchall()
        }
        if "is_tbd" not in contest_columns:
            conn.execute(
                "ALTER TABLE contests ADD COLUMN is_tbd INTEGER NOT NULL DEFAULT 0"
            )
        conn.commit()
    finally:
        conn.close()


def get_or_create_tag(conn: sqlite3.Connection, name: str, created_at: str) -> int:
    """返回标签 id；不存在时创建。标签名在 SQLite 中按 NOCASE 去重。"""
    name = name.strip()
    row = conn.execute(
        "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name,)
    ).fetchone()
    if row is not None:
        return int(row["id"])
    try:
        cursor = conn.execute(
            "INSERT INTO tags (name, created_at) VALUES (?, ?)", (name, created_at)
        )
        return int(cursor.lastrowid)
    except sqlite3.IntegrityError:
        # 并发创建同名标签时，重新读取已经存在的记录。
        row = conn.execute(
            "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if row is None:
            raise
        return int(row["id"])


def set_problem_tags(
    conn: sqlite3.Connection,
    problem_id: int,
    tag_names: Iterable[str],
    created_at: str,
) -> None:
    """整体替换一道题的标签，自动去重并创建新标签。"""
    conn.execute("DELETE FROM problem_tags WHERE problem_id = ?", (problem_id,))
    seen: set[str] = set()
    for raw_name in tag_names:
        name = raw_name.strip()
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        tag_id = get_or_create_tag(conn, name, created_at)
        conn.execute(
            "INSERT OR IGNORE INTO problem_tags (problem_id, tag_id) VALUES (?, ?)",
            (problem_id, tag_id),
        )


def cleanup_orphan_tags(conn: sqlite3.Connection) -> None:
    """删除不再被任何题目引用的标签。"""
    conn.execute(
        "DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM problem_tags)"
    )


def all_tag_names(conn: sqlite3.Connection) -> list[str]:
    """按名称返回所有标签，供管理员表单的 datalist 使用。"""
    rows = conn.execute("SELECT name FROM tags ORDER BY name COLLATE NOCASE").fetchall()
    return [str(row["name"]) for row in rows]


def query_all(sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
    """在当前请求连接上执行查询并返回全部行。"""
    return get_db().execute(sql, tuple(params)).fetchall()


def query_one(sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
    """在当前请求连接上执行查询并返回一行或 None。"""
    return get_db().execute(sql, tuple(params)).fetchone()
