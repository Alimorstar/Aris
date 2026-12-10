# Aris 2.0 前端 · 四份并行方案

四个 Agent 各做了一版前端，全部放在这里，互相独立、互不引用。

- **后端只有一份**（就是本仓库 `main` 分支的 `aris2/`），四份前端都只是客户端。
- **协议只有一套**（[`doc/19-本地接口协议.md`](../doc/19-本地接口协议.md)），四份都能连同一个后端。
- **硬约束一致**（[`doc/23-前端接入要点.md`](../doc/23-前端接入要点.md)）：不拉后端、不发 `shutdown`、前端退出不影响正在运行的链、写命令整份提交 + `expected_rev`、事件只当增量。

> 这里没有「谁对谁错」，只有四种取向。选型是产品决定，不是技术结论。

---

## 1. 一分钟看效果

| 方案 | 最快的看法 | 要不要装依赖 / 构建 |
| --- | --- | --- |
| [`gpt/`](gpt/) | 双击 [`gpt/preview/Aris-日间.html`](gpt/preview/Aris-日间.html) 或 [`Aris-夜航.html`](gpt/preview/Aris-夜航.html) | 只看不用；连后端要 `npm ci` + `npm run build:desktop` |
| [`claude/`](claude/) | 必须构建：`npm install` → `npm run dev` | **要**（Vue + Vite） |
| [`minimax/`](minimax/) | 双击 [`minimax/index.html`](minimax/index.html)，选晨曦 / 夜航 | 不用（纯静态） |
| [`deepseek/`](deepseek/) | 双击 [`deepseek/index.html`](deepseek/index.html)，选晨光 / 控制室；或双击 `tools/run-ui.cmd` 连真后端 | 不用（纯静态） |

后三个的「双击」都是真能用：内置模拟后端，能新建、编辑、校验、运行、停止、看日志和历史，数据在内存里，刷新复原。

---

## 2. 四份对照

| | `gpt` | `claude` | `minimax` | `deepseek` |
| --- | --- | --- | --- | --- |
| 技术栈 | 原生 ES Module + esbuild + CodeMirror 6 + Tauri 2 | Vue 3 + TypeScript + Vite + Element Plus + Pinia + CodeMirror 6 + Tauri 2 | 原生 ES Module，零依赖、零构建 | 原生 ES Module，零依赖、零构建 |
| 皮肤 | 纸白（日间）/ 夜航（深色），界面内切换 | 深色（侧栏）/ 浅色（顶栏），设置里切 | 晨曦 / 夜航，两个独立入口 + 选择页 | 晨光 / 控制室，两个入口 + 选择页 |
| 离线演示 | 两份自包含 HTML（各 ~450 KB，内联样式/脚本/编辑器） | 无，必须跑 Vite | 有（模拟后端） | 有（模拟后端） |
| 连真后端 | Tauri 内 Rust 侧持 TCP | Tauri 内 Rust 侧持 TCP | `tools/dev_bridge.py`（HTTP + SSE） | `tools/bridge.py`（HTTP + SSE）+ `run-ui.cmd` |
| 自测 | `node --test` + Playwright 界面验收 | 无 | `tools/smoke_test.js` | `tools/selftest.html` |
| 设计文档 | [`DESIGN.md`](gpt/DESIGN.md) | [`design-spec.md`](claude/design-spec.md) 等 5 份 | [`DESIGN.md`](minimax/DESIGN.md) | [`design/gui-spec.md`](deepseek/design/gui-spec.md) + 截图 |
| 体量（入库） | 1.3 MB | 219 KB | 348 KB | 647 KB |

四份都按「任务链 → 任务 → 节点」组织，都能编辑节点 Python、连 `next` / `on_error`，都做了日志（虚拟滚动或分级过滤）和运行状态。

---

## 3. 各自的跑法

### 3.1 `gpt/` —— 原生 + esbuild + Tauri

```bash
cd ui/gpt
npm ci                 # 只有它需要装依赖
npm run build          # 重建 preview/*.html 与 dist/
npm run build:desktop  # 出 ArisUI.exe（rustc + MSVC 已就绪）
```

桌面版和后端各自独立：先 `python main.py` 起后端，再开 `src-tauri/target/release/ArisUI.exe`。
细节与验收清单见 [`gpt/README.md`](gpt/README.md)。

### 3.2 `claude/` —— Vue 3 + Vite + Tauri

```bash
cd ui/claude
npm install
npm run dev            # 浏览器里看（http://localhost:5173）
npm run dev:tauri      # 或直接开 Tauri 窗口
```

交付说明、视觉指南、交接记录都在目录里（`DELIVERY.md` / `VISUAL-GUIDE.md` / `HANDOFF.md`）。

### 3.3 `minimax/` —— 纯静态，两套皮肤

```bash
# 只看界面：直接双击 index.html

# 连真后端（仓库根目录）
python main.py
python ui/minimax/tools/dev_bridge.py     # 默认 http://127.0.0.1:47900
```

逻辑冒烟：`node ui/minimax/tools/smoke_test.js`。皮肤结构见 [`minimax/README.md`](minimax/README.md)，规范见 [`DESIGN.md`](minimax/DESIGN.md)。

### 3.4 `deepseek/` —— 纯静态 + 自带桥

```bash
# 仓库根目录
python main.py
python ui/deepseek/tools/bridge.py        # 起桥并打开 http://127.0.0.1:47821/index.html
```

也可以双击 `ui/deepseek/tools/run-ui.cmd`。桥只做 HTTP ↔ 帧协议转换，不抢单实例锁、不转发 `shutdown`。自检页在 `tools/selftest.html`。

---

## 4. 四份都还没做的

- **桌面端真人验收**：托盘、UAC、RDP 会话、真机长跑，四份都只做到「能编译 / 能静态跑」。
- **选型**：还没有合并成一个。共同的部分（协议客户端、存链流程、日志虚拟滚动）已经验证可行，合并时按 `doc/23` 的约束拼装即可。
- **依赖与产物未入库**：`node_modules/`、`dist/`、`src-tauri/target/` 都在 `.gitignore` 里，`gpt/` 需要先 `npm ci`。

## 5. 目录约定

- 每个方案只改自己目录里的东西，公共的只有 `ui/README.md`（这份）和仓库 `doc/`。
- 新增方案就再加一个 `ui/<名字>/`，并在第 2 节表格里补一行。
- 各目录里的 `README.md` 是那个方案的原始说明，路径相对自己的目录；跨到仓库 `doc/` 一律用 `../../doc/`。
