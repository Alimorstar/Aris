# Aris 2.0 · 前端（两套风格）

给 [`Aris 2.0`](../../README.md) 后端做的图形前端。同一份逻辑，两套视觉：
**A 晨光**（浅色、留白、文档感）与 **B 控制室**（深色、紧凑、仪表盘感）。

- 纯静态：`HTML + CSS + 原生 ES Module`，**没有构建步骤、没有 npm 依赖、没有外部字体和图标库**。
- 图标全部内联 SVG（`src/icons.js`），矢量、随主题变色。
- 没连后端时跑内置演示数据，改链 / 校验 / 存盘 / 冲突 / 运行 / 停止 / 日志 / 历史全流程都能走一遍。
- 设计规范见 [`design/gui-spec.md`](design/gui-spec.md) —— 新增组件前先读它。

![A 晨光](design/shots/light.png)
![B 控制室](design/shots/dark.png)

---

## 1 怎么打开

### 方式一：连真后端（推荐）

```bash
# 终端 1：起后端（仓库根目录，会常驻托盘）
python main.py

# 终端 2：起前端桥，会自动打开浏览器
python ui/deepseek/tools/bridge.py
```

也可以双击 `ui/deepseek/tools/run-ui.cmd`（等于 `python ui/deepseek/tools/bridge.py`），它会打开
`http://127.0.0.1:47821/index.html`，在那里选风格。

桥的作用：浏览器的 `fetch` / `EventSource` 说不了 Aris 的帧协议（`4 字节大端长度 + UTF-8 JSON`），
`bridge.py` 把 HTTP 翻成帧、把后端事件转成 SSE。**它不抢单实例锁、也不会转发 `shutdown`**，
关掉它不影响后端，关掉前端也不影响正在挂机的链。

### 方式二：只看演示数据

直接双击 `ui/index.html`，或在桥接地址后面加 `?mode=mock`。
此时界面用 `src/mock-backend.js` 顶替后端（内存里的假链、假运行、假日志），
顶栏与左栏都会标明「演示数据」。

### 方式三：桥在、后端没起

界面会明确显示「后端没有运行」，给两条路：重新连接 / 先用演示数据。
**前端不会自己去拉后端**（决策 38：前端退出不能影响链）。

---

## 2 和后端怎么对上

| 界面动作 | 命令 | 备注 |
| --- | --- | --- |
| 载入左栏 | `list_chains` | 正常链在前，临时链单列一组 |
| 打开链 | `get_chain` | 拿到的对象**就地改**，整份提交回去 |
| 编辑时校验 | `validate_chain`（停 0.4 秒） | 校验只有后端一份，界面不重复实现 |
| 输入代码 | `check_code`（停 0.7 秒） | 语法错可以存，结构错存不了 |
| 保存 | `update_chain` + `expected_rev` | 冲突不硬覆盖，弹「重新载入 / 用我的版本覆盖」 |
| 新建 | `create_chain` | 链 id 留空，由后端生成 |
| 删除 | `delete_chain` | 走后端回收站，失败回 `delete_failed` |
| 运行 | `run_chain` | 支持整链 / 指定任务 / 指定 exposed 节点 |
| 停止 | `stop_chain` | 是请求，界面显示「停止中…」并轮询 `get_status` |
| 日志 | `tail_log` + `log` 事件 | 虚拟滚动，环形缓冲最多显示 2000 行 |
| 历史 | `get_history` | 表格：结束时间 / 链 / 触发 / 结果 / 耗时 / run / 错误 |
| 运行总览 | `get_status` | 并发数、链数、运行时长、临时链数 |
| 事件 | `subscribe` | `log` / `status` / `run` / `chains_changed` / `notice` |

按 `doc/23` 的硬约束实现的部分：

- **整份提交**：`state.chain` 就是 `get_chain` 的返回值（含未知键 `_extra`），只改字段不重组对象。
- **新任务/新节点 id 留空**，由后端补；链 id 不给就不给。
- **`rev` 只用于乐观锁**：`update_chain` 带 `expected_rev`，不回写客户端给的 rev。
- **`chains_changed` 只当增量信号**：收到就重拉列表；正在编辑的那条比对 `rev`，不一致就提示"磁盘上的版本变了"。
- **重连拉全量**：SSE 重连后先 `list_chains` + `get_chain` + `tail_log` + `get_history`。
- **只读模式**：后端回 `write_disabled` 时把编辑面切成只读（顶栏 + 检查器都有标记），不是弹错误码。
- **不实现第二套校验**：界面只显示后端返回的 `errors` / `warnings`。

---

## 3 目录

```
ui/
├── index.html            选风格（两张大卡 + 结构示意 SVG）
├── app-light.html        风格 A 入口
├── app-dark.html         风格 B 入口
├── assets/
│   ├── base.css          骨架 + 全部组件（只用令牌）
│   ├── theme-light.css   令牌 A
│   ├── theme-dark.css    令牌 B + 布局差异（底栏通铺）
│   └── landing.css       选风格页
├── src/
│   ├── app.js            组装、事件委托、浮层、快捷键
│   ├── store.js          状态与动作（唯一发命令的地方）
│   ├── transport.js      通道：桥接 HTTP/SSE 或演示后端
│   ├── view-sidebar.js   左栏
│   ├── view-canvas.js    主区（任务分区 + 节点流）
│   ├── view-inspector.js 检查器（节点 / 链 / 检查）
│   ├── view-console.js   底栏（日志虚拟滚动 / 历史 / 运行）
│   ├── icons.js          内联 SVG 图标集
│   ├── util.js           时间/路径/防抖等
│   ├── mock-backend.js   演示后端
│   └── mock-data.js      演示数据（形状与 schema 1 一致）
├── tools/
│   ├── bridge.py         HTTP + SSE ↔ 本机后端帧协议
│   ├── run-ui.cmd        双击即用
│   └── selftest.html     在同一浏览器里跑一遍交互自检
└── design/
    ├── gui-spec.md       设计规范
    └── shots/            两套风格的截图
```

---

## 4 自检

```bash
# 起桥（--no-open 不弹浏览器）
python ui/deepseek/tools/bridge.py --no-open

# 浏览器打开 http://127.0.0.1:47821/tools/selftest.html
# 它会用 iframe 加载演示模式的界面，依次点：选节点 → 改字段 → 加节点 → 保存 → 运行 → 切页签
```

也可以用无头浏览器跑一次并读结果：

```bash
msedge --headless=new --virtual-time-budget=20000 \
  --dump-dom http://127.0.0.1:47821/tools/selftest.html | grep -A5 'id="selftest"'
```

---

## 5 已知边界

- **还没有 Tauri 壳。** 现在是一个浏览器前端：所有请求走 `bridge.py`。
  按 `doc/18` / `doc/23`，正式壳是独立的 `ArisUI.exe`，网络请求要搬到 Rust 侧包成
  `#[tauri::command]`，事件由 Rust 侧持有连接再 `emit` 给 WebView。
  本次交付的 `store.js` / `transport.js` 已经把"通道"抽成一层接口，
  换壳时只需要换掉 `transport.js` 的实现，其余不动。
- **演示后端的校验与语法检查是近似实现**（括号/引号配平、结构规则），
  只为让界面在没后端时能演示；连上真后端后这两件事一律以后端为准。
- 前端不做语法高亮（后端才是权威，高亮容易和真实语法偏差）；
  代码框有行号、Tab 缩进、`:` 结尾自动缩进、后端语法检查。
- 没有做拖拽排序：用节点上的上移/下移按钮，避免误拖改结构。
- 窗口最小宽度按 **1180px** 设计；窄于此会自动收窄左右栏，再窄建议不缩窗口。

---

## 6 许可

- 前端代码随 Aris 2.0 仓库（MIT，见仓库根 `README.md`）。
- 字体走系统栈（`Inter` / `Segoe UI` / `PingFang SC` / `Microsoft YaHei UI`），不打包字体文件。
- 图标为手写内联 SVG，无第三方图标库。
