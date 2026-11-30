"""项目中共享的状态常量与中文标签。"""

from __future__ import annotations

# 判题状态。PENDING / JUDGING 是中间状态，其余为最终状态。
PENDING = "PENDING"
JUDGING = "JUDGING"
AC = "AC"
WA = "WA"
CE = "CE"
TLE = "TLE"
RE = "RE"
SE = "SE"

FINAL_STATUSES = {AC, WA, CE, TLE, RE, SE}
RUNNING_STATUSES = {PENDING, JUDGING}

STATUS_LABELS = {
    PENDING: "等待判题",
    JUDGING: "判题中",
    AC: "通过",
    WA: "答案错误",
    CE: "编译错误",
    TLE: "运行超时",
    RE: "运行错误",
    SE: "系统错误",
}

# 前端筛选下拉框的展示顺序
STATUS_ORDER = [AC, WA, CE, TLE, RE, SE, PENDING, JUDGING]
