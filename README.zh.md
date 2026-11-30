# SYCUMAIN V3 — 国际学生管理门户

[English](README.md) | **简体中文**

面向大学国际处的统一 Web 门户：学生档案、教学运行与课表、校内住宿、出入境合规、文档材料，以及围绕这些内容的机构内沟通。它取代了国际处此前使用的电子表格和多个独立控制台，并对"谁在何时改了什么"保留不可篡改的审计记录。

本门户为单一机构（沈阳城市学院）构建，部署在其自有基础设施上，由四类用户使用：管理员、管理层、教师和学生。

**状态：** 已验证为可稳定进入机构用户验收测试阶段，局限见 [§16](#16-已知局限与待办事项)。它**尚未**被宣布为可投入生产：没有任何机构数据完成迁移，也未进行过生产部署。上述结论的支撑证据见 [`docs/v3-full-system-functionality-and-usability-verification.md`](docs/v3-full-system-functionality-and-usability-verification.zh.md)。

---

## 目录

1. [系统概述与目的](#1-系统概述与目的)
2. [功能与机构模块](#2-功能与机构模块)
3. [架构与技术栈](#3-架构与技术栈)
4. [角色与权限](#4-角色与权限)
5. [语言与 RTL](#5-语言与-rtl)
6. [开发前置条件](#6-开发前置条件)
7. [本地启动](#7-本地启动)
8. [环境配置](#8-环境配置)
9. [Docker Compose 服务](#9-docker-compose-服务)
10. [数据库与迁移](#10-数据库与迁移)
11. [种子数据与合成数据](#11-种子数据与合成数据)
12. [测试与验证](#12-测试与验证)
13. [文档存储与恶意软件扫描](#13-文档存储与恶意软件扫描)
14. [备份与恢复](#14-备份与恢复)
15. [运行期安全防护](#15-运行期安全防护)
16. [已知局限与待办事项](#16-已知局限与待办事项)
17. [开发、预发与生产](#17-开发预发与生产)

---

## 1. 系统概述与目的

中国高校的国际处必须同时回答关于每一名外国留学生的四个问题：*材料是否有效、住在哪里、在学什么、今天有什么需要决定？* 这些答案分散在学籍、宿管、出入境管理和各教学院系手中，靠人工核对正是记录开始走样的地方。

本门户把它们放在一起：

* **一份学生档案**同时承载身份、护照与居留许可信息、入学记录、专业与培养方案归属、住宿分配、选课与文档材料，每一处变更都可追溯到人、可审计。
* **共享的机构级结构**——学年学期、专业、开课方案、课程、教学班、教室、校历——只建模一次，被所有流程复用，包括全校共享的机构课表和每个学生的个性化课表。
* **合规工作是一等公民**：到期倒计时、官方证件值的核验、经审核的变更申请（而非静默修改），以及只读审计日志。
* **访问权限跟随角色**，在服务端与界面中同时生效：教师只看到自己所教的学生，学生只看到自己的档案，管理层负责业务运营但不管理系统本身。

界面提供五种语言，包含阿拉伯语从右到左排版，并在关键路径上对标 WCAG 2.2 AA 实践。

## 2. 功能与机构模块

| 模块 | 作用 |
|---|---|
| **认证与账号** | 基于会话 Cookie 的登录、服务端会话吊销、首次登录强制修改密码、管理员协助的密码重置、一次性激活链接、账号启用/禁用、带理由记录的角​​色分配、在配置了投递通道时的自助密码找回。 |
| **学生** | 在一个事务中同时创建学生档案与其登录账号的入学办理、档案编辑、护照/证件、名录搜索与筛选、带预览与重复项报告的 CSV 导入、CSV 导出、状态流转、归档、照片上传、自助档案。 |
| **招生** | 按入学批次划分的招生事件、历史数据迁移控制台、授权人员的核验操作、带审批的专业/培养方案变更申请、入学日期更正、入学起始日期及其更正。 |
| **教学** | 学年学期、专业方向、专业、开课方案、课程、教学班、教室、选课（对更早批次强制要求授权）、教师指派、考核、成绩、考勤、校历与假期、核对报表、带"预览 → 应用 → 回滚"的课程目录导入。 |
| **课表** | 共享的**机构课表**展示指定学期内某开课方案下全部教学班的安排，任何已认证角色均可查看，与查看者本人是否选课无关。**个人课表**只展示学生本人已选的教学班。教师时间冲突会被拒绝。 |
| **住宿** | 楼栋 → 楼层 → 房间 → 床位，入住统计、床位分配、调宿、退宿、按床位与按房间的历史、并发分配保护、住宿数据批量导入。 |
| **出入境** | 护照、签证与居留许可记录及其版本历史、核验状态、到期倒计时、批次总览与导出、提醒、文档附件、经审核的变更申请、保留已核验值的重新导入。 |
| **文档** | 上传时的服务端类型/大小校验与强制恶意软件扫描、元数据、预览、带授权的下载、带理由的替换、审核决定、按学生汇总。 |
| **沟通** | 多语言公告及其发布/归档、按用户的通知、带工作人员回复的支持工单，以及学生永远看不到的内部备注。 |
| **报表与监督** | 按角色划分的仪表盘、学生/教学/住宿/出入境报表、带筛选与变更前后详情的审计日志、账号管理、迁移账号报告。 |
| **考勤与考试** | 课堂考勤、缺勤登记/更正/取消、出勤率、考试排期、以"发布"为显式动作的成绩、成绩更正。 |

## 3. 架构与技术栈

```
浏览器 ──HTTPS──► Caddy ──► Next.js (standalone) :3000
                      └────► FastAPI / uvicorn     :8001
                                   └──► PostgreSQL :5432
```

| 层次 | 技术 |
|---|---|
| 前端 | Next.js 15（App Router）、React 19、TypeScript、Tailwind CSS、Radix UI、`next-intl`，以及基于轻量 `useApi` Hook 的 TanStack Query 用法 |
| 后端 | Python ≥ 3.11、FastAPI、SQLAlchemy 2、Alembic、Pydantic v2、psycopg 3、uvicorn |
| 数据库 | PostgreSQL 16 |
| 文档 | 本地文件系统卷，或任意兼容 S3 的存储桶（boto3 extra） |
| 恶意软件扫描 | 通过 TCP 连接 ClamAV（clamd），并提供仅在开发环境使用的显式桩件 |
| Web 服务器 | 生产编排中的 Caddy（`infra/caddy/`） |
| 测试 | pytest（API）、Playwright（浏览器）、ruff（Lint）、`tsc`/`next lint`（前端） |
| 运行时版本 | Node **24 LTS**（`.nvmrc`、`engines.node >= 24`、Docker 基础镜像与 CI 三者一致）、Python 3.11 |

目录结构：

```
apps/api/          FastAPI 应用、Alembic 迁移、pytest 测试套件
apps/web/          Next.js 应用、Playwright 测试套件、翻译词条
infra/docker/      Dockerfile.api、Dockerfile.web
infra/caddy/       Caddyfile 与本地 CA 版 Caddyfile
scripts/           e2e、备份、恢复、演示账号、压测与认证辅助脚本
docs/              工程报告、部署指南、迁移文档
docker-compose.yml         开发栈
docker-compose.test.yml    一次性浏览器测试栈
docker-compose.prod.yml    生产形态栈（边缘 TLS）
```

前端从不直接访问数据库。每个请求都会在 API 侧重新鉴权；隐藏某个导航项只是可用性决定，绝不是访问控制手段。

## 4. 角色与权限

共有四个角色，定义在 `apps/api/app/permissions/constants.py` 中，并附带一份扁平的权限目录。API 在每条路由上检查权限；`apps/api/app/permissions/scope.py` 中的作用域策略决定调用者可以看到*哪些行*。

| 能力 | ADMIN | MANAGEMENT | TEACHER | STUDENT |
|---|:--:|:--:|:--:|:--:|
| 机构配置、账号、角色变更 | ✅ | — | — | — |
| 审计日志 | ✅ | 只读 | — | — |
| 学生名录 | ✅ | ✅ | 本人所教学生 | 本人档案 |
| 创建/办理学生入学 | ✅ | ✅ | — | — |
| 创建**学生**账号 | ✅ | ✅ | — | — |
| 创建教职工账号 / 授予角色 | ✅ | — | — | — |
| 专业、学期、开课方案、教学班 | ✅ | ✅ | 只读 | 只读 |
| 课表管理 | ✅ | ✅ | 只读 | 只读 |
| 机构共享课表 | ✅ | ✅ | ✅ | ✅ |
| 个人课表 | 本人 | 本人 | 本人课程 | 本人 |
| 考勤录入 | ✅ | ✅ | 本人课程 | — |
| 成绩 | ✅ | ✅ | 本人课程 | 本人，且已发布 |
| 住宿记录与分配 | ✅ | ✅ | — | 本人分配 |
| 出入境记录 | ✅ | ✅ | — | 本人，只读 |
| 出入境变更申请 | 审核 | 审核 | — | 提交 |
| 机构报表 | ✅ | ✅ | — | — |
| 公告 | ✅ | ✅ | 只读 | 只读 |
| 支持工单 | 全部 | 全部 | 本人 | 本人 |
| 文档 | 全部 | 全部 | 按范围 | 本人，只读 |

运维上必须知道的几点：

* 学生可以**读取**本人的出入境记录，但不得编辑；变更须通过 `POST /students/{id}/immigration/change-requests` 提交并接受审核。
* 管理层只能创建**学生**账号。创建 ADMIN、MANAGEMENT 或 TEACHER 账号的尝试会被拒绝，且管理层在账号列表中看不到管理员账号。
* 住宿分配以**账号 ID**（`students.user_id`）为键，而不是学生档案 ID；界面会自动发送正确的标识符。
* 权限矩阵在服务端强制执行，并由 API 测试套件覆盖；导航层会额外隐藏角色无权使用的界面。

## 5. 语言与 RTL

五种语言同时发布，每种都有完整词条（`apps/web/messages/`）：

| 语言 | 代码 | 方向 |
|---|---|---|
| 英语 | `en` | LTR |
| 简体中文 | `zh` | LTR |
| 法语 | `fr` | LTR |
| 俄语 | `ru` | LTR |
| 阿拉伯语 | `ar` | **RTL** |

* 每种语言都包含相同的 2,670 个翻译键；`node apps/web/scripts/check-i18n.mjs` 会在出现缺口、未解析的静态或动态键、以及缺少消息文本的后端错误码时失败。
* 阿拉伯语在 `<html>` 上设置 `lang="ar"` 与 `dir="rtl"`；导航、表格、表单与对话框均正确镜像。
* 界面语言在页头选择，并体现在 URL 中（`/en/app/...`、`/ar/app/...`），因此链接被复制时所用的语言就是打开时的语言。
* 公告按语言分别翻译，API 依据 `Accept-Language` 返回对应译文。

## 6. 开发前置条件

| 需求 | 版本 | 说明 |
|---|---|---|
| Docker Desktop（或 Docker Engine + Compose v2） | 当前版本 | 用于运行开发、测试与生产编排 |
| Node.js | **24 LTS** | `apps/web/.nvmrc` 内容为 `24`；`engines.node` 为 `>= 24` |
| pnpm | 12（通过 `corepack enable`） | CI 与 Docker 镜像均使用；锁文件为 `apps/web/pnpm-lock.yaml` |
| Python | 3.11+ | 仅本机侧 API 开发与测试需要 |
| 可用磁盘 | 约 5 GB | 镜像、数据卷、Playwright 浏览器 |

仓库是自包含的：本地开发不需要任何外部服务账号。TLS、邮件投递与外部 ClamAV 主机属于生产环境范畴。

## 7. 本地启动

### 7.1 快速路径（Docker）

```bash
make up          # 构建并启动 db + api + web
make logs        # 跟踪日志
make down        # 停止，保留数据
```

| 服务 | 地址 |
|---|---|
| 门户 | <http://localhost:3101> |
| API | <http://localhost:8001/api/v1/health> |
| OpenAPI | <http://localhost:8001/docs> |
| PostgreSQL | `localhost:5435`，数据库 `school_portal_v2` |

在**开发**编排下，API 会在容器启动时自动执行迁移并写入演示数据（见 [§11](#11-种子数据与合成数据)）。登录页会为四个演示账号显示仅开发环境可见的账号按钮。

### 7.2 本机侧开发

```bash
# API
cd apps/api
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
export DATABASE_URL=postgresql://portal:portal@localhost:5435/school_portal_v2
.venv/bin/python -m alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8001

# Web
cd apps/web
corepack enable
pnpm install --frozen-lockfile
pnpm dev            # http://localhost:3101
```

`make help` 会列出所有受支持的 target，包括 Lint、类型检查、翻译检查、迁移与浏览器套件。

## 8. 环境配置

配置以环境变量形式提供，由 API 通过 `apps/api/app/config/settings.py` 读取。模板：

* `.env.example` —— 开发默认值与所有可选开关。
* `.env.production.example` —— 生产编排所需变量。

**永远不要提交真实值。** `.env`、`.env.production`、`.env.rehearsal` 与 `.demo-credentials.json` 已被 Git 忽略；若提交了环境变量文件，CI 的安全检查任务会失败。

| 变量 | 用途 |
|---|---|
| `DATABASE_URL` | PostgreSQL 连接串。API 会拒绝参考（V1）端口。 |
| `ENVIRONMENT` | `development`、`testing` 或 `production`；影响种子数据与迁移守卫。 |
| `SECRET_KEY` | 会话签名材料。每次部署都必须重新生成。 |
| `CORS_ORIGINS` | 受信任浏览器来源的 JSON 列表；同时也是来源守卫的白名单。 |
| `SESSION_EXPIRE_MINUTES` | 会话有效期（默认 7 天）。 |
| `SEED_DEMO_DATA` | 为真时写入演示数据；生产环境会拒绝。 |
| `DEMO_PASSWORD` | 演示账号使用的初始密码（仅开发环境）。 |
| `PASSWORD_RESET_DELIVERY` | `disabled`、`dev`（令牌直接返回给客户端）或已配置的投递通道。 |
| `STORAGE_BACKEND` | `local` 或 `s3`。 |
| `STORAGE_LOCAL_ROOT` | 本地文档存储目录。 |
| `MALWARE_SCANNER` | `clamav`，或仅限开发环境的 `dev-clean` 桩件。 |
| `CLAMAV_HOST`、`CLAMAV_PORT`、`CLAMAV_TIMEOUT_SECONDS` | clamd 端点与超时。 |
| `MAX_IMPORT_ROWS`、`MAX_IMPORT_SIZE_MB`、`MAX_EXPORT_ROWS`、`MAX_UPLOAD_SIZE_MB` | 导入与导出上限。 |
| `LOG_LEVEL`、`LOG_FORMAT`、`SLOW_REQUEST_MS`、`SQL_ECHO` | 日志；在参数即个人数据的场景下 `SQL_ECHO` 必须关闭。 |
| `ADMISSIONS_WRITE_ENABLED`、`ADMISSION_*_ENABLED` | 分阶段招生功能的开关。 |
| `ADMISSION_COHORT_SOURCE` | `POINTER`（当前模型）或 `LEGACY`（只读回退）。 |
| `ACTIVATION_LINK_BASE`、`ACTIVATION_RETURN_LINK` | 激活链接使用的基础 URL。 |
| `MIGRATION_CONFIRM` | 在生产环境中必须写出所迁移的数据库名。 |
| `APP_ORIGIN`、`SITE_ADDRESS`、`ACME_EMAIL`、`HTTP_PORT`、`HTTPS_PORT`、`POSTGRES_*`、`PROD_NETWORK_SUBNET` | 生产编排与边缘 TLS。 |
| `BOOTSTRAP_ADMIN_EMAIL` | 生产编排创建的初始管理员。 |

## 9. Docker Compose 服务

| 文件 | 用途 | 对外端口 |
|---|---|---|
| `docker-compose.yml` | 开发：源码以绑定挂载方式接入，开启热重载 | web 3101、api 8001、db 5435 |
| `docker-compose.test.yml` | 一次性浏览器测试栈，由 `scripts/e2e.sh` 删除 | web 3002、api 8002、db 5436 |
| `docker-compose.prod.yml` | 生产形态：使用镜像、不挂载源码、TLS 由 Caddy 终止 | 仅 80/443 |
| `docker-compose.perf.yml` | 隔离的压测运行 | 独立 project |

运维命令：

```bash
make up                 # 开发栈
make down               # 停止，保留数据卷
make prod-config        # 校验生产编排可以正确解析
make prod-build         # 构建生产镜像
make prod-migrate       # 显式迁移步骤（绝不在容器启动时执行）
make prod-up            # 在 TLS 之后启动生产栈
```

这些编排刻意分开——生产编排不会继承开发覆盖文件，生产环境中也不会发布任何开发容器。

## 10. 数据库与迁移

PostgreSQL 16、SQLAlchemy 模型、Alembic 迁移。`apps/api/tools/schema_revision.py` 可以在不导入应用的情况下解析当前 schema 版本。

```bash
make migrate             # 在开发数据库上执行 alembic upgrade head
make migrate-check       # 模型与迁移不一致时失败（alembic check）
```

创建迁移：

```bash
cd apps/api
.venv/bin/python -m alembic revision --autogenerate -m "describe the change"
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m alembic check     # 必须报告没有新的操作
```

在把 Alembic 指向任何数据库之前需要了解的守卫：

* `apps/api/app/database/migration_guard.py` 会拒绝迁移**参考 V1** 数据库与 PostgreSQL 系统数据库。
* 当 `ENVIRONMENT=production` 时，`MIGRATION_CONFIRM` 必须等于 `DATABASE_URL` 中的数据库名，否则迁移拒绝执行。
* pytest 套件通过模型（`create_all`）构建自己的 schema，**绝不能**针对已迁移的数据库运行：若干迁移会安装触发器，拒绝夹具的行删除。因此 CI 单独迁移一个数据库（`school_portal_migration_check`），并在 `school_portal_test_v2` 上运行测试。
* 测试夹具数据库位于 **5434** 端口，并拒绝其他任何 URL 形式。它是一次性的，不含任何应用数据。

## 11. 种子数据与合成数据

当 `SEED_DEMO_DATA=true`（生产环境之外的默认值）时，开发栈会在 API 启动时写入：

* 角色与权限，始终写入；
* 一份合成数据批次——学生、招生事件、开课方案、教学班、课表、楼栋/房间/床位、住宿分配、出入境档案、文档、公告、支持工单；
* 四个演示账号：`admin@`、`management@`、`teacher@` 与 `student@school.portal`，密码取自 `DEMO_PASSWORD`。

生产环境拒绝写入演示数据，`SEED_DEMO_DATA` 在那里必须保持关闭。

若要把演示账号从共享密码轮换掉（走与办公室相同的"管理员协助重置"路径），在栈运行时执行：

```bash
python3 scripts/demo_accounts.py           # 轮换并校验
python3 scripts/demo_accounts.py --show    # 打印已记录的密码
```

结果写入 `.demo-credentials.json`（权限 0600，已被 Git 忽略）。登录页的开发环境按钮会提交 `NEXT_PUBLIC_DEMO_PASSWORD`（未设置时使用种子默认值）。轮换会改变账号密码，因此轮换后请用已记录的凭据登录（`scripts/demo_accounts.py --show`），或将 `NEXT_PUBLIC_DEMO_PASSWORD` 设为轮换后的值并重启 web 容器。

除已记录的 CSV 导入器与招生迁移控制台外，本仓库不含其他生产数据导入路径；机构数据迁移是一套独立且需预演的程序——见 [`docs/data-migration.md`](docs/data-migration.zh.md)。

## 12. 测试与验证

快速校验：

```bash
make typecheck      # tsc --noEmit
make lint           # next lint
make i18n           # 五语言一致性、动态键、错误码
make migrate-check  # 模型与迁移对比
make check          # typecheck + i18n + migrate-check
```

API 套件（需要 **5434** 上的 PostgreSQL，数据库名 `school_portal_test_v2`；夹具会自行创建并删除 schema，因此任何使用该名称的空 Postgres 均可）：

```bash
docker run -d --name school-portal-test-db -e POSTGRES_DB=school_portal_test_v2 \
  -e POSTGRES_USER=portal -e POSTGRES_PASSWORD=portal -p 127.0.0.1:5434:5432 postgres:16-alpine

make test-api
# 或：cd apps/api && .venv/bin/python -m pytest -q
cd apps/api && .venv/bin/python -m ruff check app tests tools
```

浏览器套件（在 5436/8002/3002 上自建一次性栈并在结束后拆除，含数据卷）：

```bash
./scripts/e2e.sh                        # 全部用例
./scripts/e2e.sh e2e/smoke.spec.ts      # 单个用例
```

针对生产构建校验语言路由与 RTL：

```bash
cd apps/web && pnpm check:locales
```

全新数据库迁移校验（绝不要针对已有数据库执行）：

```bash
docker run --rm -d --name mig-check -e POSTGRES_DB=mig -e POSTGRES_USER=portal \
  -e POSTGRES_PASSWORD=portal -p 127.0.0.1:5499:5432 postgres:16-alpine
cd apps/api && DATABASE_URL=postgresql://portal:portal@localhost:5499/mig \
  .venv/bin/python -m alembic upgrade head
cd apps/api && DATABASE_URL=postgresql://portal:portal@localhost:5499/mig \
  .venv/bin/python -m alembic check
docker rm -f mig-check
```

CI（`.github/workflows/ci.yml`）在每次推送时运行七个任务：变更检测、后端（Lint + 从零迁移 + 一致性 + 完整套件）、OpenAPI 契约、前端（类型、Lint、i18n、构建、五语言 + RTL）、生产镜像与编排、安全公告扫描，以及隔离的浏览器套件。`release.yml` 在 `v*` 标签上构建并发布不可变镜像与发布清单；它不执行部署。

## 13. 文档存储与恶意软件扫描

* 元数据存放在 PostgreSQL（`documents` 表），文件字节存放在所配置的存储中。
* `STORAGE_BACKEND=local` 写入 `STORAGE_LOCAL_ROOT`（生产编排中是一个 Docker 卷）；`STORAGE_BACKEND=s3` 指向任意兼容 S3 的存储桶。
* 上传在入库前会校验内容类型与大小。
* **每次上传都会被扫描。** 当 `MALWARE_SCANNER=clamav` 时，API 会把文件流式发送给 clamd。若扫描器不可达，上传会被**拒绝**——未扫描的文档永不入库。`dev-clean` 是开发/测试用桩件，会把所有文件报告为干净；它绝不可用于机构环境。
* 被拒绝的上传不会留下文档行，也不会留下存储对象。被判定为恶意的上传会记入审计并以 `MALWARE_DETECTED` 拒绝。
* 下载按文档与角色授权；学生只能看到自己的文档。替换需要填写理由，审核决定会被记录。

配置与完整扫描理由见 [`docs/deployment-v3.md`](docs/deployment-v3.zh.md) §5 与 [`docs/v3-phase-10-stabilization-and-release-hardening-report.md`](docs/v3-phase-10-stabilization-and-release-hardening-report.md) §F。

## 14. 备份与恢复

两个脚本都作用于已部署的（生产形态）栈，并且始终把备份写到数据库卷之外。

```bash
# 备份：数据库导出 + 文档存储 + SHA-256 清单
COMPOSE_PROJECT=sycumain-v3-prod COMPOSE_FILE=docker-compose.prod.yml \
  COMPOSE_ENV_FILE=.env.production ./scripts/backup.sh

# 通过恢复到临时数据库来验证备份（默认，安全）
COMPOSE_PROJECT=sycumain-v3-prod COMPOSE_FILE=docker-compose.prod.yml \
  COMPOSE_ENV_FILE=.env.production ./scripts/restore.sh latest
```

在你依赖某份备份之前，`restore.sh latest` 会先证明三件事：schema 可以恢复、记录的行数保持不变、每份文档的字节都存在且校验和一致。

替换线上的数据被刻意设计成更难：

```bash
./scripts/restore.sh latest --live --with-storage   # 会提示输入数据库名
```

不输入数据库名就无法触及线上数据。恢复顺序、schema 版本前置条件以及回滚不得跨越的边界记录在 [`docs/deployment-v3.md`](docs/deployment-v3.zh.md) §8。

## 15. 运行期安全防护

* **来源守卫**——每个非安全请求都会对照配置的可信来源校验；跨站请求以 `CSRF_ORIGIN_REJECTED` 拒绝。
* **会话安全**——`HttpOnly` 会话 Cookie、服务端会话记录、其他会话的吊销，以及账号停用与密码重置时的吊销。
* **强制修改密码**——被创建或被重置的账号在修改密码之前无法使用门户。
* **审计不可篡改**——`audit_logs` 只允许追加：`UPDATE`/`DELETE`/`TRUNCATE` 会被数据库触发器拒绝（已在运行中的数据库上验证），非属主角色会被收回写权限。受支持的操作会记录变更前后的值。
* **出入境数据溯源**——官方值只能通过授权更新或已批准的变更申请修改；学生无法直接写入。
* **迁移守卫**——拒绝参考 V1 数据库与系统数据库；生产环境要求 `MIGRATION_CONFIRM`；生产环境绝不在容器启动时执行迁移。
* **上传失败即拒绝**——没有扫描器就不接受上传。
* **限流**——登录、激活与密码重置接口按 IP 与按账号限流，返回的通用响应不会泄露账号是否存在。
* **仓库中不含密钥**——提交环境变量文件会导致 CI 失败；web 镜像构建时不包含 `.env` 或 `.git`。

## 16. 已知局限与待办事项

1. **尚未迁移任何机构数据。** 门户仅在合成数据上运行过。迁移预演是业主的下一步，已单独记录。
2. **尚未进行生产部署。** TLS、DNS、主机加固、机构存储上的备份与监控均未在真实环境中演练。
3. **生产环境的恶意软件扫描需要真实的 clamd。** 本地运行使用 `dev-clean` 桩件或本地 ClamAV 实例；上线前必须配置并测试机构 clamd 端点。
4. **密码重置投递尚未接入邮件服务商。** `PASSWORD_RESET_DELIVERY` 默认为 `disabled`；目前受支持的路径是管理员协助重置与激活链接。
5. **前端仍有六条依赖安全公告**（3 条高、3 条中，无严重），全部为 Next.js/Tailwind 下的传递依赖。CI 仅在严重级别阻断。协同升级 Next.js 是解决办法。
6. **后端依赖审计目前仅为提示性质**，因为 `pyproject.toml` 使用下限区间且没有锁文件。
7. **`main` 未配置分支保护**，因此 CI 结果并未作为合并的强制要求。
8. **`alembic upgrade head --sql`（离线模式）** 在较早的版本上已损坏；在线迁移不受影响，CI 与部署使用的正是在线迁移。
9. **住宿分配接收账号 ID**，而大多数其他接口接收学生档案 ID。界面已处理这一点；API 调用方必须知悉。
10. **预发环境不是独立编排。** 预发环境是生产编排的第二次部署，拥有自己的 project 名称、环境变量文件与数据库——见 [§17](#17-开发预发与生产)。
11. **无障碍是实用的 WCAG 2.2 AA 审计**，并非合规认证。键盘路径、焦点顺序、可访问名称、对比度抽样、RTL 与 200 % 文字缩放均有测试覆盖。

## 17. 开发、预发与生产

| | 开发 | 预发 / 预演 | 生产 |
|---|---|---|---|
| 编排 | `docker-compose.yml` | `docker-compose.prod.yml` | `docker-compose.prod.yml` |
| 源码 | 绑定挂载，热重载 | 烘焙镜像 | 烘焙镜像 |
| 数据库 | 5435 上的容器 | 预发主机上的专用数据库 | 专用数据库，受限的应用角色 |
| 种子数据 | 启动时写入合成演示数据 | 合成数据或预演的副本 | **无** |
| 迁移 | 容器启动时 | 显式 `make prod-migrate` | 显式执行，且在已验证的备份之后 |
| TLS | 无 | 本地 CA 或真实证书 | 通过 ACME 获取的真实证书 |
| API 暴露 | 发布在 8001 | 仅内网 | 仅内网，位于 Caddy 之后 |
| `MIGRATION_CONFIRM` | 不需要 | 需要 | 需要 |
| 用途 | 功能开发 | 预演与验收 | 机构运营 |

预发部署*就是使用不同取值的生产编排*：独立的 project 名称、`.env.production` 文件与数据库，运行在非生产主机上。仓库中没有任何东西能把开发栈变成生产栈，也没有任何生产路径会写入演示数据。

---

## 文档地图

下方链接指向中文译本；英文原文位于 `docs/<同名>.md`。完整清单与逐文档翻译状态见 [`docs/README.zh.md`](docs/README.zh.md)。

| 文档 | 内容 |
|---|---|
| [`docs/v3-full-system-functionality-and-usability-verification.md`](docs/v3-full-system-functionality-and-usability-verification.zh.md) | 本阶段的验证：覆盖了什么、通过了什么、修了什么，以及就绪结论 |
| [`docs/deployment-v3.md`](docs/deployment-v3.zh.md) | 拓扑、发布流程、密钥、上传、备份/恢复、回滚 |
| [`docs/data-migration.md`](docs/data-migration.zh.md) | 历史数据迁移与招生迁移控制台 |
| [`docs/v3-ci-cd-setup-and-release-workflow.md`](docs/v3-ci-cd-setup-and-release-workflow.md) | CI 任务、发布产物、为何暂缓 CD |
| [`docs/v3-ci-completion-report.md`](docs/v3-ci-completion-report.md) | 逐任务的 CI 验证证据 |
| [`docs/v3-phase-10-stabilization-and-release-hardening-report.md`](docs/v3-phase-10-stabilization-and-release-hardening-report.md) | 审计完整性、性能、迁移安全、扫描 |
| [`docs/scu-timetable-implementation-plan.md`](docs/scu-timetable-implementation-plan.md) | 课表模型与核对 |
| [`docs/scu-academic-admission-architecture.md`](docs/scu-academic-admission-architecture.md) | 招生事件、培养方案归属与核验 |
| [`docs/production-readiness-certification-v3.md`](docs/production-readiness-certification-v3.zh.md) | 性能、安全与无障碍认证（CI 前阶段） |
| [`docs/functional-certification-v3.md`](docs/functional-certification-v3.zh.md) | 模块与角色认证（阶段 6） |
| [`docs/roadmap.md`](docs/roadmap.zh.md) | 剩余的开发路线图 |
