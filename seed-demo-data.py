"""Populate the four existing campus shards with repeatable fictional course data."""

import os
import random
from datetime import datetime, time, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

import pymysql
from pymysql.cursors import DictCursor
from werkzeug.security import generate_password_hash


TZ = timezone(timedelta(hours=8))
DEPARTMENTS = {
    1: ("全科医学科", "心血管内科", "消化内科", "呼吸内科", "神经内科", "骨科门诊"),
    2: ("内科门诊", "心血管内科", "呼吸内科", "普外科", "皮肤科", "眼科"),
    3: ("骨科门诊", "运动医学科", "康复医学科", "神经内科", "普外科", "全科医学科"),
    4: ("儿科门诊", "儿童保健科", "呼吸内科", "耳鼻喉科", "消化内科", "全科医学科"),
}
SURNAMES = "陈林王李张刘周吴郑沈许顾赵孙徐胡何高罗梁宋朱郭马杨蒋"
GIVEN_NAMES = ("雨桐", "宇辰", "子涵", "嘉宁", "明轩", "雅文", "晓晴", "梓轩", "嘉禾", "思远", "知夏", "文博", "亦然", "安琪", "若琳", "浩然", "佳怡", "睿哲", "欣悦", "明睿")


def identifier(*parts):
    return uuid5(NAMESPACE_URL, "anhospital/demo/" + "/".join(map(str, parts))).hex


def full_name(index):
    return SURNAMES[index % len(SURNAMES)] + GIVEN_NAMES[(index // len(SURNAMES)) % len(GIVEN_NAMES)]


def utc(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def main():
    rng = random.Random(20261222)
    now = datetime.now(TZ).replace(second=0, microsecond=0)
    db = pymysql.connect(host=os.getenv("PROXY_HOST", "proxy"), port=int(os.getenv("PROXY_PORT", "3307")),
                         user="hospital_api", password=os.environ["PROXY_PASSWORD"], database="hospital",
                         charset="utf8mb4", cursorclass=DictCursor, autocommit=True, read_timeout=90, write_timeout=90)

    with db, db.cursor() as cursor:
        def query(sql, *params):
            cursor.execute(sql, params)
            return cursor.fetchall()

        def insert_many(sql, values):
            if values:
                cursor.executemany(sql, values)

        campuses = query("SELECT campus_id FROM campus ORDER BY campus_id")
        assert {row["campus_id"] for row in campuses} == set(DEPARTMENTS), "All four campuses are required"
        existing_accounts = {row["username"]: row["user_id"] for row in query("SELECT username, user_id FROM user_account")}
        new_accounts = []

        def account(username, name, role, campus):
            user_id = identifier("account", username)
            if username in existing_accounts:
                if existing_accounts[username] != user_id:
                    raise RuntimeError(f"Account name conflict: {username}")
                return user_id
            new_accounts.append((user_id, username, generate_password_hash(os.environ["DEMO_PASSWORD"]), name, role, campus))
            return user_id

        patient_ids = [account(f"patient{index:03d}", full_name(index), "patient", None) for index in range(1, 181)]
        staff = {}
        for campus, departments in DEPARTMENTS.items():
            staff[campus] = []
            for index, department in enumerate(departments):
                for position in range(2):
                    serial = index * 2 + position + 1
                    username = f"doctor{campus}{serial:02d}"
                    name = full_name(240 + (campus - 1) * 12 + serial)
                    user_id = account(username, name, "doctor", campus)
                    title = ("主任医师", "副主任医师", "主治医师")[serial % 3]
                    staff[campus].append((user_id, name, title, department))

        insert_many("INSERT INTO user_account (user_id, username, password_hash, display_name, role, campus_id) VALUES (%s,%s,%s,%s,%s,%s)", new_accounts)

        for campus, departments in DEPARTMENTS.items():
            db.begin()
            try:
                dept_ids = {row["name"]: row["department_id"] for row in query("SELECT name, department_id FROM department WHERE campus_id=%s", campus)}
                new_departments = []
                for department in departments:
                    if department not in dept_ids:
                        dept_ids[department] = identifier("department", campus, department)
                        new_departments.append((campus, dept_ids[department], department))
                insert_many("INSERT INTO department (campus_id, department_id, name) VALUES (%s,%s,%s)", new_departments)

                doctors = {row["user_id"]: row for row in query("SELECT doctor_id, user_id, active FROM doctor WHERE campus_id=%s", campus)}
                new_doctors = []
                for user_id, name, title, department in staff[campus]:
                    if user_id not in doctors:
                        doctor_id = identifier("doctor", campus, user_id)
                        new_doctors.append((campus, doctor_id, dept_ids[department], user_id, name, title))
                        doctors[user_id] = {"doctor_id": doctor_id, "active": 1}
                insert_many("INSERT INTO doctor (campus_id, doctor_id, department_id, user_id, name, title) VALUES (%s,%s,%s,%s,%s,%s)", new_doctors)

                previous = query("SELECT schedule_id, doctor_id, starts_at, ends_at FROM schedule WHERE campus_id=%s", campus)
                known_schedule_ids = {row["schedule_id"] for row in previous}
                doctor_ids = [doctors[user_id]["doctor_id"] for user_id, *_ in staff[campus] if doctors[user_id]["active"]]
                original_id = f"2{campus:031d}"
                if any(row["doctor_id"] == original_id and row["active"] for row in doctors.values()):
                    doctor_ids.insert(0, original_id)
                new_schedules, new_appointments = [], []
                for index, doctor_id in enumerate(doctor_ids):
                    for offset in (-5, -2, 0, 1, 3, 5, 7):
                        day = now.date() + timedelta(days=offset)
                        start = datetime.combine(day, time(9 if index % 2 == 0 else 14), TZ)
                        end = start + timedelta(hours=3)
                        if offset == 0 and index == 0:
                            start, end = now - timedelta(minutes=40), now + timedelta(minutes=80)
                        schedule_id = identifier("schedule", campus, doctor_id, day, offset)
                        if schedule_id in known_schedule_ids or any(row["doctor_id"] == doctor_id and row["starts_at"] < utc(end) and row["ends_at"] > utc(start) for row in previous):
                            continue
                        capacity = rng.choice((16, 18, 20, 24, 30))
                        booking_count = capacity if rng.random() < 0.12 else rng.randint(5, min(capacity, 18))
                        used = 0
                        for number, patient_id in enumerate(rng.sample(patient_ids, booking_count)):
                            appointment_id = identifier("appointment", schedule_id, number)
                            created = min(now - timedelta(minutes=15), start - timedelta(days=rng.randint(1, 5), minutes=rng.randint(1, 120)))
                            if rng.random() < 0.16:
                                status = "cancelled"
                            elif end <= now:
                                status = "completed"
                            elif start <= now:
                                status = "visiting" if number == 0 else rng.choice(("completed", "booked"))
                            else:
                                status = "booked"
                            cancelled = utc(min(now, start - timedelta(minutes=1), created + timedelta(hours=2))) if status == "cancelled" else None
                            used += status != "cancelled"
                            new_appointments.append((campus, appointment_id, schedule_id, patient_id, status, appointment_id if status == "cancelled" else "active", utc(created), cancelled))
                        new_schedules.append((campus, schedule_id, doctor_id, utc(start), utc(end), "closed" if start <= now else "open", capacity, capacity - used))

                insert_many("INSERT INTO schedule (campus_id, schedule_id, doctor_id, starts_at, ends_at, state, capacity, remaining) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", new_schedules)
                insert_many("INSERT INTO appointment (campus_id, appointment_id, schedule_id, patient_id, status, dedup_key, created_at, cancelled_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)", new_appointments)
                db.commit()
            except Exception:
                db.rollback()
                raise
            print(f"Campus {campus}: added {len(new_departments)} departments, {len(new_doctors)} doctors, {len(new_schedules)} schedules, {len(new_appointments)} appointments", flush=True)

        print("Table totals:", flush=True)
        for table in ("campus", "user_account", "department", "doctor", "schedule", "appointment"):
            print(table, query(f"SELECT COUNT(*) AS total FROM {table}")[0]["total"], flush=True)


if __name__ == "__main__":
    main()
