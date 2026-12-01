# 三部分仓库结构与迁移记录

KakaStudio 主仓库保留原 Git 历史，前后端是主仓库内的独立目录，GPU 是 backend/gpu-manager 子模块。两个远程仓库分别为 ClemonHao/KakaStudio 和 ClemonHao/KakaStusioGPUManager。

业务后端从原 backend 包迁至 backend/backend；原 dist 移至 frontend/dist。原 GPU API 实现、配置管理和三份 GPU 前端文件只存在于 GPU 仓库。业务后端中的 gpu_console.py、agent_hub.py 是很薄的宿主适配器：提供当前账号、权限和审计回调，GPU 模块不导入业务数据库模块。业务后端掌管会话/审计库，GPU 模块掌管节点/设备/任务/结果库，两个数据库保持独立。

原 /opt/3_work/ai_backend 仅保留本机兼容链接和已有虚拟环境，唯一维护入口是主仓库 backend/。本机 backend/.venv 指向原虚拟环境，这是机器本地状态，不会入库；其他电脑按照 README 创建自己的环境。旧前端目录的 Python 后端、脚本和测试备份留在根 .local/split-legacy-*，可回滚，不参与版本控制。

迁移时先停止 4173/4174/4175 和 Agent，备份 SQLite，再迁移数据和身份，更新 LaunchAgent 路径后恢复。数据库不重建、密码不重置、中心指纹和节点 UUID 不改变。原代码备份在本机 /private/tmp/kaka-split-backup-*，迁移前账号库快照在 /private/tmp/kaka-split-accounts.sqlite；tmp 目录不是长期备份。

本次首次发布前，GitHub SSH 认证已恢复，并通过 fetch 和 ls-remote 核对两个远程仓库均为空。GPU 仓库先发布 main，主仓库再提交并发布对应 gitlink；主仓库保留原有历史，不使用强制推送。此后更新仍应先推送 GPU 提交，再推送引用它的主仓库提交。
