# Aris 2.0

**任务链调度器 · 重制版。** 本仓库是 2.0，与 1.0（`Z:\Desktop\Aris`）**是两个独立的 Git 仓库**。

- 1.0：进程调度器（链 → 任务 → 程序），已部署在 `Z:\Tools\Aris`，只做维护，不再加功能。
- 2.0：**Python 宿主**（链 → 任务 → **节点**，节点体是一段 Python），从零重写。

2.0 **不迁移、不适配** 1.0 的任务链文件 —— 运行逻辑已经不一样了，旧链手改转移。

---

## 当前状态：后端完成，前端四份并行方案待选型

| 部分 | 状态 |
| --- | --- |
| 执行内核（节点 / 任务 / 链 / 变量 / 失败两级 / 临时链 / 链自修改） | ✅ 完成 |
| 调度器（manual / once / daily / interval + 3 秒轮询刷新） | ✅ 完成 |
| 后端运行时（命令分发 / 事件推送 / 运行历史） | ✅ 完成 |
| 本地接口（loopback + 端口段 + 握手）+ 端口发现 | ✅ 完成 |
| CLI（11 个子命令） | ✅ 完成 |
| MCP Server（stdio，7 个 tool） | ✅ 完成 |
| 托盘（ctypes，失败降级） | ✅ 完成 |
| 启动时自动提权（只有 daemon；CLI / MCP 不提） | ✅ 完成 |
| 写命令（`create_chain` / `update_chain` / `delete_chain` / `validate_chain` / `check_code`） | ✅ 完成 —— 前端存链用；MCP 仍只读 |
| 链文件变化通知（`chains_changed` 事件）+ 乐观锁（`rev`） | ✅ 完成 |
| **前端** | 🟡 **四份并行方案已入库**（[`ui/`](ui/README.md)：gpt / claude / minimax / deepseek），待选型；桌面端未人工验收 |
| 打包成 exe | ⚠️ 配置已就绪（`Aris.spec` + `build.ps1`），**尚未实际构建过** |

**自测 681 个用例全过**；文档自检、文件大小检查通过。

---

## 快速上手

```bash
# 起后端（常驻托盘）
python main.py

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

退出码：`0` 成功 / `1` 失败 / `2` 用法错。
加 `--json` 输出 JSON（给脚本 / Agent 用）。

### 三个入口的关系

```
        ┌──────────────────────────────┐
        │  后端进程（常驻，含托盘）      │
        │  调度 / 执行 / 日志 / 变量     │
        └──────────────┬───────────────┘
                       │ 127.0.0.1:47800~47820（握手 + 帧）
        ┌──────────────┼───────────────┐
        │              │               │
     CLI 客户端     MCP Server      前端（ui/ 四方案）
   （不抢单实例锁） （不抢锁、不带托盘）  Tauri 2 独立 exe
```

**CLI 和 MCP 都不抢单实例锁** —— 1.0 最别扭的地方就是「起一个完整进程再转发，还会丢参数」。
2.0 它们只是后端的瘦客户端，直接发命令。

---

## 节点怎么写

节点 = 一段 Python 代码。完整规范见 [`doc/15-节点编写规范.md`](doc/15-节点编写规范.md)。

```python
# 节点里能直接用的名字
log.info("开始了")
var.set("key", 1)                      # 两级变量规范
chain.set_next_run("2030-01-01T08:00:00")   # 运行时改链 / 排下次运行
pid = proc.launch("D:/game/game.exe")  # 启动程序
save_image(截图数据, name="活动页面")
fail("试下一个节点")                    # 普通失败
abort("后面的别试了")                   # 完全失败
```

**节点之间不隔离**：第一个节点 `import` 的库，后面的节点都能用。

---

## 文档

| 文档 | 讲什么 |
| --- | --- |
| [`doc/14-节点化与MCP设计.md`](doc/14-节点化与MCP设计.md) | **设计**：节点模型、全局函数、变量、失败与续跑 |
| [`doc/15-节点编写规范.md`](doc/15-节点编写规范.md) | **怎么写节点**：内置函数、失败两级、链自修改、控制台运行 |
| [`doc/16-Aris2工程规范.md`](doc/16-Aris2工程规范.md) | **工程约束**：文件大小、错误与日志、测试、安全、代码组织 |
| [`doc/17-外部审查清单.md`](doc/17-外部审查清单.md) | **审查分级**：给外部审查者（AI / 人）的严重 / 警告 / 建议三级 |
| [`doc/18-Aris2入口与进程架构.md`](doc/18-Aris2入口与进程架构.md) | **入口与进程**：CLI / GUI / MCP、端口发现、参数转发、前后端分进程 |
| [`doc/19-本地接口协议.md`](doc/19-本地接口协议.md) | **协议定稿**：帧、握手、端口发现、命令清单（含 5 条写命令）、事件、MCP tool |
| [`doc/20-施工蓝图.md`](doc/20-施工蓝图.md) | **决策与约束**：71 条已定决策、硬约束、目录结构、设计速查、待办 |
| [`doc/21-施工记录.md`](doc/21-施工记录.md) | **施工过程**：分阶段计划、跑测试环境、当前进度与人工验收清单 |
| [`doc/22-审查记录.md`](doc/22-审查记录.md) | **审查记录**：两轮内部 + 三轮外部审查的问题、提交、剩余项 |
| [`doc/23-前端接入要点.md`](doc/23-前端接入要点.md) | **前端开工前必读**：架构硬约束、存链流程、文件变化同步、界面坑 |
| [`ui/README.md`](ui/README.md) | **四份前端方案**：gpt / claude / minimax / deepseek 的对照与跑法 |
| [`REVIEW-PROMPT.md`](REVIEW-PROMPT.md) | **第 1 轮外部审查提示词**（后端 + CLI + MCP 整体） |
| [`REVIEW-PROMPT-2.md`](REVIEW-PROMPT-2.md) | **第 2 轮外部审查提示词**（写命令 / 前端前置，含本轮改动清单与审查重点） |
| [`REVIEW-PROMPT-3.md`](REVIEW-PROMPT-3.md) | **第 3 轮外部审查提示词**（验证上一轮 17 条修复 + 找修复引入的新问题 + 补审执行器状态机） |

---

## 工程约定（摘要，详见 `doc/16`）

- **文件大小三档**：32 KB 提醒 / 40 KB 警告 / **48 KB 阻止提交**。
  检查脚本 `tools/size_check.py`，钩子 `.githooks/pre-commit`。
- **禁止静默失败**：不许裸 `except: pass`，捕获后至少 `LOG.warn`。
- **本地接口只绑 `127.0.0.1`**，绝不绑 `0.0.0.0`。
- **密钥不进任务链文件**，只放 `data/config.json`（已 gitignore）。
- **依赖方向单向**：`models ← core ← ipc ← entry`，禁止反向 import。
- **每个阶段一个提交，主干随时可部署。**

### 首次克隆后启用提交钩子

```bash
git config core.hooksPath .githooks
```

### 自检

```bash
python tools/run_tests.py             # 全部自测（391 个）
python tools/run_tests.py stage2      # 只跑某个阶段
python tools/docs_check.py            # 文档自检（链接 / 注入名 / 命令 / tool / 错误码）
python tools/size_check.py --all      # 文件大小体检
```

### 打包

```powershell
.\build.ps1                # 先跑自测 + 文档自检 + 大小检查，再 PyInstaller 目录打包
.\build.ps1 -Clean         # 先清 build/ 和 dist/
```

产物在 `dist/Aris/Aris.exe`。**目录打包，不是单文件** —— 后端只用标准库，体积本来就小。

> ⚠️ **还没实际构建过**：可用的 Python 里没装 PyInstaller。
> 构建前先 `python -m pip install pyinstaller`。

---

## 目录结构

```
Aris2/
├── main.py             启动器（打包入口）
├── Aris.spec           PyInstaller 配置
├── build.ps1           打包脚本（先自检再打包）
├── doc/                设计文档 14~23（14~19 设计，20~22 施工与审查，23 前端接入）
├── ui/                 前端四份并行方案（gpt / claude / minimax / deepseek）
├── design/             自己的界面设计（画布页 + 笔记 + 截图；双击 index.html 即用）
├── tools/
│   ├── run_tests.py    自测总入口
│   ├── tests/          阶段 1~5 的自测
│   ├── docs_check.py   文档自检
│   ├── size_check.py   文件大小检查
│   └── _trash.py       回收站删除（薄壳）
├── .githooks/          提交前钩子
├── data/               运行期数据（gitignore）
└── aris2/
    ├── version.py      全部常量
    ├── errors.py       异常体系
    ├── config.py       配置键集中定义 + 路径约定
    ├── models.py       Chain / Task / Node / Schedule
    ├── graph.py        可达性 / 祖先 / 控制台允许范围
    ├── logbus.py       日志总线
    ├── store.py        链文件读写
    ├── trash.py        回收站
    ├── core/           执行内核：namespace / chain_api / builtins / executor / scheduler / runtime
    ├── ipc/            本地接口：proto / server / client
    └── entry/          入口：intent / cli / mcp / daemon / tray / main
```
