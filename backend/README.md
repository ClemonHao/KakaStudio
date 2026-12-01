# 卡卡工坊后端

业务 Python 包位于 backend/；tests/ 覆盖账号、权限、工程与通知和 GPU 集成边界。前端独立位于 ../frontend，默认静态目录 ../frontend/dist，可通过 KAKA_FRONTEND_ROOT 修改。

GPU 实现由 gpu-manager/ Git submodule 提供。宿主通过 backend/gpu_plugin.py 注入账号权限与审计，backend/gpu_console.py 和 backend/agent_hub.py 只适配集成。4175 的页面在 gpu-manager/web，独立随模块更新。业务账号库 .local/kaka.sqlite3 与 GPU 状态 .runtime/hub/hub.sqlite 分离。

环境：Python 3.12+，安装 requirements.txt；先在主仓库执行 git submodule update --init --recursive。服务入口：scripts/run-backend.sh（4173）、scripts/run-admin.sh（4174）、scripts/run-gpu.sh（4175）；macOS 常驻安装：python scripts/install-local-service.py。

跨平台 GPU 入口：python start_console.py / python start_agent.py。配置在 config/local.yaml、config/agent.local.yaml，支持 --config；节点密钥、数据和私有素材不进入版本库。更详细的模块启动与服务安装见 gpu-manager/docs/ONE_CLICK_START.md。

业务流程见 docs/BUSINESS_OVERVIEW.md；迁移前的后端操作说明在 docs/BACKEND.md，其中旧路径按当前目录结构调整。
