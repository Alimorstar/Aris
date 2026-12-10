# Aris2 前端设计规范文档

**版本**: 1.0  
**生成时间**: 2026/12/10  
**维护人员**: 前端开发团队

---

## 一、设计理念

Aris2 任务链调度器提供两套完整的设计主题，满足不同使用场景和用户偏好：

### 风格 A：专业深色主题（Professional Dark）
- **定位**: 适合长时间编码工作的专业用户
- **灵感**: VS Code、JetBrains IDE
- **特点**: 低对比度、护眼、专注
- **布局**: 左侧导航栏（Sidebar Navigation）

### 风格 B：现代浅色主题（Modern Light）
- **定位**: 适合管理视图和日常操作的商务用户
- **灵感**: Notion、Linear、Figma
- **特点**: 清爽明亮、宽松留白、卡片式
- **布局**: 顶部导航栏（Top Navigation）

---

## 二、色彩系统

### 2.1 风格 A：深色主题色板

#### 背景色
```css
--color-bg-primary: #1e1e1e;      /* 主背景 */
--color-bg-secondary: #252526;    /* 侧边栏/卡片 */
--color-bg-tertiary: #2d2d30;     /* 输入框/悬停 */
--color-bg-elevated: #323233;     /* 弹出层 */
```

#### 边框色
```css
--color-border: #3e3e42;          /* 默认边框 */
--color-border-hover: #555555;    /* 悬停边框 */
```

#### 文字色
```css
--color-text-primary: #cccccc;    /* 主要文字 */
--color-text-secondary: #969696;  /* 次要文字 */
--color-text-tertiary: #6a6a6a;   /* 辅助文字 */
```

#### 功能色
```css
--color-brand: #409eff;           /* 品牌色（蓝色） */
--color-brand-hover: #66b1ff;     /* 品牌悬停 */
--color-brand-active: #3a8ee6;    /* 品牌按下 */

--color-success: #67c23a;         /* 成功（绿色） */
--color-warning: #e6a23c;         /* 警告（橙色） */
--color-danger: #f56c6c;          /* 危险（红色） */
--color-info: #4fc3f7;            /* 信息（青色） */
```

---

### 2.2 风格 B：浅色主题色板

#### 背景色
```css
--color-bg-primary: #f5f7fa;      /* 主背景 */
--color-bg-secondary: #ffffff;    /* 卡片/顶栏 */
--color-bg-tertiary: #f0f2f5;     /* 输入框/悬停 */
--color-bg-elevated: #ffffff;     /* 弹出层 */
```

#### 边框色
```css
--color-border: #e4e7ed;          /* 默认边框 */
--color-border-hover: #c0c4cc;    /* 悬停边框 */
```

#### 文字色
```css
--color-text-primary: #1a1a2e;    /* 主要文字 */
--color-text-secondary: #606266;  /* 次要文字 */
--color-text-tertiary: #909399;   /* 辅助文字 */
```

#### 功能色
```css
--color-brand: #7c3aed;           /* 品牌色（紫色） */
--color-brand-hover: #9333ea;     /* 品牌悬停 */
--color-brand-active: #6d28d9;    /* 品牌按下 */

--color-success: #10b981;         /* 成功（翠绿） */
--color-warning: #f59e0b;         /* 警告（琥珀） */
--color-danger: #ef4444;          /* 危险（鲜红） */
--color-info: #3b82f6;            /* 信息（天蓝） */
```

---

## 三、间距系统

### 3.1 基准网格：4px

所有间距、尺寸、边距均基于 4px 的倍数，确保视觉一致性。

```css
--spacing-xs: 4px;    /* 极小间距 */
--spacing-sm: 8px;    /* 小间距 */
--spacing-md: 12px;   /* 中间距 */
--spacing-lg: 16px;   /* 大间距 */
--spacing-xl: 24px;   /* 超大间距 */
--spacing-2xl: 32px;  /* 特大间距 */
```

### 3.2 使用规则

| 场景 | 推荐间距 | 示例 |
|------|---------|------|
| 图标与文字间隙 | `xs` - `sm` (4-8px) | 按钮内图标 |
| 表单项内间距 | `sm` - `md` (8-12px) | Input padding |
| 卡片内边距 | `md` - `lg` (12-16px) | Card padding |
| 组件间距 | `lg` - `xl` (16-24px) | 按钮组间隙 |
| 区块间距 | `xl` - `2xl` (24-32px) | Section margin |
| 页面外边距 | `xl` - `2xl` (24-32px) | Page padding |

---

## 四、圆角规范

### 4.1 圆角级别

```css
--radius-sm: 4px;     /* 风格 A 小圆角 */
--radius-md: 8px;     /* 风格 A 中圆角 */
--radius-lg: 12px;    /* 风格 A 大圆角 */

--radius-sm: 6px;     /* 风格 B 小圆角 */
--radius-md: 10px;    /* 风格 B 中圆角 */
--radius-lg: 14px;    /* 风格 B 大圆角 */
```

### 4.2 应用规则

| 组件类型 | 圆角大小 | 说明 |
|---------|---------|------|
| 按钮、徽章、标签 | `sm` (4px/6px) | 小型交互元素 |
| 输入框、下拉框 | `sm` (4px/6px) | 表单控件 |
| 卡片、面板 | `md` (8px/10px) | 中型容器 |
| 对话框、抽屉 | `lg` (12px/14px) | 大型弹出层 |
| 圆形头像、指示点 | `50%` | 完全圆形 |
| 药丸状（Pill） | `20px` 或更大 | 连接状态指示器 |

---

## 五、阴影层级

### 5.1 阴影定义

#### 风格 A（深色）
```css
--shadow-sm: 0 2px 4px rgba(0, 0, 0, 0.3);    /* 轻微浮起 */
--shadow-md: 0 4px 12px rgba(0, 0, 0, 0.4);   /* 中等浮起 */
--shadow-lg: 0 8px 24px rgba(0, 0, 0, 0.5);   /* 明显浮起 */
```

#### 风格 B（浅色）
```css
--shadow-sm: 0 1px 3px rgba(0, 0, 0, 0.08);   /* 轻微浮起 */
--shadow-md: 0 4px 12px rgba(0, 0, 0, 0.1);   /* 中等浮起 */
--shadow-lg: 0 10px 40px rgba(0, 0, 0, 0.12); /* 明显浮起 */
```

### 5.2 使用场景

| 阴影级别 | Z 轴高度 | 应用场景 |
|---------|---------|---------|
| `sm` | 1-2px | 卡片默认、工具提示 |
| `md` | 4-8px | 下拉菜单、悬浮按钮 |
| `lg` | 16-24px | 对话框、抽屉、模态层 |

---

## 六、字体规范

### 6.1 字体族

```css
/* 界面字体 */
--font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', 
               'Helvetica Neue', Arial, 'PingFang SC', 'Microsoft YaHei', sans-serif;

/* 等宽字体（代码编辑器） */
--font-mono: 'Cascadia Code', 'Fira Code', 'Source Code Pro', 'Consolas', monospace;
```

### 6.2 字号层级

| 用途 | 字号 | 行高 | 字重 |
|------|------|------|------|
| 大标题（Page Title） | 24px | 1.3 | 600 |
| 中标题（Section Title） | 18px | 1.4 | 600 |
| 小标题（Card Title） | 16px | 1.4 | 600 |
| 正文（Body） | 14px | 1.5 | 400 |
| 辅助文字（Caption） | 13px | 1.4 | 400 |
| 小号文字（Small） | 12px | 1.3 | 400 |
| 极小文字（Micro） | 11px | 1.2 | 400 |

### 6.3 字重规范

- **400 (Regular)**: 正文、描述
- **500 (Medium)**: 导航项、按钮文字
- **600 (Semibold)**: 标题、强调
- **700 (Bold)**: 仅用于特殊强调（慎用）

---

## 七、动效规范

### 7.1 过渡时长

```css
--transition-fast: 150ms ease;              /* 快速响应 */
--transition-base: 250ms ease;              /* 标准过渡 */

/* 或使用更平滑的缓动函数： */
--transition-fast: 150ms cubic-bezier(0.4, 0, 0.2, 1);
--transition-base: 250ms cubic-bezier(0.4, 0, 0.2, 1);
```

### 7.2 使用场景

| 过渡类型 | 时长 | 应用 |
|---------|------|------|
| `fast` | 150ms | 悬停、焦点、按钮状态 |
| `base` | 250ms | 展开/折叠、淡入淡出 |
| 自定义 | 300-500ms | 页面切换、抽屉滑入 |

### 7.3 可动画属性

**推荐**（性能友好）：
- `opacity`
- `transform` (translate, scale, rotate)
- `background-color`
- `color`
- `border-color`

**避免动画**：
- `width` / `height`（除非必要）
- `top` / `left`（用 `transform` 代替）
- `box-shadow`（除非变化轻微）

---

## 八、组件设计规范

### 8.1 按钮（Button）

#### 尺寸规格
| 尺寸 | 高度 | 水平 padding | 字号 | 圆角 |
|------|------|-------------|------|------|
| Small | 28px | 12px | 13px | sm |
| Medium | 32px | 16px | 14px | sm |
| Large | 40px | 20px | 15px | sm |

#### 类型与状态
- **Primary**: 品牌色背景，白色文字
- **Default**: 中性背景，默认文字
- **Danger**: 危险色背景，白色文字
- **Text**: 无背景，文字颜色
- **Disabled**: 50% 不透明度，禁用鼠标事件

#### 实现示例
```vue
<el-button type="primary" size="small">
  <SvgIcon name="add" :size="14" />
  新建任务
</el-button>
```

---

### 8.2 输入框（Input）

#### 规格
- **高度**: 32px (medium) / 28px (small)
- **内边距**: 0 12px
- **边框**: 1px solid `--color-border`
- **圆角**: `--radius-sm`
- **字号**: 14px

#### 状态
- **默认**: 灰色边框
- **聚焦**: 品牌色边框，轻微外发光
- **错误**: 危险色边框
- **禁用**: 50% 不透明度，灰色背景

---

### 8.3 卡片（Card）

#### 风格 A（深色）
```css
background: var(--color-bg-secondary);
border: 1px solid var(--color-border);
border-radius: var(--radius-md);
padding: 16px;
transition: border-color 150ms ease;

&:hover {
  border-color: var(--color-brand);
}
```

#### 风格 B（浅色）
```css
background: var(--color-bg-secondary);
border: 1px solid var(--color-border);
border-radius: var(--radius-md);
padding: 20px;
box-shadow: var(--shadow-sm);
transition: box-shadow 150ms ease, transform 150ms ease;

&:hover {
  box-shadow: var(--shadow-md);
  transform: translateY(-2px);
}
```

---

### 8.4 徽章与标签（Badge & Tag）

#### 徽章（数字/状态指示）
```css
padding: 2px 8px;
border-radius: 10px;
font-size: 12px;
font-weight: 500;
background: var(--color-bg-tertiary);
color: var(--color-text-secondary);
```

#### 标签（分类/状态）
```vue
<el-tag size="small" type="success">已启用</el-tag>
<el-tag size="small" type="warning">已禁用</el-tag>
<el-tag size="small" type="info">临时</el-tag>
```

---

### 8.5 导航项（Nav Item）

#### 风格 A：侧边栏导航
```css
.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  color: var(--color-text-secondary);
  font-size: 14px;
  transition: all 150ms ease;
}

.nav-item.active {
  background: rgba(64, 158, 255, 0.15);
  color: var(--color-brand);
}
```

#### 风格 B：顶部导航
```css
.nav-link {
  padding: 8px 16px;
  border-radius: var(--radius-sm);
  position: relative;
}

.nav-link.active::after {
  content: '';
  position: absolute;
  bottom: -1px;
  left: 16px;
  right: 16px;
  height: 2px;
  background: var(--color-brand);
}
```

---

### 8.6 对话框与弹出层（Dialog & Popover）

#### 对话框规格
- **最小宽度**: 480px
- **最大宽度**: 800px
- **圆角**: `--radius-lg`
- **阴影**: `--shadow-lg`
- **背景遮罩**: `rgba(0, 0, 0, 0.5)`

#### 确认对话框
```javascript
ElMessageBox.confirm('确定要删除这条任务链吗？', '确认删除', {
  type: 'warning',
  confirmButtonText: '确认',
  cancelButtonText: '取消',
})
```

---

### 8.7 状态指示器（Status Indicator）

#### 运行中指示
```vue
<div class="running-indicator">
  <div class="pulse-dot"></div>
  <span>运行中</span>
</div>

<style>
.pulse-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-success);
  animation: pulse 1.5s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(1.2); }
}
</style>
```

#### 连接状态点
```css
.status-dot {
  width: 6-8px;
  height: 6-8px;
  border-radius: 50%;
  background: var(--color-danger);  /* 未连接 */
}

.connected .status-dot {
  background: var(--color-success);
  box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.2);  /* 外发光 */
}
```

---

## 九、图标使用规范

### 9.1 矢量 SVG 图标

**全部使用内联 SVG**，不引入外部图标库（Iconify、Font Awesome 等），确保：
- 完全可控的颜色（继承 `currentColor`）
- 无网络依赖
- 文件体积小
- 渲染清晰

### 9.2 图标尺寸

| 场景 | 尺寸 | 示例 |
|------|------|------|
| 导航图标 | 18px | 侧边栏/顶栏导航 |
| 按钮图标 | 14-16px | 按钮内图标 |
| 卡片元信息 | 14px | 任务数/节点数图标 |
| 大型插画 | 48-64px | 空状态占位 |

### 9.3 添加新图标

在 `SvgIcon.vue` 的 `icons` 对象中添加：

```typescript
const icons: Record<string, string> = {
  newIcon: `<path d="..." stroke="currentColor" stroke-width="2"/>`,
}
```

**图标规范**：
- viewBox 统一为 `0 0 24 24`
- stroke-width 推荐 `2` 或 `1.5`
- 使用 `currentColor` 继承文字颜色
- 保持笔画端点 `stroke-linecap="round"`
- 保持连接点 `stroke-linejoin="round"`

### 9.4 现有图标清单

| 图标名 | 用途 | 视觉 |
|--------|------|------|
| `chain` | 任务链 | 链条图标 |
| `monitor` | 运行监控 | 显示器+曲线 |
| `history` | 历史记录 | 时钟+箭头 |
| `settings` | 设置 | 齿轮 |
| `play` | 运行 | 圆形播放 |
| `stop` | 停止 | 圆形停止 |
| `edit` | 编辑 | 铅笔 |
| `delete` | 删除 | 垃圾桶 |
| `add` | 新建 | 圆形加号 |
| `reload` | 刷新 | 旋转箭头 |
| `save` | 保存 | 软盘 |
| `close` | 关闭 | X |
| `check` | 校验/确认 | 对勾 |
| `warning` | 警告 | 三角感叹号 |
| `info` | 信息 | 圆形 i |
| `node` | 节点 | 两个矩形+连线 |
| `schedule` | 计划 | 日历 |
| `chevronDown` | 展开 | V 形下箭头 |
| `chevronRight` | 右箭头 | > 形箭头 |
| `connected` | 已连接 | 对勾路径 |
| `sun` | 浅色主题 | 太阳 |
| `moon` | 深色主题 | 月亮 |

---

## 十、布局规范

### 10.1 风格 A：左侧导航布局

```
┌────────────────────────────────┐
│ Logo │                         │
│──────│                         │
│ 任务链 │      主内容区            │
│ 监控  │   (router-view)        │
│ 历史  │                         │
│ 设置  │                         │
│──────│                         │
│ 连接  │                         │
└────────────────────────────────┘
  200px         Flex: 1
```

- 侧边栏固定宽度 200px
- 主内容区占据剩余空间
- 垂直滚动在主内容区

---

### 10.2 风格 B：顶部导航布局

```
┌──────────────────────────────────┐
│ Logo │ 任务链 监控 历史 设置 │ 连接 │
└──────────────────────────────────┘
┌──────────────────────────────────┐
│                                  │
│        主内容区（居中）             │
│      max-width: 1400px           │
│                                  │
└──────────────────────────────────┘
```

- 顶栏固定高度 64px
- 内容区居中，最大宽度 1400px
- 两侧自动留白

---

### 10.3 页面内布局

#### 视图头部
```vue
<header class="view-header">
  <div class="header-left">
    <h1 class="view-title">页面标题</h1>
    <span class="count-badge">12 条</span>
  </div>
  <div class="header-actions">
    <el-input placeholder="搜索..." />
    <el-button>刷新</el-button>
    <el-button type="primary">新建</el-button>
  </div>
</header>
```

#### 卡片网格
```css
.chain-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(380px, 1fr));
  gap: 16px;
}
```

#### 两列布局（编辑器）
```css
.editor-layout {
  display: grid;
  grid-template-columns: 320px 1fr;
  gap: 16px;
}
```

---

## 十一、响应式设计

### 11.1 断点定义

| 断点 | 宽度 | 设备 |
|------|------|------|
| xs | < 768px | 手机 |
| sm | 768px - 1024px | 平板 |
| md | 1024px - 1280px | 小屏笔记本 |
| lg | 1280px - 1920px | 标准显示器 |
| xl | > 1920px | 大屏/4K |

### 11.2 适配规则

由于 Aris2 是**桌面应用（Tauri）**，主要针对 1200×800 以上的窗口，**暂不强制移动端适配**，但需确保：

- 窗口最小宽度 1024px 可用
- 卡片网格自动响应（`auto-fill` + `minmax`）
- 长文本省略（`text-overflow: ellipsis`）

---

## 十二、无障碍（Accessibility）

### 12.1 基本原则

1. **键盘导航**：所有交互元素可用 Tab 键访问
2. **焦点可见**：焦点状态有明显视觉反馈
3. **颜色对比**：文字与背景对比度 ≥ 4.5:1 (WCAG AA)
4. **语义化标签**：使用 `<button>`、`<nav>`、`<main>`
5. **替代文本**：图标旁有文字说明，或 `aria-label`

### 12.2 实践

```vue
<!-- ✅ 正确：图标+文字 -->
<el-button>
  <SvgIcon name="play" :size="14" />
  运行
</el-button>

<!-- ⚠️ 仅图标时需 aria-label -->
<button aria-label="主题切换" class="theme-toggle">
  <SvgIcon name="sun" :size="18" />
</button>
```

---

## 十三、新增组件开发指引

### 13.1 创建流程

1. **确定组件类型**：公共组件 (`common/`)、编辑器组件 (`editor/`)、业务组件 (`views/`)
2. **参考设计规范**：色彩、间距、圆角、动效
3. **使用 CSS 变量**：不硬编码颜色/尺寸
4. **测试两套主题**：分别在深色和浅色主题下验证视觉效果
5. **确保图标内联**：新图标加入 `SvgIcon.vue`

### 13.2 组件模板

```vue
<template>
  <div class="my-component">
    <!-- 组件内容 -->
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'

// Props
const props = defineProps<{
  title: string
}>()

// State
const loading = ref(false)

// Methods
function handleAction() {
  // ...
}
</script>

<style scoped>
.my-component {
  padding: var(--spacing-lg);
  border-radius: var(--radius-md);
  background: var(--color-bg-secondary);
  border: 1px solid var(--color-border);
  transition: border-color var(--transition-fast);
}

.my-component:hover {
  border-color: var(--color-brand);
}
</style>
```

---

## 十四、性能优化建议

### 14.1 CSS

- 使用 CSS 变量减少重复
- 避免深层嵌套选择器（> 3 层）
- 动画优先使用 `transform` 和 `opacity`
- 避免全局样式污染（使用 `scoped`）

### 14.2 组件

- 大列表使用虚拟滚动（如需要）
- 图片懒加载
- 防抖/节流用户输入
- 合理使用 `v-if` 和 `v-show`

---

## 十五、主题切换实现

### 15.1 实现方式

通过 HTML 根元素的 `data-theme` 属性切换：

```javascript
// 切换到浅色主题
document.documentElement.setAttribute('data-theme', 'light')

// 切换到深色主题
document.documentElement.setAttribute('data-theme', 'dark')

// 保存用户偏好
localStorage.setItem('theme', 'light')
```

### 15.2 两套入口方案

#### 方案 A：单一入口 + 切换器（推荐）
使用 `AppLight.vue`，内置主题切换按钮，默认浅色主题，用户可手动切换。

#### 方案 B：双入口
- `App.vue` → 深色主题（左侧导航）
- `AppLight.vue` → 浅色主题（顶部导航）

在 `main.ts` 中根据环境变量或用户配置选择：

```typescript
import App from './App.vue'  // 深色
import AppLight from './AppLight.vue'  // 浅色

const SelectedApp = import.meta.env.VITE_THEME === 'light' ? AppLight : App
const app = createApp(SelectedApp)
```

---

## 十六、文件组织

```
frontend/src/
├── assets/
│   └── styles/
│       ├── global.css          # 风格 A 深色主题变量
│       └── theme-light.css     # 风格 B 浅色主题变量
├── components/
│   ├── common/
│   │   └── SvgIcon.vue         # 矢量图标组件
│   └── editor/
│       └── CodeEditor.vue      # CodeMirror 包装
├── views/
│   ├── ChainList.vue           # 任务链列表
│   ├── ChainEditor.vue         # 任务链编辑器
│   ├── Monitor.vue             # 运行监控
│   ├── History.vue             # 历史记录
│   └── Settings.vue            # 设置页面
├── stores/
│   ├── connection.ts           # 连接状态
│   ├── chains.ts               # 任务链数据
│   ├── runtime.ts              # 运行状态
│   └── logs.ts                 # 日志数据
├── types/
│   └── index.ts                # TypeScript 类型定义
├── utils/
│   └── api.ts                  # IPC 命令封装
├── router/
│   └── index.ts                # 路由配置
├── App.vue                     # 深色主题入口（左侧导航）
├── AppLight.vue                # 浅色主题入口（顶部导航）
└── main.ts                     # 应用入口
```

---

## 十七、常见问题（FAQ）

### Q1：如何添加新的 SVG 图标？
在 `components/common/SvgIcon.vue` 的 `icons` 对象中添加新条目，确保使用 `currentColor` 和统一的 `viewBox`。

### Q2：如何修改品牌色？
修改 `global.css` 和 `theme-light.css` 中的 `--color-brand` 相关变量。

### Q3：如何让新组件支持两套主题？
使用 CSS 变量（`var(--color-*)`），避免硬编码颜色值，系统会自动根据 `data-theme` 切换。

### Q4：卡片悬停效果不一致？
风格 A 使用边框颜色变化，风格 B 使用阴影提升+轻微上移。参考本文档「八、组件设计规范 → 8.3 卡片」。

### Q5：如何确保 4px 网格对齐？
所有尺寸使用 `--spacing-*` 变量，或手动计算为 4 的倍数。

---

## 十八、版本历史

| 版本 | 日期 | 变更内容 |
|------|------|---------|
| 1.0 | 2026/12/10 | 初版发布，定义两套主题完整规范 |

---

**维护建议**：每次新增组件或调整设计时，同步更新本文档对应章节。
