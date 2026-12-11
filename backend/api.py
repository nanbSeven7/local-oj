"""前端使用的 JSON API。

* POST /api/submissions       创建提交并异步排队
* GET  /api/submissions/<id>  轮询判题结果
* POST /api/debug             使用自定义输入编译并运行一次，不写入提交记录
"""

from __future__ import annotations

import re
from datetime import datetime

from flask import Blueprint, current_app, jsonify, request

from . import constants as C
from .auth import is_admin
from .contests import contest_status
from .db import get_db

api_bp = Blueprint("api", __name__)

MAX_SOURCE_LENGTH = 100_000
MAX_USERNAME_LENGTH = 32
MAX_DEBUG_INPUT_LENGTH = 1_000_000
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def _error(message: str, status: int = 400):
    return jsonify({"error": message}), status


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@api_bp.get("/progress")
def get_progress():
    """按昵称返回每道题的做题进度，用于首页的 AC 状态标记。

    这是本地 OJ，没有账号登录，因此以提交时填写的昵称为身份。没有昵称时
    使用“匿名”。只返回 visible 题目，避免暴露隐藏题。
    """
    username = (request.args.get("username") or "").strip()
    username = _CONTROL_CHARS.sub("", username)[:MAX_USERNAME_LENGTH] or "匿名"

    db = get_db()
    rows = db.execute(
        """
        SELECT p.id,
               COUNT(s.id) AS attempts,
               COALESCE(MAX(CASE WHEN s.status = 'AC' THEN 1 ELSE 0 END), 0) AS accepted
          FROM problems p
          LEFT JOIN submissions s
                 ON s.problem_id = p.id AND s.username = ?
         WHERE p.is_visible = 1
         GROUP BY p.id
         ORDER BY p.id
        """,
        (username,),
    ).fetchall()

    response = jsonify(
        {
            "username": username,
            "problems": {
                str(row["id"]): {
                    "attempts": row["attempts"],
                    "accepted": bool(row["accepted"]),
                    "attempted": row["attempts"] > 0,
                }
                for row in rows
            },
        }
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@api_bp.post("/debug")
def debug_run():
    """用自定义输入调试代码；结果只返回给当前页面，不创建 submission。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = request.form

    try:
        problem_id = int(payload.get("problem_id", 0))
    except (TypeError, ValueError):
        return _error("problem_id 必须是整数")
    try:
        contest_id = int(payload.get("contest_id") or 0)
    except (TypeError, ValueError):
        return _error("contest_id 必须是整数")

    source_code = str(payload.get("source_code") or "")
    input_data = str(payload.get("input") or "")

    if problem_id <= 0:
        return _error("缺少有效的题目编号")
    if not source_code.strip():
        return _error("代码不能为空")
    if len(source_code) > MAX_SOURCE_LENGTH:
        return _error(f"代码过长（最多 {MAX_SOURCE_LENGTH} 字符）")
    if "\x00" in source_code:
        return _error("代码中不能包含 NUL 字符")
    if len(input_data) > MAX_DEBUG_INPUT_LENGTH:
        return _error(f"调试输入过长（最多 {MAX_DEBUG_INPUT_LENGTH} 字符）")

    db = get_db()
    problem = db.execute(
        "SELECT id, title, time_limit_ms, is_visible FROM problems WHERE id = ?",
        (problem_id,),
    ).fetchone()
    if problem is None:
        return _error("题目不存在", 404)

    contest = None
    if contest_id:
        contest = db.execute(
            "SELECT * FROM contests WHERE id = ? AND is_visible = 1", (contest_id,)
        ).fetchone()
        if contest is None:
            return _error("比赛不存在", 404)
        if contest_status(contest) != "running":
            return _error("比赛不在进行中，不能调试")
        member = db.execute(
            "SELECT 1 FROM contest_problems WHERE contest_id = ? AND problem_id = ?",
            (contest_id, problem_id),
        ).fetchone()
        if member is None:
            return _error("这道题不在该比赛中")
    if not problem["is_visible"] and contest is None:
        return _error("题目不存在", 404)

    result = current_app.extensions["judge"].debug(
        source_code=source_code,
        input_data=input_data,
        time_limit_ms=int(problem["time_limit_ms"]),
    )
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response


@api_bp.post("/submissions")
def create_submission():
    """接收代码，写入数据库，然后交给后台判题线程。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = request.form

    try:
        problem_id = int(payload.get("problem_id", 0))
    except (TypeError, ValueError):
        return _error("problem_id 必须是整数")
    try:
        contest_id = int(payload.get("contest_id") or 0)
    except (TypeError, ValueError):
        return _error("contest_id 必须是整数")

    username = str(payload.get("username") or "").strip()
    username = _CONTROL_CHARS.sub("", username)[:MAX_USERNAME_LENGTH] or "匿名"
    source_code = str(payload.get("source_code") or "")

    if problem_id <= 0:
        return _error("缺少有效的题目编号")
    if not source_code.strip():
        return _error("代码不能为空")
    if len(source_code) > MAX_SOURCE_LENGTH:
        return _error(f"代码过长（最多 {MAX_SOURCE_LENGTH} 字符）")
    if "\x00" in source_code:
        return _error("代码中不能包含 NUL 字符")

    db = get_db()
    problem = db.execute(
        "SELECT id, title, is_visible FROM problems WHERE id = ?", (problem_id,)
    ).fetchone()
    if problem is None:
        return _error("题目不存在", 404)

    contest = None
    if contest_id:
        contest = db.execute(
            "SELECT * FROM contests WHERE id = ? AND is_visible = 1", (contest_id,)
        ).fetchone()
        if contest is None:
            return _error("比赛不存在", 404)
        if contest_status(contest) != "running":
            return _error("比赛不在进行中，不能提交")
        member = db.execute(
            "SELECT 1 FROM contest_problems WHERE contest_id = ? AND problem_id = ?",
            (contest_id, problem_id),
        ).fetchone()
        if member is None:
            return _error("这道题不在该比赛中")
    if not problem["is_visible"] and contest is None:
        return _error("题目不存在", 404)

    test_count = db.execute(
        "SELECT COUNT(*) AS n FROM test_cases WHERE problem_id = ?", (problem_id,)
    ).fetchone()["n"]
    if test_count == 0:
        return _error("该题目还没有配置测试点，暂时无法提交")

    cursor = db.execute(
        """
        INSERT INTO submissions
            (problem_id, username, language, source_code, status, total_cases,
             contest_id, created_at)
        VALUES (?, ?, 'C++', ?, 'PENDING', ?, ?, ?)
        """,
        (problem_id, username, source_code, test_count, contest_id or None, _now_iso()),
    )
    submission_id = int(cursor.lastrowid)
    db.commit()

    try:
        current_app.extensions["judge"].enqueue(submission_id)
    except Exception as exc:  # noqa: BLE001
        current_app.logger.exception("提交 #%s 入队失败", submission_id)
        db.execute(
            "UPDATE submissions SET status = 'SE', message = ?, judged_at = ? WHERE id = ?",
            (f"提交入队失败：{exc}", _now_iso(), submission_id),
        )
        db.commit()
        return _error("判题队列不可用，请检查服务日志", 500)

    response = jsonify(
        {
            "id": submission_id,
            "contest_id": contest_id or None,
            "status": C.PENDING,
            "status_label": C.STATUS_LABELS[C.PENDING],
            "url": f"/submission/{submission_id}",
            "poll_url": f"/api/submissions/{submission_id}",
        }
    )
    response.status_code = 202
    response.headers["Cache-Control"] = "no-store"
    return response


@api_bp.get("/submissions/<int:submission_id>")
def get_submission(submission_id: int):
    """返回提交状态和测试点摘要，供题目页轮询。

    不返回隐藏测试点的输入、标准答案或用户完整输出；管理员可以在提交详情页
    查看实际输出。这样普通用户无法通过 API 直接拿到隐藏数据。
    """
    db = get_db()
    submission = db.execute(
        """
        SELECT s.id, s.problem_id, s.username, s.status, s.passed_cases,
               s.total_cases, s.time_ms, s.message, s.compile_output,
               s.created_at, s.judged_at, s.contest_id, s.score,
               p.title AS problem_title
          FROM submissions s
          JOIN problems p ON p.id = s.problem_id
          LEFT JOIN contests c ON c.id = s.contest_id
         WHERE s.id = ?
           AND (p.is_visible = 1
                OR (s.contest_id IS NOT NULL AND c.is_visible = 1))
        """,
        (submission_id,),
    ).fetchone()
    if submission is None:
        return _error("提交不存在", 404)

    contest = None
    if submission["contest_id"]:
        contest = db.execute(
            "SELECT * FROM contests WHERE id = ?", (submission["contest_id"],)
        ).fetchone()

    hide_during_contest = False
    acm_hide_cases = False
    if contest is not None and not is_admin():
        status = contest_status(contest)
        if status == "running":
            if contest["format"] == "LANQIAO":
                hide_during_contest = True
            elif contest["format"] == "ACM":
                acm_hide_cases = True

    cases = db.execute(
        """
        SELECT case_no, status, time_ms, message
          FROM submission_cases
         WHERE submission_id = ?
         ORDER BY case_no
        """,
        (submission_id,),
    ).fetchall()

    if hide_during_contest:
        return jsonify(
            {
                "id": submission["id"],
                "problem_id": submission["problem_id"],
                "problem_title": submission["problem_title"],
                "contest_id": submission["contest_id"],
                "score": None,
                "username": submission["username"],
                "status": "PENDING",
                "status_label": "比赛中（结果暂不公开）",
                "passed_cases": 0,
                "total_cases": submission["total_cases"],
                "time_ms": None,
                "message": "蓝桥杯比赛进行中，比赛结束后统一公布判题结果和分数。",
                "compile_output": "",
                "created_at": submission["created_at"],
                "judged_at": None,
                "finished": True,
                "hidden_result": True,
                "cases": [],
            }
        )

    response = jsonify(
        {
            "id": submission["id"],
            "problem_id": submission["problem_id"],
            "problem_title": submission["problem_title"],
            "contest_id": submission["contest_id"],
            "score": submission["score"] if not acm_hide_cases else None,
            "username": submission["username"],
            "status": submission["status"],
            "status_label": C.STATUS_LABELS.get(
                submission["status"], submission["status"]
            ),
            "passed_cases": submission["passed_cases"],
            "total_cases": submission["total_cases"],
            "time_ms": submission["time_ms"],
            "message": (
                "判题完成，比赛进行中不显示测试点明细。"
                if acm_hide_cases else submission["message"]
            ),
            "compile_output": "" if acm_hide_cases else submission["compile_output"],
            "created_at": submission["created_at"],
            "judged_at": submission["judged_at"],
            "finished": submission["status"] in C.FINAL_STATUSES,
            "cases": [] if acm_hide_cases else [
                {
                    "case_no": row["case_no"],
                    "status": row["status"],
                    "status_label": C.STATUS_LABELS.get(row["status"], row["status"]),
                    "time_ms": row["time_ms"],
                    "message": row["message"],
                }
                for row in cases
            ],
        }
    )
    response.headers["Cache-Control"] = "no-store"
    return response
