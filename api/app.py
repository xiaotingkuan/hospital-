import os
from datetime import date, datetime, time, timedelta, timezone
from contextlib import contextmanager
from functools import wraps
from uuid import uuid4

import click
import pymysql
from flask import Flask, abort, g, request
from itsdangerous import BadData, URLSafeTimedSerializer
from pymysql.cursors import DictCursor
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash


CAMPUS_TIMEZONE = timezone(timedelta(hours=8))
CAMPUS_IDS = (1, 2, 3, 4)
DEMO_CAMPUSES = (
    (1, "中心院区", "模拟地址一", "澄州市云川区安和路88号", "全科医学科", "林知远", "主任医师"),
    (2, "东院区", "模拟地址二", "澄州市东湖区景明路168号", "内科门诊", "沈亦宁", "主治医师"),
    (3, "北院区", "模拟地址三", "澄州市北辰区松岭路36号", "骨科门诊", "周明川", "副主任医师"),
    (4, "南院区", "模拟地址四", "澄州市南溪区青禾路120号", "儿科门诊", "许文静", "主治医师"),
)
DEMO_ACCOUNTS = (
    (1, "doctor_central", "中心院区演示医生", "林知远", "doctor", 1),
    (2, "doctor_east", "东院区演示医生", "沈亦宁", "doctor", 2),
    (3, "admin_central", "中心院区管理员", "刘晓琳", "campus_admin", 1),
    (4, "admin_east", "东院区管理员", "顾文欣", "campus_admin", 2),
    (5, "admin_all", "总管理员", "赵明德", "super_admin", None),
    (6, "doctor_north", "北院区演示医生", "周明川", "doctor", 3),
    (7, "doctor_south", "南院区演示医生", "许文静", "doctor", 4),
    (8, "admin_north", "北院区管理员", "陈慧敏", "campus_admin", 3),
    (9, "admin_south", "南院区管理员", "何雨晴", "campus_admin", 4),
)


def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    tokens = URLSafeTimedSerializer(os.environ["APP_SECRET"], salt="hospital-api")
    enabled_campuses = tuple(
        int(campus_id)
        for campus_id in os.getenv("ENABLED_CAMPUS_IDS", ",".join(map(str, CAMPUS_IDS))).split(",")
    )
    if not enabled_campuses or not set(enabled_campuses) <= set(CAMPUS_IDS):
        raise ValueError("ENABLED_CAMPUS_IDS must contain campus IDs from 1 to 4.")

    def database():
        if "db" not in g:
            g.db = pymysql.connect(
                host=os.getenv("PROXY_HOST", "proxy"),
                port=int(os.getenv("PROXY_PORT", "3307")),
                user="hospital_api",
                password=os.environ["PROXY_PASSWORD"],
                database="hospital",
                charset="utf8mb4",
                cursorclass=DictCursor,
                autocommit=True,
                connect_timeout=5,
                read_timeout=10,
                write_timeout=10,
            )
        return g.db

    @app.teardown_appcontext
    def close_database(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def execute(sql, *params):
        with database().cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.rowcount

    def rows(sql, *params):
        with database().cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()

    def first(sql, *params):
        with database().cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchone()

    @contextmanager
    def transaction():
        db = database()
        db.begin()
        try:
            yield
            db.commit()
        except Exception:
            db.rollback()
            raise

    def require_row(sql, *params):
        row = first(sql, *params)
        if row is None:
            abort(404, "记录不存在")
        return row

    def input_body():
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400, "请求体必须是 JSON 对象")
        return data

    def patch_body(*allowed):
        data = input_body()
        if not data or data.keys() - set(allowed):
            abort(400, "请提供要修改的字段，且只提交此接口支持的字段")
        return data

    def field(data, key, length, *, minimum=1, strip=True):
        value = data.get(key)
        if isinstance(value, str) and strip:
            value = value.strip()
        if not isinstance(value, str) or not minimum <= len(value) <= length:
            abort(400, f"{key} 长度须为 {minimum} 到 {length}")
        return value

    def utc_date(data, key):
        try:
            timestamp = datetime.fromisoformat(field(data, key, 40))
        except ValueError:
            abort(400, f"{key} 必须是 ISO 8601 日期时间")
        if timestamp.tzinfo is None:
            abort(400, f"{key} 必须包含时区")
        return timestamp.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)

    def campus_number(campus_id):
        if type(campus_id) is not int or campus_id not in CAMPUS_IDS:
            abort(400, "campus_id 须为 1 至 4")
        if campus_id not in enabled_campuses:
            abort(503, "该院区尚未接入当前部署")
        return campus_id

    def authenticate(*roles):
        def decorate(endpoint):
            @wraps(endpoint)
            def view(*args, **kwargs):
                scheme, _, token = request.headers.get("Authorization", "").partition(" ")
                if scheme.lower() != "bearer" or not token:
                    abort(401, "请先登录")
                try:
                    user_id = tokens.loads(token, max_age=12 * 3600)
                except BadData:
                    abort(401, "登录凭据无效或已过期")
                g.user = first(
                    "SELECT user_id, role, campus_id FROM user_account WHERE user_id=%s AND active=1",
                    user_id,
                )
                if g.user is None:
                    abort(401, "账号不可用")
                if g.user["role"] not in roles:
                    abort(403, "该账号没有此操作权限")
                return endpoint(*args, **kwargs)
            return view
        return decorate

    @app.errorhandler(HTTPException)
    def http_error(error):
        return {"error": error.description}, error.code

    @app.errorhandler(pymysql.MySQLError)
    def sql_error(error):
        if isinstance(error, pymysql.err.IntegrityError) and error.args[0] == 1062:
            return {"error": "记录已存在或该预约已提交"}, 409
        app.logger.error("Database error code: %s", error.args[0] if error.args else "unknown")
        return {"error": "数据库操作失败，请稍后重试"}, 503

    def insert_account(user_id, username, password, name, role, campus_id):
        execute(
            """INSERT INTO user_account (user_id, username, password_hash, display_name, role, campus_id)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            user_id, username, generate_password_hash(password), name, role, campus_id,
        )

    def new_account(data, role, campus_id=None):
        user_id = uuid4().hex
        insert_account(
            user_id, field(data, "username", 40),
            field(data, "password", 128, minimum=8, strip=False),
            field(data, "display_name", 80), role, campus_id,
        )
        return {"user_id": user_id}, 201

    @app.cli.command("seed-demo")
    def seed_demo():
        """Create demo accounts for the four campuses."""
        password = os.environ["DEMO_PASSWORD"]
        for index, username, _, name, role, campus_id in DEMO_ACCOUNTS:
            user_id = f"3{index:031d}"
            if first("SELECT user_id FROM user_account WHERE user_id=%s", user_id) is None:
                insert_account(user_id, username, password, name, role, campus_id)
        click.echo("Demo accounts ready.")

    @app.cli.command("refresh-demo-profile")
    def refresh_demo_profile():
        """Replace placeholder demo profiles and add daytime demonstration schedules."""
        for index, username, old_name, name, _, _ in DEMO_ACCOUNTS:
            execute("UPDATE user_account SET display_name=%s WHERE user_id=%s AND username=%s AND display_name=%s",
                    name, f"3{index:031d}", username, old_name)
        if 1 in enabled_campuses:
            for prefix, name in (("Moved", "心血管内科"), ("Renamed", "消化内科")):
                old_department = first("SELECT department_id FROM department WHERE campus_id=1 AND name LIKE %s ORDER BY department_id LIMIT 1",
                                       prefix + " %")
                if old_department and not first("SELECT department_id FROM department WHERE campus_id=1 AND name=%s", name):
                    execute("UPDATE department SET name=%s WHERE campus_id=1 AND department_id=%s",
                            name, old_department["department_id"])
            execute("UPDATE doctor SET name='宋雅文' WHERE campus_id=1 AND name='Edited doctor'")
            execute("UPDATE user_account SET display_name='宋雅文' WHERE role='doctor' AND display_name='Smoke doctor'")
        tomorrow = datetime.now(CAMPUS_TIMEZONE).date() + timedelta(days=1)
        for campus_id, campus, old_address, address, department, doctor, title in DEMO_CAMPUSES:
            execute("UPDATE campus SET address=%s WHERE campus_id=%s AND address=%s", address, campus_id, old_address)
            if campus_id not in enabled_campuses:
                continue
            department_id = f"1{campus_id:031d}"
            doctor_id = f"2{campus_id:031d}"
            execute("UPDATE department SET name=%s WHERE campus_id=%s AND department_id=%s AND name='全科'",
                    department, campus_id, department_id)
            execute("UPDATE doctor SET name=%s, title=%s WHERE campus_id=%s AND doctor_id=%s AND name=%s",
                    doctor, title, campus_id, doctor_id, campus + "演示医生")
            starts_at = datetime.combine(tomorrow, time(9), CAMPUS_TIMEZONE).astimezone(timezone.utc).replace(tzinfo=None)
            ends_at = starts_at + timedelta(hours=2)
            db = database()
            db.begin()
            try:
                lock_doctor(campus_id, doctor_id)
                overlapping = first("""SELECT schedule_id FROM schedule WHERE campus_id=%s AND doctor_id=%s
                                       AND starts_at<%s AND ends_at>%s LIMIT 1 FOR UPDATE""",
                                    campus_id, doctor_id, ends_at, starts_at)
                if overlapping is None:
                    execute("""INSERT INTO schedule (campus_id, schedule_id, doctor_id, starts_at, ends_at, state, capacity, remaining)
                               VALUES (%s,%s,%s,%s,%s,'open',20,20)""",
                            campus_id, uuid4().hex, doctor_id, starts_at, ends_at)
                db.commit()
            except Exception:
                db.rollback()
                raise
        click.echo("Hospital demo profiles and schedules ready.")

    @app.get("/health")
    def health():
        first("SELECT user_id FROM user_account LIMIT 1")
        for campus_id in enabled_campuses:
            first("SELECT department_id FROM department WHERE campus_id=%s LIMIT 1", campus_id)
        return {"status": "ok"}

    @app.get("/")
    @app.get("/patient")
    @app.get("/doctor")
    @app.get("/admin")
    def home():
        return app.send_static_file("index.html")

    @app.post("/auth/register")
    def register():
        return new_account(input_body(), "patient")

    @app.post("/auth/login")
    def login():
        data = input_body()
        user = first(
            """SELECT user_id, password_hash, display_name, role, campus_id
               FROM user_account WHERE username=%s AND active=1""",
            field(data, "username", 40),
        )
        password = field(data, "password", 128, strip=False)
        if user is None or not check_password_hash(user.pop("password_hash"), password):
            abort(401, "用户名或密码不正确")
        return {"token": tokens.dumps(user["user_id"]), "user": user}

    @app.get("/campuses")
    def campuses():
        items = rows("SELECT campus_id, name, address FROM campus ORDER BY campus_id")
        return {"items": [item for item in items if item["campus_id"] in enabled_campuses]}

    @app.get("/campuses/<int:campus_id>/departments")
    def departments(campus_id):
        return {"items": rows(
            "SELECT department_id, name FROM department WHERE campus_id=%s ORDER BY name",
            campus_number(campus_id),
        )}

    @app.get("/campuses/<int:campus_id>/schedules")
    def public_schedules(campus_id):
        department_id = request.args.get("department_id", "")
        selected_date = request.args.get("date")
        date_condition = ""
        dates = ()
        if selected_date is not None:
            try:
                day = date.fromisoformat(selected_date)
                if day.isoformat() != selected_date:
                    raise ValueError
                midnight = datetime.combine(day, time.min, CAMPUS_TIMEZONE)
                dates = tuple(
                    value.astimezone(timezone.utc).replace(tzinfo=None)
                    for value in (midnight, midnight + timedelta(days=1))
                )
            except (ValueError, OverflowError):
                abort(400, "date 须为 YYYY-MM-DD 格式的有效日期")
            date_condition = "AND s.starts_at >= %s AND s.starts_at < %s"
        return {"items": rows(
            f"""SELECT s.campus_id, s.schedule_id, s.doctor_id, d.name AS doctor_name,
                      d.department_id, s.starts_at, s.ends_at, s.remaining
               FROM schedule s JOIN doctor d
                 ON d.campus_id=s.campus_id AND d.doctor_id=s.doctor_id
               WHERE s.campus_id=%s AND d.active=1 AND s.state='open' AND s.starts_at>UTC_TIMESTAMP()
                 AND (%s='' OR d.department_id=%s)
                 {date_condition}
               ORDER BY s.starts_at, s.schedule_id""",
            campus_number(campus_id), department_id, department_id, *dates,
        )}

    @app.post("/admin/accounts")
    @authenticate("super_admin")
    def create_staff():
        data = input_body()
        role = data.get("role")
        if role not in ("doctor", "campus_admin"):
            abort(400, "仅可开通医生或院区管理员账号")
        return new_account(data, role, campus_number(data.get("campus_id")))

    @app.get("/admin/statistics")
    @authenticate("super_admin")
    def statistics():
        period = request.args.get("period", "all")
        today = datetime.now(CAMPUS_TIMEZONE).date()
        if period == "all":
            counts = rows("SELECT campus_id, status, COUNT(*) AS total FROM appointment GROUP BY campus_id, status")
            return {"items": counts, "period": period}
        if period not in ("today", "last7"):
            abort(400, "统计范围须为今日、近7天或全部")
        first_day = today if period == "today" else today - timedelta(days=6)
        start = datetime.combine(first_day, time.min, CAMPUS_TIMEZONE).astimezone(timezone.utc).replace(tzinfo=None)
        end = datetime.combine(today + timedelta(days=1), time.min, CAMPUS_TIMEZONE).astimezone(timezone.utc).replace(tzinfo=None)
        counts = rows("""SELECT campus_id, status, COUNT(*) AS total FROM appointment
                         WHERE created_at>=%s AND created_at<%s GROUP BY campus_id, status""", start, end)
        return {"items": counts, "period": period, "date_from": first_day.isoformat(), "date_to": today.isoformat()}

    def doctor_assignments(user_id, active_only=False):
        return rows(
            "SELECT campus_id, doctor_id, department_id, name, title, active FROM doctor WHERE user_id=%s"
            + (" AND active=1" if active_only else "") + " ORDER BY campus_id",
            user_id,
        )

    def lock_doctor_account(user_id):
        return require_row(
            "SELECT user_id, campus_id, display_name FROM user_account WHERE user_id=%s AND role='doctor' AND active=1 FOR UPDATE",
            user_id,
        )

    def require_all_campuses():
        if set(enabled_campuses) != set(CAMPUS_IDS):
            abort(503, "请先接入全部院区，再进行跨院区医生管理")

    @app.get("/admin/all-doctors")
    @authenticate("super_admin")
    def all_doctors():
        accounts = rows("SELECT user_id, username, display_name, campus_id FROM user_account WHERE role='doctor' AND active=1 ORDER BY display_name")
        return {"items": [{**account, "assignments": doctor_assignments(account["user_id"])} for account in accounts]}

    @app.patch("/admin/all-doctors/<user_id>/profile")
    @authenticate("super_admin")
    def change_doctor_profile(user_id):
        require_all_campuses()
        data = patch_body("name", "title")
        changes = {key: field(data, key, limit) for key, limit in (("name", 80), ("title", 50)) if key in data}
        with transaction():
            lock_doctor_account(user_id)
            assignments = doctor_assignments(user_id)
            if not assignments:
                abort(404, "该医生尚未建立档案")
            columns = ", ".join(f"{key}=%s" for key in changes)
            for assignment in assignments:
                execute(f"UPDATE doctor SET {columns} WHERE campus_id=%s AND doctor_id=%s",
                        *changes.values(), assignment["campus_id"], assignment["doctor_id"])
            if "name" in changes:
                execute("UPDATE user_account SET display_name=%s WHERE user_id=%s", changes["name"], user_id)
        return {**changes, "updated_campuses": [item["campus_id"] for item in assignments]}

    @app.post("/admin/all-doctors/<user_id>/assignments")
    @authenticate("super_admin")
    def assign_doctor(user_id):
        require_all_campuses()
        data = input_body()
        campus_id = campus_number(data.get("campus_id"))
        department_id = field(data, "department_id", 32)
        source = data.get("source_campus_id")
        if source is not None:
            source = campus_number(source)
            if source == campus_id:
                abort(400, "调出和调入院区必须不同")
        with transaction():
            account = lock_doctor_account(user_id)
            assignments = doctor_assignments(user_id)
            active = {item["campus_id"]: item for item in assignments if item["active"]}
            if not active:
                abort(409, "请先由所属院区建立医生档案")
            if source is not None and source not in active:
                abort(404, "医生当前未在调出院区出诊")
            if campus_id in active and source is None:
                abort(409, "医生已在目标院区出诊")
            require_row("SELECT department_id FROM department WHERE campus_id=%s AND department_id=%s",
                        campus_id, department_id)
            profile = active.get(account["campus_id"], next(iter(active.values())))
            target = next((item for item in assignments if item["campus_id"] == campus_id), None)
            if target is None:
                execute("""INSERT INTO doctor (campus_id, doctor_id, department_id, user_id, name, title)
                           VALUES (%s,%s,%s,%s,%s,%s)""",
                        campus_id, uuid4().hex, department_id, user_id, profile["name"], profile["title"])
            else:
                execute("UPDATE doctor SET active=1, department_id=%s, name=%s, title=%s WHERE campus_id=%s AND doctor_id=%s",
                        department_id, profile["name"], profile["title"], campus_id, target["doctor_id"])
            if source is not None:
                source_doctor = active[source]["doctor_id"]
                execute("""UPDATE schedule SET state='closed' WHERE campus_id=%s AND doctor_id=%s
                           AND starts_at>UTC_TIMESTAMP() AND state IN ('draft','open')""", source, source_doctor)
                if first("""SELECT a.appointment_id FROM appointment a JOIN schedule s
                            ON a.campus_id=s.campus_id AND a.schedule_id=s.schedule_id
                            WHERE a.campus_id=%s AND s.doctor_id=%s AND a.status IN ('booked','visiting') LIMIT 1 FOR UPDATE""",
                         source, source_doctor):
                    abort(409, "调出院区仍有未完成挂号，请先处理后调动")
                execute("UPDATE doctor SET active=0 WHERE campus_id=%s AND doctor_id=%s", source, source_doctor)
                if account["campus_id"] == source:
                    execute("UPDATE user_account SET campus_id=%s WHERE user_id=%s", campus_id, user_id)
        return {"campus_id": campus_id, "source_campus_id": source}, 201

    @app.post("/admin/departments")
    @authenticate("campus_admin")
    def create_department():
        department_id = uuid4().hex
        execute(
            "INSERT INTO department (campus_id, department_id, name) VALUES (%s,%s,%s)",
            g.user["campus_id"], department_id, field(input_body(), "name", 80),
        )
        return {"department_id": department_id}, 201

    @app.patch("/admin/departments/<department_id>")
    @authenticate("campus_admin")
    def edit_department(department_id):
        campus_id = g.user["campus_id"]
        name = field(patch_body("name"), "name", 80)
        require_row(
            "SELECT department_id FROM department WHERE campus_id=%s AND department_id=%s",
            campus_id, department_id,
        )
        execute(
            "UPDATE department SET name=%s WHERE campus_id=%s AND department_id=%s",
            name, campus_id, department_id,
        )
        return {"department_id": department_id, "name": name}

    @app.post("/admin/doctors")
    @authenticate("campus_admin")
    def create_doctor():
        data = input_body()
        campus_id = g.user["campus_id"]
        doctor_id = uuid4().hex
        user_id = field(data, "user_id", 32)
        department_id = field(data, "department_id", 32)
        require_row(
            "SELECT department_id FROM department WHERE campus_id=%s AND department_id=%s",
            campus_id, department_id,
        )
        with transaction():
            user = lock_doctor_account(user_id)
            if user["campus_id"] != campus_id:
                abort(404, "本院区医生账号不存在")
            if doctor_assignments(user_id):
                abort(409, "医生已有档案，请由总管理员管理跨院区出诊")
            execute("""INSERT INTO doctor (campus_id, doctor_id, department_id, user_id, name, title)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    campus_id, doctor_id, department_id, user_id, user["display_name"], field(data, "title", 50))
        return {"doctor_id": doctor_id}, 201

    @app.patch("/admin/doctors/<doctor_id>")
    @authenticate("campus_admin")
    def edit_doctor(doctor_id):
        campus_id = g.user["campus_id"]
        data = patch_body("department_id", "name", "title")
        original = require_row(
            "SELECT user_id, name, title FROM doctor WHERE campus_id=%s AND doctor_id=%s AND active=1",
            campus_id, doctor_id,
        )
        lengths = {"department_id": 32, "name": 80, "title": 50}
        user_id = original["user_id"]
        changes = {key: field(data, key, limit) for key, limit in lengths.items() if key in data}
        if "department_id" in changes:
            require_row(
                "SELECT department_id FROM department WHERE campus_id=%s AND department_id=%s",
                campus_id, changes["department_id"],
            )
        with transaction():
            lock_doctor_account(user_id)
            original = require_row("SELECT name, title FROM doctor WHERE campus_id=%s AND doctor_id=%s AND active=1 FOR UPDATE",
                                   campus_id, doctor_id)
            if any(key in changes and changes[key] != original[key] for key in ("name", "title")):
                if len(doctor_assignments(user_id)) > 1:
                    abort(409, "跨院区医生的姓名和职称由总管理员统一维护")
            columns = ", ".join(f"{key}=%s" for key in changes)
            execute(f"UPDATE doctor SET {columns} WHERE campus_id=%s AND doctor_id=%s",
                    *changes.values(), campus_id, doctor_id)
        return {"doctor_id": doctor_id, **changes}

    @app.get("/admin/doctors")
    @authenticate("campus_admin")
    def admin_doctors():
        return {"items": rows(
            "SELECT doctor_id, department_id, name, title, active FROM doctor WHERE campus_id=%s ORDER BY name",
            g.user["campus_id"],
        )}

    @app.get("/admin/schedules")
    @authenticate("campus_admin")
    def admin_schedules():
        return {"items": rows(
            "SELECT * FROM schedule WHERE campus_id=%s ORDER BY starts_at, schedule_id",
            g.user["campus_id"],
        )}

    def validate_schedule_times(starts_at, ends_at):
        if starts_at <= datetime.now(timezone.utc).replace(tzinfo=None) or ends_at <= starts_at:
            abort(400, "排班须从未来开始，且结束时间晚于开诊时间")

    def schedule_capacity(data):
        capacity = data.get("capacity")
        if type(capacity) is not int or not 1 <= capacity <= 1000:
            abort(400, "号源数量须为 1 到 1000 的整数")
        return capacity

    def lock_doctor(campus_id, doctor_id):
        doctor = require_row(
            "SELECT user_id FROM doctor WHERE campus_id=%s AND doctor_id=%s AND active=1",
            campus_id, doctor_id,
        )
        lock_doctor_account(doctor["user_id"])
        require_row("SELECT doctor_id FROM doctor WHERE campus_id=%s AND doctor_id=%s AND active=1 FOR UPDATE", campus_id, doctor_id)
        return doctor["user_id"]

    def check_schedule_overlap(campus_id, doctor_id, starts_at, ends_at, exclude=""):
        doctor = require_row("SELECT user_id FROM doctor WHERE campus_id=%s AND doctor_id=%s", campus_id, doctor_id)
        for assignment in doctor_assignments(doctor["user_id"], active_only=True):
            if first("""SELECT schedule_id FROM schedule
                        WHERE campus_id=%s AND doctor_id=%s AND starts_at<%s AND ends_at>%s
                          AND schedule_id<>%s AND state<>'closed' LIMIT 1 FOR UPDATE""",
                     assignment["campus_id"], assignment["doctor_id"], ends_at, starts_at, exclude):
                abort(409, "医生已在本院区或其他院区安排重叠排班")

    @app.post("/admin/schedules")
    @authenticate("campus_admin")
    def create_schedule():
        data = input_body()
        campus_id = g.user["campus_id"]
        doctor_id = field(data, "doctor_id", 32)
        starts_at = utc_date(data, "starts_at")
        ends_at = utc_date(data, "ends_at")
        validate_schedule_times(starts_at, ends_at)
        capacity = schedule_capacity(data)
        schedule_id = uuid4().hex
        db = database()
        db.begin()
        try:
            lock_doctor(campus_id, doctor_id)
            check_schedule_overlap(campus_id, doctor_id, starts_at, ends_at)
            execute(
                """INSERT INTO schedule (campus_id, schedule_id, doctor_id, starts_at, ends_at, capacity, remaining)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                campus_id, schedule_id, doctor_id, starts_at, ends_at, capacity, capacity,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {"schedule_id": schedule_id}, 201

    def set_schedule_state(schedule_id, state):
        if state not in ("open", "closed"):
            abort(400, "state 须为 open 或 closed")
        changed = execute(
            """UPDATE schedule SET state=%s WHERE campus_id=%s AND schedule_id=%s
               AND ((%s='open' AND state='draft' AND starts_at>UTC_TIMESTAMP())
                    OR (%s='closed' AND state='open'))""",
            state, g.user["campus_id"], schedule_id, state, state,
        )
        if changed != 1:
            abort(409, "当前院区没有可执行该操作的排班")
        return {"state": state}

    @app.patch("/admin/schedules/<schedule_id>")
    @authenticate("campus_admin")
    def edit_schedule(schedule_id):
        data = patch_body("state", "starts_at", "ends_at", "capacity")
        if "state" in data:
            if len(data) != 1:
                abort(400, "请单独提交发布或停号操作")
            return set_schedule_state(schedule_id, data["state"])
        campus_id = g.user["campus_id"]
        change_time = "starts_at" in data or "ends_at" in data
        db = database()
        db.begin()
        try:
            if change_time:
                original = require_row(
                    "SELECT doctor_id FROM schedule WHERE campus_id=%s AND schedule_id=%s",
                    campus_id, schedule_id,
                )
                lock_doctor(campus_id, original["doctor_id"])
            schedule = require_row(
                """SELECT doctor_id, starts_at, ends_at, state, capacity, remaining
                   FROM schedule WHERE campus_id=%s AND schedule_id=%s FOR UPDATE""",
                campus_id, schedule_id,
            )
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if schedule["state"] == "closed" or schedule["starts_at"] <= now:
                abort(409, "已停号或已开诊的排班无法修改")
            starts_at = utc_date(data, "starts_at") if "starts_at" in data else schedule["starts_at"]
            ends_at = utc_date(data, "ends_at") if "ends_at" in data else schedule["ends_at"]
            if change_time:
                if schedule["state"] != "draft":
                    abort(409, "已发布的排班无法修改就诊时间")
                validate_schedule_times(starts_at, ends_at)
                check_schedule_overlap(campus_id, schedule["doctor_id"], starts_at, ends_at, schedule_id)
            capacity = schedule_capacity(data) if "capacity" in data else schedule["capacity"]
            booked = schedule["capacity"] - schedule["remaining"]
            if capacity < booked:
                abort(409, "总号源不能少于已占用的号源")
            remaining = capacity - booked
            execute(
                """UPDATE schedule SET starts_at=%s, ends_at=%s, capacity=%s, remaining=%s
                   WHERE campus_id=%s AND schedule_id=%s""",
                starts_at, ends_at, capacity, remaining, campus_id, schedule_id,
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {
            "schedule_id": schedule_id, "starts_at": starts_at, "ends_at": ends_at,
            "capacity": capacity, "remaining": remaining,
        }

    def patient_accounts(appointments):
        patient_ids = tuple({item["patient_id"] for item in appointments})
        if not patient_ids:
            return {}
        placeholders = ",".join(["%s"] * len(patient_ids))
        return {row["user_id"]: row for row in rows(
            f"SELECT user_id, username, display_name FROM user_account WHERE user_id IN ({placeholders})",
            *patient_ids,
        )}

    @app.get("/admin/appointments")
    @authenticate("campus_admin")
    def admin_appointments():
        items = rows(
            """SELECT a.campus_id, a.appointment_id, a.schedule_id, a.patient_id, a.status,
                      a.created_at, a.cancelled_at, s.starts_at, s.ends_at,
                      d.doctor_id, d.name AS doctor_name, d.title AS doctor_title,
                      dep.name AS department_name
               FROM appointment a JOIN schedule s ON a.campus_id=s.campus_id AND a.schedule_id=s.schedule_id
               JOIN doctor d ON s.campus_id=d.campus_id AND s.doctor_id=d.doctor_id
               JOIN department dep ON d.campus_id=dep.campus_id AND d.department_id=dep.department_id
               WHERE a.campus_id=%s ORDER BY a.created_at DESC, a.appointment_id""",
            g.user["campus_id"],
        )
        accounts = patient_accounts(items)
        for item in items:
            patient = accounts.get(item["patient_id"], {})
            item["patient_name"] = patient.get("display_name")
            item["patient_username"] = patient.get("username")
        return {"items": items}

    @app.get("/patient/appointments")
    @authenticate("patient")
    def patient_appointments():
        return {"items": rows(
            """SELECT campus_id, appointment_id, schedule_id, status, created_at, cancelled_at
               FROM appointment WHERE patient_id=%s ORDER BY created_at DESC, appointment_id""",
            g.user["user_id"],
        )}

    @app.post("/patient/appointments")
    @authenticate("patient")
    def book():
        data = input_body()
        campus_id = campus_number(data.get("campus_id"))
        schedule_id = field(data, "schedule_id", 32)
        appointment_id = uuid4().hex
        db = database()
        db.begin()
        try:
            changed = execute(
                """UPDATE schedule SET remaining=remaining-1
                   WHERE campus_id=%s AND schedule_id=%s AND state='open'
                     AND starts_at>UTC_TIMESTAMP() AND remaining>0""",
                campus_id, schedule_id,
            )
            if changed != 1:
                abort(409, "排班不可预约或号源已满")
            execute(
                """INSERT INTO appointment (campus_id, appointment_id, schedule_id, patient_id, created_at)
                   VALUES (%s,%s,%s,%s,UTC_TIMESTAMP())""",
                campus_id, appointment_id, schedule_id, g.user["user_id"],
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {"campus_id": campus_id, "appointment_id": appointment_id, "status": "booked"}, 201

    @app.post("/patient/appointments/<int:campus_id>/<appointment_id>/cancel")
    @authenticate("patient")
    def cancel(campus_id, appointment_id):
        campus_number(campus_id)
        patient_id = g.user["user_id"]
        appointment = require_row(
            """SELECT schedule_id FROM appointment
               WHERE campus_id=%s AND appointment_id=%s AND patient_id=%s""",
            campus_id, appointment_id, patient_id,
        )
        db = database()
        db.begin()
        try:
            schedule_id = appointment["schedule_id"]
            changed = execute(
                """UPDATE schedule SET remaining=remaining+1
                   WHERE campus_id=%s AND schedule_id=%s AND starts_at>UTC_TIMESTAMP() AND remaining<capacity""",
                campus_id, schedule_id,
            )
            if changed != 1:
                abort(409, "当前排班无法退号")
            changed = execute(
                """UPDATE appointment SET status='cancelled', dedup_key=%s, cancelled_at=UTC_TIMESTAMP()
                   WHERE campus_id=%s AND appointment_id=%s AND patient_id=%s AND status='booked'""",
                appointment_id, campus_id, appointment_id, patient_id,
            )
            if changed != 1:
                abort(409, "当前挂号状态无法退号")
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {"status": "cancelled"}

    def doctor_campus():
        selected = request.args.get("campus_id", type=int)
        if "campus_id" in request.args and selected is None:
            abort(400, "campus_id 须为整数")
        return campus_number(selected if selected is not None else g.user["campus_id"])

    def current_doctor(campus_id):
        return require_row(
            "SELECT doctor_id FROM doctor WHERE campus_id=%s AND user_id=%s",
            campus_id, g.user["user_id"],
        )["doctor_id"]

    @app.get("/doctor/schedules")
    @authenticate("doctor")
    def doctor_schedules():
        assignments = doctor_assignments(g.user["user_id"])
        if not assignments:
            abort(404, "医生档案不存在")
        schedules = []
        for item in assignments:
            schedules.extend(rows("SELECT * FROM schedule WHERE campus_id=%s AND doctor_id=%s",
                                  item["campus_id"], item["doctor_id"]))
        return {"items": sorted(schedules, key=lambda item: (item["starts_at"], item["campus_id"], item["schedule_id"]))}

    @app.get("/doctor/schedules/<schedule_id>/appointments")
    @authenticate("doctor")
    def doctor_appointments(schedule_id):
        campus_id = doctor_campus()
        require_row(
            "SELECT schedule_id FROM schedule WHERE campus_id=%s AND schedule_id=%s AND doctor_id=%s",
            campus_id, schedule_id, current_doctor(campus_id),
        )
        items = rows(
            """SELECT appointment_id, patient_id, status, created_at
               FROM appointment WHERE campus_id=%s AND schedule_id=%s ORDER BY created_at, appointment_id""",
            campus_id, schedule_id,
        )
        accounts = patient_accounts(items)
        for item in items:
            item["patient_name"] = accounts.get(item.pop("patient_id"), {}).get("display_name")
        return {"items": items}

    @app.patch("/doctor/appointments/<appointment_id>")
    @authenticate("doctor")
    def visit(appointment_id):
        state = input_body().get("status")
        if state not in ("visiting", "completed"):
            abort(400, "status 须为 visiting 或 completed")
        old_state = "booked" if state == "visiting" else "visiting"
        campus_id = doctor_campus()
        appointment = require_row(
            "SELECT schedule_id FROM appointment WHERE campus_id=%s AND appointment_id=%s",
            campus_id, appointment_id,
        )
        require_row(
            "SELECT schedule_id FROM schedule WHERE campus_id=%s AND schedule_id=%s AND doctor_id=%s",
            campus_id, appointment["schedule_id"], current_doctor(campus_id),
        )
        if execute(
            "UPDATE appointment SET status=%s WHERE campus_id=%s AND appointment_id=%s AND status=%s",
            state, campus_id, appointment_id, old_state,
        ) != 1:
            abort(409, "当前挂号状态无法执行该操作")
        return {"status": state}

    return app
