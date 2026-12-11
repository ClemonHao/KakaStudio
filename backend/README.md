# 卡卡工坊后端

业务 Python 包位于 backend/；tests/ 覆盖账号、权限、工程与通知和 GPU 集成边界。前端独立位于 ../frontend，默认静态目录 ../frontend/dist，可通过 KAKA_FRONTEND_ROOT 修改。

GPU 实现由 gpu-manager/ Git submodule 提供。宿主通过 backend/gpu_plugin.py 注入账号权限与审计，backend/gpu_console.py 和 backend/agent_hub.py 只适配集成。4175 的页面在 gpu-manager/web，独立随模块更新。业务账号库 .local/kaka.sqlite3 与 GPU 状态 .runtime/hub/hub.sqlite 分离。

环境：Python 3.12+，安装 requirements.txt；先在主仓库执行 git submodule update --init --recursive。服务入口：scripts/run-backend.sh（4173）、scripts/run-admin.sh（4174）、scripts/run-gpu.sh（4175）；macOS 常驻安装：python scripts/install-local-service.py。

跨平台 GPU 入口：python start_console.py / python start_agent.py。配置在 config/local.yaml、config/agent.local.yaml，支持 --config；节点密钥、数据和私有素材不进入版本库。更详细的模块启动与服务安装见 gpu-manager/docs/ONE_CLICK_START.md。

业务流程见 docs/BUSINESS_OVERVIEW.md；迁移前的后端操作说明在 docs/BACKEND.md，其中旧路径按当前目录结构调整。

固定收件人邮件通知复用业务通知发件箱；通过外部文件 KAKA_EMAIL_CONFIG 配置，默认关闭。SMTP 与无网络 Mock 模式、测试接口及部署步骤见 [邮件通知说明](docs/EMAIL_NOTIFICATIONS.md)。

管理后台「通知分组」可为每组选择邮件 / 微信（Server酱）、独立接收端与工程自动通知绑定，也可手动向指定组发送。配置保存到外部文件，详见 [通知分组说明](docs/NOTIFICATION_GROUPS.md)。

管理后台「权限配置」支持点击矩阵保存角色组默认权限，存储于业务数据库，并在后续 API 请求中立即执行；个人自定义权限独立。详见 [角色组权限说明](docs/ROLE_PERMISSIONS.md)。

个人创作预设由 backend/creation_presets.py 提供 GET / POST /api/creation-presets，保存在业务 SQLite 的 creation_presets 表（schema 12，兼容迁移 v10 已有预设 ID、名称及内容）。登录账号只能读取自己当前 kind 类别的预设（storyboard / candidate），两类允许同名且互不共享；创建需要 projects.write 或 generation.submit，并沿用会话、CSRF、同源和审计机制。保存完整高级字段及可选抽卡采样参数，不存具体镜头动作 / 时长，不保存或上传素材文件。预设支持 PUT 更新 / 重命名、DELETE 软删除及 POST /{id}/restore 恢复；更新和删除携带 revision 防止并发覆盖，同名预设拒绝覆盖。删除后保留配置，活动预设名称采用局部唯一索引。修改不会重写已应用的分镜或任务快照。前端使用与数据范围见 [前端说明](../frontend/README.md)。测试：.venv/bin/python -m unittest discover -s tests -p 'test_creation_presets.py'。

抽卡结果与返工由 backend/candidate_reviews.py 提供：GET /api/projects/{pid}/candidate-results、POST /api/projects/{pid}/candidate-results/{cid}/review。reviews.write 加工程访问权限可审核；归档 / 已删除项目拒绝写入。确认返工属于审核流程：服务端从被审片段的不可变参数快照派生任务，归属原提交者，记录审核人，不开放任意生成参数给审核人。新任务 kind=candidate，记录 parent_job_id 与 source_candidate_id；原提示词、原结果不变，新种子与追加修正写入新任务。相同结论重试返回同一任务，不同重复结论 / 过期版本返回 409；审批和返工任务创建位于同一个 SQLite 事务中。

Worker / Mock 结果登记入口 register_output(con, job_id, output_key=..., output_path=..., shot_index=..., duration_seconds=..., source='comfyui') 是内部函数，不提供公共伪造结果 API。正式文件必须已就绪且位于外部 KAKA_CANDIDATE_ROOT（默认 .local/candidates）内；仅允许 MP4 / WebM，通过带工程权限检查的视频接口访问。source='mock' 用于隔离测试，可不附文件，并明确标记；完整视频任务不能登记到抽卡候选表。该入口仅预留实际 Worker 接入，当前返工仍保存为等待接入的任务。业务测试：tests/test_candidate_reviews.py；独立预设测试：tests/test_creation_presets.py。
