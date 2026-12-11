# 固定收件人邮件通知

邮件复用 `notification_outbox` 和现有后台通知 worker，不需要新增队列服务或 Python 依赖。默认关闭；首期事件与 Server酱一致：**已有项目的状态发生变化**。邮件包含工程、项目、状态变化、操作者、UTC 时间及项目编号。新建、导入以及只修改名称或进度不会触发通知；暂不接入独立 GPU 管理模块的任务事件。

## 管理后台配置与测试

管理员登录 4174 账号管理后台，打开左侧「邮件通知」。可以设置启用开关、SMTP 或 Mock 模式、SMTP 服务器、端口、加密方式、账号、发件人名称、发件邮箱及固定收件人。收件人支持换行、逗号或分号分隔。保存后生效，再点击「发送测试邮件」或「运行 Mock 测试」。测试使用已保存的配置，未保存的修改不参与发送。

发件人名称对应外部配置字段 `sender_name`，默认为「卡卡工坊通知」，最多 100 个字符；留空时恢复默认值，名称不允许换行或控制字符。旧配置文件未填写该字段时自动使用默认名称；旧客户端保存时省略该字段会保留已有名称。真实邮件与 Mock 共用同一邮件构造逻辑，From 显示为 `卡卡工坊通知 <studio@example.invalid>`，SMTP 登录账号与实际发件地址仍分别使用原有配置。中文及标点由标准邮件库编码和转义。修改名称不会使排队中的邮件失效，它们在发送时使用当前配置的名称。

Mock 捕获记录的 sender 包含完整 From 显示值，另提供 sender_name、sender_address，便于验证名称与地址；历史 Mock 记录保留原样。

配置仍保存在外部文件中：设置 `KAKA_EMAIL_CONFIG` 时使用指定的绝对路径；未设置时默认使用业务后端 `.local/email.yaml`，首次保存自动创建，默认不启用。密码留空会保留原来的环境变量或密钥文件来源；填写新密码时，系统在配置文件旁创建权限 0600 的独立密钥文件，YAML 只保存其引用，密码不回显、不写入业务数据库、审计或浏览器存储。需使用免认证中继时，同时清空 SMTP 账号并勾选清除密码配置。

配置通过文件锁和临时文件替换写入；不同管理员同时编辑时，后保存者会收到版本冲突提示，可点击「重新加载配置」后再编辑。只读文件或符号链接配置仍可查看和测试，页面禁止写入；若需要从界面保存，部署时应允许服务用户写入配置文件及所在目录。Docker 中配置目录与密钥目录需持久化挂载，并对服务用户开放写入；密钥仍不进入镜像。

页面发送测试时也携带所见配置的版本。如果另一位管理员或外部工具已修改文件，本次测试返回版本冲突，不会使用页面尚未看到的新 SMTP 配置发送。

密码轮换使用新的密钥文件名，旧文件保留以供正在发送的任务读取。以 `.kaka-email-` 开头的旧密钥文件，可在确认没有旧配置或运行中的发送任务引用后，由部署人员清理。文件和目录应仅允许服务用户访问。

「发送记录」展示收件人、SMTP / Mock 模式、发送状态、尝试次数、创建与提交时间及安全错误说明；支持按状态和模式筛选、每页 20 条分页，并每 5 秒自动更新。刷新记录不覆盖正在编辑的表单。界面和接口只向拥有 system.manage 权限的管理员开放，沿用登录会话、CSRF 和同源校验。

按团队配置邮件 / 微信接收方式、指定组发送及工程自动路由，见 [通知分组说明](NOTIFICATION_GROUPS.md)。分组邮件复用此处的 SMTP 与发件人配置，各组独立指定收件人，记录在「通知分组」中查看；此页保留全局通知记录。

## 外部配置

复制 `config/email.example.yaml` 到部署环境的私有位置，例如 `backend/config/email.local.yaml`，修改实际 SMTP 服务、发件人和固定收件人，再将 `enabled` 改为 `true`。最多 20 个普通 ASCII 邮箱地址，不支持通讯录显示名；重复地址会去重。

通过服务环境变量指定**绝对路径**：

```sh
export KAKA_EMAIL_CONFIG=/absolute/path/email.local.yaml
export KAKA_EMAIL_PASSWORD='your-mail-provider-authorization-code'
./scripts/run-backend.sh
```

用户名应填写邮件服务商要求的账号；密码通常是 SMTP 授权码。不要把密码直接写入 YAML。可将 `password_env` 替换为 `password_file`，读取只读挂载的密钥文件；相对路径以 YAML 所在目录为基准。若使用无需认证的内部 SMTP 中继，同时省略 username 和密码来源。仅支持 STARTTLS（通常 587）或隐式 TLS（security: ssl，通常 465），均验证服务器证书。

当前启动脚本会读取私有文件 `.local/server.env`，可将上述环境变量写入该文件。业务端 4173 和账号管理端 4174 都启动 worker，须使用**相同的配置路径和密钥环境**；SQLite 原子领取保证同一记录只被一个 worker 处理。增加或修改环境变量后重启这两个服务；配置文件内容每次入队和发送时重新读取，无需重启。4175 GPU 控制台不启动邮件 worker。

Docker 部署时，通过 `KAKA_EMAIL_CONFIG` 指向容器内配置路径。只通过部署文件维护时可使用只读挂载；若需要管理后台保存，应挂载可写的持久化配置目录。不要把配置或密钥构建进镜像。`config/email*.local.yaml`、`.local/`、`secrets/` 和 `.kaka-email-*.secret` 已忽略提交。

配置缺失或无效时不新增或发送邮件，不影响项目保存和 Server酱通道；状态接口返回 `configured: false`，无效文件另返回 `email_configuration_unavailable`，不会返回文件路径、密码或底层异常。重新启用会继续处理已有待发送记录；关闭期间的项目事件不会补发。

## 无网络 Mock 验收

将 `KAKA_EMAIL_CONFIG` 指向 `config/email.mock.example.yaml` 的绝对路径并启动服务。Mock 与 SMTP 使用相同入队、去重、领取和状态流程；Mock **不连接 SMTP**，成功状态为 `mock_sent`，模拟邮件保存在数据库供管理员检查。

使用现有管理员会话 Cookie；POST 还需登录响应中的 `csrf_token`，放在 `X-CSRF-Token` 请求头。可在 `/api/docs` 查看接口定义。

| 接口 | 用途 |
| --- | --- |
| `GET /api/integrations/email/config` | 可编辑配置与版本号、密码是否可用及来源类型，不返回密码、密钥路径或环境变量名 |
| `PUT /api/integrations/email/config` | 保存配置到外部文件；携带 revision，密码可省略以保留现有值；客户端不能指定文件路径或环境变量名 |
| `GET /api/integrations/email/status` | 配置是否可用、模式、固定收件人数、状态统计及最近 20 条记录；不返回密码、收件地址或正文 |
| `GET /api/integrations/email/records` | 管理员分页查询收件人和发送结果；支持 status、mode、offset、limit，不返回正文 |
| `POST /api/integrations/email/test` | 向外部配置中的固定收件人入队测试邮件，返回 202 与 notification_ids |
| `GET /api/integrations/email/mock/messages` | 仅在 Mock 模式下返回最近 20 封模拟邮件，包括收件人和正文；其他模式返回 404 |

测试请求体：

```json
{"idempotency_key":"email-smoke-001","mock_scenario":"success"}
```

相同管理员和幂等键重复请求返回原记录，不重复发送；同一键更换模拟场景返回 409。请求不接受收件人、SMTP 配置或自定义正文。**SMTP 模式下调用测试接口会真实发送至固定收件人**；Mock 场景只能在外部配置 `mode: mock` 时使用，不能通过请求切换生产模式。

可测试的 mock_scenario：

- `success`：成功，保存模拟邮件。
- `fail_once`：首次连接失败，自动重试后成功。
- `fail_always`：持续连接失败，到达 max_attempts 后 failed。
- `uncertain`：模拟提交结果不明确，保留 uncertain，不自动重发。

也可在 Mock 模式下修改一个项目的状态，验证实际业务事件。接口仅限管理员，沿用已有会话、权限、CSRF 和同源检查；拥有 system.manage 的非管理员不能查看全局邮件内容。

## 可靠性及数据库

项目更新与通知入队处于同一数据库事务；保存回滚时不通知。每个事件、通道、固定收件人拥有独立记录；邮件和 Server酱各自领取、统计与重试。一个收件人失败不会使已成功的收件人重发。默认每个通道每轮领取一条，轮询间隔 2 秒，适合首期小规模通知。

原发件箱增加 channel、recipient、transport、config_id、mock_scenario；旧记录保留 Server酱身份和原状态。邮件事件键由原业务事件键与收件地址 SHA-256 组合；邮件 Message-ID 根据通知记录 ID 固定，重试不变。地址和正文仍存于业务数据库，应沿用现有数据库的访问控制与备份策略。`notification_email_mock` 仅保存成功的模拟邮件，与发件箱记录级联删除；首期不提供自动清理或人工重发接口。

状态流转：pending → sending → sent / mock_sent / retry / failed / uncertain。SMTP 返回成功表示服务器接受提交，**不代表最终投递或阅读**；首期没有退信与送达回调。明确的临时连接故障或 SMTP 4xx 按 `retry_seconds × 当前尝试次数` 重试，默认最多 3 次；明确的永久拒绝记 failed。提交中连接中断或发送进程退出而租约过期时，记 uncertain，需人工核实，防止重复邮件。邮件发送租约为 300 秒；发送超时每项操作默认 10 秒、最多 15 秒。

队列记录绑定发送模式、发件人及 SMTP 路由摘要；修改这些配置会使尚未发送的旧记录标记 failed（email_configuration_changed），不会将 Mock 记录变成真实邮件。移除的固定收件人也不再发送旧记录（email_recipient_removed）。密码轮换不会改变路由摘要。服务只保存分类错误码，不保存 SMTP 原始响应或异常。

## 自动验证

在 backend 目录运行：

```sh
.venv/bin/python -m unittest discover -s tests -q
```

新增测试覆盖事务回滚、重复事件、通道隔离、多收件人、并发领取、旧数据库迁移、TLS 与认证、失败分类、Mock 重试及无网络保证，以及真实账号接口的登录、CSRF、管理员权限和项目状态触发。自动测试全部使用临时数据库和 SMTP 替身，不发送真实邮件。
