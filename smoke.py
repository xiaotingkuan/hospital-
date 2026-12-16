"""Exercise the API with disposable synthetic users and schedules."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


BASE_URL = os.getenv("HOSPITAL_API_URL", "http://127.0.0.1:8000")
DEMO_PASSWORD = os.environ["DEMO_PASSWORD"]


def api(method, path, *, data=None, token=None, expected=200):
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    body = json.dumps(data).encode() if data is not None else None
    req = Request(BASE_URL + path, data=body, headers=headers, method=method)
    try:
        response = urlopen(req, timeout=20)
    except HTTPError as error:
        response = error
    with response:
        status = response.getcode()
        payload = json.load(response)
    expected_statuses = expected if isinstance(expected, tuple) else (expected,)
    if status not in expected_statuses:
        raise AssertionError(f"{method} {path}: expected {expected}, got {status}: {payload}")
    return payload


def login(username):
    return api("POST", "/auth/login", data={"username": username, "password": DEMO_PASSWORD})["token"]


def new_patient():
    username = "smoke_" + uuid4().hex
    api("POST", "/auth/register", expected=201, data={
        "username": username, "password": DEMO_PASSWORD, "display_name": "Demo patient",
    })
    return login(username)


def open_schedule(admin, doctor_id, capacity, offset=0):
    start = datetime.now(timezone.utc) + timedelta(days=2, minutes=offset, seconds=uuid4().int % 10000)
    for _ in range(10):
        result = api("POST", "/admin/schedules", token=admin, expected=(201, 409), data={
            "doctor_id": doctor_id,
            "starts_at": start.isoformat(),
            "ends_at": (start + timedelta(minutes=10)).isoformat(),
            "capacity": capacity,
        })
        if "schedule_id" in result:
            break
        start += timedelta(days=1)
    else:
        raise AssertionError("Could not find a free demo time slot")
    schedule_id = result["schedule_id"]
    api("PATCH", f"/admin/schedules/{schedule_id}", token=admin, data={"state": "open"})
    return schedule_id


def book(token, campus_id, schedule_id, expected=201):
    return api("POST", "/patient/appointments", token=token, expected=expected, data={
        "campus_id": campus_id, "schedule_id": schedule_id,
    })


def remaining(campus_id, schedule_id):
    schedules = api("GET", f"/campuses/{campus_id}/schedules")["items"]
    return next(row["remaining"] for row in schedules if row["schedule_id"] == schedule_id)


def verify_schedule_maintenance(central_admin, east_admin, patient, second_patient):
    handle = uuid4().hex[:12]
    super_admin = login("admin_all")
    account = api("POST", "/admin/accounts", token=super_admin, expected=201, data={
        "username": "doctor_" + handle, "password": DEMO_PASSWORD,
        "display_name": "Smoke doctor", "role": "doctor", "campus_id": 1,
    })["user_id"]
    department_id = api("POST", "/admin/departments", token=central_admin, expected=201,
                        data={"name": "Smoke " + handle})["department_id"]
    department_path = f"/admin/departments/{department_id}"
    department_name = "Renamed " + handle
    api("PATCH", department_path, token=east_admin, expected=404, data={"name": department_name})
    api("PATCH", department_path, token=central_admin, data={"name": department_name})
    departments = api("GET", "/campuses/1/departments")["items"]
    assert any(row["department_id"] == department_id and row["name"] == department_name for row in departments)

    doctor_id = api("POST", "/admin/doctors", token=central_admin, expected=201, data={
        "user_id": account, "department_id": department_id, "title": "Initial title",
    })["doctor_id"]
    doctor_path = f"/admin/doctors/{doctor_id}"
    api("PATCH", doctor_path, token=east_admin, expected=404, data={"title": "Forbidden"})
    api("PATCH", doctor_path, token=central_admin, expected=404,
        data={"department_id": "10000000000000000000000000000002"})
    replacement_department = api(
        "POST", "/admin/departments", token=central_admin, expected=201,
        data={"name": "Moved " + handle},
    )["department_id"]
    api("PATCH", doctor_path, token=central_admin, data={"department_id": replacement_department})
    assert any(
        row["doctor_id"] == doctor_id and row["department_id"] == replacement_department
        for row in api("GET", "/admin/doctors", token=central_admin)["items"]
    )
    api("PATCH", doctor_path, token=central_admin, data={"department_id": department_id})
    api("PATCH", doctor_path, token=central_admin, data={"name": "Edited doctor", "title": "Edited title"})
    doctors = api("GET", "/admin/doctors", token=central_admin)["items"]
    updated_doctor = next(row for row in doctors if row["doctor_id"] == doctor_id)
    assert updated_doctor["name"] == "Edited doctor" and updated_doctor["title"] == "Edited title"
    assert updated_doctor["department_id"] == department_id

    local_timezone = timezone(timedelta(hours=8))
    starts_at = (datetime.now(local_timezone) + timedelta(days=3)).replace(
        hour=0, minute=10, second=0, microsecond=0,
    )
    ends_at = starts_at + timedelta(minutes=30)
    draft = api("POST", "/admin/schedules", token=central_admin, expected=201, data={
        "doctor_id": doctor_id, "starts_at": starts_at.isoformat(),
        "ends_at": ends_at.isoformat(), "capacity": 2,
    })["schedule_id"]
    draft_path = f"/admin/schedules/{draft}"
    other_start = starts_at + timedelta(hours=2)
    api("POST", "/admin/schedules", token=central_admin, expected=201, data={
        "doctor_id": doctor_id, "starts_at": other_start.isoformat(),
        "ends_at": (other_start + timedelta(minutes=30)).isoformat(), "capacity": 1,
    })
    api("PATCH", draft_path, token=central_admin, expected=409, data={
        "starts_at": other_start.isoformat(), "ends_at": (other_start + timedelta(minutes=30)).isoformat(),
    })
    api("PATCH", draft_path, token=east_admin, expected=404, data={"capacity": 4})
    adjusted = api("PATCH", draft_path, token=central_admin, data={
        "starts_at": (starts_at + timedelta(minutes=5)).isoformat(), "capacity": 3,
    })
    assert adjusted["capacity"] == adjusted["remaining"] == 3
    assert adjusted["starts_at"].endswith("16:15:00 GMT")
    api("PATCH", draft_path, token=central_admin, data={"state": "open"})
    api("PATCH", draft_path, token=central_admin, expected=409, data={"ends_at": ends_at.isoformat()})

    path = f"/campuses/1/schedules?department_id={department_id}&date="
    assert [row["schedule_id"] for row in api("GET", path + starts_at.date().isoformat())["items"]] == [draft]
    assert not api("GET", path + (starts_at - timedelta(days=1)).date().isoformat())["items"]
    api("GET", path + "2026-02-30", expected=400)

    booking = book(patient, 1, draft)["appointment_id"]
    book(second_patient, 1, draft)
    api("PATCH", draft_path, token=central_admin, expected=409, data={"capacity": 1})
    assert remaining(1, draft) == 1
    adjusted = api("PATCH", draft_path, token=central_admin, data={"capacity": 2})
    assert adjusted["remaining"] == 0
    adjusted = api("PATCH", draft_path, token=central_admin, data={"capacity": 4})
    assert adjusted["remaining"] == 2
    api("POST", f"/patient/appointments/1/{booking}/cancel", token=patient)
    assert remaining(1, draft) == 3
    with ThreadPoolExecutor(max_workers=2) as pool:
        reduction = pool.submit(
            api, "PATCH", draft_path, token=central_admin, expected=(200, 409), data={"capacity": 1},
        )
        reservation = pool.submit(book, patient, 1, draft, (201, 409))
        reduced = "capacity" in reduction.result()
        booked = "appointment_id" in reservation.result()
    assert reduced != booked
    assert remaining(1, draft) == (0 if reduced else 2)
    api("PATCH", draft_path, token=central_admin, data={"state": "closed"})
    api("PATCH", draft_path, token=central_admin, expected=409, data={"capacity": 5})
    book(patient, 1, draft, expected=409)


def main():
    api("GET", "/health")
    campus_names = {1: "central", 2: "east", 3: "north", 4: "south"}
    assert {row["campus_id"] for row in api("GET", "/campuses")["items"]} == campus_names.keys()
    api("GET", "/campuses/5/schedules", expected=400)
    admins = {campus: login("admin_" + name) for campus, name in campus_names.items()}
    doctors = {campus: login("doctor_" + name) for campus, name in campus_names.items()}
    patient, second_patient = new_patient(), new_patient()
    api("GET", "/admin/appointments", token=patient, expected=403)

    doctor_ids = {campus: f"2{campus:031d}" for campus in campus_names}
    schedules = {campus: open_schedule(admin, doctor_ids[campus], 2) for campus, admin in admins.items()}
    appointments = {
        campus: book(patient, campus, schedule)["appointment_id"]
        for campus, schedule in schedules.items()
    }
    history = api("GET", "/patient/appointments", token=patient)["items"]
    assert {(row["campus_id"], row["appointment_id"]) for row in history} == set(appointments.items())

    physical_rows = []
    for campus, appointment in appointments.items():
        next_campus = campus % len(campus_names) + 1
        schedule = schedules[campus]
        admin, doctor = admins[campus], doctors[campus]
        assert remaining(campus, schedule) == 1
        book(patient, campus, schedule, expected=409)
        assert remaining(campus, schedule) == 1, "Duplicate booking must roll back the decrement"

        hospital_rows = api("GET", "/admin/appointments", token=admin)["items"]
        assert all(row["campus_id"] == campus for row in hospital_rows)
        assert appointment in {row["appointment_id"] for row in hospital_rows}
        api("PATCH", f"/admin/schedules/{schedule}", token=admins[next_campus],
            expected=409, data={"state": "closed"})
        patient_list = f"/doctor/schedules/{schedule}/appointments"
        api("GET", patient_list, token=doctors[next_campus], expected=404)
        appointments_for_doctor = api("GET", patient_list, token=doctor)["items"]
        assert any(
            row["appointment_id"] == appointment and row["patient_name"] == "Demo patient"
            for row in appointments_for_doctor
        )

        cancel = f"/patient/appointments/{campus}/{appointment}/cancel"
        api("POST", cancel, token=second_patient, expected=404)
        if campus % 2:
            api("POST", cancel, token=patient)
            api("POST", cancel, token=patient, expected=409)
            assert remaining(campus, schedule) == 2
            status = "cancelled"
        else:
            visit = f"/doctor/appointments/{appointment}"
            api("PATCH", visit, token=doctors[next_campus], expected=404, data={"status": "visiting"})
            api("PATCH", visit, token=doctor, data={"status": "visiting"})
            api("PATCH", visit, token=doctor, data={"status": "completed"})
            assert remaining(campus, schedule) == 1
            status = "completed"
        physical_rows.append({"campus_id": campus, "appointment_id": appointment, "status": status})

        race_schedule = open_schedule(admin, doctor_ids[campus], 1, offset=360)
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(
                lambda token: book(token, campus, race_schedule, expected=(201, 409)),
                (patient, second_patient),
            ))
        assert sum("appointment_id" in result for result in outcomes) == 1
        assert remaining(campus, race_schedule) == 0

    summary = api("GET", "/admin/statistics", token=login("admin_all"))["items"]
    assert {row["campus_id"] for row in summary} == campus_names.keys()
    verify_schedule_maintenance(admins[1], admins[2], patient, second_patient)
    print(json.dumps({"result": "passed", "appointments": physical_rows}))


if __name__ == "__main__":
    main()
