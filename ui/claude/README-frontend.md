# Aris2 Frontend

Aris2 任务链调度器的桌面端前端，基于 **Tauri 2** + **Vue 3** + **TypeScript**。

---

## 📦 技术栈

- **框架**: Vue 3.5 (Composition API + `<script setup>`)
- **桌面壳**: Tauri 2.1
- **UI 库**: Element Plus 2.9
- **状态管理**: Pinia 2.2
- **路由**: Vue Router 4.5
- **代码编辑器**: CodeMirror 6
- **语言**: TypeScript 5.6
- **构建工具**: Vite 6.0

---

## 🎨 双主题设计

Aris2 提供两套完整的设计主题，自动匹配用户偏好：

| 主题 | 布局 | 色调 | 灵感来源 | 适用场景 |
|------|------|------|---------|---------|
| **深色主题（风格 A）** | 左侧导航栏 | 深色 (#1e1e1e) | VS Code | 长时间编码、低光环境 |
| **浅色主题（风格 B）** | 顶部导航栏 | 浅色 (#f5f7fa) | Notion / Linear | 管理视图、日常操作 |

### 切换主题

在应用内进入 **设置** → **外观** → **界面布局**，选择后重新加载。

或通过 URL 参数强制指定：
```
http://localhost:5173/?theme=light   # 浅色主题
http://localhost:5173/?theme=dark    # 深色主题
```

详细设计规范见 [`design-spec.md`](./design-spec.md)。

---

## 🚀 快速开始

### 环境要求

| 依赖 | 版本 |
|------|------|
| Node.js | ≥ 18.0 |
| pnpm | ≥ 8.0 |
| Rust | stable（仅 Tauri 构建） |

### 安装依赖

```bash
cd frontend
pnpm install
```

---

## 🛠️ 开发模式

### 1. 仅前端开发（推荐）

运行 Vite 开发服务器，连接已启动的 Aris 后端（端口 47800-47820）：

```bash
pnpm dev
```

浏览器访问: `http://localhost:5173`

**优点**：热重载快速、调试方便、无需 Rust 环境。  
**前提**：Aris 后端需单独运行（`python -m aris2.main` 或已构建的可执行文件）。

---

### 2. Tauri 桌面应用开发

运行完整的 Tauri 应用（Rust 后端 + Vue 前端）：

```bash
pnpm tauri dev
```

会打开桌面窗口（1200×800），前端热重载由 Vite 提供。

**注意**：首次运行会编译 Rust 依赖，耗时较长（3-10 分钟）。

---

## 📦 生产构建

### 构建 Tauri 桌面应用

```bash
pnpm tauri build
```

输出位置：
- **Windows**: `src-tauri/target/release/aris2.exe` + 安装包 (`.msi`)
- **macOS**: `src-tauri/target/release/bundle/macos/`
- **Linux**: `src-tauri/target/release/bundle/appimage/`

---

### 仅构建前端静态资源（可选）

```bash
pnpm build
```

输出到 `dist/`，可用于嵌入其他 Web 服务器。

---

## 📁 目录结构

```
frontend/
├── index.html                    # HTML 入口
├── package.json                  # 依赖配置
├── vite.config.ts                # Vite 配置
├── tsconfig.json                 # TypeScript 配置
├── design-spec.md                # 设计规范文档
├── HANDOFF.md                    # 交接文档
├── src-tauri/                    # Tauri Rust 层
│   ├── Cargo.toml
│   ├── tauri.conf.json
│   └── src/
│       ├── main.rs               # Tauri 应用入口
│       ├── commands.rs           # Tauri 命令
│       └── ipc.rs                # IPC 客户端（TCP 连接 Aris 后端）
└── src/                          # Vue 前端
    ├── main.ts                   # 应用入口（主题选择）
    ├── App.vue                   # 深色主题布局（左侧导航）
    ├── AppLight.vue              # 浅色主题布局（顶部导航）
    ├── router/
    │   └── index.ts              # 路由配置
    ├── stores/                   # Pinia 状态管理
    │   ├── connection.ts         # 连接状态
    │   ├── chains.ts             # 任务链数据
    │   ├── runtime.ts            # 运行状态
    │   └── logs.ts               # 日志数据
    ├── types/
    │   └── index.ts              # TypeScript 类型定义
    ├── utils/
    │   └── api.ts                # IPC 命令封装
    ├── assets/
    │   └── styles/
    │       ├── global.css        # 深色主题 CSS 变量
    │       └── theme-light.css   # 浅色主题 CSS 变量
    ├── components/
    │   ├── common/
    │   │   └── SvgIcon.vue       # 内联 SVG 图标
    │   └── editor/
    │       └── CodeEditor.vue    # CodeMirror 6 包装
    └── views/                    # 页面组件
        ├── ChainList.vue         # 任务链列表
        ├── ChainEditor.vue       # 任务链编辑器
        ├── Monitor.vue           # 运行监控
        ├── History.vue           # 历史记录
        └── Settings.vue          # 设置（含主题切换）
```

---

## 🔌 IPC 通信架构

前端通过 Tauri 与 Aris 后端通信：

```
Vue 前端 → Tauri Command → Rust IPC 客户端 → Aris 后端 (TCP 47800-47820)
                   ↑                            ↓
                   ← ← ← ← ← ← JSON 帧 ← ← ← ← ←
```

### 端口发现顺序
1. 读取 `.temp/ipc.port`
2. 读取 `%LOCALAPPDATA%\Aris\ipc.port` (Windows)
3. 读取 `%ProgramData%\Aris\ipc.port` (Windows)
4. 扫描 `127.0.0.1:47800-47820`

### 握手协议
- 魔术字: `ARIS-IPC`
- 帧格式: 4 字节大端长度 + UTF-8 JSON

详见 [doc/19-本地接口协议.md](../../doc/19-本地接口协议.md)。

---

## 🎯 核心功能

| 页面 | 功能 | 文件 |
|------|------|------|
| **任务链列表** | 卡片网格、搜索、运行/停止/编辑/删除 | `ChainList.vue` |
| **任务链编辑器** | 基本信息编辑、任务/节点管理、CodeMirror Python 编辑、校验、乐观锁 | `ChainEditor.vue` |
| **运行监控** | 实时运行状态、日志流（3s 轮询） | `Monitor.vue` |
| **历史记录** | 运行历史表格、筛选 | `History.vue` |
| **设置** | 连接状态、布局切换、关于信息 | `Settings.vue` |

---

## 🧪 调试技巧

### Tauri 开发者工具
Tauri 窗口中按 `F12` 或右键 → 检查元素，打开 DevTools。

### 查看 Rust 日志
```bash
# 启用 Tauri 内部日志
$env:RUST_LOG="tauri=debug,aris2_frontend=debug"
pnpm tauri dev
```

### 修改 Tauri 窗口尺寸
编辑 `src-tauri/tauri.conf.json` → `windows[0].width / height`。

---

## 📝 开发约定

### 1. 组件命名
- **页面组件**: PascalCase (`ChainList.vue`)
- **公共组件**: PascalCase (`SvgIcon.vue`)
- **文件名**: 与组件名一致

### 2. 样式规范
- 使用 CSS 变量（`var(--color-*)`），不硬编码颜色
- `scoped` 样式避免全局污染
- 间距遵循 4px 网格（`--spacing-*`）

### 3. 图标使用
- 全部使用内联 SVG（`SvgIcon.vue`）
- 新图标统一加入 `icons` 对象
- 尺寸: 14-18px（按钮/导航），48-64px（空状态）

### 4. 状态管理
- 全局状态用 Pinia stores
- 组件内部状态用 `ref` / `reactive`
- API 调用统一走 `utils/api.ts`

---

## 🐛 常见问题

### Q: Tauri 窗口无法打开？
**A**: 确认后端已运行且端口正确。检查 `src-tauri/src/ipc.rs` 端口发现逻辑。

### Q: 前端热重载不生效？
**A**: 
- **Vite 模式**：自动热重载
- **Tauri 模式**：前端热重载正常，Rust 层需重启

### Q: Element Plus 组件样式错乱？
**A**: 确认已导入 `element-plus/dist/index.css`（`main.ts` 中）。

### Q: 如何添加新页面？
**A**: 
1. 创建 `views/NewPage.vue`
2. 在 `router/index.ts` 添加路由
3. 在导航栏添加链接（`App.vue` 或 `AppLight.vue`）

### Q: 如何修改品牌色？
**A**: 编辑 `assets/styles/global.css` 和 `theme-light.css` 中的 `--color-brand` 变量。

---

## 📚 相关文档

- [设计规范文档](./design-spec.md) - 色彩、间距、组件设计
- [交接文档](./HANDOFF.md) - 项目背景和已完成内容
- [后端协议](../../doc/19-本地接口协议.md) - IPC 命令详细说明

---

## 📄 许可证

与 Aris 主项目保持一致。

---

**开发愉快！** 🎉
