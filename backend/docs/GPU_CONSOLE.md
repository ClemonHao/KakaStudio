# GPU 控制台 4175

GPU 控制台是 Kaka Studio 的独立本地入口，用于查看设备状态并保存使用方式配置。与创作端 4173、管理端 4174 共用账号数据库，但使用独立的 `kaka_gpu_session` 登录会话；只有管理员角色且具有 `system.manage` 权限的启用账号可以访问。每次请求重新核验权限，写操作同时校验来源和 CSRF。

## 页面功能

- 查看设备总数、共享卡、专用卡和空闲候选数量。
- 按电脑及使用方式筛选，查看单卡利用率、显存、温度、ComfyUI 队列和空闲原因。
- 登记 GPU 的设备标识、电脑标识、UUID 和对应 ComfyUI 地址。
- 设置 `shared` 共享方式或 `comfyui` 专用方式，配置启用状态。
- 共享卡可调整利用率上限、显存用量上限、剩余显存下限和连续空闲时间。
- 硬件监控支持本机 nvidia-smi、远程 GPU Agent 和显式启用的 Mock；专用卡可只读实例队列。
- 保存时检查设备/实例重复和配置版本冲突，保留上一版配置和操作审计。

页面不预置实际设备。未登记 GPU 时显示空清单；未知或离线数据不显示为空闲。Mock 数据明确标识为模拟数据。

共享 GPU 可以处理正常任务，持续空闲后成为 ComfyUI 候选。专用 GPU 按绑定实例队列判断。控制台尚未接通 GPU 原子预留和真实任务派发；停用或移除登记不会终止 GPU 进程，也不会关闭 ComfyUI。

## 启动与常驻服务

执行引擎 `/opt/3_work/ai_backend` 的 Python 环境需已安装依赖。控制台复用其中的配置与监控模块，同时加载门户业务后端。原 4173/4174 环境无需安装额外执行引擎依赖。

手动运行：

```bash
./scripts/run-gpu.sh
```

访问 http://127.0.0.1:4175 ，使用现有管理员账号登录。

macOS 仅安装或重启 GPU 服务，不重启原有两个入口：

```bash
python3 scripts/install-local-service.py --only gpu
```

LaunchAgent 为 `com.kaka-studio.gpu`，监听 `0.0.0.0:4175`。日志位于 `.local/gpu-server.log`、`.local/gpu-server-error.log`。局域网/VPN 访问仍需具备路由和系统防火墙许可。

```bash
launchctl kickstart -k gui/$(id -u)/com.kaka-studio.gpu
```

## 外部配置

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| `KAKA_EXECUTOR_ROOT` | 门户同级的 ai_backend 目录 | 执行引擎源码和 Python 环境 |
| `KAKA_GPU_CONFIG` | 执行引擎 config/local.yaml | 实际读写的外部 YAML 配置 |
| `KAKA_GPU_AGENT_TOKEN_FILE` | 执行引擎 .runtime/secrets/gpu_agent_token | 新登记远程 Agent 使用的服务端凭证 |
| `KAKA_DB_PATH` | 门户 .local/kaka.sqlite3 | 与现有账号管理共用的业务数据库 |

配置不存在时先在执行引擎运行 `python3 scripts/prepare.py`。节点凭证仅在服务端读取，浏览器不能填写文件路径，也不会收到密钥值或密钥路径。新登记远程 Agent 使用服务端指定的节点密钥，已有远程设备保留原凭证引用。只有将对应凭证配置到实际节点后，远程采集才会成功。

常驻服务可在门户 `.local/gpu-server.env` 中设置上述环境变量，脚本启动时读取；修改后重启 `com.kaka-studio.gpu`。该文件与凭证均不放入公开静态目录。

保存完整 GPU 清单时保留数据库连接、业务接入方等其他配置字段，仅更新 GPU 及监测周期。写入使用文件锁、版本摘要和原子替换，保留同目录 `.previous` 备份；新的配置文件和备份均为 0600 权限。变更前后的审计不保存节点凭证。

保存后本控制台重新载入监控，空闲观察窗口重新开始。独立执行引擎进程当前在启动时加载配置，需要重启或重新载入后才能读取变更；控制台不会自动重启其他服务。

## 内部接口与验证

| 接口 | 功能 |
| --- | --- |
| `GET /api/gpu/config` | 读取可编辑配置及版本摘要，隐藏凭证路径 |
| `PUT /api/gpu/config` | 携带 revision 保存，旧版本返回 409 |
| `GET /api/gpu/status` | 读取设备当前状态及其配置版本 |

GPU 接口只注册在 4175 的 GPU surface 上。该入口不开放项目、工程、用户管理或原工作台的业务脚本接口。账号认证接口沿用既有后端。

测试使用独立临时配置和数据库，覆盖权限、独立会话、CSRF、跨站请求、配置冲突、无效设备、备份、凭证隐藏和权限撤销。浏览器验收覆盖登录、状态清单、共享阈值保存和新增绑定。

相关资料：[执行引擎 GPU 说明](../gpu-manager/docs/GPU_MONITORING.md)、[四 GPU 配置示例](../gpu-manager/config/gpus.example.yaml)。

## 分布式执行 Agent（已实现）

4175 新增“计算节点”和“节点任务”。节点页提供中心地址、指纹、带配对配置的安装包，以及批准、撤销和暂停接单；GPU 页面可按电脑筛选，修改节点 GPU 的用途、地址和阈值。节点配置存入 Hub 数据库，使用独立整数版本；显示“已生效”之前不派发。旧设备仍保存到原 YAML，仅监控。

节点任务使用持久数据库队列，具备请求幂等、单卡预留、Socket 签名、断线事件重放和受保护结果下载。前端每 5 秒刷新。暂停不会终止已有任务，取消按钮发送指定执行尝试的取消请求，节点确认前不释放卡。

新增接口：`GET /api/gpu/hub`、`GET /api/gpu/nodes`、节点 approval/config、`GET/POST /api/gpu/tasks`、任务 cancel、受保护 artifacts content，以及签名 Agent WebSocket 与文件上传接口。浏览器操作沿用管理员会话、system.manage 权限和 CSRF；节点使用独立签名身份，不使用浏览器 Cookie。

参见 [安装说明](../gpu-manager/docs/AGENT_INSTALL.md)。当前输入素材在节点本地准备；真实 H3/NVIDIA 推理需在 GPU 电脑验收。

跨平台启动：在执行引擎目录运行 `python3 start_console.py`（Windows 使用 `py -3.12 start_console.py`），首次自动检查和准备虚拟环境。Console 路径可通过 `--portal-root` 指定，`--check` 只检查；已有服务不会被重启。详情见 [一键启动](../gpu-manager/docs/ONE_CLICK_START.md)。
