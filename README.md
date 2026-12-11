# Local OJ — 本地简易在线判题系统

一个部署在个人电脑上的算法刷题 OJ：Flask + SQLite + 原生 HTML/CSS/JS，调用本机
`g++` 编译并运行 C++17 代码。

> **安全警告（务必阅读）**
>
> 本项目的判题程序**没有沙箱、没有内存限制、没有系统调用过滤**。用户提交的 C++
> 代码会以启动 Flask 的 Windows 用户权限直接运行，可以读写本机文件、访问网络。
>
> 只允许在**本机、可信环境、算法学习**场景使用。默认只监听 `127.0.0.1`，请勿修改为
> `0.0.0.0`，更不要做端口转发或部署到公网。若确实需要接收不可信代码，请把判题
> 放进虚拟机/容器/独立低权限账户，并配合真正的沙箱方案。

---

## 1. 功能

- 管理员录入/编辑题目：标题、题面、输入格式、输出格式、样例、提示、时间限制、标签。
- 标签分类与搜索：题目可打多个标签，首页支持按标签筛选和按标题/题面/标签搜索。
- 提交前调试：用自定义输入编译运行代码，查看 stdout/stderr、编译错误和耗时，不写入提交记录。
- 本地 CodeMirror IDE：C++ 语法高亮、行号、括号匹配、Tab=4 空格、Ctrl+Enter 提交，支持放大编辑。
- 每组题目可配置任意多组**隐藏测试点**（stdin 文本 + 标准答案文本），存放在 SQLite。
- 题目列表显示每题的时间限制、测试点数、提交数和 **AC 次数**。
- 题目超过 20 道时自动分页（每页 12 道），分页保留搜索和标签筛选。
- 题单合集：管理员可创建合集并勾选题目；公开页可浏览合集，题目仍完整显示在首页。
- 模拟比赛：支持 ACM（通过题数 + 罚时）和蓝桥杯（每题、每个测试点分值）两种赛制，包含比赛列表、倒计时、比赛内提交和排行榜；比赛时间可以设为「时间待定」，先把题目准备好，之后再排期。
- 按当前浏览器昵称显示做题进度：已 AC（绿色）、尝试过（橙色）、未开始（灰色），并用行底色和状态方块区分。
- 首页统计：可见题目、累计提交、AC 提交、**通过题数**（至少有一份 AC 提交的可见题目数）。
- 用户查看题目、填写昵称、提交 C++ 代码。
- 后台单线程判题队列：自动编译 → 逐测试点运行 → 比对输出 → 写回结果。
- 结果状态：`AC`、`WA`、`CE`、`TLE`、`RE`；另有 `SE` 表示判题环境/内部异常。
- 前端轮询判题结果，不需要手动刷新。
- 管理员可以查看全部提交、查看实际输出、重新判题、隐藏/删除题目。
- 依赖极少：Python 3.10+、Flask、g++。

## 2. 目录结构

```text
OJ/
├── run.py                     # 启动入口（默认 127.0.0.1:5000）
├── init_db.py                 # 建表 + 可选演示数据
├── requirements.txt
├── README.md
├── backend/                   # 后端（Flask，全部 Python 代码）
│   ├── app.py                 # 应用工厂、配置、模板过滤器
│   ├── db.py                  # SQLite 连接与表结构
│   ├── auth.py                # 管理员会话装饰器
│   ├── views.py               # 用户页面路由
│   ├── api.py                 # JSON 提交 / 轮询接口
│   ├── admin.py               # 管理员页面与题目 CRUD
│   ├── judge.py               # g++ 编译、运行、TLE/RE/WA 判定
│   └── constants.py           # 状态常量与中文标签
├── frontend/                  # 前端（HTML 模板 + 静态资源）
│   ├── templates/
│   │   ├── base.html
│   │   ├── index.html
│   │   ├── problem.html
│   │   ├── submissions.html
│   │   ├── submission.html
│   │   ├── admin_login.html
│   │   ├── admin_dashboard.html
│   │   ├── admin_problem_form.html
│   │   ├── 404.html
│   │   └── _macros.html
│   └── static/
│       ├── style.css
│       ├── app.js
│       ├── editor.js           # CodeMirror 初始化与 Tab/快捷键
│       └── vendor/codemirror/  # 本地 CodeMirror 5（离线可用）
├── data/                      # 运行期生成
│   ├── oj.sqlite3             # 题目、标签、测试点、提交记录
│   ├── .secret_key            # Flask 会话密钥（自动生成）
│   └── work/                  # 判题临时目录（每次判题后清理）
├── dsh-plugin/
│   └── dsh-local-oj-entry/    # DeepSeek Harness 对话界面 OJ 入口插件
├── scripts/
│   ├── start_oj.ps1           # 后台启动 OJ（供登录任务/手动调用）
│   └── stop_oj.ps1            # 停止 OJ
├── tools/
│   └── create_dp_collection.py   # 创建/刷新题单合集（示例工具）
└── tests/
    └── smoke_test.py          # 端到端测试：真编译、真运行
```

测试数据选择存放在 SQLite 的 `test_cases` 表中；每次判题从数据库读取，不依赖外部
文件。如果要备份整个题库和提交记录，复制 `data/oj.sqlite3` 即可。

## 3. 环境要求

| 依赖 | 版本 / 说明 |
| --- | --- |
| Python | 3.10 及以上（本项目在 3.12 上测试） |
| Flask | 3.x（按 `requirements.txt` 安装） |
| g++ | 支持 C++17 的 MinGW-w64 / MSYS2 / GCC / Clang |
| 浏览器 | Chrome / Edge / Firefox 等现代浏览器 |

### 3.1 Windows 安装 g++（三选一）

**方式 A：w64devkit（最省事，免安装）**

1. 打开 <https://github.com/skeeto/w64devkit/releases>，下载最新的
   `w64devkit-x64-*.7z.exe`。
2. 运行下载的 exe，解压到例如 `C:\Users\<你的用户名>\AppData\Local\w64devkit`。
3. 把 `...\w64devkit\bin` 加入系统 `PATH`，然后**新开** PowerShell 验证：

   ```powershell
   g++ --version
   ```

   本项目也会自动探测默认位置
   `%LOCALAPPDATA%\w64devkit\bin\g++.exe`。如果不在默认位置，可设置：

   ```powershell
   $env:OJ_GXX = "<w64devkit 目录>\bin\g++.exe"
   ```

**方式 B：MSYS2**

1. 安装 [MSYS2](https://www.msys2.org/)。
2. 打开 “MSYS2 UCRT64” 终端，执行：

   ```bash
   pacman -Syu
   pacman -S mingw-w64-ucrt-x86_64-gcc
   ```

3. 把 `C:\msys64\ucrt64\bin` 加入 `PATH`，验证 `g++ --version`。

> 程序会自动探测常见的 MSYS2 路径，包括
> `C:\msys64\ucrt64\bin\g++.exe` 和
> `%LOCALAPPDATA%\msys64\ucrt64\bin\g++.exe`。如果安装到了其他位置，
> 请设置 `OJ_GXX`。

**方式 C：Visual Studio 的 C++ 工具**

Visual Studio 自带的 `cl.exe` 不是 g++，本项目默认不调用它。若要用，需要自行写一个
包装脚本把编译参数转换为 MSVC 形式，或者直接使用上面两种 MinGW 方案。

> 如果启动日志显示“未找到 g++”，所有提交都会返回 `SE`。先解决编译器问题，再使用判题。

### 3.2 Linux / macOS

Ubuntu / Debian：

```bash
sudo apt update
sudo apt install python3 python3-venv g++
```

macOS（安装 Xcode Command Line Tools，提供 clang++；再用 `OJ_GXX` 指定）：

```bash
xcode-select --install
# 找到 clang++：which clang++
export OJ_GXX="$(which clang++)"
```

本项目默认识别 `g++`，Clang 也能编译 C++17；如果使用 clang++，必须通过 `OJ_GXX`
环境变量显式指定。

## 4. 部署步骤（Windows 推荐流程）

以下命令在项目目录 （本 README 所在目录） 中执行。

### 4.1 创建虚拟环境并安装依赖

```powershell
cd <项目目录>
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

如果 PowerShell 提示“禁止运行脚本”，可以只对当前终端临时放行：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

或者不激活，直接使用虚拟环境里的解释器：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

### 4.2 初始化数据库（可选加入演示题）

```powershell
python init_db.py --demo
```

输出示例：

```text
数据库已初始化：<项目目录>\data\oj.sqlite3
已创建演示题目 #1：A+B Problem
已创建演示题目 #2：区间和
演示数据写入完成。
```

`--demo` 只在题库为空时插入演示题；已有题目不会重复插入。只想建表就去掉
`--demo`。

### 4.3 设置管理员密码并启动

```powershell
$env:OJ_ADMIN_PASSWORD = "换成你自己的密码"
$env:OJ_ADMIN_USERNAME = "admin"   # 可选，默认 admin
python run.py
```

看到下面类似的输出即启动成功：

```text
==============================================================
 Local OJ 已启动
 访问地址 : http://127.0.0.1:5000
 管理员   : admin（密码来自 OJ_ADMIN_PASSWORD）
 ...
==============================================================
```

浏览器打开 <http://127.0.0.1:5000>。

管理员入口：<http://127.0.0.1:5000/admin/login>。

默认值（未设置环境变量时）：用户名 `admin`，密码 `admin123`。**强烈建议修改**。

> 上面的 `$env:` 只对当前 PowerShell 窗口有效。想持久化可执行
> `setx OJ_ADMIN_PASSWORD "你的密码"`，然后重新打开终端。注意 `setx` 的值会保存在
> 当前用户环境变量中，不要在多人共用电脑上使用弱密码。

## 5. 使用教程

### 5.1 管理员录入第一道题

1. 打开 <http://127.0.0.1:5000/admin/login>，用管理员账号登录。
2. 点击“新建题目”。
3. 填写：
   - **题目标题**：例如 `A+B Problem`；
   - **题目描述**：题意、数据范围；
   - **输入/输出格式**；
   - **样例输入/输出**：仅展示给用户，可留空；
   - **标签**：例如 `模拟, 数组, 贪心`，用于首页分类和搜索；
   - **时间限制**：每个测试点的毫秒数，范围 100–60000；
   - **隐藏测试点**：至少一组。每组的“测试输入”会原样写入程序 stdin，
     “标准答案”用于输出比对。
4. 可以点“添加测试点”增加多组；支持上移、下移、删除。
5. 保存后回到管理后台，确认“测试点”数量正确、题目状态为“显示”。

测试点示例（A+B）：

```text
输入：
1 2
输出：
3
```

再添加一组：

```text
输入：
1000000000 2000000000
输出：
3000000000
```

保存后，用户端只能看到题面和样例，**看不到隐藏测试点**。

### 5.2 用户提交代码

1. 首页点击题目。
2. 在“昵称”中填一个名字（会保存在浏览器 localStorage）。
3. 在代码框粘贴 C++17 代码，例如：

   ```cpp
   #include <bits/stdc++.h>
   using namespace std;

   int main() {
       ios::sync_with_stdio(false);
       cin.tie(nullptr);

       long long a, b;
       cin >> a >> b;
       cout << a + b << '\n';
       return 0;
   }
   ```

4. 可先在“调试运行”区域填写自定义输入，点击“运行调试”查看 stdout/stderr；
   调试不会产生提交记录。
5. 点击“提交判题”。
6. 页面会显示“判题中”，然后自动显示总体状态和每个测试点的结果。

### 5.3 查看提交记录

- 顶部“提交记录”可以按题目、状态、昵称筛选。
- 点击 `#编号` 或“详情”查看代码、编译输出、每个测试点状态。
- 管理员在详情页可以“重新判题”，也可以看到每个测试点的实际输出（用于排查
  WA）。普通用户看不到隐藏测试点的输入、标准答案和实际输出。

### 5.4 管理题目

- **编辑**：修改题面或测试点。保存时会整体替换测试点列表，旧提交结果不会重算。
- **隐藏/显示**：隐藏后普通用户无法访问题目和提交；管理员仍可见。
- **删除**：会级联删除该题的所有测试点和提交记录，不可恢复。
- **重判**：在提交详情页或管理员提交列表中操作。重判会清空旧明细并重新排队。

## 6. 判题规则

### 6.1 编译

```text
g++ -std=c++17 -O2 -pipe -o main.exe main.cpp
```

Windows 下会自动追加 `-static`，避免临时目录里运行程序时缺少 MinGW 的
`libstdc++` / `winpthread` DLL。

- 编译超时：默认 20 秒（可用 `OJ_COMPILE_TIMEOUT` 修改）。
- 返回非零：`CE`，前端展示编译器 stdout + stderr。
- 找不到 g++：`SE`，提示安装或设置 `OJ_GXX`。

### 6.2 运行与判定顺序

每个测试点都会：

1. 用测试输入作为 stdin 启动编译后的程序；
2. 用**每个测试点**的时间限制计时；
3. 按以下优先级判定：
   - 超时 → `TLE`；
   - 退出码非 0 → `RE`；
   - 输出与标准答案不一致 → `WA`；
   - 全部通过 → `AC`。

判题在**第一个未通过的测试点停止**（常见 OJ 行为），所以详情页可能只显示前面
若干测试点。全部通过时显示全部测试点。

> Windows 上启动一个进程本身有几十毫秒开销，而且计时包含进程启动时间。练习时建议
> 把时间限制设为 500 ms 以上，避免把正常程序误判为 TLE；算法题常见限制为
> 1000 ms 或 2000 ms。

### 6.3 输出比对

比较的是“规范化后的文本”：

- 统一 `CRLF` / `CR` 为 `LF`；
- 忽略每行**行末**空格和制表符；
- 忽略末尾多余空行；
- 保留行首空格、行内空格和中间空行。

因此：

```text
3   ← 行末空格会被忽略
```

视为与 `3` 相同；但 `3 4` 与 `3` 不同。

### 6.4 状态说明

| 状态 | 含义 |
| --- | --- |
| `AC` | Accepted，全部测试点通过 |
| `WA` | Wrong Answer，输出不一致 |
| `CE` | Compile Error，g++ 编译失败 |
| `TLE` | Time Limit Exceeded，单点运行超时 |
| `RE` | Runtime Error，非零退出码/崩溃 |
| `SE` | System Error，判题环境或内部异常（额外状态） |
| `PENDING` / `JUDGING` | 排队中 / 判题中 |

## 7. 配置项

所有配置都通过环境变量传入，Windows PowerShell 示例：

```powershell
$env:OJ_ADMIN_USERNAME = "admin"
$env:OJ_ADMIN_PASSWORD = "your-password"
$env:OJ_PORT = "5001"
$env:OJ_DATABASE = "<项目目录>\data\oj.sqlite3"
$env:OJ_GXX = "C:\msys64\ucrt64\bin\g++.exe"
python run.py
```

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `OJ_ADMIN_USERNAME` | `admin` | 管理员用户名 |
| `OJ_ADMIN_PASSWORD` | `admin123` | 管理员密码，**必须修改** |
| `OJ_SECRET_KEY` | 自动生成并保存到 `data/.secret_key` | Flask 会话密钥 |
| `OJ_DATABASE` | `data/oj.sqlite3` | SQLite 文件路径 |
| `OJ_JUDGE_WORK_DIR` | `data/work` | 判题临时目录 |
| `OJ_GXX` | 自动探测 | g++/clang++ 可执行文件路径 |
| `OJ_COMPILE_TIMEOUT` | `20` | 编译超时秒数 |
| `OJ_HOST` | `127.0.0.1` | 监听地址；非回环地址默认拒绝启动 |
| `OJ_PORT` | `5000` | 监听端口 |
| `OJ_ALLOW_PUBLIC` | 未设置 | 设为 `1` 才允许非回环监听（不推荐） |

> 不要设置 `OJ_HOST=0.0.0.0`。如果误设，程序会拒绝启动；除非显式设置
> `OJ_ALLOW_PUBLIC=1`，但那会失去最后一道防误暴露的保护。

## 8. 数据与备份

- 题目、测试点、提交记录都在 `data/oj.sqlite3`。
- 判题临时文件在 `data/work/`，每次判题结束会删除对应子目录。
- 备份：停止服务后复制 `data/oj.sqlite3`（以及同目录的 `-wal`/`-shm` 文件，如果存在）；
  或者用 SQLite 的 `.backup` 命令在线备份。
- 重置题库：停止服务，删除 `data/oj.sqlite3*`，重新执行 `python init_db.py --demo`。

## 9. 运行测试

项目自带端到端冒烟测试，会真实调用 g++：

```powershell
$env:OJ_GXX = "C:\msys64\ucrt64\bin\g++.exe"   # 如果 g++ 不在 PATH
python tests/smoke_test.py
```

测试覆盖：

- 输出规范化；
- AC（含行末空格、末尾空行）；
- WA；
- CE；
- TLE（死循环）；
- RE（非零退出码）；
- 提交前调试（自定义输入）；
- 管理员登录、创建题目、保存标签；
- 标签筛选与标签搜索。

测试使用临时数据库，不会修改 `data/oj.sqlite3`。

## 10. HTTP 接口（便于二次开发）

### 创建提交

```http
POST /api/submissions
Content-Type: application/json

{
  "problem_id": 1,
  "username": "alice",
  "source_code": "#include <bits/stdc++.h>\n..."
}
```

成功返回 `202`：

```json
{
  "id": 12,
  "status": "PENDING",
  "status_label": "等待判题",
  "url": "/submission/12",
  "poll_url": "/api/submissions/12"
}
```

### 查询提交

```http
GET /api/submissions/12
```

返回总体状态、`passed_cases` / `total_cases`、编译输出和测试点摘要。该接口不会返回
隐藏测试点的输入、标准答案或用户完整输出。

## 11. 常见问题

**Q：启动时报 `ModuleNotFoundError: No module named 'flask'`**

没有激活虚拟环境，或者装到了别的 Python。使用：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

**Q：提交全部返回 `SE`，提示找不到 g++**

先运行 `g++ --version`。如果命令不存在，把 MinGW 的 `bin` 加入 `PATH`，或设置
`$env:OJ_GXX="...\g++.exe"`，然后**重启** `python run.py`。管理后台首页会显示当前
识别到的编译器路径。

**Q：PowerShell 不允许激活虚拟环境**

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

这只影响当前窗口，不会改系统策略。

**Q：5000 端口被占用**

```powershell
$env:OJ_PORT = "5001"
python run.py
```

然后访问 <http://127.0.0.1:5001>。

**Q：编译时报 `bits/stdc++.h: No such file or directory`**

说明用的不是 MinGW-w64/GCC，或安装不完整。建议使用 w64devkit 或 MSYS2 的 UCRT64
工具链。也可以把代码改成只包含 `<iostream>` 等标准头文件。

**Q：判题一直停在“判题中”**

查看运行 `python run.py` 的终端是否有异常；检查 `data/work/` 是否有残留目录。
服务重启后会把未完成的提交重新排队。若仍卡住，可在管理员提交列表点“重判”。

**Q：中文输出乱码**

判题器优先按 UTF-8 解码，失败后尝试 GB18030。建议源代码和测试数据都保存为 UTF-8。
Windows 控制台的代码页不影响这里，因为判题使用管道捕获输出。

**Q：可以多人同时用吗？**

技术上可以在本机开多个浏览器；判题队列是单线程串行执行的。没有多用户登录、权限
隔离和资源配额，不适合作为公开服务。

## 12. 已知限制（有意保持简单）

- 无沙箱、无内存限制、无 CPU 时间隔离、无系统调用过滤。
- 判题队列在进程内，重启会丢失排队中的任务（启动时自动重新排队）。
- 单线程判题，一次只编译/运行一个提交。
- 没有用户注册/登录，昵称可随意填写。
- 没有 CSRF token、防刷题、防作弊等生产功能。
- 使用 Flask 内置开发服务器；仅适合本机学习，不适合作为生产 Web 服务。

如果这些限制有影响，可以在当前结构上逐步替换：用 `waitress`/`gunicorn` 跑 Web，
用独立队列 + 容器沙箱做判题，用正式用户系统替换管理员单账号。

## 13. DeepSeek Harness 对话界面入口（可选）

项目还包含一个 DSH 客户端插件，用来在对话界面里直接打开 OJ：

```text
dsh-plugin/dsh-local-oj-entry/
├── package.json          # dsh.bundle + dsh.client 声明
├── cordis.patch.yml      # 插入 Host Loader 行
├── lib/
│   ├── index.js          # Host 侧空插件
│   └── client.js         # 注册聊天标题栏和左侧栏入口
└── README.md
```

入口位置：

- 对话标题栏右侧的 **OJ 刷题** 按钮；
- 左侧栏底部的 **OJ 刷题** 常驻入口（收起侧栏时显示 `OJ`）。

点击后会调用 DSH 的 `sidebarRight.openTab('browser', ...)`，优先在当前对话右侧
内置浏览器中打开 <http://127.0.0.1:5000/>；没有该服务时回退到系统浏览器。

本地怎么接入这个插件：

- 源码：`dsh-plugin/dsh-local-oj-entry`
- DSH profile：`<DSH profile 目录>`
- profile 依赖：`dsh-local-oj-entry: link:<项目绝对路径>/dsh-plugin/dsh-local-oj-entry`
- profile 的 `dsh.profile.bundles` 已包含 `dsh-local-oj-entry`

如果 OJ 换了端口，修改 `lib/client.js` 顶部的 `OJ_URL`，保存后 DSH HMR 会自动
重新加载插件；未启用 HMR 时重启 DSH 即可。DSH 重启后，插件仍会从 profile 的
bundles 配置中自动加载。

> 该入口只负责打开 URL，不负责启动 Flask 服务。点击前请确认
> `http://127.0.0.1:5000/` 可访问。

## 14. 添加你自己的题目

本仓库**不包含任何题目内容**，数据库也是空的。拿到代码后有三种方式录题：

### 方式一：后台手动录入（推荐）

启动服务后访问 <http://127.0.0.1:5000/admin>，用管理员账号登录，逐题填写：

- 标题、题面、输入格式、输出格式、样例输入/输出、提示
- 时间限制（毫秒）
- 任意多组**隐藏测试点**：每组一个 stdin 文本 + 一个标准答案文本
- 标签（可选，首页可按标签筛选）

### 方式二：用演示题快速验证

```powershell
python init_db.py --demo
```

往空题库里写入两道演示题（A+B Problem、区间和），每道带 4 组测试点。
用来确认判题链路是否跑通，不需要自己造数据。

### 方式三：写导入脚本

如果你的题目有结构化来源（文档、PDF、题库导出），可以参考下面的思路自己写脚本：

```python
from backend.db import connect_db, set_problem_tags

conn = connect_db("data/oj.sqlite3")
with conn:
    cur = conn.execute(
        """INSERT INTO problems
           (title, description, input_format, output_format,
            sample_input, sample_output, hint, time_limit_ms, is_visible, created_at)
           VALUES (?,?,?,?,?,?,?,?,1,?)""",
        (title, desc, in_fmt, out_fmt, sample_in, sample_out, hint, 1000, now),
    )
    pid = cur.lastrowid
    for stdin_text, expected in cases:
        conn.execute(
            "INSERT INTO testcases (problem_id, stdin, expected) VALUES (?,?,?)",
            (pid, stdin_text, expected),
        )
    set_problem_tags(conn, pid, ["基础", "模拟"])
```

> 表结构见 `backend/db.py` 里的建表语句。`tools/` 目录下只保留了
> `create_dp_collection.py`（创建题单合集的工具），其余导入脚本属于作者私有题库，未公开。

### 关于标准答案

原作者的标准答案放在 `tools/reference_solutions/`，同样未公开。你自己的题建议单独
放一个不进版本库的目录（`.gitignore` 里加一条即可），避免误传。

## 15. 模拟比赛

管理员入口：`/admin/contests`；用户入口：导航栏「比赛」或 `/contests`。

### 15.1 创建比赛

后台「比赛管理」→「新建比赛」，可以设置：

- 比赛名称、说明、开始时间、比赛时长；
- 赛制：`ACM` 或 `蓝桥杯`；
- 是否在用户端显示；
- 从平台已有题库勾选比赛题目。

选择题目的区域可以直接添加新题目：

- 新建比赛时点「保存比赛并添加题目」，会先保存比赛，再进入题目编辑器；
- 已创建的比赛点「添加新题目」进入题目编辑器；
- 题目保存后会回到比赛编辑页并自动选中该题；
- 自定义题同时保存到普通题库，可在后台继续编辑测试点；
- 自定义题有「加入平台题库（首页题目列表）」选项：取消勾选后只在当前比赛中可见，
  不出现在首页题库、搜索和普通做题进度中，之后可在后台题目管理中重新设为可见；
- 如果是蓝桥杯赛制，回到比赛编辑页后即可填写该题每个测试点的分数。

**时间待定（先出题、后约时间）**

新建或编辑比赛时勾选「时间待定」，可以不填开始时间直接保存：

- 比赛以「时间待定」状态显示在 `/contests` 列表里（带黄色标签），题目、赛制、分值都会保存好；
- 待定期间比赛内题目对普通用户不可见，也不能提交（管理员可以进去检查题目）；
- 排行榜页会提示「时间还没确定」，不生成空榜；
- 等你确定时间后，进后台「比赛管理」，该比赛的按钮会变成「安排时间」，点进去取消勾选、填写开始时间即可开赛；
- 数据库层面用 `contests.is_tbd` 标记，待定的比赛 `start_at` / `end_at` 为空字符串。

### 15.2 两种赛制

**ACM 赛制**

- 题目只有全部测试点通过才计为通过；
- 罚时 = 首次通过时间（从比赛开始计算的分钟数） + 20 × 首次通过前的错误提交次数；
- 排行榜按通过题数降序、罚时升序排列。

**蓝桥杯赛制**

- 每道题可以给每个测试点单独设置分数；
- 提交会跑完全部测试点，通过的测试点累加得分，允许部分分；
- 同一道题取所有提交中的最高分；
- 排行榜按总分降序，再按最后一次提交时间升序排列；
- 比赛进行中不展示判题结果、测试点明细、得分和排行榜分数，比赛结束后统一公布。

**比赛进行中的结果可见性**

- ACM 赛制：提交后只显示这道题的整体状态，不返回测试点明细、每点通过数或编译器输出；
- 蓝桥杯赛制：比赛进行中完全隐藏判题结果和分数，比赛结束后才显示；
- 公开提交列表在比赛进行中不会展示比赛提交，避免提前泄露结果。

### 15.3 数据表

- `contests`：比赛基础信息、开始/结束时间、赛制；
- `contest_problems`：比赛题目与顺序；
- `contest_case_scores`：蓝桥杯每个测试点的分数；
- `submissions.contest_id`：比赛提交；
- `submissions.score`：蓝桥杯得分（ACM/普通练习为 0）。

比赛提交和普通题目提交共用同一套判题队列。比赛结束、未开始或题目不在比赛中时，
API 会拒绝提交。

> 比赛用户身份仍使用昵称，没有独立注册/登录；同一昵称的提交会合并到同一排行榜行。
> 判题仍然没有沙箱，模拟比赛只适合本机可信环境。
