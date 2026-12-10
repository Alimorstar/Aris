# Aris2 前端开发交接文档

**生成时间**: 2026/12/10 02:56:40  
**交接原因**: 当前会话上下文接近上限，需切换新会话继续开发

---

## 一、项目位置

| 路径 | 说明 |
|------|------|
| `C:\Users\admin\Desktop\Aris2` | 项目根目录 |
| `C:\Users\admin\Desktop\Aris2\frontend` | 前端工作目录（Tauri 2 + Vue 3） |
| `C:\Users\admin\Desktop\Aris2\doc\` | 后端文档目录 |

---

## 二、已完成的文件

### Rust / Tauri 层（全部完成 ✅）
| 文件 | 状态 |
|------|------|
| `frontend/src-tauri/src/ipc.rs` | IPC 客户端：端口发现、握手、4字节大端帧 |
| `frontend/src-tauri/src/commands.rs` | Tauri 命令：connect / disconnect / ipc_command |
| `frontend/src-tauri/src/main.rs` | Tauri 应用入口 |
| `frontend/src-tauri/Cargo.toml` | 依赖：tauri 2.0, tokio, serde, anyhow |
| `frontend/src-tauri/tauri.conf.json` | 窗口 1200×800，标题"Aris 2 · 任务链调度器" |
| `frontend/src-tauri/build.rs` | tauri_build |

### 前端配置（全部完成 ✅）
| 文件 | 状态 |
|------|------|
| `frontend/package.json` | Vue 3.5, Element Plus 2.9, Pinia, vue-router, CodeMirror 6, @iconify/vue |
| `frontend/vite.config.ts` | Vue 插件，alias @ → src，port 5173 |
| `frontend/tsconfig.json` | ESNext, bundler, strict |
| `frontend/index.html` | ⚠️ **未创建**，需新建 |

### TypeScript 层（全部完成 ✅）
| 文件 | 状态 |
|------|------|
| `frontend/src/types/index.ts` | 全协议类型：Chain, ChainTask, ChainNode, LogEntry, HistoryEntry, ArisEvent… |
| `frontend/src/utils/api.ts` | 所有 IPC 命令封装：ping, listChains, getChain, runChain, stopChain, createChain, updateChain, deleteChain, validateChain, checkCode… |

### Pinia Stores（全部完成 ✅）
| 文件 | 状态 |
|------|------|
| `frontend/src/stores/connection.ts` | 连接状态、connect/disconnect、backendInfo |
| `frontend/src/stores/chains.ts` | 链列表、fetchChains、fetchChain、saveChain、removeChain |
| `frontend/src/stores/runtime.ts` | 运行状态、run、stop、fetchStatus |
| `frontend/src/stores/logs.ts` | 日志列表、fetchLogs、clearLogs |

### Vue 组件与视图（部分完成）
| 文件 | 状态 |
|------|------|
| `frontend/src/main.ts` | 应用入口，注册 Pinia + Router + ElementPlus |
| `frontend/src/router/index.ts` | 路由：/ → /chains, /chains/:id, /monitor, /history, /settings |
| `frontend/src/assets/styles/global.css` | 深色主题 CSS 变量（风格 A） |
| `frontend/src/components/common/SvgIcon.vue` | 内联 SVG 图标组件（chain/monitor/history/settings/play/stop/edit/delete/add/reload/save/close/check/warning/info/node/schedule 等） |
| `frontend/src/components/editor/CodeEditor.vue` | CodeMirror 6 包装，Python 语法高亮，oneDark 主题 |
| `frontend/src/views/ChainList.vue` | 任务链列表，卡片网格，搜索，运行/停止/编辑/删除 |
| `frontend/src/views/ChainEditor.vue` | 任务链编辑器（主核心页）：基本信息、任务/节点编辑、CodeMirror、校验、乐观锁、只读模式 |
| `frontend/src/views/Monitor.vue` | 运行监控：运行状态、实时日志、3s 轮询 |
| `frontend/src/views/History.vue` | 历史记录表格 |
| `frontend/src/views/Settings.vue` | 设置：连接状态、重连、关于 |
| `frontend/src/App.vue` | 应用根组件（左侧导航栏布局）⚠️ 有轻微笔误需检查 |

---

## 三、待完成的任务 🔴

以下是**必须完成**的部分，优先级从高到低：

### 3.1 修复 App.vue 中的笔误（高优先级）
App.vue 中有几处笔误（写作时偶发），需检查并修正：
- `<router-link to="/monitor"` 和 `</router-link>` 标签未正确关闭（写成了 `</router>`）
- `.nav-item` 样式中 `align-items: optimistic` 应为 `align-items: center`
- `.connection-status .status-dot` 中 `1height` 应为 `height`
- `.colorcp-border` 应为 `--color-border`
- `.naw-item` 应为 `.nav-item`（settings 路由链接）

### 3.2 创建 index.html（必须）
```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Aris 2 · 任务链调度器</title>
  </head>
  <body>
    <div id="app"></div>
    <script type="module" src="/src/main.ts"></script>
  </body>
</html>
```

### 3.3 风格 B：现代浅色主题（全套，未开始）
这是用户要求的**第二套 UI**，风格完全不同：
- **设计方向**：Notion/Linear 风格，顶部导航栏，卡片布局，宽松留白
- **主色调**：背景 `#f5f7fa`，主色 `#7c3aed`（紫色），文字 `#1a1a2e`
- **实现方式**：通过 CSS 变量切换（在 App.vue 添加 `data-theme` 属性），或独立一套入口
- **文件建议**：
  - `frontend/src/assets/styles/theme-light.css` — 浅色变量覆盖
  - Settings.vue 中添加主题切换开关
  - 或者：直接在现有 CSS 变量体系里加一组 `[data-theme="light"]` 覆盖

#### 风格 B 的核心差异
| 项目 | 风格 A（已完成） | 风格 B（待做）|
|------|------|------|
| 整体色调 | 深色 #1e1e1e | 浅色 #f5f7fa |
| 导航位置 | 左侧竖向 | 顶部横向 |
| 卡片风格 | 暗底有边框 | 白底投影 |
| 主色 | #409eff（蓝） | #7c3aed（紫） |
| 文字风格 | VS Code 风 | Notion/Linear 风 |
| 字体 | 系统默认 | Resource Han Rounded（已有 OFL 授权） |

### 3.4 设计规范文档 design-spec.md（未开始）
放到 `frontend/design-spec.md`，内容包括：
- 色彩系统（两套主题的完整色板）
- 间距系统（4px 基准网格）
- 圆角规范（sm 4px / md 8px / lg 12px）
- 阴影层级
- 字体规范
- 组件设计规范（按钮、输入框、卡片、徽章、标签、弹窗）
- 图标使用规范（全部 SVG，不引入外部图标库）
- 动效规范（fast 150ms / base 250ms）
- 新增组件的开发指引

### 3.5 README-frontend.md（未开始）
放到 `frontend/README-frontend.md`，内容包括：
- 环境要求（Node 18+, Rust stable, pnpm）
- 安装：`pnpm install`
- 仅运行前端：`pnpm dev`（Vite 开发服务器，连接已运行的 Aris 后端）
- Tauri 桌面版：`pnpm tauri dev` / `pnpm tauri build`
- 目录结构说明
- 两套主题切换说明

---

## 四、关键设计决策（续作时参考）

### IPC 通信架构
- 前端 → Tauri 命令 `invoke('ipc_command', { cmd, args })`
- Tauri Rust 层管理 TCP 连接到 `127.0.0.1:47800-47820`
- 握手魔术字 `ARIS-IPC`，4字节大端长度 + UTF-8 JSON 帧
- 端口发现顺序：`.temp/ipc.port` → `%LOCALAPPDATA%\Aris\ipc.port` → `%ProgramData%\Aris\ipc.port` → 扫描端口范围

### 存链注意事项（来自 doc/23）
- 新链 chain.id 传空字符串，后端自动填充任务/节点 ID
- 更新链需传 `expected_rev` + `expected_updated_at` 做乐观锁，冲突会报错
- 结构错误阻止保存；语法错误只产生 warnings（允许保存）
- 只读模式（ipc.allow_write=false）时前端须禁用所有编辑操作，ChainEditor 已实现 `isReadOnly` ref

### 停止运行
- stop_chain 是异步的，收到响应不代表已停止
- 应轮询 get_status 确认状态变化，Monitor.vue 已有 3s 轮询

### 节点名称
- 节点 name 是合法 Python 3 标识符（允许中文）
- 存储时使用 node.id（非 name）来跳转

---

## 五、依赖版本（package.json 中已定义）

```
Vue 3.5.13 · Element Plus 2.9.0 · Pinia 2.2.6 · vue-router 4.5.0
CodeMirror 6.35.3 · @codemirror/lang-python · @codemirror/theme-one-dark
@iconify/vue 4.1.2 · @tauri-apps/api 2.1.1
TypeScript 5.6.3 · Vite 6.0.3
```

---

## 六、文件目录结构（当前实际状态）

```
frontend/
├── index.html                    ⚠️ 待创建
├── package.json                  ✅
├── vite.config.ts                ✅
├── tsconfig.json                 ✅
├── README-frontend.md            ⚠️ 待创建
├── design-spec.md                ⚠️ 待创建
├── src-tauri/
│   ├── Cargo.toml                ✅
│   ├── build.rs                  ✅
│   ├── tauri.conf.json           ✅
│   └── src/
│       ├── main.rs               ✅
│       ├── commands.rs           ✅
│       └── ipc.rs                ✅
└── src/
    ├── main.ts                   ✅
    ├── App.vue                   ⚠️ 有笔误待修复
    ├── router/
    │   └── index.ts              ✅
    ├── stores/
    │   ├── connection.ts         ✅
    │   ├── chains.ts             ✅
    │   ├── runtime.ts            ✅
    │   └── logs.ts               ✅
    ├── types/
    │   └── index.ts              ✅
    ├── utils/
    │   └── api.ts                ✅
    ├── assets/
    │   ├── styles/
    │   │   └── global.css        ✅ 风格A深色变量
    │   └── icons/                (空，图标已内联到 SvgIcon.vue)
    ├── components/
    │   ├── common/
    │   │   └── SvgIcon.vue       ✅ 内联SVG图标
    │   └── editor/
    │       └── CodeEditor.vue    ✅ CodeMirror 6 Python
    └── views/
        ├── ChainList.vue         ✅
        ├── ChainEditor.vue       ✅ (核心编辑器)
        ├── Monitor.vue           ✅
        ├── History.vue           ✅
        └── Settings.vue          ✅
```

---

*交接完毕。新会话接手后，建议第一步先修复 App.vue 笔误，第二步创建 index.html，然后推进风格 B 和两份文档。*
