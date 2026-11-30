# dsh-local-oj-entry

在 DeepSeek Harness 对话界面中加入「OJ 刷题」入口的本地 DSH 客户端插件。

## 入口位置

- 对话标题栏右侧的工具区：`OJ 刷题`
- 左侧栏底部的常驻入口：`OJ 刷题`（侧栏收起时显示 `OJ` 图标）

点击后优先调用 DSH 的内置右侧浏览器 `sidebarRight.openTab('browser', ...)`，
在对话旁边打开 <http://127.0.0.1:5000/>。如果当前 DSH 运行环境没有内置浏览器，
则回退到系统默认浏览器新标签页。

## 结构

```text
dsh-local-oj-entry/
├── package.json          # dsh.bundle + dsh.client 声明
├── cordis.patch.yml      # 插入 Host Loader 行
├── lib/
│   ├── index.js          # Host 侧空插件，仅维持 Loader 行
│   └── client.js         # 浏览器侧懒加载 CJS 插件，注册两个 slot
└── README.md
```

## 修改 OJ 地址

编辑 `lib/client.js` 顶部的：

```js
const OJ_URL = "http://127.0.0.1:5000/";
```

改成实际地址。如果 DSH 的 HMR 已启用，保存后会自动重新加载插件；否则重启 DSH。

## 安装到 DSH profile

插件源码位于本项目，推荐用 `link:` 方式装到 DSH profile，这样修改源码后能由
DSH HMR 自动更新：

```powershell
$node = "D:\DeepSeek\resources\runtime\primary-runtime\dependencies\node\bin\node.exe"
$pnpm = "D:\DeepSeek\resources\runtime\primary-runtime\dependencies\pnpm\bin\pnpm.mjs"
& $node $pnpm --dir "C:\Users\30852\.dsh\profiles\desktop" add "link:D:\Desktop\OJ\dsh-plugin\dsh-local-oj-entry"
```

然后在 profile 的 `package.json` 里把 `dsh-local-oj-entry` 加到
`dsh.profile.bundles` 数组末尾：

```json
"bundles": [
  "@deepseek-ai/dsh-base",
  "@deepseek-ai/dsh-web-app",
  "dsh-local-oj-entry"
]
```

如果 DSH 的 HMR 开启，保存 profile `package.json` 后插件树会重新组合；否则重启 DSH。

> 本插件只负责打开 URL，不负责启动 OJ 服务。使用前请确认
> `http://127.0.0.1:5000/` 可访问，OJ 服务启动方式见项目根目录 README。
