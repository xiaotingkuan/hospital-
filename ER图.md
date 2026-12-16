# 多院区门诊挂号系统概念 E–R 图

![多院区门诊挂号系统概念 E–R 图（Chen 表示法）](概念ER图.png)

## 联系和参与次数

图上的 `(min,max)` 标在各自实体一侧，表示该实体的每个实例参与这条联系的最少与最多次数。

| 联系 | 一侧 | 另一侧 |
| --- | --- | --- |
| 院区设有科室 | 一个院区可有零到多个科室 | 一个科室归属一个院区 |
| 用户账号归属院区 | 一个账号归属零或一个院区 | 一个院区可分配零到多个职工账号 |
| 科室下设医生档案 | 一个科室可有零到多个医生档案 | 一个医生档案归属一个同院区科室 |
| 用户账号对应医生档案 | 一个账号可对应零或一个医生档案 | 一个医生档案对应一个同院区医生账号 |
| 医生档案安排出诊 | 一个医生可有零到多个排班 | 一个排班对应一名同院区医生 |
| 用户账号提交患者预约 | 一个患者账号可提交零到多张挂号单 | 一张挂号单由一个患者账号提交 |
| 挂号单对应排班 | 一张挂号单对应一个同院区排班 | 一个排班可有零到多张挂号单 |

用户账号统一存放。医生和院区管理员账号各归属一个院区，患者和总管理员账号的院区编号为空。医生账号开通后可以暂时没有医生档案。患者可以在两个院区分别挂号，挂号单的院区来自就诊排班。

## 关系模式

同一行的多个主键字段共同组成复合主键。图上的联系在关系模式中落实为引用字段。

| 关系及全部属性 | 主键 | 物理外键 | 逻辑引用 |
| --- | --- | --- | --- |
| `campus(campus_id, name, address)` | `(campus_id)` | — | — |
| `user_account(user_id, username, password_hash, display_name, role, campus_id, active)` | `(user_id)` | — | `campus_id → campus.campus_id`，医生和院区管理员必填，患者和总管理员为空 |
| `department(campus_id, department_id, name)` | `(campus_id, department_id)` | — | `campus_id → campus.campus_id` |
| `doctor(campus_id, doctor_id, department_id, user_id, name, title)` | `(campus_id, doctor_id)` | `(campus_id, department_id) → department(campus_id, department_id)` | `user_id → user_account.user_id`，由 API 校验账号角色、启用状态和院区 |
| `schedule(campus_id, schedule_id, doctor_id, starts_at, ends_at, state, capacity, remaining)` | `(campus_id, schedule_id)` | `(campus_id, doctor_id) → doctor(campus_id, doctor_id)` | — |
| `appointment(campus_id, appointment_id, schedule_id, patient_id, status, dedup_key, created_at, cancelled_at)` | `(campus_id, appointment_id)` | `(campus_id, schedule_id) → schedule(campus_id, schedule_id)` | `patient_id → user_account.user_id`，由 API 从已登录的患者账号取得 |

## 与数据库实现的对应关系

- 科室、医生档案、排班和挂号单使用 `campus_id` 与各自编号组成复合主键。实体图保留这些字段，便于对照分库设计。
- 医生的科室引用 `department_id`、排班的医生引用 `doctor_id`、挂号单的排班引用 `schedule_id` 由图中联系表达。三个物理外键都包含 `campus_id`。
- 院区归属通过固定院区编号、账号约束、分片规则和接口校验实现。医生和挂号单对统一账号的引用由后端校验。
- 登录名全局唯一。同院区科室名称唯一，医生档案的 `(campus_id, user_id)` 唯一。挂号单使用 `(campus_id, schedule_id, patient_id, dedup_key)` 唯一约束，退号保留历史并允许重新挂号。
- 院区表是广播表，统一账号集中在中心院区库。四张业务表按 `campus_id` 分布到四个独立 MySQL 实例。

建表 SQL 见 [院区及业务表](sql/shared.sql) 和 [统一账号表](sql/central.sql)。分库规则见 [Proxy 配置模板](proxy/database-hospital.yaml.in)。
