# 卡卡工坊前端

仅包含业务界面：dist/index.html 创作工作台、dist/admin.html 账号管理及配套 JS/CSS/公开资源。账号、工程权限、项目和通知数据通过 /api 调用业务后端。GPU 控制台已移入 ../backend/gpu-manager/web，不在此前端维护。

目前为无需构建的原生静态页面。默认由业务后端同源提供 frontend/dist，可替换为静态服务器并反向代理 /api 和受保护素材路径 /assets/characters/ 到业务后端；不要把私有角色素材复制到公开静态目录。

前端检查：node --test tests/*.test.cjs。业务测试位于 ../backend/tests；旧功能说明保留于 docs/LEGACY_PROJECT_README.md，里面的历史路径不再是当前部署入口。

手机适配覆盖业务工作台和账号管理，自动切换卡片列表、可折叠图标侧栏和单列表单。设计与验收记录见 [手机端适配](docs/MOBILE.md)。
