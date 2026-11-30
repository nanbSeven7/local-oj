/**
 * Local OJ entry — browser half.
 *
 * Two entry points:
 *  - `conversation.session.header.utilities`: a compact "OJ 刷题" button in the
 *    conversation title bar.
 *  - `sidebar.footer.action`: a persistent sidebar row (icon-only when the
 *    sidebar is collapsed).
 *
 * Clicking uses DSH's right-sidebar Browser tab when available, so the OJ opens
 * beside the conversation. On surfaces without that service it falls back to a
 * normal browser tab.
 *
 * This file is a hand-written lazy-CJS client bundle. The format is the same as
 * the built-in DSH client plugins: executing the script only registers a
 * factory; module code runs when the Loader materializes the plugin.
 */
window.__ModuleLoader__.load({
  id: "dsh-local-oj-entry",
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });

    const { jsx, jsxs } = require("react/jsx-runtime");

    /** Local OJ address. Keep this in sync with run.py's default port. */
    const OJ_URL = "http://127.0.0.1:5000/";

    const CSS = `
      .dsh-local-oj-entry {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 28px;
        margin: 0 2px;
        padding: 0 9px;
        border: 0.5px solid var(--dsw-alias-border-l3, rgba(127, 127, 127, .3));
        border-radius: var(--dsw-radius-sm, 8px);
        background: transparent;
        color: var(--dsw-alias-label-primary, inherit);
        font: inherit;
        font-size: 13px;
        line-height: 1;
        text-decoration: none;
        white-space: nowrap;
        cursor: pointer;
      }
      .dsh-local-oj-entry:hover {
        background: var(--dsw-alias-interactive-bg-hover, rgba(127, 127, 127, .12));
        text-decoration: none;
      }
      .dsh-local-oj-entry:focus-visible {
        outline: var(--dsw-focus-ring-width, 2px) solid
          var(--dsw-focus-ring-color, var(--dsw-alias-state-business-primary, #2563eb));
        outline-offset: 1px;
      }
      .dsh-local-oj-mark {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        min-width: 22px;
        height: 16px;
        padding: 0 4px;
        border-radius: 4px;
        background: #2563eb;
        color: #fff;
        font-family: var(--ds-font-family-code, ui-monospace, monospace);
        font-size: 9px;
        font-weight: 700;
        letter-spacing: .02em;
        line-height: 1;
      }
      .dsh-local-oj-sidebar {
        display: flex;
        align-items: center;
        gap: 8px;
        width: calc(100% + 4px);
        height: 36px;
        margin: 2px -2px;
        padding: 0 8px;
        border-radius: var(--dsw-radius-md, 8px);
        color: var(--dsw-alias-label-primary, inherit);
        font: inherit;
        font-size: 14px;
        text-decoration: none;
        white-space: nowrap;
        overflow: hidden;
        cursor: pointer;
      }
      .dsh-local-oj-sidebar:hover {
        background: var(--dsw-alias-interactive-bg-hover, rgba(127, 127, 127, .12));
        text-decoration: none;
      }
      .dsh-local-oj-sidebar:focus-visible {
        outline: var(--dsw-focus-ring-width, 2px) solid
          var(--dsw-focus-ring-color, var(--dsw-alias-state-business-primary, #2563eb));
        outline-offset: -2px;
      }
      .dsh-local-oj-sidebar.dsh-local-oj-rail {
        width: 36px;
        height: 36px;
        margin: 0;
        padding: 0;
        justify-content: center;
      }
      .dsh-local-oj-rail .dsh-local-oj-label {
        display: none;
      }
      .dsh-local-oj-label {
        overflow: hidden;
        text-overflow: ellipsis;
      }
      @media (max-width: 760px) {
        .dsh-local-oj-entry .dsh-local-oj-label {
          display: none;
        }
      }
    `;

    /**
     * Open the OJ beside the conversation. The desktop composition provides
     * `sidebarRight`; Web or a stripped composition falls back to `window.open`.
     */
    function createOpenAction(ctx) {
      return function openOj(event) {
        if (event && typeof event.preventDefault === "function") event.preventDefault();

        const sidebarRight = ctx.get("sidebarRight");
        if (sidebarRight && typeof sidebarRight.openTab === "function") {
          try {
            sidebarRight.openTab("browser", {
              params: { url: OJ_URL },
              revealIfOpened: true,
            });
            return;
          } catch (error) {
            // A Web profile disables the sidebar Browser tab type. Fall through
            // to the external browser instead of leaving the click inert.
            console.warn("Local OJ: sidebar browser unavailable, opening externally", error);
          }
        }

        window.open(OJ_URL, "_blank", "noopener,noreferrer");
      };
    }

    /** Compact button in the conversation title-bar utilities. */
    function HeaderOjEntry({ openOj }) {
      return jsxs("a", {
        className: "dsh-local-oj-entry",
        href: OJ_URL,
        title: "打开本地 OJ 刷题平台",
        "aria-label": "打开本地 OJ 刷题平台",
        onClick: openOj,
        children: [
          jsx("span", { className: "dsh-local-oj-mark", "aria-hidden": "true", children: "OJ" }),
          jsx("span", { className: "dsh-local-oj-label", children: "刷题" }),
        ],
      });
    }

    /** Persistent sidebar footer row; label hides in the collapsed rail. */
    function SidebarOjEntry({ wide, openOj }) {
      return jsxs("a", {
        className:
          "dsh-local-oj-sidebar" + (wide === false ? " dsh-local-oj-rail" : ""),
        href: OJ_URL,
        title: "打开本地 OJ 刷题平台",
        "aria-label": "打开本地 OJ 刷题平台",
        onClick: openOj,
        children: [
          jsx("span", { className: "dsh-local-oj-mark", "aria-hidden": "true", children: "OJ" }),
          jsx("span", { className: "dsh-local-oj-label", children: "OJ 刷题" }),
        ],
      });
    }

    function installStyle(ctx) {
      const existing = document.querySelector('style[data-dsh-local-oj-entry="true"]');
      if (existing) existing.remove();
      const style = document.createElement("style");
      style.dataset.dshLocalOjEntry = "true";
      style.textContent = CSS;
      document.head.appendChild(style);
      ctx.effect(
        () => () => {
          style.remove();
        },
        "dsh-local-oj-entry: styles",
      );
    }

    function apply(ctx) {
      installStyle(ctx);
      const openOj = createOpenAction(ctx);
      const inject = () => ({ openOj });

      ctx.slots.inject("conversation.session.header.utilities", () =>
        ctx.slots.register(
          {
            name: "conversation.session.header.utilities",
            id: "local-oj-entry",
            order: 30,
            inject,
          },
          HeaderOjEntry,
        ),
      );

      ctx.slots.inject("sidebar.footer.action", () =>
        ctx.slots.register(
          {
            name: "sidebar.footer.action",
            id: "local-oj-entry",
            order: 30,
            inject,
          },
          SidebarOjEntry,
        ),
      );
    }

    exports.apply = apply;
    exports.inject = ["slots"];
    return module.exports;
  },
});
