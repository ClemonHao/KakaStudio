# Ubuntu 24.04：公网 IP 创作端 + SSH 管理端

## 临时直接运行（当前速度测试）

在仓库根目录执行：

```bash
git pull --ff-only
git submodule update --init --recursive
bash start.sh --install
```

首次使用 `--install` 创建 backend/.venv 并安装锁定依赖，然后检查资源和端口、初始化随机管理员并启动。已有管理员保持不变。以后直接 `bash start.sh`；依赖更新时再加 `--install`。需要 Python 3.12+ 和 venv，无需 Node。

默认同时运行 0.0.0.0:4173 创作端（前端页面和业务 API）与 127.0.0.1:4174 账号管理后台。不启动 4175 GPU 管理、Agent 或 Worker；共享依赖子模块仍须存在。Ctrl+C、终端断开或任一服务异常退出时停止两个进程，退出 SSH 后不保持运行。首次凭证见 backend/.local/bootstrap-admin.txt。

`bash start.sh --check` 仅检查，不安装、不创建账号、不启动。修改端口：`bash start.sh --port 4183`；仅本机监听：`bash start.sh --host 127.0.0.1`。两个端口中任意一个被占用时，均在初始化账号和启动前退出，不会终止旧进程。管理端可用 `--admin-port 4184` 更换端口。

脚本继承当前环境变量及应用默认外部配置，不读取 systemd 的 /etc/kaka-studio/server.env。即使之前导出 KAKA_SURFACE=gpu，也强制使用业务模式。HTTP 默认 KAKA_SECURE_COOKIE=0；显式设为 1 时仅适用于 HTTPS。

管理后台默认保持仅本机监听，沿用下文的 SSH 隧道访问方式。若本次需要临时直接访问公网管理端，使用 `bash start.sh --admin-host 0.0.0.0`，并仅为自己的来源 IP 放行 4174。启动日志中两个服务均就绪后会显示 READY。

公网测试须在云安全组临时允许所选端口，建议限制来源 IP。访问 http://服务器公网IP:4173/；HTTP 不加密登录信息。测试结束关闭临时规则。下方 systemd / Nginx 步骤可暂时跳过。

适用本次目标：x86_64、2 核、2GB 内存、Python 3.12、无域名、不迁移账号。部署到 `/srv/kakastudio`，不使用 `~/KakaStudio` 内的虚拟环境。服务器无需 Node 或 GPU：已构建的导演台及内置模型随 `frontend/dist/director` 发布，3D 渲染与 PNG 导出在访问者浏览器执行。当前阶段不运行 ComfyUI、4175 或 GPU Agent。

## 1. 系统依赖与干净发布目录

以下命令在云服务器上以有 sudo 权限的 `ubuntu` 用户执行。GitHub SSH 必须已能读取主仓库和 GPU 子模块；若提示认证失败，先配置该服务器的 GitHub 读取权限，不要复制本机私人密钥。`/srv/kakastudio` 应为空或不存在；已有部署不要覆盖，参考后面的更新流程。

```bash
sudo apt-get update
sudo apt-get install -y python3.12-venv python3-pip git nginx ca-certificates
sudo install -d -o ubuntu -g ubuntu -m 755 /srv/kakastudio
git clone --recurse-submodules git@github.com:ClemonHao/KakaStudio.git /srv/kakastudio
cd /srv/kakastudio
git submodule update --init --recursive
umask 022
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
backend/.venv/bin/python -m pip check
backend/.venv/bin/python backend/scripts/check-deployment.py
```

最后应显示 PASS。无需在 2GB 服务器上重新构建前端；不要运行 `npm install`，也不要从 macOS 上传 `.venv` 或 `node_modules`。依赖安装阶段需要能够访问包仓库。

## 2. 服务账号和配置

仅首次创建。若已有 `kaka` 账号，先核实其用途，不要重复创建或改动其他服务账号。

```bash
sudo useradd --system --home /srv/kakastudio --shell /usr/sbin/nologin kaka
sudo chgrp -R kaka /srv/kakastudio
sudo chmod -R g+rX /srv/kakastudio
sudo install -d -o kaka -g kaka -m 700 /srv/kakastudio/backend/.local
sudo install -d -o root -g kaka -m 750 /etc/kaka-studio
sudo install -o root -g kaka -m 640 deploy/linux/server.env.example /etc/kaka-studio/server.env
cd /srv/kakastudio/backend
sudo -u kaka .venv/bin/python -m backend.init_admin
sudo -u kaka cat .local/bootstrap-admin.txt
```

保存随机初始密码，不要把凭证输出转发到共享聊天。账号名为 `admin`，登录后在个人账号中修改密码。已有管理员不会被覆盖。默认通知关闭；首次不需要 SMTP 或 ComfyUI 配置。

外部配置 `/etc/kaka-studio/server.env` 使用 systemd 格式，不能加 `export`。本方案是 HTTP，因此 `KAKA_SECURE_COOKIE=0`。数据库、通知配置和候选文件均在仅服务用户可写的 `.local`。不要把 `.local` 放入 Nginx 静态目录或 Git。

## 3. 启动两个常驻服务

先检查旧实例是否占用端口：

```bash
sudo ss -ltnp | grep -E ':(80|4173|4174)[[:space:]]' || true
```

若 4173 / 4174 已被旧实例占用，先通过原启动方式停止对应旧实例；不要直接终止不明进程。随后执行：

```bash
cd /srv/kakastudio
sudo install -m 644 deploy/linux/kaka-web.service /etc/systemd/system/kaka-web.service
sudo install -m 644 deploy/linux/kaka-admin.service /etc/systemd/system/kaka-admin.service
sudo systemd-analyze verify /etc/systemd/system/kaka-web.service /etc/systemd/system/kaka-admin.service
sudo systemctl daemon-reload
sudo systemctl enable --now kaka-web kaka-admin
sudo systemctl status kaka-web kaka-admin --no-pager
backend/.venv/bin/python backend/scripts/check-deployment.py --url http://127.0.0.1:4173
curl --fail http://127.0.0.1:4174/api/health
```

两个服务仅绑定 127.0.0.1，单 worker，异常退出自动重启。服务仅允许写 `.local`；以后若变更数据目录，须同步修改 `ReadWritePaths` 和权限。

## 4. 公网 IP 访问

此步骤针对本次新安装的 Nginx，停用其默认欢迎页。若服务器已有其他网站，不要移除它们的配置；需先协调 80 端口和默认虚拟主机。

```bash
cd /srv/kakastudio
sudo install -m 644 deploy/linux/nginx-ip.conf /etc/nginx/sites-available/kaka-studio
sudo ln -s /etc/nginx/sites-available/kaka-studio /etc/nginx/sites-enabled/kaka-studio
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx
backend/.venv/bin/python backend/scripts/check-deployment.py --url http://127.0.0.1
```

在云平台安全组中允许 **TCP 80**；保留现有 SSH 访问规则，**不开放 4173 / 4174 / 4175**。如已启用 UFW，另执行 `sudo ufw allow 80/tcp`；不要为了本部署直接启用或重置防火墙，以免锁住 SSH。

浏览器访问 `http://你的服务器公网IP/`。公网访问仍需登录和项目权限，不会自动开放匿名项目查看。HTTP 不加密登录和业务数据；仅适合当前过渡验证。正式敏感业务应使用 VPN，或后续配置 HTTPS。HTTPS 升级模板为 `nginx-https.conf.example`；仅给创作服务设置安全 Cookie，SSH HTTP 管理端保持 0。

## 5. 从自己的电脑访问管理后台

在自己的电脑终端执行，把地址替换成实际公网 IP：

```bash
ssh -N -L 127.0.0.1:14174:127.0.0.1:4174 ubuntu@你的服务器公网IP
```

保持该终端开启，浏览器访问 `http://127.0.0.1:14174/`。本地使用 14174，避免与本机原有 4174 管理后台冲突。使用刚生成的 `admin` 和随机密码登录。SSH 密钥或密码沿用你登录服务器的方式；不需要在云安全组开放 14174。

注意创作端和管理端会话独立，需要分别登录。公网 `/admin.html` 返回 404，管理服务不直接暴露公网。

## 6. 验收和故障定位

在服务器再检查公网代理资源（替换实际 IP）：

```bash
cd /srv/kakastudio
backend/.venv/bin/python backend/scripts/check-deployment.py --url http://你的服务器公网IP
```

若云网络不支持从本机访问自己的公网 IP，可在外部电脑访问浏览器，并保留服务器上通过 127.0.0.1 的代理自检。

浏览器验收：公网登录 → 工程/项目 → 剧本分镜 → 3D 导演台 → 放置角色 → 导出 JSON → 从导演台项目菜单重新导入 JSON → 导出 PNG → 返回分镜。访问端需要可用 WebGL。换成远程 IP 后，本机旧地址的浏览器场景草稿不会自动同步，需要先在原地址导出 JSON 并保留模型/动作文件，再在新地址导入。

```bash
sudo journalctl -u kaka-web -u kaka-admin -n 100 --no-pager
sudo tail -n 100 /var/log/nginx/error.log
sudo ss -ltnp | grep -E ':(80|4173|4174)[[:space:]]'
```

- 502：先检查两个服务状态、Python 依赖和目录权限。
- 登录后又要求登录：HTTP 阶段检查 `KAKA_SECURE_COOKIE=0`、Host 代理头，以及是否混用了不同 IP/端口。
- 导演台被拒绝嵌入：保留应用 SAMEORIGIN 和 `frame-ancestors 'self'`，不要额外添加全局 DENY 或 `frame-src 'none'`。
- bundle 或模型 404 / 校验失败：确认发布包含完整 `frontend/dist/director`，不能只复制 JS 或 HTML；始终整站部署在域名/IP 根路径，不支持 `/kaka/` 子路径。

## 更新与回退

更新前检查 `git status --short`，不要覆盖服务器上的未提交修改。先停业务服务，再备份数据库与配置：

```bash
sudo systemctl stop kaka-web kaka-admin
sudo tar -czf /root/kaka-backup-$(date +%Y%m%d-%H%M%S).tgz -C /srv/kakastudio/backend .local -C /etc kaka-studio
cd /srv/kakastudio
git rev-parse HEAD   # 记录回退用的旧提交
git pull --ff-only
git submodule update --init --recursive
backend/.venv/bin/python -m pip install -r backend/requirements.txt
backend/.venv/bin/python -m pip check
backend/.venv/bin/python backend/scripts/check-deployment.py
sudo chgrp -R kaka backend/.venv frontend/dist
sudo chmod -R g+rX backend/.venv frontend/dist
sudo systemctl start kaka-web kaka-admin
backend/.venv/bin/python backend/scripts/check-deployment.py --url http://127.0.0.1
```

备份含凭证，保留在 root 专属目录。Git 更新不应覆盖 `.local`。若有数据库 schema 升级，回退旧代码需同时恢复对应升级前数据库；不能假设旧代码能读取新 schema。更新 service / env / Nginx 时先审查差异，不能直接覆盖正在使用的外部配置。

`verify-ubuntu.sh` 仅用于一次性开发验证容器，**不要在服务器上运行**。容器验证覆盖依赖、服务文件语法、Nginx 和 HTTP 行为；真实 systemd 开机保活、云安全组和访问者浏览器仍需目标机验收。
