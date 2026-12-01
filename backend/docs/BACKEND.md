# Kaka Studio 本地用户后端

## 微信通知（Server酱）

配置 `SERVERCHAN_SENDKEY`（Turbo SCT 格式）即可启用，常驻服务从 `.local/server.env` 加载。密钥只存服务器配置（0600，目录 0700，已忽略 Git），不在前端、通知记录或 API 响应中返回。此推送接口不需要 AppKey。更换 SendKey 后重启两个服务。未配置时不积压历史通知；启用前的状态变化不会补发。

视频项目 PUT 保存时，若 `payload.status` 相比服务器旧值发生变化，在同一事务内写入通知发件箱（数据库版本 5）。新建、历史导入、名称/内容/进度更新、移动、删除/恢复、工程归档不触发。每个项目修订版本仅入队一次；冲突或事务回滚不入队。通知包含工程、视频项目、前后状态、操作人和 UTC 时间，不包含剧本、素材或密钥。通知发往当前 SendKey 对应的 Server酱通道，并非按负责人分别发送。

两个服务的后台发送器通过数据库原子领取，避免重复领取，不阻塞项目保存；待发送记录在重启后保留。连接建立失败或 HTTP 429 最多尝试三次；读写超时、上游异常或发送器中断时标为 uncertain，避免盲目重发。无法承诺外部平台恰好投递一次；sent 只代表 Server酱返回 code=0，不代表微信送达或已读。账号额度、接收通道由 Server酱控制台维护。

管理端“系统配置 → 微信通知”显示配置状态、累计状态数量和最近 20 条记录。`GET /api/integrations/serverchan/status` 要求 `system.manage`，不返回密钥及消息正文。pending/retry 为等待发送，sending 为发送中，sent 为接口接受，failed 为失败，uncertain 为待核实。当前不提供前端重发按钮。重新进入界面读取最新状态。

官方 API：https://sct.ftqq.com/docs/getting-started/sendkey/

## 范围

本版本使用 FastAPI + SQLite，实现用户申请、管理员审批、会话登录、角色及自定义权限保存、账号停用、修改个人密码和审计。用户数据不再依赖浏览器 localStorage。

工程、项目及分镜资料已保存后端，并按角色权限与工程成员范围共同授权。素材上传文件仍在浏览器；预置角色资料及原始立绘通过工程权限校验后提供。候选画面仍为演示内容。

## 运行

Python 3.11+（当前使用 3.15），项目虚拟环境：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --no-user -r requirements.txt
.venv/bin/python -m backend.init_admin
./scripts/run-backend.sh
```

用户端：http://127.0.0.1:4173；监听 `0.0.0.0:4173`。管理端：http://127.0.0.1:4174；监听 `0.0.0.0:4174`，手动启动使用 `./scripts/run-admin.sh`。各端的前端与 API 同源，共享 SQLite 数据库。`PORT=8080 ./scripts/run-backend.sh` 可覆盖端口。不要用多个 Uvicorn worker 启动此轻量版本。

macOS 常驻服务由 `scripts/install-local-service.py` 安装，服务名称为 `com.kaka-studio.web` 和 `com.kaka-studio.admin`，分别对应两个端口。配置位于 `~/Library/LaunchAgents/`，原配置备份到 `.local/*.previous.plist`。

```sh
launchctl kickstart -k gui/$(id -u)/com.kaka-studio.web
launchctl bootout gui/$(id -u)/com.kaka-studio.web
```

## 首次管理员与申请流程

执行初始化脚本会在没有启用管理员时创建 `admin`，默认密码为 `admin`（甲方演示账号），凭证同时保存到 `.local/bootstrap-admin.txt`，文件权限 0600。脚本不会覆盖已有管理员密码。登录后可在“账号与配置”中修改密码。修改密码撤销该用户的所有会话。

新用户在登录页选择“申请加入”，提交用户名、名称、至少 10 字符密码及申请理由。申请不能指定角色或权限。管理员从“用户管理”审批，设置启用/拒绝、角色或自定义权限、审批备注。已有成员支持启用/停用。

角色默认值：

- 只读成员：查看演示项目、素材及自己的任务。
- 制作人员：编辑演示项目、上传本地素材、创建任务草稿、导出。
- 审核人员：编辑剧本分镜、审核演示内容、导出。
- 管理员：全部权限。

自定义模式以勾选项替代角色默认权限，管理员始终使用完整角色权限。至少保留一名启用管理员。权限修改下次 API 调用即生效；停用立即删除会话。前端每分钟复核账号状态，不会因此自动覆盖未提交的表单。

## API 与认证

管理端交互文档 http://127.0.0.1:4174/api/docs，OpenAPI `/api/openapi.json`。用户管理及审计 API 仅在管理端提供，用户端返回 404。管理端拒绝没有 users.manage 或 system.manage 权限的账号登录，也不提供新用户申请接口。使用 HttpOnly、SameSite=Lax 的 Cookie：用户端 `kaka_user_session`，管理端 `kaka_admin_session`，默认会话 12 小时。`GET /api/auth/me` 返回当前用户和 `csrf_token`；已登录写操作必须带 `X-CSRF-Token`。不使用前端可修改的角色值进行授权。

| 接口 | 功能 | 权限 |
| --- | --- | --- |
| POST /api/auth/applications | 公开提交申请 | 无，有限流 |
| POST /api/auth/login | 登录 | 无，有限流 |
| GET /api/auth/me | 当前身份及 CSRF | 已登录 |
| POST /api/auth/logout | 注销当前会话 | 已登录 + CSRF |
| POST /api/auth/password | 修改个人密码并撤销全部会话 | 已登录 + 原密码 + CSRF |
| GET /api/permissions | 权限目录、角色默认权限 | 已登录 |
| GET /api/users | 用户和申请列表 | users.manage |
| PATCH /api/users/{id} | 审批、角色、权限、启停 | users.manage + CSRF |
| GET /api/audit | 最近 100 条审计记录 | system.manage |
| GET /api/health | 服务健康 | 无 |

PATCH 使用 `revision` 防止并发覆盖。提交 `permissions: null` 采用角色权限，提交数组采用显式自定义权限。冲突返回 409；未登录 401；无权限或 CSRF 失败 403；参数错误 422；登录/申请超限 429。

账号忘记密码目前由部署人员处理，尚未提供邮件找回、邀请链接或管理员重置 API。钉钉绑定尚未接入，已预留 external_identities 表，其唯一键为 provider + client_id + subject_id。

## ComfyUI 预留接口

| 接口 | 当前行为 |
| --- | --- |
| GET /api/integrations/comfyui/status | 连接与工作流就绪状态，管理员可检查配置节点可达性 |
| GET /api/generation/workflows | 已登记的工作流与参数约束，当前 ref2va-v1 未配置 |
| POST /api/generation/jobs | 保存任务草稿，含所属人、项目、参数快照、候选数及幂等键 |
| GET /api/generation/jobs | 普通用户仅自己，generation.manage 可看全部 |
| GET /api/generation/jobs/{id} | 按所属人/管理权限检查后返回详情 |
| GET /api/generation/jobs/{id}/candidates | 当前返回空候选，明确尚未生成 |
| POST /api/generation/jobs/{id}/cancel | 取消尚未执行的任务草稿 |
| POST /api/generation/jobs/{id}/dispatch | 预留执行，当前返回 501 |
| POST /api/generation/jobs/{id}/retry | 预留重试，当前返回 501 |
| POST /api/generation/jobs/{id}/selection | 预留锁定候选，当前无候选返回 409 |
| POST /api/generation/assets | 预留上传/参考素材映射，当前返回 501 |

当前任务状态是 `awaiting_configuration` 或 `cancelled`，不能理解为已经在 GPU 队列中。不启动假进度，不生成假的候选视频。前端项目的“生成与交付”表单已经接入真实任务草稿 API。

任务示例：

```json
{
  "project_id": "AQ-M01-E01",
  "workflow_id": "ref2va-v1",
  "candidate_count": 4,
  "parameters": {
    "prompt": "卡卡静静坐在池边",
    "steps": 50,
    "seed": 100084,
    "duration_seconds": 10
  },
  "idempotency_key": "client-generated-unique-key"
}
```

同一用户、相同幂等键及相同参数返回原任务；相同键不同参数返回 409。前端每次主动提交生成新键。

`backend/comfy.py` 定义独立的 GenerationAdapter 协议及 HTTP 适配器，提供 `/system_stats`、`/prompt`、`/history/{prompt_id}`、`/queue`、取消排队任务的方法。浏览器不能传入任意服务器 URL 或任意工作流 JSON。地址只从服务端 COMFYUI_URL 读取。

后续落地顺序：导入已验证的 API 格式 JSON → 登记不可变模板版本及节点映射 → 素材上传并登记引用 → 每个候选创建独立 seed 子任务 → Worker 提交并保存 prompt_id → 通过 WebSocket 或历史查询同步状态 → 结果落盘并受控预览下载 → 实现候选锁定及断线恢复。

POST /prompt 超时可能发生“上游已受理但本地未拿到 ID”，不能盲目重发。Worker 需要持久化提交状态、上游关联信息与结果，重启后恢复。取消运行任务须按实际 ComfyUI 版本校验目标任务，不能直接调用全局 interrupt 影响其他用户。

官方接口参考：https://docs.comfy.org/development/comfyui-server/comms_routes

## 配置与维护

- `KAKA_DB_PATH`：覆盖 SQLite 路径，默认 `.local/kaka.sqlite3`。
- `KAKA_SECURE_COOKIE=1`：通过 HTTPS 反向代理使用时启用 Secure Cookie；当前 HTTP VPN 本地版本为 0。
- `COMFYUI_URL`：内网 ComfyUI HTTP(S) 地址，仅影响管理员连接检查；仅设置 URL 不会启用视频生成。

常驻服务可从 `.local/server.env` 加载上述环境变量，文件由本机管理员维护，修改后重启服务。HTTP 本地版本应在可信 VPN 内访问，不能作为公网生产认证入口。后续公网部署需配置 HTTPS、受信代理头和网络访问策略。

数据库及初始凭证在 dist 外，静态服务不提供访问。密码采用带随机盐的 PBKDF2-SHA256，服务端保存会话 Token 的 SHA256 摘要。审计不记录密码或会话 Token。日志在 `.local/server.log` 和 `.local/server-error.log`。

SQLite 使用 WAL。备份时使用 SQLite backup API 或停止服务后复制数据库及 WAL；不要只复制运行中的主数据库文件。可通过以下命令备份：

```sh
.venv/bin/python -c "import sqlite3; s=sqlite3.connect('.local/kaka.sqlite3'); d=sqlite3.connect('.local/kaka-backup.sqlite3'); s.backup(d); d.close(); s.close()"
```

测试：`.venv/bin/python -m unittest discover -s tests -v`。测试使用临时 SQLite，不修改真实账号。

## 两套界面

用户端保留工作台、项目管理、生成任务、审核中心、素材与角色、成片中心及个人账号。管理端包含用户管理、权限配置、系统配置、操作审计及个人账号。两端不提供相互切换按钮。管理端的权限矩阵展示默认角色规则，实际逐人授权仍在用户管理里保存。

两个端口使用不同 Cookie，因此两端需要分别登录；账号和密码相同，登录一端不会自动登录另一端。停用账号或修改密码仍会撤销该账号两端的会话。VPN 使用相同服务器地址分别访问 4173 和 4174 端口。

## 工程与视频项目层级

新增 `engineering_projects` 和 `video_projects` 表，数据库版本为 2。父级工程记录名称、主题、客户、负责人、说明、进行中 / 已归档状态及版本号；视频项目保存完整 JSON 文档，包含工程 ID 与版本号。默认工程 ID 为 `aquarium`，原四集种子项目从 `backend/seed_projects.json` 幂等初始化。两端共用数据库。

- `GET /api/engineering-projects`：工程及项目数量、待审核数、交付数、平均进度。
- `POST /api/engineering-projects`、`PATCH /api/engineering-projects/{id}`：新建、编辑、归档与恢复；两端仅管理员角色可写，且要求 `engineering.manage`。
- `GET /api/projects?engineering_id=...`：工程内项目，省略筛选时返回全部可见项目。
- `POST /api/projects`、`PUT /api/projects/{id}`：要求 `projects.write`；更新需传 `revision`，冲突返回 409。移动工程另需 `engineering.manage`，同步修改已关联生成任务的工程归属。
- `POST /api/projects/import-legacy`：将旧版浏览器项目一次性迁入水族馆工程，已有非初始版本不会被其他浏览器旧数据覆盖。
- `POST /api/generation/jobs`：支持 `engineering_id`；传入时校验视频项目与工程匹配。`GET /api/generation/jobs?engineering_id=...` 按工程筛选，仍保留原任务所有权检查。

创作端保存项目时会同步服务器。首次升级前保留数据库备份，旧版浏览器数据备份键为 `kaka-legacy-project-backup`，同步失败的恢复键为 `kaka-unsynced-project-{id}`。并发冲突不会覆盖服务器较新版本。归档工程仍可读取，项目新增、更新和显式关联该工程的生成任务提交被拒绝。

角色权限与工程范围同时校验：管理员可查看全部工程，负责人自动访问本工程，其余用户需加入工程。`projects.read` / `projects.write` 本身不授予其他工程访问权。上传文件仍在本机 IndexedDB，按本机账号分别保存，不跨设备同步；服务器素材存储仍需后续建设。完整规则见下文“工程成员访问隔离”。

### 指定工程负责人

管理端 `GET /api/engineering-projects/owner-candidates` 返回已注册、已启用且拥有 `engineering.owner` 权限的候选用户，仅返回 ID、用户名、显示名称与角色。

`PATCH /api/engineering-projects/{id}/owner` 请求体改为 `{"owner_user_id":"用户ID","revision":当前工程版本号}`。需要登录、CSRF、管理员角色及 `engineering.manage` 权限；Admin 可直接在创作端“全部工程”操作。负责人通过 `engineering_projects.owner_user_id` 关联注册账号，显示名修改后显示最新名称。原任意文本 `owner` 字段不再接受，资格不符合返回 422。工程新建和编辑也只接受合格的 `owner_user_id`，允许传 null 表示暂不指定。

若管理员停用负责人账号或移除其 `engineering.owner` 资格，系统在同一事务内解除该用户的工程负责人关联并记录审计。工程分组与平台查看范围保持原有规则，负责人资格不会自动授予工程管理或用户管理权限。

## 验收用户及权限层级

新增 `lead`（工程负责人）角色：制作人员的全部权限，加上审核、管理生成任务与可担任负责人的资格。默认管理员拥有全部权限，因而也具备负责人资格。权限模板形成严格包含关系：`viewer < operator < lead < admin`；原 reviewer 保留为独立审核角色。

已按要求创建 Xie（xie / lead）、Hao（hao / operator）、Wang（wang / viewer），海底世界绑定 Xie。初始化模块 `python -m backend.init_demo_users` 只创建不存在的账号，不重置已有账号。首次创建的验收凭证保存到 `.local/demo-users.txt`（0600，静态服务不提供访问），后端仅保存密码哈希。数据库版本现为 3，升级新增可空的负责人账号外键。

## 工程列表统计与筛选

工程总览改为紧凑列表，两端支持组合搜索、负责人（含未指定）、工程状态筛选，以及按更新时间、创建时间、负责人正 / 倒序排序。时间列随时间排序选项显示对应字段，负责人排序使用更新时间列。列表直接使用已加载的数据，不需要额外的刷新按钮。

统计口径：待审核为 `status=待审核`；已完成为 `status=已完成`；待交付为已完成且 `delivery_status!=delivered`。因此待交付是已完成的子集，两列不能相加作为项目总数。没有交付标记的旧完成项目视为待交付；`delivery_status` 支持 `pending` 和 `delivered`。成片审核通过时记录 `pending`。当前仍未接入真实视频交付，列表数量是制作记录的状态统计。工程 API 新增 `pending_delivery_count`，与前端统计一致。

## 全部工程中的管理员入口

Admin 在创作端 `/#engineerings` 直接显示“新建工程”、工程管理和指定负责人入口。两端接口统一要求 `role=admin` 且拥有 `engineering.manage`，非管理员即使被自定义授予该权限也不能管理工程。原有普通成员的视频项目制作权限保持原规则。工程新建支持名称、主题、客户、说明与合格负责人下拉选择；创建后进入工程详情继续添加视频项目。

## 视频项目管理与回收站

项目列表中的 Admin“管理”入口包含重命名、移动和删除。删除前显示确认，删除后可在本工程回收站恢复。

- `PATCH /api/projects/{id}/name`：请求体 `{"name":"新名称","revision":当前版本号}`，保留制作状态、剧本、分镜并记录名称变更。
- `DELETE /api/projects/{id}`：请求体 `{"revision":当前版本号}`，软删除，保留完整文档和关联任务。
- `GET /api/projects/trash?engineering_id=...`：查询本工程回收站，返回 `_deletedAt` 和版本号。
- `POST /api/projects/{id}/restore`：请求体 `{"revision":当前版本号}`，恢复到原工程；归档工程需先恢复工程。

上述接口均要求 Admin 角色和 `engineering.manage`，写操作还需 CSRF。数据库版本为 4，新增 `video_projects.deleted_at`。普通项目列表和工程统计排除已删除项目；删除后不能编辑或新建生成任务，初始化不会将已删除的预置项目重新加入。升级前备份位于 `.local/kaka-before-project-management.sqlite3`。

## 从项目管理移动单个视频项目

管理员在创作端“项目管理”的视频行中点击“移动工程”，选择另一个进行中的工程。目标下拉排除当前工程及归档工程；没有目标工程时不能提交。移动前等待本机项目文档同步，使用原有 `PUT /api/projects/{id}` 的版本检查与管理员校验，项目 ID 及完整文档保持不变，关联后端任务同步变更工程 ID。移动成功后原工程列表移除该项目，目标工程可继续编辑。独立上传素材当前没有项目关联，仍保留在原工程的本机素材列表。

## 工程成员访问隔离

数据库版本 6 新增 `engineering_members`，唯一键为工程 ID 与用户 ID，记录加入时间和操作者。访问必须同时满足账号功能权限和工程范围；Admin 全部可见，`owner_user_id` 对应负责人自动可见，其他成员需显式加入。只有 Admin 且有 `engineering.manage` 可以配置成员，负责人不能自行邀请。负责人变更后旧负责人的隐式访问权立即撤销，若其仍在显式成员名单则保留访问。

首次迁移仅保留已有启用的 Hao、Wang 在海底世界的显式成员关系，Xie 通过负责人关系访问。新用户不自动加入工程，其他工程只向管理员、负责人及明确加入的成员开放。初始化不会重新添加已移除成员。停用成员不能登录或再次添加；重新启用后已有显式关系仍有效，可由 Admin 移除。

| 接口 | 功能 |
| --- | --- |
| GET /api/engineering-projects/member-candidates | Admin 获取已启用注册用户的基本身份 |
| GET /api/engineering-projects/{id}/members | Admin 获取显式成员、负责人 ID 与工程版本 |
| PUT /api/engineering-projects/{id}/members | Admin 提交 `revision` 和 `member_user_ids`，替换显式成员 |
| GET /api/engineering-projects/{id}/access | 检查当前账号的工程访问权与工程是否可编辑 |
| GET /api/projects/{id} | 读取有权访问的未删除项目 |
| GET /api/engineering-projects/{id}/characters | 检查工程范围及 assets.read 后读取角色资料 |

成员修改要求 CSRF，校验用户启用状态与工程版本，冲突 409；未知或无权工程统一 404。工程列表及项目列表排除无权数据，项目写入、历史导入、任务创建和单个任务操作均检查工程范围。任务创建即使不传工程 ID，也根据真实项目确定归属，不能用旧接口绕过。任务列表保留“本人任务或 generation.manage”的既有规则，再与工程范围取交集。视频移动到其他工程后，关联任务同步改变访问范围。非 Admin 的系统审计过滤工程相关记录，通知诊断不返回跨工程明细。

前端在工程列表和详情显示“成员管理”。账号切换与退出时清理视图，服务端项目文档不再写入公用浏览器缓存。`auth/me` 返回授权工程 ID，页面每分钟复核；范围或角色变更后重新加载授权资料。后端限制在后续请求立即生效，客户端已读内容不能追溯收回。

上传文件按账号分库存入 IndexedDB，本机素材说明和制作日志使用账号独立的缓存键。旧版本未归属账号的本机素材在首次管理员登录时迁入该管理员的本机资料，原文件保留。未同步项目草稿键改为 `kaka-unsynced-project:{user_id}:{project_id}`。这只管理当前应用的本机展示与读写，不提供浏览器持有者之间的加密隔离；未来共享文件仍需服务器存储及独立文件鉴权。

预置完整剧本不再位于公开 content.js。角色资料保存在 `backend/seed_characters.json`，原始立绘位于 `backend/private-assets/characters`，通过受保护路由返回；登录页、Logo 和横幅品牌水印仍作为公开展示资源。
