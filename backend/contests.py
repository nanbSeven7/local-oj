"""模拟比赛的时间与赛制辅助函数。"""

from __future__ import annotations

from datetime import datetime, timedelta

# 比赛状态：
#   tbd      时间待定（题目已就绪，但还没排期）
#   upcoming 未开始
#   running  进行中
#   ended    已结束
STATUS_LABELS = {
    "tbd": "时间待定",
    "upcoming": "未开始",
    "running": "进行中",
    "ended": "已结束",
}

# 允许提交/判题的状态
RUNNING = "running"


def now_local() -> datetime:
    return datetime.now().astimezone()


def parse_datetime(value: str) -> datetime:
    """解析数据库/表单中的时间；无时区时按本机时区处理。"""
    text = (value or "").strip()
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt


def normalize_datetime(value: str) -> str:
    return parse_datetime(value).isoformat(timespec="seconds")


def end_from_start(start: datetime, duration_minutes: int) -> datetime:
    return start + timedelta(minutes=max(1, int(duration_minutes)))


def is_tbd(contest) -> bool:
    """比赛是否处于“时间待定”状态。

    兼容两种情况：is_tbd 标记为真，或者开始时间为空。
    """
    try:
        flag = contest["is_tbd"]
    except (KeyError, IndexError, TypeError):
        flag = 0
    if flag:
        return True
    try:
        start = contest["start_at"]
    except (KeyError, IndexError, TypeError):
        return False
    return not (start or "").strip()


def contest_status(contest, now: datetime | None = None) -> str:
    """返回比赛状态：tbd / upcoming / running / ended。"""
    if is_tbd(contest):
        return "tbd"
    now = now or now_local()
    try:
        start = parse_datetime(contest["start_at"])
        end = parse_datetime(contest["end_at"])
    except (ValueError, TypeError):
        return "tbd"
    if now < start:
        return "upcoming"
    if now <= end:
        return "running"
    return "ended"


def contest_status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def format_name(fmt: str) -> str:
    return "ACM 赛制" if fmt == "ACM" else "蓝桥杯赛制"
