# 3D 导演台（本地导出阶段）

基于 MIT 项目 amwyygyuge/3d-director-desk，版本固定在 vendor/3d-director-desk/UPSTREAM.json。上游源码保持原样，独立 iframe 构建避免宿主样式与运行时冲突。未启用上游调试桥或 MCP 服务。

## 边界和生命周期

父页面 DirectorEmbed 负责项目/镜头上下文、按钮、下载和消息验证；子页面 DeskHost 负责每实例 HostAdapter、命令分发和异步截图；ScenePersistence 通过正式工程导入/导出命令保存浏览器草稿。Three 对象留在上游运行时，宿主不直接修改场景 Store。离开页面销毁 iframe、监听器、计时器与预览 URL，场景资源由上游组件卸载释放。

协议 kaka-director/v1，校验同源、窗口来源、随机会话和请求编号。只支持 export-json（只读查询）、capture-png（瞬时截图命令）；异步结果由父页面持有，离开页面后丢弃。按钮执行期间禁用，失败允许重试，不自动重试截图。该协议不是公开 AI 远程控制接口，不接受任意命令。未改变上游 DeskDocument、命令契约或协议。

浏览器草稿按账号、项目、镜头隔离，不同步服务器或其他设备。含 blob URL 的本地模型/动作无法跨刷新还原，清除失效草稿并提示另存工程与源文件。存储失败明确提示，不承诺持久保存。JSON 文件遵循上游格式，不内嵌模型文件。PNG 下载到本机，暂不绑定服务端分镜、不连接 ComfyUI。

性能：保持上游 demand 渲染与单实例依赖；草稿观察避开异步导入的中间态，延迟合并写入；iframe 卸载后不保留隐藏画布。宿主不使用毛玻璃或尺寸动画。

## 构建与验收

Node 22.12+（或20.19+），进入 frontend/director 执行 npm ci，再执行 npm run build。产物在 frontend/dist/director，随现有静态站部署，无需新增端口。重新构建不会删除宿主其他静态资源。

验收：从分镜进入、建立场景、导出可解析 JSON 和有效 PNG、返回分镜、重新进入恢复场景、不同镜头隔离、错误提示。无可用 ComfyUI 时仍完整运行。撤回集成仅移除宿主入口、脚本及 director 产物；不会修改后端数据库或任务。
