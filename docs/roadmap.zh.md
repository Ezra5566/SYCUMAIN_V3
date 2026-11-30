# 三周实施路线图

[English](roadmap.md) | **简体中文**

## 阶段 0 — 冻结范围 ✅

## 阶段 1 — 基础 ✅ 已完成

## 阶段 2 — 身份与授权 ✅ 已完成

## 阶段 3 — 学生核心 ✅ 已完成

构建内容：
- [x] 带状态枚举（ACTIVE、INACTIVE、GRADUATED、WITHDRAWN、SUSPENDED）的学生模型
- [x] 学生 CRUD API（列表、创建、获取、更新、归档）
- [x] 分页、搜索与按状态筛选
- [x] 学生自助更新（受限字段）
- [x] 授权强制（ADMIN/MANAGEMENT/TEACHER/STUDENT）
- [x] 带搜索与筛选的学生名录界面
- [x] 带后续模块标签页的学生档案界面
- [x] 完整的测试套件（新增 24 个测试）
- [x] 阶段 1+2 的全部测试仍然通过（共 68 个）
- [x] Ruff Lint 通过
- [x] TypeScript 类型检查通过
- [x] Next.js 生产构建通过
- [x] Pytest 通过

### 阶段 3 架构

**学生模型：**
```
Student
├── id (UUID)
├── user_id (FK → users, unique)
├── student_id (unique index)
├── first_name, last_name, preferred_name
├── date_of_birth, gender, nationality
├── phone, emergency_contact_name, emergency_contact_phone
├── status (ACTIVE/INACTIVE/GRADUATED/WITHDRAWN/SUSPENDED)
├── created_at, updated_at
└── user relationship
```

**API 端点：**
- GET /api/v1/students/ — 列出学生（分页、可搜索）
- POST /api/v1/students/ — 创建学生
- GET /api/v1/students/{id} — 获取学生档案
- PATCH /api/v1/students/{id} — 更新学生（管理员/管理层）
- PATCH /api/v1/students/{id}/self — 自助更新（仅学生）
- POST /api/v1/students/{id}/archive — 归档学生
- PATCH /api/v1/students/{id}/status — 更新状态

**授权矩阵：**
| 操作 | ADMIN | MANAGEMENT | TEACHER | STUDENT |
|-----------|-------|------------|---------|---------|
| 列出学生 | ✅ | ✅ | ❌ | ❌ |
| 创建学生 | ✅ | ✅ | ❌ | ❌ |
| 查看任意学生 | ✅ | ✅ | ❌ | ❌ |
| 查看本人学生档案 | ✅ | ✅ | ❌ | ✅ |
| 编辑学生 | ✅ | ✅ | ❌ | ❌ |
| 自助更新 | ❌ | ❌ | ❌ | ✅ |
| 归档学生 | ✅ | ✅ | ❌ | ❌ |

**前端路由：**
- /app — 仪表盘，含学生名录入口
- /app/students — 带搜索/筛选的学生名录
- /app/students/[id] — 带标签页的学生档案

**数据库迁移：**
- cfe639bbeb30 — 扩展学生模型，加入状态与额外字段

退出条件：
管理层能够创建并找到一份完整的学生记录。
**状态：✅ 已达成**

## 阶段 4 — 住宿

先构建数据模型：
- 楼栋
- 楼层
- 房间
- 床位
- 分配

然后：
- 可视化的楼层/楼栋界面
- 入住状态
- 房间抽屉面板
- 学生交叉链接
- 分配/调动

退出条件：
房间 → 学生与 学生 → 房间 始终一致。

## 阶段 5 — 出入境

构建：
- 签证
- 居留许可
- 到期计算
- 仪表盘
- 变更申请
- 审批流程
- 通知
- 审计历史

退出条件：
管理层可以查看所有学生的出入境状态，且学生不能直接覆盖官方记录。

## 阶段 6 — 教学

构建：
- 专业方向
- 专业
- 课程
- 教学班
- 选课
- 教师
- 教室
- 学年学期
- 课表

退出条件：
管理层只需编辑一次课表，正确的学生/教师视图就会自动更新。

## 阶段 7 — 平台

构建：
- 公告
- 支持工单
- 通知
- 文档处理
- 基础报表

## 阶段 8 — 加固

构建/测试：
- 审计日志
- 授权测试
- Playwright 关键流程
- 错误状态
- 加载状态
- 无障碍
- 备份校验
- 监控
- 生产部署

## MVP 退出标准

在满足以下条件之前，门户不算"可供生产使用"：
- 关键工作流可端到端运行
- 授权已测试
- 备份存在且已验证
- 生产密钥已隔离
- 监控可用
- 迁移受控
- 错误被妥善处理
- 预发环境已测试
- 冒烟测试通过
