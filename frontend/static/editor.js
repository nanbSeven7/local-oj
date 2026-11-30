/**
 * Local OJ code editor.
 *
 * CodeMirror 5 is vendored under static/vendor/codemirror so this works
 * offline. The plain textarea remains the source of truth until this script
 * initializes, and app.js falls back to it if CodeMirror cannot load.
 */
(function () {
  "use strict";

  const textarea = document.getElementById("source-code");
  if (!textarea || !window.CodeMirror) return;

  const form = document.getElementById("submission-form");
  const submitButton = document.getElementById("submit-button");

  function submitFromEditor() {
    if (submitButton && !submitButton.disabled) {
      submitButton.click();
    } else if (form && typeof form.requestSubmit === "function") {
      form.requestSubmit();
    }
  }

  function insertSoftTab(cm) {
    // With a selection, indent the selected line(s) by one level. With no
    // selection, move to the next 4-column stop (4 spaces at column 0).
    if (cm.somethingSelected()) {
      cm.indentSelection("add");
      return;
    }
    const cursor = cm.getCursor();
    const spaces = 4 - (cursor.ch % 4);
    cm.replaceSelection(" ".repeat(spaces), "end");
  }

  const editor = CodeMirror.fromTextArea(textarea, {
    mode: "text/x-c++src",
    theme: "localoj",
    lineNumbers: true,
    lineWrapping: false,
    indentUnit: 4,
    tabSize: 4,
    indentWithTabs: false,
    smartIndent: true,
    electricChars: true,
    autoCloseBrackets: true,
    matchBrackets: true,
    styleActiveLine: true,
    autofocus: false,
    scrollbarStyle: "native",
    placeholder: "在这里粘贴 C++ 代码；Tab 缩进 4 个空格，Ctrl+Enter 提交。",
    extraKeys: {
      Tab: insertSoftTab,
      "Shift-Tab": "indentLess",
      "Ctrl-/": "toggleComment",
      "Cmd-/": "toggleComment",
      "Ctrl-Enter": submitFromEditor,
      "Cmd-Enter": submitFromEditor,
    },
  });

  // Keep the original textarea synchronized for form fallbacks and for any
  // code path that still reads codeInput.value directly.
  editor.on("change", function () {
    editor.save();
  });

  editor.setSize("100%", null);

  // -------------------------------------------------------------------------
  // 放大编辑：页面内浮层，而不是铺满整个浏览器。
  // -------------------------------------------------------------------------
  const shell = document.getElementById("editor-shell");
  const expandButton = document.getElementById("editor-expand");
  const backdrop = document.getElementById("editor-backdrop");
  const expandLabel = expandButton
    ? expandButton.querySelector("[data-editor-expand-label]")
    : null;
  let expanded = false;

  function setExpanded(next) {
    if (!shell || !expandButton || !backdrop) return;
    expanded = Boolean(next);
    shell.classList.toggle("is-expanded", expanded);
    document.body.classList.toggle("editor-expanded", expanded);
    backdrop.hidden = !expanded;
    expandButton.setAttribute("aria-pressed", String(expanded));
    expandButton.title = expanded ? "退出放大（Esc）" : "放大编辑区（Esc 退出）";
    if (expandLabel) {
      expandLabel.textContent = expanded ? "退出放大" : "放大编辑";
    }
    // 尺寸变化后 CodeMirror 必须重新测量，否则光标和滚动区域会错位。
    requestAnimationFrame(function () {
      editor.refresh();
      if (expanded) editor.focus();
    });
  }

  if (expandButton) {
    expandButton.addEventListener("click", function () {
      setExpanded(!expanded);
    });
  }
  if (backdrop) {
    backdrop.addEventListener("click", function () {
      setExpanded(false);
    });
  }
  document.addEventListener(
    "keydown",
    function (event) {
      if (expanded && event.key === "Escape") {
        event.preventDefault();
        setExpanded(false);
      }
    },
    true
  );
  window.addEventListener("resize", function () {
    if (expanded) editor.refresh();
  });

  // A font/layout change can happen while the page is settling. Asking
  // CodeMirror to remeasure avoids a one-frame blank gutter or misplaced caret.
  requestAnimationFrame(function () {
    editor.refresh();
  });

  window.ojEditor = {
    getValue: function () {
      return editor.getValue();
    },
    setValue: function (value) {
      editor.setValue(value);
      editor.save();
    },
    focus: function () {
      editor.focus();
    },
    refresh: function () {
      editor.refresh();
    },
    instance: editor,
  };
})();
