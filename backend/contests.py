"""模拟比赛的时间与赛制辅助函数。"""

from __future__ import annotations

from datetime import datetime, timedelta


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


def contest_status(contest, now: datetime | None = None) -> str:
    now = now or now_local()
    start = parse_datetime(contest["start_at"])
    end = parse_datetime(contest["end_at"])
    if now < start:
        return "upcoming"
    if now <= end:
        return "running"
    return "ended"


def contest_status_label(status: str) -> str:
    return {
        "upcoming": "未开始",
        "running": "进行中",
        "ended": "已结束",
    }.get(status, status)


def format_name(fmt: str) -> str:
    return "ACM 赛制" if fmt == "ACM" else "蓝桥杯赛制"
