# Kaka Studio · 卡卡工坊

快速前台启动（不启动 GPU 管理）：在仓库根目录执行 `bash start.sh --install`，之后使用 `bash start.sh`。默认启动 4173 创作端（前端页面和业务 API）与 127.0.0.1:4174 账号管理后台，Ctrl+C 同时停止；`bash start.sh --check` 仅检查环境、资源和端口。服务器无需 Node。

通过 `--services` 选择任意非空启动组合，未选择的服务不会启动或占用端口：

```bash
bash start.sh --services 4173                # 仅创作端和业务 API
bash start.sh --services 4174                # 仅账号管理后台
bash start.sh --services 4175                # 仅 GPU 控制台和中心服务
bash start.sh --services 4173,4174           # 默认组合，不启动 GPU 管理
bash start.sh --services 4173,4175           # 创作端 + GPU 管理
bash start.sh --services 4173,4174,4175      # 全部启动
bash start.sh --services 4173,4174,4175 --check  # 仅检查，不启动
```

也可设置环境变量 `KAKA_SERVICES=4173,4174`，命令行参数优先。`--install` 可与 `--services` 一起使用，安装后启动指定服务；`--install` 与 `--check` 不能同时使用。

4173 默认监听 `0.0.0.0`，4174 和 4175 默认监听 `127.0.0.1`。需要内网其他设备访问时，可显式设置 `--admin-host 0.0.0.0`、`--gpu-host 0.0.0.0`（或环境变量 `KAKA_ADMIN_HOST`、`KAKA_GPU_HOST`）。GPU Agent 需要通过可达的中心地址连接；选中 4175 会启动控制台、中心调度及已有的发现机制，不会安装或启动本机 Agent、ComfyUI 进程或独立 Worker。

`--services` 中的数字代表服务类型；创作端和账号后台仍可分别通过 `--port`、`--admin-port` 修改实际端口。4175 保持固定以匹配现有内网发现机制。启动前只检查所选服务的监听端口；任一所选服务启动失败会停止本次已启动的其他服务，Ctrl+C 也会统一停止本次启动的服务。

首次选中 4175 正式启动时，如果默认的 `backend/config/local.yaml` 不存在，会自动生成空 GPU 配置及独立随机令牌，不登记虚拟 GPU，Mock API 默认关闭。配置和令牌均保留在本机，不上传 Git；已有文件不会覆盖。`--check` 仅提示正式启动时将初始化，不创建配置、令牌或账号。通过 `KAKA_GPU_CONFIG` 指定自定义路径时，该文件必须事先准备好，避免误拼路径被当成新配置。

主仓库：`git@github.com:ClemonHao/KakaStudio.git`

项目分为三个部分：

| 部分 | 路径 | 职责 |
| --- | --- | --- |
| 卡卡工坊前端 | frontend/ | 创作工作台和管理页面、浏览器状态与 API 调用 |
| 卡卡工坊后端 | backend/ | 账号、权限、工程/项目、业务任务草稿、通知和审计 |
| GPU 管理 | backend/gpu-manager/ | 独立 Git submodule；GPU 监测、Agent、发现、队列执行和 4175 控制台 |

GPU 仓库为 `git@github.com:ClemonHao/KakaStusioGPUManager.git`，仓库拼写按实际地址保留。主仓库通过 gitlink 锁定 GPU 提交，不复制其实现代码。

## 获取与运行

```sh
git clone --recurse-submodules git@github.com:ClemonHao/KakaStudio.git
cd KakaStudio
# 已克隆的项目初始化子模块：
git submodule update --init --recursive
cd backend
python3 -m venv .venv
# Windows 使用 .venv/Scripts/python.exe
.venv/bin/python -m pip install -r requirements.txt
```

业务工作台启动 `backend/scripts/run-backend.sh`（4173），管理员入口 `backend/scripts/run-admin.sh`（4174），从各自目录定位文件运行。Windows 可在 backend 目录使用 `.venv\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 4173`；管理员入口设置 KAKA_SURFACE=admin 并选择 4174。

GPU 一键启动在主仓库 backend 目录运行 `python3 start_console.py` 或 `python3 start_agent.py`，Windows 使用 `py -3.12`。GPU 模块本身也提供对应入口。首次需要 Python 3.12+，其余环境检查和依赖准备由启动器完成。Agent 的外部配对配置不能省略。

当前仍按同源方式部署：业务后端从 frontend/dist 提供静态页面并处理 /api；GPU 4175 使用子模块 web/，不会读取业务前端中的 GPU 页面。更换静态目录可设置 KAKA_FRONTEND_ROOT（指向 dist），GPU 模块目录可设置 KAKA_GPU_MODULE_ROOT。不需要靠复制代码来共享模块。

## 独立更新 GPU

```sh
# 在 GPU 仓库提交并推送实现改动后，主仓库显式更新锁定版本：
git -C backend/gpu-manager fetch origin
git -C backend/gpu-manager checkout <reviewed-gpu-commit>
git add backend/gpu-manager
git commit -m "Update GPU manager version"
```

切换主仓库版本后执行 `git submodule update --init --recursive`；不自动追踪远程最新版本。子模块有未提交变更时先保存，避免更新时丢失工作。必须先推送 GPU 提交，再推送引用它的主仓库提交，否则其他电脑无法初始化。

## 数据与验证

业务账号、项目和会话：backend/.local/。GPU 节点身份、任务和结果：backend/.runtime/；外部配置：backend/config/。六张预置角色图片纳入版本库，位于 backend/backend/private-assets/characters/，部署时随 Git 同步；图片仍通过后端鉴权提供，不复制到公开静态目录。其他私有素材默认忽略。机器密钥、凭证、数据库和虚拟环境不提交 Git。升级子模块不移动或覆盖这些数据。

```sh
cd backend
.venv/bin/python -m unittest discover -s tests -q
.venv/bin/python -m pytest gpu-manager/tests -q
cd ../frontend
node --test tests/*.test.cjs
```

详见 [后端说明](backend/README.md)、[前端说明](frontend/README.md)、[GPU 说明](backend/gpu-manager/README.md)、[迁移记录](docs/REPOSITORY_LAYOUT.md)。

Linux 服务器直接安装、systemd 常驻、HTTPS 代理、数据迁移及部署自检见 [Linux 部署说明](deploy/linux/README.md)。
