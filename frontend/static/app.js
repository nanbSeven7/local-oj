/* Local OJ 前端交互：提交与轮询、测试点编辑器、确认对话框。 */
(function () {
  "use strict";

  // ---------------------------------------------------------------------------
  // 小工具
  // ---------------------------------------------------------------------------
  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function statusBadge(status, label) {
    return make("span", "badge status status-" + String(status).toLowerCase(), label || status);
  }

  // ---------------------------------------------------------------------------
  // 首页：按当前昵称显示“已 AC / 尝试过 / 未开始”
  // ---------------------------------------------------------------------------
  const problemTable = document.getElementById("problem-table");
  if (problemTable) {
    (async function loadProgress() {
      const note = document.getElementById("progress-note");
      let username = "匿名";
      let saved = "";
      try {
        saved = window.localStorage.getItem("local-oj.username") || "";
      } catch (_) {
        /* localStorage 可能被禁用 */
      }
      if (saved.trim()) username = saved.trim();

      if (note) {
        note.textContent = saved.trim()
          ? "按昵称「" + username + "」统计"
          : "未设置昵称，按「匿名」统计";
      }

      let data;
      try {
        const response = await fetch(
          "/api/progress?username=" + encodeURIComponent(username),
          { cache: "no-store" }
        );
        data = await response.json();
        if (!response.ok) throw new Error(data.error || "加载失败");
      } catch (error) {
        if (note) note.textContent = "我的进度加载失败";
        return;
      }

      const states = data.problems || {};
      problemTable.querySelectorAll("tr[data-problem-id]").forEach(function (row) {
        const state = states[row.dataset.problemId] || {};
        const kind = state.accepted
          ? "ac"
          : state.attempted
            ? "attempted"
            : "unstarted";
        const label = kind === "ac" ? "已 AC" : kind === "attempted" ? "尝试过" : "未开始";
        const badge = row.querySelector("[data-progress-state]");
        const text = row.querySelector("[data-progress-label]");
        if (badge) {
          badge.className = "progress-state state-" + kind;
        }
        if (text) text.textContent = label;
        row.classList.toggle("row-ac", kind === "ac");
        row.classList.toggle("row-attempted", kind === "attempted");
      });
    })();
  }

  // ---------------------------------------------------------------------------
  // 题目页：提交代码 + 轮询结果
  // ---------------------------------------------------------------------------
  const submissionForm = document.getElementById("submission-form");
  if (submissionForm) {
    const panel = document.getElementById("judge-result");
    const button = document.getElementById("submit-button");
    const usernameInput = document.getElementById("username");
    const codeInput = document.getElementById("source-code");
    const problemId = Number(submissionForm.dataset.problemId);
    const contestId = Number(submissionForm.dataset.contestId || 0);
    const usernameKey = "local-oj.username";

    try {
      const saved = window.localStorage.getItem(usernameKey);
      if (saved && usernameInput && !usernameInput.value) usernameInput.value = saved;
    } catch (_) {
      /* 某些隐私模式会禁用 localStorage，忽略即可 */
    }

    function setBusy(busy, text) {
      if (!button) return;
      button.disabled = busy;
      button.textContent = text || (busy ? "提交中…" : "提交判题");
    }

    function showError(message) {
      if (!panel) return;
      panel.hidden = false;
      panel.replaceChildren();
      const box = make("div", "notice notice-warning result-error", message);
      panel.appendChild(box);
    }

    function renderResult(data) {
      if (!panel) return;
      panel.hidden = false;
      panel.replaceChildren();

      const header = make("div", "result-header");
      const statusBox = make("div", "result-status");
      statusBox.appendChild(statusBadge(data.status, data.status_label));
      statusBox.appendChild(
        make("h3", "", data.hidden_result ? "结果暂不公开" : (data.finished ? "判题完成" : "判题进行中"))
      );

      const meta = make("div", "result-meta");
      meta.textContent =
        "通过 " + data.passed_cases + "/" + data.total_cases +
        (data.time_ms !== null && data.time_ms !== undefined ? " · 最大用时 " + data.time_ms + " ms" : "") +
        (data.score !== null && data.score !== undefined && Number(data.score) > 0
          ? " · 得分 " + data.score
          : "");
      header.appendChild(statusBox);
      header.appendChild(meta);
      panel.appendChild(header);

      if (data.message) {
        panel.appendChild(make("p", "result-message", data.message));
      }

      if (data.cases && data.cases.length) {
        const table = make("table", "result-cases");
        const thead = document.createElement("thead");
        const headRow = document.createElement("tr");
        ["测试点", "状态", "用时", "说明"].forEach(function (text) {
          headRow.appendChild(make("th", "", text));
        });
        thead.appendChild(headRow);
        table.appendChild(thead);

        const tbody = document.createElement("tbody");
        data.cases.forEach(function (item) {
          const row = document.createElement("tr");
          row.appendChild(make("td", "", "#" + item.case_no));
          const statusCell = document.createElement("td");
          statusCell.appendChild(statusBadge(item.status, item.status_label));
          row.appendChild(statusCell);
          row.appendChild(make("td", "", item.time_ms === null || item.time_ms === undefined ? "—" : item.time_ms + " ms"));
          row.appendChild(make("td", "", item.message || ""));
          tbody.appendChild(row);
        });
        table.appendChild(tbody);
        panel.appendChild(table);
      }

      if (data.compile_output) {
        panel.appendChild(make("p", "result-meta", "编译器输出："));
        panel.appendChild(make("pre", "output-box compile-output", data.compile_output));
      }

      const actions = make("div", "result-actions");
      const link = make("a", "button button-small button-ghost", "查看提交详情");
      link.href = "/submission/" + data.id;
      actions.appendChild(link);
      panel.appendChild(actions);

      if (!data.finished) {
        panel.appendChild(make("p", "muted small", "正在等待判题线程，请稍候…"));
      }
    }

    async function poll(url, attempt) {
      if (attempt > 180) {
        showError("等待判题结果超时。请到提交记录页查看，或联系管理员检查服务日志。");
        setBusy(false);
        return;
      }
      try {
        const response = await fetch(url, { cache: "no-store" });
        const data = await response.json().catch(function () { return {}; });
        if (!response.ok) {
          throw new Error(data.error || "查询判题结果失败（HTTP " + response.status + "）");
        }
        renderResult(data);
        if (data.finished) {
          setBusy(false);
          return;
        }
      } catch (error) {
        if (attempt < 5) {
          // 偶发网络错误先重试几次，避免短暂刷新导致结果丢失。
          window.setTimeout(function () { poll(url, attempt + 1); }, 800);
          return;
        }
        showError(error.message || String(error));
        setBusy(false);
        return;
      }
      window.setTimeout(function () { poll(url, attempt + 1); }, 700);
    }

    submissionForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      // CodeMirror keeps the visible document; the original textarea remains
      // the fallback when the editor script is unavailable.
      const sourceCode = window.ojEditor
        ? window.ojEditor.getValue()
        : (codeInput ? codeInput.value : "");
      if (!sourceCode.trim()) {
        showError("代码不能为空。");
        return;
      }

      const username = (usernameInput && usernameInput.value.trim()) || "匿名";
      try {
        window.localStorage.setItem(usernameKey, username);
      } catch (_) {
        /* 忽略 localStorage 不可用 */
      }

      setBusy(true, "提交中…");
      if (panel) {
        panel.hidden = false;
        panel.replaceChildren(make("p", "muted", "正在创建提交…"));
      }

      try {
        const response = await fetch("/api/submissions", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            problem_id: problemId,
            contest_id: contestId || undefined,
            username: username,
            source_code: sourceCode,
          }),
        });
        const data = await response.json().catch(function () { return {}; });
        if (!response.ok) {
          throw new Error(data.error || "提交失败（HTTP " + response.status + "）");
        }
        if (panel) panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
        await poll(data.poll_url, 0);
      } catch (error) {
        showError(error.message || String(error));
        setBusy(false);
      }
    });

    // -----------------------------------------------------------------------
    // 提交前调试：自定义输入运行一次，不创建 submission
    // -----------------------------------------------------------------------
    const debugInput = document.getElementById("debug-input");
    const debugButton = document.getElementById("debug-button");
    const debugStatus = document.getElementById("debug-status");
    const debugResult = document.getElementById("debug-result");
    const restoreDebugButton = document.getElementById("restore-debug-sample");
    const initialDebugInput = debugInput ? debugInput.value : "";

    function debugBadge(status, label) {
      const classByStatus = {
        OK: "ac",
        CE: "ce",
        TLE: "tle",
        RE: "re",
        SE: "se",
      };
      const css = classByStatus[status] || "se";
      return make("span", "badge status status-" + css, label || status);
    }

    function renderDebugResult(data) {
      if (!debugResult) return;
      debugResult.hidden = false;
      debugResult.replaceChildren();

      const header = make("div", "result-header");
      const statusBox = make("div", "result-status");
      statusBox.appendChild(
        debugBadge(
          data.status,
          {
            OK: "运行成功",
            CE: "编译错误",
            TLE: "运行超时",
            RE: "运行错误",
            SE: "系统错误",
          }[data.status] || data.status
        )
      );
      statusBox.appendChild(make("h3", "", "调试结果"));

      const meta = make("div", "result-meta");
      const bits = [];
      if (data.time_ms !== null && data.time_ms !== undefined) bits.push("用时 " + data.time_ms + " ms");
      if (data.exit_code !== null && data.exit_code !== undefined) bits.push("退出码 " + data.exit_code);
      meta.textContent = bits.join(" · ");
      header.appendChild(statusBox);
      header.appendChild(meta);
      debugResult.appendChild(header);

      if (data.message) debugResult.appendChild(make("p", "result-message", data.message));

      if (data.compile_output) {
        debugResult.appendChild(make("p", "result-meta", "编译器输出："));
        debugResult.appendChild(make("pre", "output-box compile-output", data.compile_output));
      }

      debugResult.appendChild(make("p", "result-meta", "stdout："));
      debugResult.appendChild(
        make("pre", "output-box", data.stdout || "（无输出）")
      );

      if (data.stderr) {
        debugResult.appendChild(make("p", "result-meta", "stderr："));
        debugResult.appendChild(make("pre", "output-box compile-output", data.stderr));
      }

      if (data.truncated) {
        debugResult.appendChild(make("p", "muted small", "输出较长，已截断显示。"));
      }
    }

    async function runDebug() {
      if (!debugInput || !debugButton) return;
      const source = window.ojEditor
        ? window.ojEditor.getValue()
        : (codeInput ? codeInput.value : "");
      if (!source.trim()) {
        if (debugStatus) debugStatus.textContent = "代码不能为空";
        return;
      }

      debugButton.disabled = true;
      debugButton.textContent = "编译运行中…";
      if (debugStatus) debugStatus.textContent = "正在编译并运行…";
      if (debugResult) debugResult.hidden = true;

      try {
        const response = await fetch("/api/debug", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            problem_id: problemId,
            contest_id: contestId || undefined,
            source_code: source,
            input: debugInput.value,
          }),
        });
        const data = await response.json().catch(function () { return {}; });
        if (!response.ok) {
          throw new Error(data.error || "调试失败（HTTP " + response.status + "）");
        }
        if (debugStatus) {
          debugStatus.textContent =
            data.status === "OK" ? "运行完成" : "运行结束，请查看调试结果";
        }
        renderDebugResult(data);
      } catch (error) {
        if (debugStatus) debugStatus.textContent = "调试失败";
        if (debugResult) {
          debugResult.hidden = false;
          debugResult.replaceChildren();
          debugResult.appendChild(
            make("div", "notice notice-warning result-error", error.message || String(error))
          );
        }
      } finally {
        debugButton.disabled = false;
        debugButton.textContent = "运行调试";
      }
    }

    if (debugButton) debugButton.addEventListener("click", runDebug);
    if (restoreDebugButton && debugInput) {
      restoreDebugButton.addEventListener("click", function () {
        debugInput.value = initialDebugInput;
        if (debugStatus) debugStatus.textContent = "已恢复样例输入";
      });
    }
  }

  // ---------------------------------------------------------------------------
  // 管理员题目编辑页：动态增删/排序测试点
  // ---------------------------------------------------------------------------
  const editor = document.querySelector("[data-test-case-editor]");
  const addCaseButton = document.getElementById("add-test-case");
  const caseTemplate = document.getElementById("test-case-template");

  if (editor && addCaseButton && caseTemplate) {
    function getCases() {
      return Array.from(editor.querySelectorAll("[data-test-case]"));
    }

    function renumber() {
      const items = getCases();
      items.forEach(function (item, index) {
        const indexNode = item.querySelector(".test-case-index");
        if (indexNode) indexNode.textContent = String(index + 1);
        const up = item.querySelector("[data-move-up]");
        const down = item.querySelector("[data-move-down]");
        const remove = item.querySelector("[data-remove-case]");
        if (up) up.disabled = index === 0;
        if (down) down.disabled = index === items.length - 1;
        if (remove) remove.disabled = items.length <= 1;
      });
    }

    addCaseButton.addEventListener("click", function () {
      const node = caseTemplate.content.firstElementChild.cloneNode(true);
      editor.appendChild(node);
      renumber();
      const textarea = node.querySelector('textarea[name="case_input"]');
      if (textarea) textarea.focus();
      node.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });

    editor.addEventListener("click", function (event) {
      const button = event.target.closest("button");
      if (!button || !editor.contains(button)) return;
      const item = button.closest("[data-test-case]");
      if (!item) return;

      if (button.matches("[data-remove-case]")) {
        if (getCases().length > 1) item.remove();
      } else if (button.matches("[data-move-up]") && item.previousElementSibling) {
        editor.insertBefore(item, item.previousElementSibling);
      } else if (button.matches("[data-move-down]") && item.nextElementSibling) {
        editor.insertBefore(item.nextElementSibling, item);
      }
      renumber();
    });

    renumber();
  }

  // ---------------------------------------------------------------------------
  // 所有带 data-confirm 的表单，使用页面内确认框（内置浏览器可能屏蔽原生 confirm）
  // ---------------------------------------------------------------------------
  let confirmLayer = null;

  function closeConfirm() {
    if (confirmLayer && confirmLayer.parentNode) {
      confirmLayer.parentNode.removeChild(confirmLayer);
    }
    confirmLayer = null;
  }

  function showConfirm(message, onConfirm) {
    closeConfirm();
    const layer = document.createElement("div");
    layer.className = "oj-confirm-backdrop";
    const dialog = document.createElement("div");
    dialog.className = "oj-confirm-dialog";
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    const text = document.createElement("p");
    text.textContent = message;
    const actions = document.createElement("div");
    actions.className = "oj-confirm-actions";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "button button-ghost";
    cancel.textContent = "取消";
    const ok = document.createElement("button");
    ok.type = "button";
    ok.className = "button button-danger";
    ok.textContent = "确认";
    cancel.addEventListener("click", closeConfirm);
    ok.addEventListener("click", function () {
      closeConfirm();
      onConfirm();
    });
    layer.addEventListener("click", function (event) {
      if (event.target === layer) closeConfirm();
    });
    actions.appendChild(cancel);
    actions.appendChild(ok);
    dialog.appendChild(text);
    dialog.appendChild(actions);
    layer.appendChild(dialog);
    document.body.appendChild(layer);
    confirmLayer = layer;
    cancel.focus();
  }

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && confirmLayer) closeConfirm();
  });

  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (form.dataset.confirmed === "1") return;
      event.preventDefault();
      const message = form.getAttribute("data-confirm") || "确定执行此操作？";
      showConfirm(message, function () {
        form.dataset.confirmed = "1";
        form.requestSubmit();
        window.setTimeout(function () {
          delete form.dataset.confirmed;
        }, 1000);
      });
    });
  });

  // ---------------------------------------------------------------------------
  // 判题详情页：判题中自动刷新
  // ---------------------------------------------------------------------------
  const autoRefresh = document.querySelector('[data-auto-refresh][data-running="true"]');
  if (autoRefresh) {
    window.setTimeout(function () {
      window.location.reload();
    }, 1600);
  }
})();
