# Aris 2.0 · 任务调度工作台

## 直接打开

- [Aris · 纸白 / 日间版](preview/Aris-日间.html)：雾白底色、苔绿强调，适合日常配置。
- [Aris · 夜航 / 深色版](preview/Aris-夜航.html)：石墨底色、冷紫强调，适合持续监控。

双击 HTML 即可用现代浏览器打开。每个文件都自带样式、SVG、脚本和编辑器，不需要启动服务或安装依赖。右上角可切换主题。示例支持新建、编辑、删除、模拟运行/停止、历史和日志筛选；**不执行 Python、不连接后端、不写真实任务链**。支持文件页本地存储的浏览器会保留示例编辑；刷新会重置模拟运行状态。

## 连接真实后端（Windows）

1. 安装 Node.js 22+、Rust stable MSVC、Visual Studio C++ Build Tools（含 Windows SDK）和 Microsoft Edge WebView2 Runtime。
2. 在当前目录执行：

   ```powershell
   npm ci
   npm run build:desktop
   ```

3. 单独启动后端：在仓库根目录执行 `python main.py`，或运行已打包的 `Aris.exe`。
4. 打开 `src-tauri/target/release/ArisUI.exe`。请直接打开工作台；后端旧有托盘入口未改动。桌面版与后端独立运行；退出前端不会退出后端。找不到后端时界面会提示并允许重连。

## 开发和维护

- 组件与主题约定见 [双主题界面设计规范](DESIGN.md)。业务接口见 [本地接口协议](../../doc/19-本地接口协议.md)。
- `npm run build`：重建两份离线文件和桌面 Web 资源。不要直接修改生成的预览。
- `npm test`：数据合并、桥接、日志窗口计算及模拟操作单测。
- `npx playwright install chromium --only-shell` 后运行 `npm run test:ui`：验收双主题、编辑、运行/停止、历史、日志和窄屏。
- 桌面验收请使用有交互桌面的 Windows 用户会话：离线提示 → 启动独立后端 → 重连 → 用测试任务链验证写入与事件 → 关闭 UI 后确认后端仍运行。不要对真实任务链执行测试。
