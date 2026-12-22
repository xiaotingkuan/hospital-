# 四院区门诊挂号系统 V2

本地用 Docker Compose 启动四个独立的 MySQL 8.4 实例、ShardingSphere-Proxy 5.5.2 和 Flask API。API 通过 Proxy 连接逻辑库 `hospital`。按 `campus_id - 1` 路由到 `ds_0` 至 `ds_3`，依次为中心、东、北、南院区，物理库依次为 `hospital_central`、`hospital_east`、`hospital_campus3`、`hospital_campus4`。统一账号只存中心院区库，四个库保存同一份院区字典。

## 启动

在 Docker Desktop 引擎启动后，进入此目录并运行以下命令。

```powershell
.\start.ps1
Invoke-RestMethod http://127.0.0.1:28000/health
```

初始化只在空数据卷执行，停止容器后数据仍会保留。脚本会生成本地 `.env` 和 Proxy 配置，并开通演示账号。演示账号的密码为 `.env` 中的 `DEMO_PASSWORD`。API 和 Proxy 的宿主端口分别为 `28000` 和 `23307`，均绑定回环地址。

本地启动成功后，浏览器打开 [澄州市安和医院门诊挂号系统](http://127.0.0.1:28000/)。首页提供 [患者端](http://127.0.0.1:28000/patient)、[医生端](http://127.0.0.1:28000/doctor)、[管理员端](http://127.0.0.1:28000/admin) 三个入口。患者可自助注册，医生和管理员使用下方演示账号登录。医院名称、地址及初始人员均为课程演示用虚构信息。

分布式部署时，网页由服务器的 API 容器提供。接入端的 SSH 连接可同时转发本地网页端口 `28000` 到服务器 Docker 网络的 `api:8000`，通过同一浏览器地址访问真实的分布式后端。

总管理员的“全院医生管理”支持设置医生主执业院区、增加跨院区出诊、办理调动和统一修改姓名及职称。`user_account.campus_id` 保存医生主执业院区，`doctor` 表按出诊院区分片，同一账号可拥有多个院区档案；`doctor.active` 标识是否仍在该院区出诊。调动保留原院区历史档案并结束其尚未开始的放号，存在未完成挂号时禁止调动。医生端按本人账号查询各院区排班。

ShardingSphere 启用 Atomikos XA 事务。统一修改医生档案、跨院区调动和跨院区排班冲突检查依赖同一事务，跨节点操作失败时统一回滚。各节点 MySQL 的 `hospital` 用户具有 XA 恢复权限，Proxy 的 `logs` 使用持久化卷。已有数据库节点可在升级服务前通过 `docker exec -i <MySQL容器名> sh < sql/upgrade-doctor.sh` 执行可重复的医生表升级。

| 角色 | 演示账号 |
| --- | --- |
| 院区管理员 | `admin_central`、`admin_east`、`admin_north`、`admin_south` |
| 医生 | `doctor_central`、`doctor_east`、`doctor_north`、`doctor_south` |
| 总管理员 | `admin_all` |
| 患者 | 通过 `POST /auth/register` 创建 |

## API

带身份的接口使用登录返回的 `Authorization: Bearer <token>`。创建排班时提交带时区的 ISO 8601 时间，例如 `2030-01-01T09:00:00+08:00`，服务器按 UTC 存储。

| 操作 | 请求 | JSON 字段 |
| --- | --- | --- |
| 注册患者 | `POST /auth/register` | `username`、`password`、`display_name` |
| 登录 | `POST /auth/login` | `username`、`password` |
| 查院区、科室、在售排班 | `GET /campuses`、`GET /campuses/{campus_id}/departments`、`GET /campuses/{campus_id}/schedules` | 支持组合查询 `department_id` 和 `date=YYYY-MM-DD`，日期按院区当地时间 UTC+08:00 |
| 开通职工账号 | `POST /admin/accounts` | 注册字段及 `campus_id`、`role`，角色为 `doctor` 或 `campus_admin` |
| 全院医生名录 | `GET /admin/all-doctors` | 总管理员查看各医生所属院区及档案 |
| 统一维护医生资料 | `PATCH /admin/all-doctors/{user_id}/profile` | `name`、`title`，XA 更新全部相关院区 |
| 增加出诊或办理调动 | `POST /admin/all-doctors/{user_id}/assignments` | `campus_id`、`department_id`，调动时增加 `source_campus_id` |
| 新建科室、医生档案 | `POST /admin/departments`、`POST /admin/doctors` | 科室填 `name`，医生填 `user_id`、`department_id`、`title` |
| 修改科室、医生档案 | `PATCH /admin/departments/{department_id}`、`PATCH /admin/doctors/{doctor_id}` | 科室填 `name`。医生可修改 `name`、`title`、`department_id` 中的任意字段 |
| 查看本院区医生、排班、挂号 | `GET /admin/doctors`、`GET /admin/schedules`、`GET /admin/appointments` | |
| 创建并发布排班 | `POST /admin/schedules`，再 `PATCH /admin/schedules/{schedule_id}` | 创建填 `doctor_id`、`starts_at`、`ends_at`、`capacity`，发布填 `state: "open"`，停止放号填 `state: "closed"` |
| 调整排班和号源 | `PATCH /admin/schedules/{schedule_id}` | 草稿可以改 `starts_at`、`ends_at` 和 `capacity`，已发布且未开诊可以改 `capacity`，总号源至少等于已占用号源 |
| 挂号、查个人记录 | `POST /patient/appointments`、`GET /patient/appointments` | 挂号填 `campus_id`、`schedule_id` |
| 退号 | `POST /patient/appointments/{campus_id}/{appointment_id}/cancel` | |
| 查本人排班、患者名单 | `GET /doctor/schedules`、`GET /doctor/schedules/{schedule_id}/appointments` | 患者名单可指定查询参数 `campus_id` |
| 开始接诊、完成接诊 | `PATCH /doctor/appointments/{appointment_id}` | `status: "visiting"` 或 `status: "completed"` |
| 查四院区挂号汇总 | `GET /admin/statistics` | |

## 验收

在当前目录运行：

```powershell
.\verify.ps1
```

脚本创建模拟患者和排班，校验四院区统一挂号历史及汇总、四个分片各自的并发抢号与重复预约回滚、权限隔离、退号和接诊。上一版的排班、日期和档案维护用例也会重跑。最后直连四个 MySQL 核对挂号单归属、院区字典和统一账号表位置。

两机联调时，主开发电脑保留院区 1、3，第二台电脑接收院区 2、4。联调通过后，主电脑保留的两个 MySQL 实例随 API、Proxy 一起部署到租用服务器。第二台电脑使用 MD2 和接收包进行准备。
