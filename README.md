# Aris 2.0

**跑在自己电脑上的自动化流程管家。** 把每天的琐事排成班：到点备份、开机后签个到、隔几小时看一眼网页有没有新东西……每一步拆成 **执行链 → 任务 → 节点**，节点本身就是一小段 Python，失败了能看出卡在哪一步、可以补救、可以重跑。

> **说明**：本项目是本人自用的 vibe coding 工具，按自己的需求随手迭代，稳定性与功能完备度都不保证。**不建议用它替代成熟方案**（如现成的调度器、自动化平台或工作流引擎）；想拿去做正式用途请自行评估、谨慎使用。

- 纯本地运行：后端只监听 `127.0.0.1`，数据全部存在本机
- 后端只用 Python 标准库，没有第三方依赖
- 同时提供 **CLI**、**MCP Server**（给 AI 客户端用）和 **图形界面**
- 2.0 与 1.0（旧的进程调度器）互相独立，不迁移旧链

| 总览 | 管理 |
| --- | --- |
| ![总览](design/screens/总览.png) | ![管理](design/screens/管理.png) |
| **状况** | **设置** |
| ![状况](design/screens/状况.png) | ![设置](design/screens/设置.png) |
| **节点编辑** | **节点编辑（暗色）** |
| ![节点编辑](design/screens/节点编辑.png) | ![节点编辑-暗色](design/screens/节点编辑-暗色.png) |

更多画面见 [`design/screens/`](design/screens)（管理-深色 / 管理-窄屏 / 管理-运行中 / Python 节点）。

---

## 快速开始

```bash
# 起后端（常驻，本地端口 47800~47820）
python main.py --no-tray

# 另开一个终端用 CLI
python main.py list                 # 有哪些链
python main.py show <链>            # 看结构
python main.py run <链>             # 触发运行
python main.py run <链> --node <节点>   # 从暴露的节点开始跑
python main.py status               # 运行状态
python main.py logs --follow        # 实时日志
python main.py history <链>         # 运行历史
python main.py shutdown             # 让后端退出

# 给 AI 客户端用的 MCP Server（stdio）
python main.py --mcp
```

退出码：`0` 成功 / `1` 失败 / `2` 用法错。加 `--json` 输出 JSON（给脚本 / Agent 用）。

### 界面

- **浏览器版**：直接打开 [`design/Aris.html`](design/Aris.html)（单文件成品，不联网、不装东西）。没有后端时进入「本地演示」模式：可编辑保存，运行只模拟成功路径，不执行 Python。
- **目录版**：打开 [`design/index.html`](design/index.html)，配合后端使用。浏览器按文件地址隔离存储，固定用一个入口；迁移用「设置 → 导出/导入 JSON」。
- **桌面版**：`pwsh -File design/desktop.ps1`，复用 `ui/gpt` 里现成的 Tauri 2 壳，输出 `ArisUI.exe`（需要 Rust MSVC、Windows 构建工具、WebView2）。桌面端不自动启动后端。
- **打包后端为 exe**：`.\build.ps1`（PyInstaller 目录打包，产物 `dist/Aris/Aris.exe`；配置已就绪，尚未实际构建）。

### 节点怎么写

节点 = 一段 Python。完整规范见 [`doc/15-节点编写规范.md`](doc/15-节点编写规范.md)。

```python
# 节点里能直接用的名字
log.info("开始了")
var.set("key", 1)                            # 两级变量
chain.set_next_run("2030-01-01T08:00:00")    # 运行时改链 / 排下次运行
pid = proc.launch("D:/game/game.exe")        # 启动程序
save_image(截图数据, name="活动页面")
fail("试下一个节点")                          # 普通失败
abort("后面的别试了")                          # 完全失败
```

节点之间不隔离：第一个节点 `import` 的库，后面的节点都能用。

---

## 目录结构

```
Aris2/
├── main.py              启动入口（后端 / CLI / MCP）
├── Aris.spec / build.ps1  PyInstaller 打包配置
├── aris2/
│   ├── models.py        Chain / Task / Node / Schedule
│   ├── graph.py         可达性 / 祖先 / 控制台允许范围
│   ├── core/            执行内核：namespace / chain_api / builtins / executor / scheduler / runtime
│   ├── ipc/             本地接口：proto / server / client
│   └── entry/           入口：intent / cli / mcp / daemon / tray / main
├── design/              自绘界面：目录版（index.html）+ 单文件成品（Aris.html）
│   ├── app.* / manage.* / editor.* / canvas.* / backend.js / shell.js
│   ├── manual.html      内置使用文档
│   ├── assets/          CodeMirror 6 打包产物与第三方许可
│   ├── screens/         各屏截图
│   └── desktop.ps1      Tauri 壳构建脚本
├── ui/                  四份并行的前端参考方案（gpt / claude / minimax / deepseek）
├── doc/                 设计文档 14~24 与两份参考方案规范
├── tools/               自测、文档自检、文件大小检查、演示数据脚本
├── data/                运行期数据（gitignore）
├── .githooks/           提交前检查钩子
└── REVIEW-PROMPT*.md    三轮外部审查的提示词留档
```

---

## 文档

| 文档 | 内容 |
| --- | --- |
| [`doc/14-节点化与MCP设计.md`](doc/14-节点化与MCP设计.md) | 节点模型、全局函数、变量、失败与续跑 |
| [`doc/15-节点编写规范.md`](doc/15-节点编写规范.md) | 内置函数、失败两级、链自修改、控制台运行 |
| [`doc/16-Aris2工程规范.md`](doc/16-Aris2工程规范.md) | 文件大小、错误与日志、测试、安全、代码组织 |
| [`doc/17-外部审查清单.md`](doc/17-外部审查清单.md) | 给外部审查者的严重 / 警告 / 建议三级 |
| [`doc/18-Aris2入口与进程架构.md`](doc/18-Aris2入口与进程架构.md) | CLI / GUI / MCP、端口发现、参数转发、前后端分进程 |
| [`doc/19-本地接口协议.md`](doc/19-本地接口协议.md) | 帧、握手、端口发现、命令与事件清单 |
| [`doc/20-施工蓝图.md`](doc/20-施工蓝图.md) | 决策与硬约束 |
| [`doc/21-施工记录.md`](doc/21-施工记录.md) | 分阶段施工过程与验收清单 |
| [`doc/23-前端接入要点.md`](doc/23-前端接入要点.md) | 前端存链流程、文件变化同步、界面坑 |
| [`doc/24-界面设计说明.md`](doc/24-界面设计说明.md) | 界面任务说明 + 四份参考方案对照 |
| [`design/README.md`](design/README.md) | 自绘工作台的用法与再生成步骤 |
| [`ui/README.md`](ui/README.md) | 四份前端方案的对照与跑法 |

---

## 开发与自检

```bash
python tools/run_tests.py        # 全部自测（681 个用例）
python tools/run_tests.py stage2 # 只跑某个阶段
python tools/docs_check.py       # 文档自检
python tools/size_check.py --all # 文件大小体检
```

首次克隆后启用提交前钩子（文件大小检查 + 文档自检）：

```bash
git config core.hooksPath .githooks
```

### 工程约定（摘要，详见 `doc/16`）

- 文件大小三档：32 KB 提醒 / 40 KB 警告 / 48 KB 阻止提交（对 `aris2/` 强制）
- 禁止静默失败：不写裸 `except: pass`，捕获后至少记录警告
- 本地接口只绑 `127.0.0.1`，绝不绑 `0.0.0.0`
- 密钥、个人配置只放 `data/config.json`，不入库；`data/` 整个目录已 gitignore
- 依赖方向单向：`models ← core ← ipc ← entry`

### 界面再生成（`design/`）

```bash
node design/release.mjs     # 重新打包单文件 Aris.html
node design/build.mjs       # 改 CodeMirror 入口后重新打包编辑器依赖（依赖 ui/gpt/node_modules）
node design/smoke.cjs       # 用独立 Edge 上下文验收成品；加 index.html 验收目录版
```

---

## 第三方与致谢

- **CodeMirror 6** 及依赖（MIT），打包在 `design/assets/codemirror.js`，完整许可见 [`design/assets/licenses.txt`](design/assets/licenses.txt)
- Python 节点图标为参照 Python Software Foundation 双蛇标志重绘的单色描边 SVG，不是官方素材
- `ui/` 下的四份前端方案（gpt / claude / minimax / deepseek）是并行做的参考实现，仅作对照

---

## 许可证

本项目以 **GNU Affero General Public License v3.0（AGPL-3.0）** 发布，全文见 [`LICENSE`](LICENSE)。
通过网络向他人提供本程序（或其修改版）的服务时，同样需要按 AGPL-3.0 提供对应源码。
