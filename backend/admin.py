"""管理员页面与操作。

管理员用环境变量中的单一账号登录，可以：
* 创建/编辑题目；
* 配置任意多组隐藏测试点；
* 显示/隐藏题目；
* 删除题目（会级联删除该题提交记录）；
* 查看全部提交并重新判题。
"""

from __future__ import annotations

import hmac
import re
import sqlite3
from datetime import datetime, timedelta

from .contests import (
    contest_status,
    contest_status_label,
    end_from_start,
    normalize_datetime,
    parse_datetime,
)

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from . import constants as C
from .auth import admin_required, is_admin
from .db import (
    all_tag_names,
    cleanup_orphan_tags,
    get_db,
    set_problem_tags,
)

admin_bp = Blueprint("admin", __name__)

MAX_TITLE_LENGTH = 200
MAX_TEXT_LENGTH = 100_000
MAX_TEST_CASES = 500
MAX_TAGS = 20
MAX_TAG_LENGTH = 30
MAX_COLLECTION_NAME = 80
MAX_COLLECTION_DESCRIPTION = 2000


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _blank_problem() -> dict:
    return {
        "id": None,
        "title": "",
        "description": "",
        "input_format": "",
        "output_format": "",
        "sample_input": "",
        "sample_output": "",
        "hint": "",
        "time_limit_ms": 1000,
        "is_visible": 1,
        "tags": [],
    }


def _text(value: str | None, limit: int = MAX_TEXT_LENGTH) -> str:
    """统一换行并限制长度；保留空行和缩进。"""
    value = (value or "").replace("\r\n", "\n").replace("\r", "\n")
    return value[:limit]


def _parse_tag_names(raw: str) -> tuple[list[str], list[str]]:
    """解析逗号分隔的标签串。

    支持中文逗号；标签名两端空白会被去掉，不区分大小写去重。
    返回 (标签列表, 错误列表)。
    """
    tags: list[str] = []
    errors: list[str] = []
    seen: set[str] = set()

    for part in re.split(r"[,，]", raw or ""):
        name = part.strip()
        if not name:
            continue
        if len(name) > MAX_TAG_LENGTH:
            errors.append(f"单个标签不能超过 {MAX_TAG_LENGTH} 个字符：{name[:20]}…")
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        tags.append(name)

    if len(tags) > MAX_TAGS:
        errors.append(f"每道题最多设置 {MAX_TAGS} 个标签。")
        tags = tags[:MAX_TAGS]
    return tags, errors


def _tag_options(db) -> list[str]:
    """管理员标签输入框的候选项。"""
    return all_tag_names(db)


def _parse_problem_form() -> tuple[dict, list[dict], list[str]]:
    """从表单读取题目和测试点。

    返回 (problem, cases, errors)。即使有错误也返回已填写的内容，方便回显。
    """
    problem = _blank_problem()
    problem["title"] = (request.form.get("title") or "").strip()
    problem["description"] = _text(request.form.get("description"))
    problem["input_format"] = _text(request.form.get("input_format"))
    problem["output_format"] = _text(request.form.get("output_format"))
    problem["sample_input"] = _text(request.form.get("sample_input"))
    problem["sample_output"] = _text(request.form.get("sample_output"))
    problem["hint"] = _text(request.form.get("hint"))
    problem["is_visible"] = 1 if request.form.get("is_visible") else 0

    errors: list[str] = []
    if not problem["title"]:
        errors.append("题目标题不能为空。")
    elif len(problem["title"]) > MAX_TITLE_LENGTH:
        errors.append(f"题目标题不能超过 {MAX_TITLE_LENGTH} 个字符。")

    try:
        time_limit_ms = int(request.form.get("time_limit_ms", "1000"))
    except (TypeError, ValueError):
        time_limit_ms = 0
    if not 100 <= time_limit_ms <= 60_000:
        errors.append("时间限制必须是 100 到 60000 之间的整数（毫秒）。")
    problem["time_limit_ms"] = time_limit_ms or 1000

    tags, tag_errors = _parse_tag_names(request.form.get("tags", ""))
    problem["tags"] = tags
    errors.extend(tag_errors)

    inputs = request.form.getlist("case_input")
    outputs = request.form.getlist("case_output")
    if len(inputs) != len(outputs):
        errors.append("测试点输入与标准答案数量不一致，请刷新页面后重试。")
    if not inputs:
        errors.append("至少需要配置一个测试点。")
    if len(inputs) > MAX_TEST_CASES:
        errors.append(f"测试点数量不能超过 {MAX_TEST_CASES} 个。")

    cases: list[dict] = []
    for index, (case_input, case_output) in enumerate(zip(inputs, outputs), start=1):
        cases.append(
            {
                "case_no": index,
                "input_data": _text(case_input),
                "expected_output": _text(case_output),
            }
        )

    return problem, cases, errors


@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    """管理员登录。账号密码来自环境变量，默认 admin / admin123。"""
    if is_admin():
        return redirect(url_for("admin.dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        expected_username = current_app.config["ADMIN_USERNAME"]
        expected_password = current_app.config["ADMIN_PASSWORD"]

        # 两个字段都比较，避免因为短路让响应时间泄露“用户名是否正确”。
        username_ok = hmac.compare_digest(username, expected_username)
        password_ok = hmac.compare_digest(password, expected_password)
        if username_ok and password_ok:
            session.clear()
            session["is_admin"] = True
            session.permanent = True
            flash("登录成功。", "success")
            return redirect(url_for("admin.dashboard"))

        flash("用户名或密码错误。", "error")
        return render_template("admin_login.html"), 401

    return render_template("admin_login.html")


@admin_bp.post("/logout")
def logout():
    """退出管理员登录。"""
    session.clear()
    flash("已退出管理员登录。", "success")
    return redirect(url_for("public.index"))


@admin_bp.get("/")
@admin_required
def dashboard():
    """管理员首页：题目管理入口和判题环境状态。"""
    db = get_db()
    problems = db.execute(
        """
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
         ORDER BY p.id
        """
    ).fetchall()
    stats = db.execute(
        """
        SELECT
          (SELECT COUNT(*) FROM problems) AS problem_count,
          (SELECT COUNT(*) FROM submissions) AS submission_count,
          (SELECT COUNT(*) FROM submissions WHERE status IN ('PENDING', 'JUDGING'))
              AS running_count
        """
    ).fetchone()
    return render_template(
        "admin_dashboard.html", problems=problems, stats=stats
    )


def _collection_problems(db):
    return db.execute(
        "SELECT id, title, is_visible FROM problems ORDER BY id"
    ).fetchall()


def _parse_collection_form(db):
    name = _text(request.form.get("name"), MAX_COLLECTION_NAME)
    description = _text(request.form.get("description"), MAX_COLLECTION_DESCRIPTION)
    is_visible = 1 if request.form.get("is_visible") else 0
    valid_ids = {row["id"] for row in _collection_problems(db)}
    problem_ids: list[int] = []
    for raw in request.form.getlist("problem_ids"):
        try:
            problem_id = int(raw)
        except (TypeError, ValueError):
            continue
        if problem_id in valid_ids and problem_id not in problem_ids:
            problem_ids.append(problem_id)

    errors = []
    if not name:
        errors.append("合集名称不能为空。")
    return {
        "name": name,
        "description": description,
        "is_visible": is_visible,
        "problem_ids": problem_ids,
    }, errors


def _render_collection_form(collection, problem_ids, mode: str):
    return render_template(
        "admin_collection_form.html",
        collection=collection,
        selected_ids=set(problem_ids),
        problems=_collection_problems(get_db()),
        mode=mode,
    )


@admin_bp.get("/collections")
@admin_required
def collections_dashboard():
    db = get_db()
    collections = db.execute(
        """
        SELECT c.*,
               (SELECT COUNT(*) FROM collection_problems cp
                 WHERE cp.collection_id = c.id) AS problem_count
          FROM collections c
         ORDER BY c.id
        """
    ).fetchall()
    return render_template("admin_collections.html", collections=collections)


@admin_bp.route("/collections/new", methods=["GET", "POST"])
@admin_required
def create_collection():
    db = get_db()
    collection = {"name": "", "description": "", "is_visible": 1}
    selected_ids: list[int] = []
    if request.method == "POST":
        data, errors = _parse_collection_form(db)
        collection = {
            "name": data["name"],
            "description": data["description"],
            "is_visible": data["is_visible"],
        }
        selected_ids = data["problem_ids"]
        if not errors:
            now = _now_iso()
            try:
                with db:
                    cur = db.execute(
                        """
                        INSERT INTO collections
                            (name, description, is_visible, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (data["name"], data["description"], data["is_visible"], now, now),
                    )
                    collection_id = int(cur.lastrowid)
                    for position, problem_id in enumerate(data["problem_ids"]):
                        db.execute(
                            """
                            INSERT INTO collection_problems
                                (collection_id, problem_id, position)
                            VALUES (?, ?, ?)
                            """,
                            (collection_id, problem_id, position),
                        )
                flash("合集已创建。", "success")
                return redirect(url_for("admin.collections_dashboard"))
            except sqlite3.IntegrityError:
                errors.append("合集名称已存在，请换一个名称。")
        for error in errors:
            flash(error, "error")

    return _render_collection_form(collection, selected_ids, "new")


@admin_bp.route("/collections/<int:collection_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_collection(collection_id: int):
    db = get_db()
    collection = db.execute(
        "SELECT * FROM collections WHERE id = ?", (collection_id,)
    ).fetchone()
    if collection is None:
        abort(404)

    selected_ids = [
        row["problem_id"]
        for row in db.execute(
            "SELECT problem_id FROM collection_problems WHERE collection_id = ? ORDER BY position, problem_id",
            (collection_id,),
        ).fetchall()
    ]

    if request.method == "POST":
        data, errors = _parse_collection_form(db)
        collection = {
            "id": collection_id,
            "name": data["name"],
            "description": data["description"],
            "is_visible": data["is_visible"],
        }
        selected_ids = data["problem_ids"]
        if not errors:
            now = _now_iso()
            try:
                with db:
                    db.execute(
                        """
                        UPDATE collections
                           SET name = ?, description = ?, is_visible = ?, updated_at = ?
                         WHERE id = ?
                        """,
                        (data["name"], data["description"], data["is_visible"], now, collection_id),
                    )
                    db.execute(
                        "DELETE FROM collection_problems WHERE collection_id = ?",
                        (collection_id,),
                    )
                    for position, problem_id in enumerate(data["problem_ids"]):
                        db.execute(
                            """
                            INSERT INTO collection_problems
                                (collection_id, problem_id, position)
                            VALUES (?, ?, ?)
                            """,
                            (collection_id, problem_id, position),
                        )
                flash("合集已更新。", "success")
                return redirect(url_for("admin.collections_dashboard"))
            except sqlite3.IntegrityError:
                errors.append("合集名称已存在，请换一个名称。")
        for error in errors:
            flash(error, "error")

    return _render_collection_form(collection, selected_ids, "edit")


@admin_bp.post("/collections/<int:collection_id>/delete")
@admin_required
def delete_collection(collection_id: int):
    db = get_db()
    collection = db.execute(
        "SELECT name FROM collections WHERE id = ?", (collection_id,)
    ).fetchone()
    if collection is None:
        abort(404)
    with db:
        db.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
    flash(f"合集「{collection['name']}」已删除。", "success")
    return redirect(url_for("admin.collections_dashboard"))


def _contest_options(db):
    return db.execute(
        """
        SELECT p.id, p.title, p.is_visible,
               (SELECT COUNT(*) FROM test_cases t WHERE t.problem_id = p.id) AS test_count
          FROM problems p
         ORDER BY p.id
        """
    ).fetchall()


def _parse_contest_form(db):
    title = _text(request.form.get("title"), MAX_TITLE_LENGTH)
    description = _text(request.form.get("description"), MAX_TEXT_LENGTH)
    is_tbd = 1 if request.form.get("is_tbd") else 0
    start_raw = (request.form.get("start_at") or "").strip()
    start = None
    if not is_tbd and start_raw:
        try:
            start = parse_datetime(start_raw)
        except ValueError:
            start = None
    try:
        duration = int(request.form.get("duration_minutes", "120"))
    except ValueError:
        duration = 0
    fmt = (request.form.get("format") or "ACM").strip().upper()
    if fmt not in {"ACM", "LANQIAO"}:
        fmt = "ACM"
    is_visible = 1 if request.form.get("is_visible") else 0

    options = {row["id"]: row for row in _contest_options(db)}
    problem_ids: list[int] = []
    for raw in request.form.getlist("problem_ids"):
        try:
            pid = int(raw)
        except (TypeError, ValueError):
            continue
        if pid in options and pid not in problem_ids:
            problem_ids.append(pid)

    case_scores: dict[str, int] = {}
    problem_scores: dict[int, int] = {}
    if fmt == "LANQIAO":
        for pid in problem_ids:
            count = int(options[pid]["test_count"])
            total = 0
            for case_no in range(1, count + 1):
                raw = request.form.get(f"case_score_{pid}_{case_no}", "0")
                try:
                    value = max(0, min(100000, int(raw)))
                except (TypeError, ValueError):
                    value = 0
                case_scores[f"{pid}_{case_no}"] = value
                total += value
            problem_scores[pid] = total

    errors = []
    if not title:
        errors.append("比赛名称不能为空。")
    if not is_tbd and start is None:
        errors.append("请填写开始时间，或勾选“时间待定，稍后安排”。")
    if not (1 <= duration <= 7 * 24 * 60):
        errors.append("比赛时长必须在 1 到 10080 分钟之间。")
    return {
        "title": title,
        "description": description,
        "start_at": start,
        "end_at": end_from_start(start, duration) if start else None,
        "duration_minutes": duration,
        "format": fmt,
        "is_visible": is_visible,
        "is_tbd": is_tbd,
        "problem_ids": problem_ids,
        "case_scores": case_scores,
        "problem_scores": problem_scores,
    }, errors


def _contest_form_context(contest, problem_ids, case_scores, mode: str):
    db = get_db()
    return {
        "contest": contest,
        "problems": _contest_options(db),
        "selected_ids": set(problem_ids),
        "case_scores": case_scores,
        "mode": mode,
    }


@admin_bp.get("/contests")
@admin_required
def contests_dashboard():
    db = get_db()
    rows = db.execute(
        """
        SELECT c.*,
               (SELECT COUNT(*) FROM contest_problems cp WHERE cp.contest_id = c.id) AS problem_count,
               (SELECT COUNT(*) FROM submissions s WHERE s.contest_id = c.id) AS submission_count
          FROM contests c
        """
    ).fetchall()
    contests = []
    for row in rows:
        item = dict(row)
        item["status"] = contest_status(item)
        item["status_label"] = contest_status_label(item["status"])
        item["is_tbd"] = 1 if item["status"] == "tbd" else 0
        contests.append(item)
    # 待定的排最前（提醒管理员尽快排期），其余按开始时间倒序。
    contests = [c for c in contests if c["is_tbd"]] + sorted(
        [c for c in contests if not c["is_tbd"]],
        key=lambda c: c.get("start_at") or "",
        reverse=True,
    )
    return render_template("admin_contests.html", contests=contests)


@admin_bp.route("/contests/new", methods=["GET", "POST"])
@admin_required
def create_contest():
    db = get_db()
    default_start = datetime.now().astimezone() + timedelta(minutes=10)
    contest = {
        "title": "",
        "description": "",
        "start_at": default_start.isoformat(timespec="seconds"),
        "start_at_input": default_start.strftime("%Y-%m-%dT%H:%M"),
        "duration_minutes": 120,
        "format": "ACM",
        "is_visible": 1,
        "is_tbd": 0,
    }
    selected_ids: list[int] = []
    case_scores: dict[str, int] = {}

    if request.method == "POST":
        data, errors = _parse_contest_form(db)
        contest = {
            "title": data["title"],
            "description": data["description"],
            "start_at": data["start_at"].isoformat(timespec="seconds") if data["start_at"] else "",
            "start_at_input": data["start_at"].strftime("%Y-%m-%dT%H:%M") if data["start_at"] else "",
            "duration_minutes": data["duration_minutes"],
            "format": data["format"],
            "is_visible": data["is_visible"],
            "is_tbd": data["is_tbd"],
        }
        selected_ids = data["problem_ids"]
        case_scores = data["case_scores"]
        if not errors:
            now = _now_iso()
            start_text = (
                data["start_at"].isoformat(timespec="seconds") if data["start_at"] else ""
            )
            end_text = (
                data["end_at"].isoformat(timespec="seconds") if data["end_at"] else ""
            )
            try:
                with db:
                    cur = db.execute(
                        """
                        INSERT INTO contests
                            (title, description, start_at, end_at, duration_minutes,
                             format, is_visible, is_tbd, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            data["title"], data["description"],
                            start_text, end_text,
                            data["duration_minutes"], data["format"], data["is_visible"],
                            data["is_tbd"],
                            now, now,
                        ),
                    )
                    contest_id = int(cur.lastrowid)
                    for position, pid in enumerate(data["problem_ids"]):
                        db.execute(
                            """
                            INSERT INTO contest_problems (contest_id, problem_id, position, score)
                            VALUES (?, ?, ?, ?)
                            """,
                            (contest_id, pid, position, data["problem_scores"].get(pid, 0)),
                        )
                    for key, value in data["case_scores"].items():
                        pid_text, case_text = key.split("_", 1)
                        db.execute(
                            """
                            INSERT INTO contest_case_scores (contest_id, problem_id, case_no, score)
                            VALUES (?, ?, ?, ?)
                            """,
                            (contest_id, int(pid_text), int(case_text), value),
                        )
                flash("比赛已创建。", "success")
                if request.form.get("next_action") == "add_problem":
                    return redirect(
                        url_for("admin.create_problem", contest_id=contest_id)
                    )
                return redirect(url_for("admin.contests_dashboard"))
            except Exception:  # noqa: BLE001
                current_app.logger.exception("创建比赛失败")
                errors.append("创建比赛失败，请查看服务日志。")
        for error in errors:
            flash(error, "error")

    return render_template("admin_contest_form.html", **_contest_form_context(
        contest, selected_ids, case_scores, "new"
    ))


@admin_bp.route("/contests/<int:contest_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_contest(contest_id: int):
    db = get_db()
    existing = db.execute("SELECT * FROM contests WHERE id = ?", (contest_id,)).fetchone()
    if existing is None:
        abort(404)

    selected_ids = [
        row["problem_id"]
        for row in db.execute(
            "SELECT problem_id FROM contest_problems WHERE contest_id = ? ORDER BY position, problem_id",
            (contest_id,),
        ).fetchall()
    ]
    case_scores = {
        f"{row['problem_id']}_{row['case_no']}": row["score"]
        for row in db.execute(
            "SELECT problem_id, case_no, score FROM contest_case_scores WHERE contest_id = ?",
            (contest_id,),
        ).fetchall()
    }
    start = None
    if (existing["start_at"] or "").strip():
        start = parse_datetime(existing["start_at"])
    contest = dict(existing)
    contest["start_at_input"] = start.strftime("%Y-%m-%dT%H:%M") if start else ""

    if request.method == "POST":
        data, errors = _parse_contest_form(db)
        contest = {
            "id": contest_id,
            "title": data["title"],
            "description": data["description"],
            "start_at": data["start_at"].isoformat(timespec="seconds") if data["start_at"] else "",
            "start_at_input": data["start_at"].strftime("%Y-%m-%dT%H:%M") if data["start_at"] else "",
            "duration_minutes": data["duration_minutes"],
            "format": data["format"],
            "is_visible": data["is_visible"],
            "is_tbd": data["is_tbd"],
        }
        selected_ids = data["problem_ids"]
        case_scores = data["case_scores"]
        if not errors:
            now = _now_iso()
            start_text = (
                data["start_at"].isoformat(timespec="seconds") if data["start_at"] else ""
            )
            end_text = (
                data["end_at"].isoformat(timespec="seconds") if data["end_at"] else ""
            )
            try:
                with db:
                    db.execute(
                        """
                        UPDATE contests
                           SET title=?, description=?, start_at=?, end_at=?,
                               duration_minutes=?, format=?, is_visible=?, is_tbd=?, updated_at=?
                         WHERE id=?
                        """,
                        (
                            data["title"], data["description"],
                            start_text, end_text,
                            data["duration_minutes"], data["format"], data["is_visible"],
                            data["is_tbd"],
                            now, contest_id,
                        ),
                    )
                    db.execute("DELETE FROM contest_problems WHERE contest_id=?", (contest_id,))
                    db.execute("DELETE FROM contest_case_scores WHERE contest_id=?", (contest_id,))
                    for position, pid in enumerate(data["problem_ids"]):
                        db.execute(
                            "INSERT INTO contest_problems (contest_id,problem_id,position,score) VALUES (?,?,?,?)",
                            (contest_id, pid, position, data["problem_scores"].get(pid, 0)),
                        )
                    for key, value in data["case_scores"].items():
                        pid_text, case_text = key.split("_", 1)
                        db.execute(
                            "INSERT INTO contest_case_scores (contest_id,problem_id,case_no,score) VALUES (?,?,?,?)",
                            (contest_id, int(pid_text), int(case_text), value),
                        )
                flash("比赛已更新。", "success")
                return redirect(url_for("admin.contests_dashboard"))
            except Exception:  # noqa: BLE001
                current_app.logger.exception("更新比赛 #%s 失败", contest_id)
                errors.append("更新比赛失败，请查看服务日志。")
        for error in errors:
            flash(error, "error")

    return render_template("admin_contest_form.html", **_contest_form_context(
        contest, selected_ids, case_scores, "edit"
    ))


@admin_bp.post("/contests/<int:contest_id>/delete")
@admin_required
def delete_contest(contest_id: int):
    db = get_db()
    row = db.execute("SELECT title FROM contests WHERE id = ?", (contest_id,)).fetchone()
    if row is None:
        abort(404)
    with db:
        # 现有数据库的 contest_id 是通过 ALTER 添加的，显式清理比赛提交。
        db.execute("DELETE FROM submissions WHERE contest_id = ?", (contest_id,))
        db.execute("DELETE FROM contests WHERE id = ?", (contest_id,))
    flash(f"比赛「{row['title']}」及其比赛提交已删除。", "success")
    return redirect(url_for("admin.contests_dashboard"))


@admin_bp.route("/problems/new", methods=["GET", "POST"])
@admin_required
def create_problem():
    """新建题目；可选 contest_id 表示从比赛编辑页新建自定义题面。"""
    contest_id = request.values.get("contest_id", type=int)
    if request.method == "POST":
        problem, cases, errors = _parse_problem_form()
        if not errors:
            db = get_db()
            now = _now_iso()
            try:
                with db:  # 事务：题目和所有测试点一起成功或一起失败
                    cursor = db.execute(
                        """
                        INSERT INTO problems
                            (title, description, input_format, output_format,
                             sample_input, sample_output, hint, time_limit_ms,
                             is_visible, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                            problem["is_visible"],
                            now,
                            now,
                        ),
                    )
                    problem_id = int(cursor.lastrowid)
                    for case in cases:
                        db.execute(
                            """
                            INSERT INTO test_cases
                                (problem_id, position, input_data, expected_output, created_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                problem_id,
                                case["case_no"],
                                case["input_data"],
                                case["expected_output"],
                                now,
                            ),
                        )
                    set_problem_tags(db, problem_id, problem["tags"], now)
                    if contest_id:
                        contest = db.execute(
                            "SELECT id FROM contests WHERE id = ?", (contest_id,)
                        ).fetchone()
                        if contest is not None:
                            position = db.execute(
                                "SELECT COALESCE(MAX(position), -1) + 1 AS n "
                                "FROM contest_problems WHERE contest_id = ?",
                                (contest_id,),
                            ).fetchone()["n"]
                            db.execute(
                                "INSERT OR IGNORE INTO contest_problems "
                                "(contest_id, problem_id, position, score) VALUES (?, ?, ?, 0)",
                                (contest_id, problem_id, position),
                            )
            except Exception:  # noqa: BLE001
                current_app.logger.exception("创建题目失败")
                flash("创建题目失败，请查看服务日志。", "error")
            else:
                flash(f"题目 #{problem_id} 已创建，共 {len(cases)} 个测试点。", "success")
                if contest_id:
                    return redirect(url_for("admin.edit_contest", contest_id=contest_id))
                return redirect(url_for("admin.dashboard"))

        for error in errors:
            flash(error, "error")
        return render_template(
            "admin_problem_form.html",
            problem=problem,
            cases=cases or [{"case_no": 1, "input_data": "", "expected_output": ""}],
            mode="new",
            contest_id=contest_id,
            tag_options=_tag_options(get_db()),
        ), 400

    return render_template(
        "admin_problem_form.html",
        problem=_blank_problem(),
        cases=[{"case_no": 1, "input_data": "", "expected_output": ""}],
        mode="new",
        contest_id=contest_id,
        tag_options=_tag_options(get_db()),
    )


@admin_bp.route("/problems/<int:problem_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_problem(problem_id: int):
    """编辑题目及测试点。保存时会整体替换测试点列表。"""
    db = get_db()
    existing = db.execute("SELECT * FROM problems WHERE id = ?", (problem_id,)).fetchone()
    if existing is None:
        abort(404)

    if request.method == "POST":
        problem, cases, errors = _parse_problem_form()
        problem["id"] = problem_id

        if not errors:
            now = _now_iso()
            try:
                with db:
                    db.execute(
                        """
                        UPDATE problems
                           SET title = ?, description = ?, input_format = ?,
                               output_format = ?, sample_input = ?, sample_output = ?,
                               hint = ?, time_limit_ms = ?, is_visible = ?, updated_at = ?
                         WHERE id = ?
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
                            problem["is_visible"],
                            now,
                            problem_id,
                        ),
                    )
                    # 测试点整体替换，避免复杂的增删改同步逻辑。
                    db.execute("DELETE FROM test_cases WHERE problem_id = ?", (problem_id,))
                    for case in cases:
                        db.execute(
                            """
                            INSERT INTO test_cases
                                (problem_id, position, input_data, expected_output, created_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                problem_id,
                                case["case_no"],
                                case["input_data"],
                                case["expected_output"],
                                now,
                            ),
                        )
                    set_problem_tags(db, problem_id, problem["tags"], now)
                    cleanup_orphan_tags(db)
            except Exception:  # noqa: BLE001
                current_app.logger.exception("更新题目 #%s 失败", problem_id)
                flash("保存失败，请查看服务日志。", "error")
            else:
                flash(f"题目 #{problem_id} 已保存，共 {len(cases)} 个测试点。", "success")
                return redirect(url_for("admin.dashboard"))

        for error in errors:
            flash(error, "error")
        return render_template(
            "admin_problem_form.html",
            problem=problem,
            cases=cases or [{"case_no": 1, "input_data": "", "expected_output": ""}],
            mode="edit",
            tag_options=_tag_options(db),
        ), 400

    cases = db.execute(
        """
        SELECT position AS case_no, input_data, expected_output
          FROM test_cases
         WHERE problem_id = ?
         ORDER BY position
        """,
        (problem_id,),
    ).fetchall()
    problem_data = dict(existing)
    problem_data["tags"] = [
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
        "admin_problem_form.html",
        problem=problem_data,
        cases=[dict(row) for row in cases] or [{"case_no": 1, "input_data": "", "expected_output": ""}],
        mode="edit",
        tag_options=_tag_options(db),
    )


@admin_bp.post("/problems/<int:problem_id>/toggle")
@admin_required
def toggle_problem(problem_id: int):
    """切换题目在用户端的显示/隐藏状态。"""
    db = get_db()
    row = db.execute("SELECT is_visible FROM problems WHERE id = ?", (problem_id,)).fetchone()
    if row is None:
        abort(404)
    new_value = 0 if row["is_visible"] else 1
    with db:
        db.execute(
            "UPDATE problems SET is_visible = ?, updated_at = ? WHERE id = ?",
            (new_value, _now_iso(), problem_id),
        )
    flash("题目已设为可见。" if new_value else "题目已隐藏。", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.post("/problems/<int:problem_id>/delete")
@admin_required
def delete_problem(problem_id: int):
    """删除题目；外键级联会同时删除测试点和提交记录。"""
    db = get_db()
    row = db.execute("SELECT title FROM problems WHERE id = ?", (problem_id,)).fetchone()
    if row is None:
        abort(404)
    with db:
        db.execute("DELETE FROM problems WHERE id = ?", (problem_id,))
        cleanup_orphan_tags(db)
    flash(f"题目「{row['title']}」及其提交记录已删除。", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.get("/submissions")
@admin_required
def submission_list():
    """管理员提交列表，复用用户端模板。"""
    db = get_db()
    problem_id = request.args.get("problem_id", type=int)
    status = (request.args.get("status") or "").strip().upper()
    username = (request.args.get("username") or "").strip()[:64]

    where = ["1 = 1"]
    params: list[object] = []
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
         WHERE {' AND '.join(where)}
         ORDER BY s.id DESC
         LIMIT 200
        """,
        params,
    ).fetchall()
    problems = db.execute("SELECT id, title, is_visible FROM problems ORDER BY id").fetchall()
    return render_template(
        "submissions.html",
        submissions=submissions,
        problems=problems,
        filters={
            "problem_id": problem_id,
            "status": status,
            "username": username,
        },
        admin_view=True,
    )


@admin_bp.post("/submissions/<int:submission_id>/rejudge")
@admin_required
def rejudge(submission_id: int):
    """清空旧判题明细并重新排队。"""
    db = get_db()
    row = db.execute(
        "SELECT status FROM submissions WHERE id = ?", (submission_id,)
    ).fetchone()
    if row is None:
        abort(404)
    if row["status"] in C.RUNNING_STATUSES:
        flash("该提交正在判题中，不能重复提交判题。", "error")
        return redirect(url_for("public.submission_detail", submission_id=submission_id))

    try:
        with db:
            db.execute("DELETE FROM submission_cases WHERE submission_id = ?", (submission_id,))
            db.execute(
                """
                UPDATE submissions
                   SET status = 'PENDING',
                       passed_cases = 0,
                       time_ms = NULL,
                       message = '等待重新判题',
                       compile_output = '',
                       judged_at = NULL
                 WHERE id = ?
                """,
                (submission_id,),
            )
        current_app.extensions["judge"].enqueue(submission_id)
    except Exception as exc:  # noqa: BLE001
        current_app.logger.exception("重新判题 #%s 失败", submission_id)
        with db:
            db.execute(
                "UPDATE submissions SET status = 'SE', message = ?, judged_at = ? WHERE id = ?",
                (f"重新判题入队失败：{exc}", _now_iso(), submission_id),
            )
        flash("重新判题失败，请查看服务日志。", "error")
    else:
        flash(f"提交 #{submission_id} 已重新加入判题队列。", "success")

    return redirect(url_for("public.submission_detail", submission_id=submission_id))
