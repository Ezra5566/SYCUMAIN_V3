# 部署 SYCUMAIN V3

[English](deployment-v3.md) | **简体中文**

**状态：** 撰写于 2026-11-24 的整改工作期间。本文所有内容均在本地针对合成数据执行；尚未部署到任何真实主机，也未迁移任何机构记录。

---

## 1. 两套栈，两组文件

| 用途 | 文件 | Web | API | 数据库 |
|---|---|---|---|---|
| 开发 | `docker-compose.yml` | 3101 | 8001 | 5435 |
| 生产形态 | `docker-compose.prod.yml` | 仅内网 | 仅内网 | 仅内网，TLS 在边缘终止 |
| 浏览器测试 | `docker-compose.test.yml` | 3002 | 8002 | 5436 |

它们是相互独立的文件，而不是覆盖关系。开发栈对外发布数据库并以绑定挂载方式接入源码；若合并两者，开发环境的改动就会悄悄削弱生产环境。浏览器测试栈是一次性的，每次运行都会由 `scripts/e2e.sh` 删除。

**5434** 上的 PostgreSQL 实例是 pytest 夹具（`apps/api/tests/conftest.py`）使用的测试数据库。它不承载任何应用数据：夹具会自行创建并删除 schema。测试套件拒绝针对不是 `localhost/school_portal_test*` 的 URL 运行。

---

## 2. 拓扑

```
浏览器 ──HTTPS──► Caddy :443 ──► web (Next.js standalone) :3000
                        └────────► api (FastAPI/uvicorn)  :8001
                                        │
                                        └──► postgres :5432
```

只有一个公开来源。`/api/*`、`/health`、`/ready` 与文档路由到 API，其余全部路由到 Next.js。由此产生的关键后果：

* 会话 Cookie 是同源的，因此不需要 CORS 例外；
* 由于浏览器的来源是 HTTPS，Cookie 可以设为 `Secure`；
* API 从不对外发布，只能通过 Caddy 访问；
* `NEXT_PUBLIC_API_URL` 是公开来源，因为调用方是**浏览器**；
* `API_INTERNAL_URL` 是 `http://api:8001`，因为**服务端渲染**是在网络内部调用 API。

`infra/caddy/Caddyfile` 通过 ACME 获取真实证书。`infra/caddy/Caddyfile.local` 使用 Caddy 的本地 CA，供隔离的预演主机使用。本仓库没有其他 TLS 方案；若使用其他边缘（nginx、机构负载均衡器），必须复现相同的路由规则与转发头。

---

## 3. 发布流程

```bash
cp .env.production.example .env.production      # 填写每一处 REPLACE_ME
docker compose --env-file .env.production -f docker-compose.prod.yml build
make backup                                     # 数据库导出 + 文档 + 摘要
make restore-verify                             # 证明导出可恢复
cd apps/api && python3 tools/schema_revision.py  # 当前代码期望的版本
docker compose --env-file .env.production -f docker-compose.prod.yml \
  --profile tools run --rm migrate              # 显式 schema 步骤
docker compose --env-file .env.production -f docker-compose.prod.yml up -d
```

迁移**绝不**在容器启动时执行：`api` 仅以 `uvicorn` 启动，`migrate` 位于 `tools` profile 之后。因此迁移失败会在任何容器被替换之前中止发布，而不是在启动时半途应用 schema。

**备份与已验证的恢复是迁移步骤的前置条件，而非可选的卫生习惯。** 前向迁移是唯一一种能把后续镜像回滚变成损坏部署的操作，因为它会在期望旧 schema 的代码之下改动 schema。因此 `release.yml` 的 `migrate` 任务要求操作者勾选 `backup_verified`（用以确认本次发布的 `make backup` 与 `make restore-verify` 均已成功），否则任务失败。手动发布时，请在 `migrate` 之前执行同样两条命令。

### 首个管理员

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  run --rm api python -m app.cli bootstrap-admin --email registrar@example.edu
```

临时密码只打印**一次**，且必须在首次登录时修改。执行该命令前 API 必须至少启动过一次：角色与权限在应用启动期间完成对账，因此在全新数据库上运行 `bootstrap-admin` 会报 `Unknown role(s): ADMIN`。这属于可用性上的小瑕疵而非缺陷——先启动栈，再执行引导。

### 发布后的验证

```bash
curl -fsS https://<host>/health          # 进程存活
curl -fsS https://<host>/ready           # 数据库与存储可用
curl -fsS -o /dev/null -w '%{http_code}\n' https://<host>/en/login
```

`/ready` 是唯一能证明该实例可以正常提供记录的健康检查。

---

## 4. 密钥

所有生产取值都来自环境（`--env-file`）。没有任何硬编码，且 `.env*` 文件被排除在所有镜像构建上下文之外——此前 `apps/api/.env` 会被复制进 API 镜像，并被每个容器的 pydantic-settings 读取，这正是某次生产启动因开发取值（`DEBUG`、`PASSWORD_RESET_DELIVERY=dev`、`MALWARE_SCANNER=dev-clean`）而失败的原因。

在以下情况下应用会拒绝以生产模式启动：

* `SECRET_KEY` 强度不足或短于 32 个字符；
* `DATABASE_URL` 使用文档中的 `portal:portal` 凭据；
* `DEBUG` 为真，或 `SEED_DEMO_DATA` 处于开启状态；
* `PASSWORD_RESET_DELIVERY=dev`，或 `ACTIVATION_RETURN_LINK` 为真；
* `MALWARE_SCANNER` 为 `dev-clean`/`eicar-test`；
* `CORS_ORIGINS` 为空或包含非 HTTPS 来源；
* `SESSION_COOKIE_SECURE` 为假。

使用 `openssl rand -hex 32` 生成 `SECRET_KEY` 与 `POSTGRES_PASSWORD`。把 `.env.production` 排除在版本控制之外（它已被 Git 忽略）。

---

## 5. 上传与恶意软件扫描

`MALWARE_SCANNER=disabled` 采取**失败即拒绝**策略：上传会被拒绝，而不是未经扫描就入库。因此学生文档上传要求二者之一：一个可通过 `CLAMAV_HOST:CLAMAV_PORT` 访问的 ClamAV 实例并设置 `MALWARE_SCANNER=clamav`，或机构决定在无扫描的情况下运行。这是本仓库不负责提供的外部依赖。

文档默认存放在 `documents` 命名卷（`/app/var/storage`），当设置 `STORAGE_BACKEND=s3` 与 `STORAGE_S3_*` 变量时则存放在兼容 S3 的存储中。

---

## 6. 备份与恢复

```bash
make backup           # pg_dump（自定义格式）+ 文档归档 + SHA-256 清单
make restore-verify   # 恢复到临时数据库并校验
```

`scripts/backup.sh` 写入主机上的 `./backups`，绝不写入数据库卷，并且除非导出文件是可读的 PostgreSQL 归档，否则拒绝结束。它还会归档文档卷，并为每个产物记录摘要。

`scripts/restore.sh` 在默认（校验）模式下恢复到 `school_portal_restore_verify`，然后检查：

* schema 可恢复且存在 `alembic_version`；
* 报告表、学生与用户的数量；
* 每个 `documents.object_key` 在恢复后的字节中都存在；
* 每个 `documents.checksum_sha256` 与恢复后的文件一致。

`--live` 会替换线上的数据库（配合 `--with-storage` 时还替换文档存储），并要求输入数据库名。它会先停止 API，因为有打开的连接会阻塞恢复。

**在一次性栈上实测（2026-11-24）：** 备份产生 247 KB 的导出文件与 191 条目的文档归档；校验流程恢复了 63 张表、1 个用户、0 份文档，并报告 `missing objects: 0`、`checksum failures: 0`。本仓库没有自动的夜间计划任务；在加入之前，调度 `make backup` 属于运维职责。

---

## 7. 刻意不做自动化的部分

以下属于外部依赖，而非代码缺陷：

| 项目 | 后果 |
|---|---|
| 密码重置的邮件投递 | `PASSWORD_RESET_DELIVERY=disabled` 会隐藏该流程。没有邮件服务商集成。 |
| ClamAV | 扫描器为 `disabled` 期间上传被拒绝（失败即拒绝）。 |
| 夜间备份 / 异地保留 | `make backup` 为手动操作；保留策略与异地副本属于运维政策。 |
| 监控与错误上报 | 仅有 JSON 日志与 `/ready`。无 APM、无告警。 |
| 压力测试过的容量 | 不作任何数字承诺。见 `engineering-remediation-v3.md` §9。 |
| 机构数据迁移 | 工具已存在；规范数据库尚未确定。 |

---

## 8. 回滚

回滚只更换镜像，不做其他事情。它从不执行 `alembic`、从不恢复数据库、从不改写数据——因此 schema 必须已经与要恢复的版本兼容。

0. **先检查 schema 版本。** `release-manifest.json` 记录 `schema_expected_head`，即所发布代码构建时对应的版本；`apps/api/tools/schema_revision.py` 打印你正在部署的代码树的版本。把它与数据库的实际版本比较：

   ```bash
   docker compose --env-file .env.production -f docker-compose.prod.yml \
     --profile tools run --rm migrate python -m alembic current
   ```

   只有当目标版本的 `schema_expected_head` 与该值相等时，回滚才是有效的。如果数据库**领先**，旧代码会启动成功，但在第一次查询涉及已改动表时失败——此时应选择方案 2，而不是方案 1。
1. 重新部署上一版镜像标签（发布流程本身不会对 schema 做破坏性写入）。
2. 如果本次发布包含迁移，优先采用**新的前向版本**；虽然每个版本都提供 `alembic downgrade`，但当存在机构数据行时，其中有若干会拒绝执行（`immigration_reminders`、考试相关表），这是刻意设计。
3. `scripts/restore.sh --live` 是最后手段，而不是首选。它要求输入数据库名并停止 API，因为线上恢复是替换数据行，而不是重新解释它们。

本仓库的每一个迁移都在模块 docstring 中说明了自己的降级立场。
