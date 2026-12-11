"""普通用户页面路由：题目列表、题目详情、提交记录、提交详情。"""

from __future__ import annotations

from flask import Blueprint, abort, current_app, jsonify, render_template, request

from . import constants as C
from .auth import is_admin
from .contests import (
    contest_status,
    contest_status_label,
    format_name,
    now_local,
    parse_datetime,
)
from .db import get_db

public_bp = Blueprint("public", __name__)

# 题目列表每页数量；超过 20 道时自动分页，保留标签/搜索条件。
# 当前 21 道题按 12 道一页分为 12 + 9，避免最后一页只剩一两道。
PAGE_SIZE = 12


@public_bp.get("/")
def index():
    """首页：题目列表，支持标签分类、关键字搜索和分页。"""
    db = get_db()
    query = (request.args.get("q") or "").strip()[:100]
    tag = (request.args.get("tag") or "").strip()[:30]
    page = max(1, request.args.get("page", type=int) or 1)

    where = ["p.is_visible = 1"]
    params: list[object] = []
    if tag:
        where.append(
            """
            EXISTS (
                SELECT 1
                  FROM problem_tags pt
                  JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.problem_id = p.id
                   AND t.name = ? COLLATE NOCASE
            )
            """
        )
        params.append(tag)
    if query:
        like = f"%{query}%"
        where.append(
            """
            (
                p.title LIKE ?
                OR p.description LIKE ?
                OR p.input_format LIKE ?
                OR p.output_format LIKE ?
                OR p.hint LIKE ?
                OR EXISTS (
                    SELECT 1
                      FROM problem_tags pt
                      JOIN tags t ON t.id = pt.tag_id
                     WHERE pt.problem_id = p.id
                       AND t.name LIKE ?
                )
            )
            """
        )
        params.extend([like] * 6)

    where_sql = " AND ".join(where)
    total_problems = db.execute(
        f"SELECT COUNT(*) AS n FROM problems p WHERE {where_sql}", params
    ).fetchone()["n"]
    total_pages = max(1, (total_problems + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, total_pages)
    offset = (page - 1) * PAGE_SIZE

    problems = db.execute(
        f"""
        SELECT p.*,
               (SELECT COUNT(*) FROM test_cases t WHERE t.problem_id = p.id) AS test_count,
               (SELECT COUNT(*) FROM submissions s WHERE s.problem_id = p.id) AS submission_count,
               (SELECT COUNT(*) FROM submissions s
                 WHERE s.problem_id = p.id AND s.status = 'AC') AS ac_count,
               (SELECT GROUP_CONCAT(t.name, ',')
                  FROM problem_tags pt
                  JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.problem_id = p.id) AS tag_names
          FROM problems p
         WHERE {where_sql}
         ORDER BY p.id
         LIMIT ? OFFSET ?
        """,
        params + [PAGE_SIZE, offset],
    ).fetchall()

    all_tags = db.execute(
        """
        SELECT t.name, COUNT(DISTINCT pt.problem_id) AS problem_count
          FROM tags t
          JOIN problem_tags pt ON pt.tag_id = t.id
          JOIN problems p ON p.id = pt.problem_id AND p.is_visible = 1
         GROUP BY t.id
         ORDER BY problem_count DESC, t.name COLLATE NOCASE
        """
    ).fetchall()

    collections = db.execute(
        """
        SELECT c.id, c.name,
               (SELECT COUNT(*)
                  FROM collection_problems cp
                  JOIN problems p ON p.id = cp.problem_id AND p.is_visible = 1
                 WHERE cp.collection_id = c.id) AS problem_count
          FROM collections c
         WHERE c.is_visible = 1
         ORDER BY c.id
        """
    ).fetchall()

    stats = db.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM problems WHERE is_visible = 1) AS problem_count,
          (SELECT COUNT(*) FROM submissions) AS submission_count,
          (SELECT COUNT(*) FROM submissions WHERE status = 'AC') AS ac_count,
          (SELECT COUNT(*) FROM problems p
            WHERE p.is_visible = 1
              AND EXISTS (
                  SELECT 1 FROM submissions s
                   WHERE s.problem_id = p.id AND s.status = 'AC'
              )) AS passed_problem_count
        """
    ).fetchone()
    return render_template(
        "index.html",
        problems=problems,
        stats=stats,
        all_tags=all_tags,
        collections=collections,
        filters={"q": query, "tag": tag},
        pagination={
            "page": page,
            "page_size": PAGE_SIZE,
            "total": total_problems,
            "total_pages": total_pages,
        },
    )


@public_bp.get("/collections")
def collection_list():
    """公开合集列表。合集只是题目分组，不影响首页题目列表。"""
    db = get_db()
    collections = db.execute(
        """
        SELECT c.*,
               (SELECT COUNT(*)
                  FROM collection_problems cp
                  JOIN problems p ON p.id = cp.problem_id AND p.is_visible = 1
                 WHERE cp.collection_id = c.id) AS problem_count
          FROM collections c
         WHERE c.is_visible = 1
         ORDER BY c.id
        """
    ).fetchall()
    return render_template("collections.html", collections=collections)


@public_bp.get("/collections/<int:collection_id>")
def collection_detail(collection_id: int):
    """合集详情：展示合集内的可见题目。"""
    db = get_db()
    collection = db.execute(
        "SELECT * FROM collections WHERE id = ?",
        (collection_id,),
    ).fetchone()
    if collection is None:
        abort(404)
    if not collection["is_visible"] and not is_admin():
        abort(404)
    problems = db.execute(
        """
        SELECT p.*,
               cp.position,
               (SELECT COUNT(*) FROM test_cases t WHERE t.problem_id = p.id) AS test_count,
               (SELECT COUNT(*) FROM submissions s WHERE s.problem_id = p.id) AS submission_count,
               (SELECT COUNT(*) FROM submissions s
                 WHERE s.problem_id = p.id AND s.status = 'AC') AS ac_count,
               (SELECT GROUP_CONCAT(t.name, ',')
                  FROM problem_tags pt
                  JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.problem_id = p.id) AS tag_names
          FROM collection_problems cp
          JOIN problems p ON p.id = cp.problem_id AND p.is_visible = 1
         WHERE cp.collection_id = ?
         ORDER BY cp.position, p.id
        """,
        (collection_id,),
    ).fetchall()
    return render_template(
        "collection_detail.html",
        collection=collection,
        problems=problems,
    )


@public_bp.get("/contests")
def contest_list():
    """公开比赛列表。

    排序：进行中的比赛排最前，其次是未开始的（按开始时间升序），
    然后是“时间待定”的比赛，最后是已结束的（按结束时间倒序）。
    """
    db = get_db()
    rows = db.execute(
        """
        SELECT c.*,
               (SELECT COUNT(*) FROM contest_problems cp WHERE cp.contest_id = c.id) AS problem_count,
               (SELECT COUNT(*) FROM submissions s WHERE s.contest_id = c.id) AS submission_count
          FROM contests c
         WHERE c.is_visible = 1
        """
    ).fetchall()
    contests = []
    for row in rows:
        item = dict(row)
        item["status"] = contest_status(item)
        item["status_label"] = contest_status_label(item["status"])
        item["format_name"] = format_name(item["format"])
        item["is_tbd"] = 1 if item["status"] == "tbd" else 0
        contests.append(item)

    running = [c for c in contests if c["status"] == "running"]
    upcoming = sorted(
        [c for c in contests if c["status"] == "upcoming"],
        key=lambda c: c.get("start_at") or "",
    )
    tbd = [c for c in contests if c["status"] == "tbd"]
    ended = sorted(
        [c for c in contests if c["status"] == "ended"],
        key=lambda c: c.get("end_at") or "",
        reverse=True,
    )
    contests = running + upcoming + tbd + ended
    return render_template("contests.html", contests=contests)


@public_bp.get("/contests/<int:contest_id>")
def contest_detail(contest_id: int):
    """比赛详情和题目列表。"""
    db = get_db()
    contest = db.execute("SELECT * FROM contests WHERE id = ?", (contest_id,)).fetchone()
    if contest is None:
        abort(404)
    if not contest["is_visible"] and not is_admin():
        abort(404)
    contest_data = dict(contest)
    status = contest_status(contest_data)
    contest_data["status"] = status
    contest_data["status_label"] = contest_status_label(status)
    contest_data["format_name"] = format_name(contest_data["format"])
    contest_data["results_hidden"] = status == "running"
    contest_data["is_tbd"] = 1 if status == "tbd" else 0
    # 时间待定时没有开始时间，模板里统一按“可作答/不可作答”判断。
    contest_data["accessible"] = status in ("running", "ended")

    problems = db.execute(
        """
        SELECT p.*, cp.position, cp.score AS contest_score,
               (SELECT COUNT(*) FROM test_cases t WHERE t.problem_id = p.id) AS test_count,
               (SELECT COUNT(*) FROM submissions s WHERE s.problem_id = p.id) AS submission_count,
               (SELECT GROUP_CONCAT(t.name, ',')
                  FROM problem_tags pt JOIN tags t ON t.id = pt.tag_id
                 WHERE pt.problem_id = p.id) AS tag_names
          FROM contest_problems cp
          JOIN problems p ON p.id = cp.problem_id
         WHERE cp.contest_id = ?
         ORDER BY cp.position, p.id
        """,
        (contest_id,),
    ).fetchall()

    return render_template(
        "contest_detail.html",
        contest=contest_data,
        problems=problems,
        contest_can_submit=(status == "running"),
    )


@public_bp.get("/contests/<int:contest_id>/standings")
def contest_standings(contest_id: int):
    """ACM 罚时榜 / 蓝桥杯分数榜。"""
    db = get_db()
    contest = db.execute("SELECT * FROM contests WHERE id = ?", (contest_id,)).fetchone()
    if contest is None:
        abort(404)
    if not contest["is_visible"] and not is_admin():
        abort(404)
    contest_data = dict(contest)
    status = contest_status(contest_data)
    contest_data["status"] = status
    contest_data["status_label"] = contest_status_label(status)
    contest_data["format_name"] = format_name(contest_data["format"])
    contest_data["results_hidden"] = (
        status == "running" and contest_data["format"] == "LANQIAO" and not is_admin()
    )
    contest_data["is_tbd"] = 1 if status == "tbd" else 0

    submissions = db.execute(
        """
        SELECT username, problem_id, status, score, created_at
          FROM submissions
         WHERE contest_id = ?
         ORDER BY username, problem_id, created_at, id
        """,
        (contest_id,),
    ).fetchall()

    standings = []
    # 时间待定：还没有开始时间，无法计算 ACM 罚时，直接给空榜。
    if status == "tbd":
        standings = []
    elif contest_data["format"] == "ACM":
        users: dict[str, dict] = {}
        for s in submissions:
            user = users.setdefault(
                s["username"],
                {"username": s["username"], "solved": 0, "penalty": 0, "wrong": {}, "solved_ids": set()},
            )
            pid = s["problem_id"]
            if pid in user["solved_ids"]:
                continue
            if s["status"] == "AC":
                minutes = max(
                    0,
                    int(
                        (parse_datetime(s["created_at"]) - parse_datetime(contest_data["start_at"]))
                        .total_seconds()
                        // 60
                    ),
                )
                user["penalty"] += minutes + 20 * user["wrong"].get(pid, 0)
                user["solved"] += 1
                user["solved_ids"].add(pid)
            else:
                user["wrong"][pid] = user["wrong"].get(pid, 0) + 1
        standings = sorted(
            users.values(),
            key=lambda u: (-u["solved"], u["penalty"], u["username"]),
        )
    else:
        users: dict[str, dict] = {}
        for s in submissions:
            user = users.setdefault(
                s["username"],
                {"username": s["username"], "total_score": 0, "last_time": "", "best": {}},
            )
            pid = s["problem_id"]
            if int(s["score"] or 0) > user["best"].get(pid, 0):
                user["best"][pid] = int(s["score"] or 0)
            if s["created_at"] > user["last_time"]:
                user["last_time"] = s["created_at"]
        for user in users.values():
            user["total_score"] = sum(user["best"].values())
        standings = sorted(
            users.values(),
            key=lambda u: (-u["total_score"], u["last_time"], u["username"]),
        )

    return render_template(
        "contest_standings.html",
        contest=contest_data,
        standings=standings,
    )


@public_bp.get("/contests/<int:contest_id>/problems/<int:problem_id>")
def contest_problem(contest_id: int, problem_id: int):
    """比赛内题目页，复用普通题目编辑器，但提交带 contest_id。"""
    db = get_db()
    contest = db.execute("SELECT * FROM contests WHERE id = ?", (contest_id,)).fetchone()
    if contest is None:
        abort(404)
    if not contest["is_visible"] and not is_admin():
        abort(404)
    member = db.execute(
        "SELECT 1 FROM contest_problems WHERE contest_id = ? AND problem_id = ?",
        (contest_id, problem_id),
    ).fetchone()
    if member is None:
        abort(404)

    status = contest_status(contest)
    # 未开始或时间待定时，普通用户看不到比赛内题目（管理员例外，便于检查）。
    if status in ("upcoming", "tbd") and not is_admin():
        abort(404)

    problem = db.execute("SELECT * FROM problems WHERE id = ?", (problem_id,)).fetchone()
    if problem is None:
        abort(404)

    test_count = db.execute(
        "SELECT COUNT(*) AS n FROM test_cases WHERE problem_id = ?", (problem_id,)
    ).fetchone()["n"]
    recent_submissions = db.execute(
        """
        SELECT id, username, status, passed_cases, total_cases, time_ms, created_at
          FROM submissions
         WHERE contest_id = ? AND problem_id = ?
         ORDER BY id DESC
         LIMIT 8
        """,
        (contest_id, problem_id),
    ).fetchall()
    problem_tags = [
        row["name"]
        for row in db.execute(
            """
            SELECT t.name FROM problem_tags pt JOIN tags t ON t.id = pt.tag_id
             WHERE pt.problem_id = ? ORDER BY t.name COLLATE NOCASE
            """,
            (problem_id,),
        ).fetchall()
    ]
    return render_template(
        "problem.html",
        problem=problem,
        test_count=test_count,
        recent_submissions=recent_submissions,
        problem_tags=[],
        contest=contest,
        contest_format_name=format_name(contest["format"]),
        contest_status_label=contest_status_label(status),
        contest_can_submit=(status == "running"),
        contest_hide_recent=(status == "running" and not is_admin()),
    )


@public_bp.get("/problem/<int:problem_id>")
def problem_detail(problem_id: int):
    """题目详情 + 提交表单。"""
    db = get_db()
    problem = db.execute("SELECT * FROM problems WHERE id = ?", (problem_id,)).fetchone()
    if problem is None:
        abort(404)
    if not problem["is_visible"] and not is_admin():
        abort(404)

    test_count = db.execute(
        "SELECT COUNT(*) AS n FROM test_cases WHERE problem_id = ?", (problem_id,)
    ).fetchone()["n"]
    recent_submissions = db.execute(
        """
        SELECT id, username, status, passed_cases, total_cases, time_ms, created_at
          FROM submissions
         WHERE problem_id = ?
         ORDER BY id DESC
         LIMIT 10
        """,
        (problem_id,),
    ).fetchall()
    problem_tags = [
        row["name"]
        for row in db.execute(
            """
            SELECT t.name
              FROM problem_tags pt
              JOIN tags t ON t.id = pt.tag_id
             WHERE pt.problem_id = ?
             ORDER BY t.name COLLATE NOCASE
            """,
            (problem_id,),
        ).fetchall()
    ]

    return render_template(
        "problem.html",
        problem=problem,
        test_count=test_count,
        recent_submissions=recent_submissions,
        problem_tags=problem_tags,
    )


@public_bp.get("/submissions")
def submission_list():
    """公开提交记录列表，支持按题目、用户名、状态筛选。"""
    db = get_db()
    problem_id = request.args.get("problem_id", type=int)
    status = (request.args.get("status") or "").strip().upper()
    username = (request.args.get("username") or "").strip()[:64]

    # 普通用户列表只展示可见题目或公开比赛内的提交，避免泄露其他隐藏题目。
    # 比赛进行中的提交暂不进入公开列表，避免提前看到结果。
    where = [
        "(p.is_visible = 1 OR (s.contest_id IS NOT NULL AND c.is_visible = 1))",
        "(s.contest_id IS NULL OR c.end_at <= ?)",
    ]
    params: list[object] = [now_local().isoformat(timespec="seconds")]
    if problem_id:
        where.append("s.problem_id = ?")
        params.append(problem_id)
    if status in C.STATUS_LABELS:
        where.append("s.status = ?")
        params.append(status)
    if username:
        where.append("s.username LIKE ?")
        params.append(f"%{username}%")

    submissions = db.execute(
        f"""
        SELECT s.id, s.problem_id, s.username, s.status, s.passed_cases,
               s.total_cases, s.time_ms, s.created_at, s.judged_at,
               p.title AS problem_title
          FROM submissions s
          JOIN problems p ON p.id = s.problem_id
          LEFT JOIN contests c ON c.id = s.contest_id
         WHERE {' AND '.join(where)}
         ORDER BY s.id DESC
         LIMIT 100
        """,
        params,
    ).fetchall()

    problems = db.execute(
        """
        SELECT id, title, is_visible
          FROM problems
         WHERE is_visible = 1
         ORDER BY id
        """
    ).fetchall()

    return render_template(
        "submissions.html",
        submissions=submissions,
        problems=problems,
        filters={
            "problem_id": problem_id,
            "status": status,
            "username": username,
        },
        admin_view=False,
    )


@public_bp.get("/submission/<int:submission_id>")
def submission_detail(submission_id: int):
    """单次提交详情：总体结果、每个测试点状态、代码与编译输出。"""
    db = get_db()
    submission = db.execute(
        """
        SELECT s.*, p.title AS problem_title, p.is_visible AS problem_visible,
               p.time_limit_ms AS problem_time_limit_ms,
               c.is_visible AS contest_visible, c.format AS contest_format,
               c.start_at AS contest_start_at, c.end_at AS contest_end_at
          FROM submissions s
          JOIN problems p ON p.id = s.problem_id
          LEFT JOIN contests c ON c.id = s.contest_id
         WHERE s.id = ?
        """,
        (submission_id,),
    ).fetchone()
    if submission is None:
        abort(404)
    if not submission["problem_visible"] and not submission["contest_visible"] and not is_admin():
        abort(404)

    hide_contest_result = False
    hide_case_results = False
    if submission["contest_id"] and not is_admin():
        contest = {
            "format": submission["contest_format"],
            "start_at": submission["contest_start_at"],
            "end_at": submission["contest_end_at"],
        }
        if contest_status(contest) == "running":
            if submission["contest_format"] == "LANQIAO":
                hide_contest_result = True
            elif submission["contest_format"] == "ACM":
                hide_case_results = True

    cases = db.execute(
        """
        SELECT case_no, status, time_ms, message, actual_output
          FROM submission_cases
         WHERE submission_id = ?
         ORDER BY case_no
        """,
        (submission_id,),
    ).fetchall()

    return render_template(
        "submission.html",
        submission=submission,
        cases=cases,
        is_running=submission["status"] in C.RUNNING_STATUSES,
        hide_contest_result=hide_contest_result,
        hide_case_results=hide_case_results,
    )


@public_bp.get("/healthz")
def healthz():
    """轻量健康检查；也方便确认 g++ 是否被识别。"""
    response = jsonify(
        {
            "ok": True,
            "gxx_ready": bool(current_app.config.get("GXX")),
            "database": current_app.config.get("DATABASE"),
        }
    )
    response.headers["Cache-Control"] = "no-store"
    return response
