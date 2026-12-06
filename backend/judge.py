"""C++ 判题核心。

主要流程：
1. 把用户代码写入临时目录；
2. 调用本机 g++ 编译；
3. 对每个测试点启动程序，把测试输入写入 stdin；
4. 捕获 stdout/stderr，做输出比对；
5. 把总体结果和每个测试点的明细写回 SQLite。

重要安全说明：
    这里没有沙箱、没有内存限制、没有系统调用过滤。提交的 C++ 程序拥有
    启动它的用户权限，可以读写文件、访问网络。只允许在本机学习环境使用，
    绝不要把这个 Flask 服务暴露到公网或不可信的网络。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from . import constants as C
from .db import connect_db

logger = logging.getLogger(__name__)

# 限制写回数据库的输出长度，避免一个异常程序把 SQLite 撑得过大。
# 注意：这只是“保存”限制，程序在运行期间的 stdout 仍然会被 subprocess 捕获到内存。
MAX_STORED_OUTPUT = 20_000
MAX_STORED_COMPILE_OUTPUT = 30_000
MAX_DEBUG_OUTPUT = 50_000

# Windows 下隐藏子进程控制台窗口；其他平台为 0。
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def truncate_text(text: str, limit: int) -> tuple[str, bool]:
    """返回 (截断后的文本, 是否发生截断)。"""
    if len(text) <= limit:
        return text, False
    return text[:limit] + "\n…（输出已截断）", True


def now_iso() -> str:
    """返回当前本地时间的 ISO 字符串，便于直接展示。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def decode_bytes(data: bytes | None) -> str:
    """尽量把编译器/程序的字节输出解码为文本。

    先按 UTF-8 解码，失败后再尝试 GB18030（兼容中文 Windows 的 GBK 输出）。
    """
    if not data:
        return ""
    for encoding in ("utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def normalize_output(text: str) -> str:
    """输出比对前的规范化。

    规则（会在 README 中说明）：
    * 统一 CRLF / CR 为 LF；
    * 去掉每行行末的空格和制表符；
    * 去掉末尾多余的空行。

    行首空格、行内空格和空行位置都会保留，因此不会把格式完全不同的答案判为正确。
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def outputs_match(actual: str, expected: str) -> bool:
    """规范化后比较两段输出。"""
    return normalize_output(actual) == normalize_output(expected)


class JudgeEngine:
    """串行判题队列。

    使用单线程 ThreadPoolExecutor 顺序处理提交。这样实现简单，避免多个 g++
    同时编译导致本机 CPU 被占满；提交后会立刻返回 submission id，前端轮询结果。
    """

    def __init__(
        self,
        db_path: str | Path,
        gxx: str | None,
        work_dir: str | Path,
        compile_timeout_seconds: int = 20,
    ) -> None:
        self.db_path = str(db_path)
        self.gxx = gxx
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.compile_timeout_seconds = compile_timeout_seconds
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="oj-judge")
        # 调试请求来自 Web 线程，不像判题队列那样天然串行；用锁避免多个
        # g++ 同时编译把本机 CPU 打满。
        self._debug_lock = threading.Lock()

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------
    def enqueue(self, submission_id: int) -> None:
        """把一次提交放入判题队列（非阻塞）。"""
        self._executor.submit(self._judge_safe, int(submission_id))

    def recover_unfinished(self) -> int:
        """服务启动时把上次异常退出留下的未完成提交重新排队。

        返回重新排队的数量。正常情况下应该为 0。
        """
        conn = connect_db(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM submissions WHERE status IN ('PENDING', 'JUDGING') ORDER BY id"
            ).fetchall()
            ids = [row["id"] for row in rows]
            if ids:
                conn.execute(
                    """
                    UPDATE submissions
                       SET status = 'PENDING',
                           message = '服务重启，已重新加入判题队列',
                           judged_at = NULL
                     WHERE status IN ('PENDING', 'JUDGING')
                    """
                )
                conn.commit()
        finally:
            conn.close()

        for submission_id in ids:
            logger.info("重新排队提交 #%s", submission_id)
            self.enqueue(submission_id)
        return len(ids)

    def shutdown(self, wait: bool = True) -> None:
        """关闭线程池，主要供测试和优雅退出使用。"""
        self._executor.shutdown(wait=wait, cancel_futures=False)

    def debug(
        self,
        source_code: str,
        input_data: str,
        time_limit_ms: int,
    ) -> dict[str, Any]:
        """编译并运行一次自定义输入，不写入 submissions。

        这是提交前的调试通道：只编译一次、运行一次，返回 stdout/stderr、
        编译输出、退出码和耗时，不做标准答案比较。
        """
        time_limit_ms = max(100, int(time_limit_ms))
        if not self.gxx:
            return {
                "status": "SE",
                "message": "未找到 g++，请安装 MinGW-w64 或设置 OJ_GXX。",
                "stdout": "",
                "stderr": "",
                "compile_output": "",
                "time_ms": None,
                "exit_code": None,
                "truncated": False,
                "time_limit_ms": time_limit_ms,
            }

        with self._debug_lock:
            workdir: Path | None = None
            try:
                workdir = Path(
                    tempfile.mkdtemp(prefix="debug_", dir=str(self.work_dir))
                )
                compiled = self._compile(source_code, workdir)
                compile_output, compile_truncated = truncate_text(
                    compiled.get("output", ""), MAX_STORED_COMPILE_OUTPUT
                )
                if not compiled["ok"]:
                    return {
                        "status": "CE",
                        "message": "编译失败，请查看编译器输出。",
                        "stdout": "",
                        "stderr": "",
                        "compile_output": compile_output,
                        "time_ms": None,
                        "exit_code": None,
                        "truncated": compile_truncated,
                        "time_limit_ms": time_limit_ms,
                    }

                run_env = os.environ.copy()
                compiler_dir = str(Path(self.gxx).resolve().parent)
                run_env["PATH"] = compiler_dir + os.pathsep + run_env.get("PATH", "")

                started = time.perf_counter()
                try:
                    completed = subprocess.run(
                        [str(compiled["executable"])],
                        cwd=str(workdir),
                        env=run_env,
                        input=input_data.encode("utf-8"),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=max(0.05, time_limit_ms / 1000.0),
                        creationflags=CREATE_NO_WINDOW,
                    )
                    elapsed_ms = int((time.perf_counter() - started) * 1000)
                    stdout_text = decode_bytes(completed.stdout)
                    stderr_text = decode_bytes(completed.stderr)
                    stdout_text, stdout_truncated = truncate_text(
                        stdout_text, MAX_DEBUG_OUTPUT
                    )
                    stderr_text, stderr_truncated = truncate_text(
                        stderr_text, MAX_DEBUG_OUTPUT
                    )
                    status = "OK" if completed.returncode == 0 else "RE"
                    message = (
                        "运行成功"
                        if status == "OK"
                        else f"程序异常退出（退出码 {completed.returncode}）"
                    )
                    return {
                        "status": status,
                        "message": message,
                        "stdout": stdout_text,
                        "stderr": stderr_text,
                        "compile_output": compile_output,
                        "time_ms": elapsed_ms,
                        "exit_code": completed.returncode,
                        "truncated": compile_truncated
                        or stdout_truncated
                        or stderr_truncated,
                        "time_limit_ms": time_limit_ms,
                    }
                except subprocess.TimeoutExpired as exc:
                    stdout_text = decode_bytes(exc.stdout)
                    stderr_text = decode_bytes(exc.stderr)
                    stdout_text, stdout_truncated = truncate_text(
                        stdout_text, MAX_DEBUG_OUTPUT
                    )
                    stderr_text, stderr_truncated = truncate_text(
                        stderr_text, MAX_DEBUG_OUTPUT
                    )
                    return {
                        "status": "TLE",
                        "message": f"运行超过时间限制 {time_limit_ms} ms，已终止。",
                        "stdout": stdout_text,
                        "stderr": stderr_text,
                        "compile_output": compile_output,
                        "time_ms": time_limit_ms,
                        "exit_code": None,
                        "truncated": compile_truncated
                        or stdout_truncated
                        or stderr_truncated,
                        "time_limit_ms": time_limit_ms,
                    }
            except Exception as exc:  # noqa: BLE001
                logger.exception("调试运行失败")
                return {
                    "status": "SE",
                    "message": f"调试器内部错误：{type(exc).__name__}: {exc}",
                    "stdout": "",
                    "stderr": "",
                    "compile_output": "",
                    "time_ms": None,
                    "exit_code": None,
                    "truncated": False,
                    "time_limit_ms": time_limit_ms,
                }
            finally:
                if workdir is not None:
                    shutil.rmtree(workdir, ignore_errors=True)

    # ------------------------------------------------------------------
    # 判题实现
    # ------------------------------------------------------------------
    def _judge_safe(self, submission_id: int) -> None:
        """捕获所有异常，保证单次判题失败不会让线程池停摆。"""
        try:
            self._judge(submission_id)
        except Exception as exc:  # noqa: BLE001 - 判题器必须兜底
            logger.exception("判题提交 #%s 时发生内部异常", submission_id)
            self._mark_system_error(
                submission_id,
                f"判题器内部异常：{type(exc).__name__}: {exc}",
            )

    def _judge(self, submission_id: int) -> None:
        conn = connect_db(self.db_path)
        try:
            submission = conn.execute(
                """
                SELECT s.*, p.time_limit_ms, p.title AS problem_title,
                       c.format AS contest_format
                  FROM submissions s
                  JOIN problems p ON p.id = s.problem_id
                  LEFT JOIN contests c ON c.id = s.contest_id
                 WHERE s.id = ?
                """,
                (submission_id,),
            ).fetchone()
            if submission is None:
                logger.warning("提交 #%s 不存在，跳过判题", submission_id)
                return

            cases = conn.execute(
                """
                SELECT case_no, input_data, expected_output
                  FROM (
                        SELECT position AS case_no,
                               input_data,
                               expected_output
                          FROM test_cases
                         WHERE problem_id = ?
                      )
                 ORDER BY case_no
                """,
                (submission["problem_id"],),
            ).fetchall()

            case_scores: dict[int, int] = {}
            if submission["contest_id"]:
                for row in conn.execute(
                    """
                    SELECT case_no, score
                      FROM contest_case_scores
                     WHERE contest_id = ? AND problem_id = ?
                    """,
                    (submission["contest_id"], submission["problem_id"]),
                ).fetchall():
                    case_scores[int(row["case_no"])] = int(row["score"])

            total_cases = len(cases)

            # 重新判题/服务重启恢复时，先清掉可能残留的旧测试点明细，
            # 避免本次提前停止后页面显示上一次的过期结果。
            conn.execute(
                "DELETE FROM submission_cases WHERE submission_id = ?",
                (submission_id,),
            )
            conn.execute(
                """
                UPDATE submissions
                   SET status = 'JUDGING',
                       total_cases = ?,
                       passed_cases = 0,
                       message = '正在编译与运行',
                       compile_output = '',
                       judged_at = NULL
                 WHERE id = ?
                """,
                (total_cases, submission_id),
            )
            conn.commit()

            if total_cases == 0:
                self._finish(
                    conn,
                    submission_id,
                    C.SE,
                    passed=0,
                    total=0,
                    time_ms=None,
                    message="该题目还没有配置测试点，无法判题。",
                )
                return

            if not self.gxx:
                self._finish(
                    conn,
                    submission_id,
                    C.SE,
                    passed=0,
                    total=total_cases,
                    time_ms=None,
                    message=(
                        "未找到 g++。请安装 MinGW-w64/MSYS2，或设置环境变量 OJ_GXX "
                        "指向 g++.exe 的完整路径。"
                    ),
                )
                return

            workdir = Path(
                tempfile.mkdtemp(prefix=f"submission_{submission_id}_", dir=str(self.work_dir))
            )
            try:
                compile_result = self._compile(submission["source_code"], workdir)
                if compile_result["ok"]:
                    self._run_cases(
                        conn=conn,
                        submission_id=submission_id,
                        submission=submission,
                        cases=cases,
                        executable=compile_result["executable"],
                        workdir=workdir,
                        case_scores=case_scores,
                    )
                else:
                    self._finish(
                        conn,
                        submission_id,
                        C.CE,
                        passed=0,
                        total=total_cases,
                        time_ms=None,
                        message="编译失败，请查看编译器输出。",
                        compile_output=compile_result["output"],
                    )
            finally:
                shutil.rmtree(workdir, ignore_errors=True)
        finally:
            conn.close()

    def _compile(self, source_code: str, workdir: Path) -> dict[str, Any]:
        """调用 g++ 编译。返回 ok/executable/output。"""
        source_path = workdir / "main.cpp"
        exe_path = workdir / ("main.exe" if os.name == "nt" else "main")
        source_path.write_text(source_code, encoding="utf-8")

        command = [
            str(self.gxx),
            "-std=c++17",
            "-O2",
            "-pipe",
        ]
        if os.name == "nt":
            # MinGW 默认动态链接 libstdc++/libgcc/winpthread。判题时程序在临时目录
            # 启动，PATH 里不一定有 MinGW 的 DLL，链接成静态可执行文件最稳妥。
            command.append("-static")
        command.extend(["-o", str(exe_path), str(source_path)])

        # 如果通过 OJ_GXX 指定了不在 PATH 中的 MinGW，必须把编译器所在目录加入
        # PATH，否则 g++ 子进程找不到 cc1plus.exe / 运行库，可能静默失败。
        env = os.environ.copy()
        compiler_dir = str(Path(self.gxx).resolve().parent)
        env["PATH"] = compiler_dir + os.pathsep + env.get("PATH", "")

        try:
            completed = subprocess.run(
                command,
                cwd=str(workdir),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.compile_timeout_seconds,
                creationflags=CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "output": f"编译超过 {self.compile_timeout_seconds} 秒，已终止。请检查代码或模板。",
            }
        except FileNotFoundError:
            return {
                "ok": False,
                "output": (
                    f"找不到编译器：{self.gxx}。请安装 g++ 或设置 OJ_GXX 环境变量。"
                ),
            }
        except OSError as exc:
            return {"ok": False, "output": f"无法启动编译器：{exc}"}

        output = decode_bytes(completed.stdout) + decode_bytes(completed.stderr)
        output = output.strip()
        if completed.returncode != 0:
            if not output:
                output = f"g++ 返回非零退出码 {completed.returncode}，但没有输出错误信息。"
            return {"ok": False, "output": output[:MAX_STORED_COMPILE_OUTPUT]}

        # 理论上 g++ 成功就会生成可执行文件；这里再检查一次，避免异常环境。
        if not exe_path.is_file():
            return {
                "ok": False,
                "output": "编译器报告成功，但没有生成可执行文件。请检查 g++ 安装是否完整。",
            }
        return {"ok": True, "executable": exe_path, "output": output}

    def _run_cases(
        self,
        *,
        conn: Any,
        submission_id: int,
        submission: Any,
        cases: list[Any],
        executable: Path,
        workdir: Path,
        case_scores: dict[int, int] | None = None,
    ) -> None:
        """逐个运行测试点。ACM/练习遇到首个失败即停止，蓝桥杯继续跑完以累计分数。"""
        time_limit_ms = int(submission["time_limit_ms"])
        time_limit_seconds = max(0.05, time_limit_ms / 1000.0)
        total_cases = len(cases)
        passed = 0
        score = 0
        max_time_ms = 0
        is_lanqiao = submission["contest_format"] == "LANQIAO"
        final_status = None
        final_message = ""
        case_scores = case_scores or {}

        # 动态链接时程序可能需要 MinGW 的 DLL；即使 Windows 下已加 -static，
        # 这里也把编译器 bin 目录加入 PATH，兼容用户自己的编译器配置。
        run_env = os.environ.copy()
        compiler_dir = str(Path(self.gxx).resolve().parent)
        run_env["PATH"] = compiler_dir + os.pathsep + run_env.get("PATH", "")

        for case in cases:
            case_no = int(case["case_no"])
            started = time.perf_counter()
            try:
                completed = subprocess.run(
                    [str(executable)],
                    cwd=str(workdir),
                    env=run_env,
                    input=case["input_data"].encode("utf-8"),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=time_limit_seconds,
                    creationflags=CREATE_NO_WINDOW,
                )
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                max_time_ms = max(max_time_ms, elapsed_ms)
                stdout_text = decode_bytes(completed.stdout)
                stderr_text = decode_bytes(completed.stderr)

                if completed.returncode != 0:
                    status = C.RE
                    message = self._runtime_error_message(completed.returncode, stderr_text)
                elif not outputs_match(stdout_text, case["expected_output"]):
                    status = C.WA
                    message = "输出与标准答案不一致。"
                else:
                    status = C.AC
                    message = "通过"

                self._insert_case_result(
                    conn,
                    submission_id=submission_id,
                    case_no=case_no,
                    status=status,
                    time_ms=elapsed_ms,
                    message=message,
                    actual_output=stdout_text,
                )
                conn.commit()

                if status == C.AC:
                    passed += 1
                    score += int(case_scores.get(case_no, 0))
                    continue

                if is_lanqiao:
                    if final_status is None:
                        final_status = status
                        final_message = f"第 {case_no} 个测试点未通过：{message}"
                    continue

                # ACM/练习：第一次失败即停止，保留尚未运行测试点的“未执行”状态。
                final_status = status
                final_message = f"第 {case_no} 个测试点未通过：{message}"
                break

            except subprocess.TimeoutExpired:
                elapsed_ms = time_limit_ms
                max_time_ms = max(max_time_ms, elapsed_ms)
                self._insert_case_result(
                    conn,
                    submission_id=submission_id,
                    case_no=case_no,
                    status=C.TLE,
                    time_ms=elapsed_ms,
                    message=f"运行超过时间限制 {time_limit_ms} ms，已终止。",
                    actual_output="",
                )
                conn.commit()
                if final_status is None:
                    final_status = C.TLE
                    final_message = f"第 {case_no} 个测试点超过时间限制 {time_limit_ms} ms。"
                if not is_lanqiao:
                    break

            except OSError as exc:
                self._insert_case_result(
                    conn,
                    submission_id=submission_id,
                    case_no=case_no,
                    status=C.RE,
                    time_ms=None,
                    message=f"无法启动程序：{exc}",
                    actual_output="",
                )
                conn.commit()
                if final_status is None:
                    final_status = C.RE
                    final_message = f"第 {case_no} 个测试点无法启动：{exc}"
                if not is_lanqiao:
                    break

        if final_status is None:
            final_status = C.AC
        self._finish(
            conn,
            submission_id,
            final_status,
            passed=passed,
            total=total_cases,
            time_ms=max_time_ms or None,
            score=score,
            message=final_message or ("全部测试点通过" if final_status == C.AC else ""),
        )

    @staticmethod
    def _runtime_error_message(returncode: int, stderr_text: str) -> str:
        stderr_text = stderr_text.strip()
        if stderr_text:
            return (
                f"程序异常退出（退出码 {returncode}）。stderr："
                f"{stderr_text[:2000]}"
            )
        return f"程序异常退出（退出码 {returncode}）。"

    @staticmethod
    def _insert_case_result(
        conn: Any,
        *,
        submission_id: int,
        case_no: int,
        status: str,
        time_ms: int | None,
        message: str,
        actual_output: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO submission_cases
                (submission_id, case_no, status, time_ms, message, actual_output)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(submission_id, case_no) DO UPDATE SET
                status = excluded.status,
                time_ms = excluded.time_ms,
                message = excluded.message,
                actual_output = excluded.actual_output
            """,
            (
                submission_id,
                case_no,
                status,
                time_ms,
                message[:MAX_STORED_OUTPUT],
                actual_output[:MAX_STORED_OUTPUT],
            ),
        )

    @staticmethod
    def _finish(
        conn: Any,
        submission_id: int,
        status: str,
        *,
        passed: int,
        total: int,
        time_ms: int | None,
        message: str,
        compile_output: str | None = None,
        score: int = 0,
    ) -> None:
        conn.execute(
            """
            UPDATE submissions
               SET status = ?,
                   passed_cases = ?,
                   total_cases = ?,
                   time_ms = ?,
                   message = ?,
                   compile_output = COALESCE(?, compile_output),
                   score = ?,
                   judged_at = ?
             WHERE id = ?
            """,
            (
                status,
                passed,
                total,
                time_ms,
                message,
                compile_output,
                score,
                now_iso(),
                submission_id,
            ),
        )
        conn.commit()

    def _mark_system_error(self, submission_id: int, message: str) -> None:
        """内部异常兜底：确保提交不会永远停留在 JUDGING。"""
        conn = connect_db(self.db_path)
        try:
            conn.execute(
                """
                UPDATE submissions
                   SET status = 'SE',
                       message = ?,
                       judged_at = ?
                 WHERE id = ?
                """,
                (message[:MAX_STORED_OUTPUT], now_iso(), submission_id),
            )
            conn.commit()
        except Exception:  # noqa: BLE001
            logger.exception("写入系统错误状态失败：提交 #%s", submission_id)
        finally:
            conn.close()
