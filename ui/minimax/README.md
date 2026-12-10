# Aris 2.0 前端（`ui/`）

任务链调度器的桌面前端。**两套皮肤、一套逻辑**：

| 皮肤 | 入口 | 气质 | 适合 |
| --- | --- | --- | --- |
| 晨曦 Dawn | [`dawn/index.html`](dawn/index.html) | 浅色、三栏工作台（左链列表 / 中流程图 / 右属性 / 底部日志） | 日常运维：找链 → 看结构 → 改节点 |
| 夜航 Night | [`night/index.html`](night/index.html) | 深色、画布优先（链标签页 / 可缩放流程图 / 终端式日志） | 长时间挂着盯运行 |

风格选择页：[`ui/index.html`](index.html)。设计规范：[`doc/24-前端设计规范.md`](DESIGN.md)。

---

## 1. 怎么跑

### 1.1 只想看界面（模拟数据）

双击 `ui/index.html`（或任意一个皮肤的 `index.html`）即可。

- 无构建、无依赖、无网络请求，`file://` 直接跑。
- 默认连**模拟后端**（`shared/mock-backend.js`）：4 条示例链、真实的命令 / 事件形状、
  假的执行过程（会发 `status` / `log` / `run` / `chains_changed`）。连上后会自动触发一次运行，
  界面一打开就有东西在动。**数据在内存里，刷新即还原。**
- 界面右上角会标「模拟数据」，主区会有一条提示条说明当前是模拟后端。

### 1.2 连真后端（开发期）

后端是 TCP 帧协议，浏览器不能直接连，所以用一个本地开发桥把帧转成 HTTP + SSE：

```bash
python main.py                      # 先起后端（常驻托盘）
python ui/minimax/tools/dev_bridge.py       # 再起桥，默认 http://127.0.0.1:47900
```

然后打开 <http://127.0.0.1:47900/dawn/> 或 `/night/`。前端检测到 `http(s)` 就会自动走 `http` 通道
（也可以用 `?transport=mock|http|tauri` 强制指定）。

桥只做三件事：`GET /info`（端口发现 + 握手）、`POST /rpc`（转发命令）、`GET /events`（SSE 推事件），
顺带把 `ui/` 静态文件发出去。它**只绑 127.0.0.1、不发 shutdown、不替前端拉后端**，
帧格式与握手全部复用 `aris2/ipc/proto.py`，没有重写一套协议。

### 1.3 正式形态（Tauri 2）

前端代码已经按 Tauri 的调用方式写好，**缺的只是 Rust 侧那五个接口**：

| 接口 | 方向 | 形状 |
| --- | --- | --- |
| `aris_connect` | `invoke` | 返回 `{info: {app, version, proto, schema, pid}, port, readonly}` |
| `aris_request` | `invoke` | 入参 `{cmd, args}`；成功返回 `data`，失败 reject `{code, message}` |
| `aris-event` | `emit` | payload `{event, data}`（后端推来的事件帧原样转发） |
| `aris-connection` | `emit` | payload `{state: "connecting"\|"connected"\|"offline", detail}` |
| （配置） | — | `tauri.conf.json` 里 `app.withGlobalTauri = true`，前端靠 `window.__TAURI__` 调 |

Rust 侧要做的事（照 [`doc/23`](../../doc/23-前端接入要点.md)）：

- 端口发现 + 握手 + 订阅事件都在 Rust 侧持有那条连接；WebView **不发 `fetch`**。
- 前端退出只关自己的连接，**不发 `shutdown`**、**不自动拉起后端**。
- 连不上就如实报「后端未运行」，不要静默重试到天荒地老。

---

## 2. 目录

```
ui/
├── index.html            风格选择页（两张矢量示意图）
├── shared/               共享层：两套皮肤共用
│   ├── dom.js            h() / s() / clear() / esc() / debounce()
│   ├── icons.js          SVG 图标表（24 栅格、1.75 描边、currentColor）
│   ├── format.js         文案、时间、状态 → tone 映射（纯函数）
│   ├── widgets.js        原子组件（按钮 / 胶囊 / 状态点 / 提示条 / 表单 / 空状态）
│   ├── mock-backend.js   模拟后端（照 doc/19 的命令与事件实现）
│   ├── transport.js      三种通道：tauri / http(dev_bridge) / mock
│   ├── store.js          状态 + 动作 + 事件处理 + 存链流程（乐观锁 / 冲突 / 只读）
│   ├── graph.js          流程图布局 + SVG 渲染（顺序 / next / on_error / 自环）
│   ├── editor.js         代码编辑器（零依赖兜底，可换 CodeMirror 6）
│   ├── inspector.js      属性面板（链 / 任务 / 节点）
│   ├── chainview.js      链头 / 提示条 / 后端校验 / 流程图入口
│   ├── logview.js        虚拟滚动日志
│   └── history.js        运行历史
├── dawn/                 皮肤「晨曦」：index.html + dawn.css + dawn.js
├── night/                皮肤「夜航」：index.html + night.css + night.js
└── tools/
    ├── smoke_test.js     逻辑冒烟自测（node，不开浏览器）
    └── dev_bridge.py     开发用 HTTP + SSE 桥
```

---

## 3. 深链参数

两个皮肤都支持，可以从托盘 / CLI / 文档直接跳到某条链的某个节点：

```
dawn/index.html?chain=daily-reward
night/index.html?chain=daily-reward&node=n-claim
dawn/index.html?chain=daily-reward&task=t-maint
```

`chain` 可以是链 id 或链名（名字有多条匹配时后端会要求用 id）。

---

## 4. 自测

```bash
node ui/minimax/tools/smoke_test.js
```

不开浏览器、不碰 DOM：把 `shared/` 里不依赖 DOM 的那层装进假 window，按 doc/19 跑一遍
**连接 → 拉全量 → 选链 → 就地改 → 校验 → 带乐观锁存 → 冲突不硬覆盖 → 运行 / 停止 → 删链 → 只读模式**，
共 32 项断言。改了 `shared/` 里的逻辑就跑一次。

浏览器里的检查靠手点：两套皮肤各开一遍，把「运行 / 停止 / 改节点 / 保存 / 冲突 / 断线」走一次。

---

## 5. 已经做到的 / 还没做的

**已经做到**

- 两套皮肤，共享同一套 store / 协议 / 组件 class。
- 链列表（搜索、过滤、正常链 / 临时链分组、运行中进度）。
- 链 / 任务 / 节点三级属性编辑，链级与任务级 preamble。
- 流程图（SVG）：泳道、节点、顺序 / `next` / `on_error` / 自环、运行状态着色、耗时、暴露标记。
- 存链全流程：`get_chain` → 就地改 → `validate_chain` → `update_chain(expected_rev)`；
  冲突给「重新载入 / 覆盖保存」；结构错与语法错分开说；只读模式切只读界面。
- 运行：受理即返回、停止是请求（显示「停止中」并轮询）、按 `chain_id` 的进度与节点状态。
- 日志：虚拟滚动、级别 / 关键词 / 只看当前链过滤、贴底跟随、「回到最新」。
- 运行历史：整链结果以记录为准，可展开看任务 → 节点两级。
- 断线 / 后端未运行 / 重连后拉全量，都有明确提示。
- 快捷键：Ctrl+S 保存、Ctrl+Enter 运行、Esc 取消选中、夜航 Ctrl+K 快速切换。
- 深链参数（`?chain=&task=&node=`）。

**还没做（下一步）**

- **Tauri 壳**（Rust 侧那五个接口）与打包成 `ArisUI.exe`。
- **CodeMirror 6** 换掉 `shared/editor.js` 的兜底编辑器（接口已经留好）。
- 托盘「打开前端」接上真实路径（后端按安装目录找 `ArisUI.exe`）。
- 拖拽排序节点（现在是上移 / 下移按钮）、画布框选、节点搜索。
- 变量 / 截图等运行产物的浏览面板。

---

## 6. 已知限制

- 模拟后端**不执行 Python**：节点是「假装跑」（按声明顺序推进并发事件），校验也只是演示级
  （结构 / 跳转 / 调度 / 空节点 / 重名等），**真校验只有后端一份**（`aris2/core/authoring.py`）。
- 没有 Tauri 壳之前，浏览器直接双击打开只能连模拟后端；连真后端走 dev_bridge。
- 皮肤固定两套（浅 / 深），没有做「跟随系统主题」和主题编辑器。
- 画布缩放是 CSS `transform`，节点很多（上百个）时不如真正的画布引擎流畅。
