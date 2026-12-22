"""Exercise cross-campus doctor assignment, promotion, and transactional rollback."""

from email.utils import parsedate_to_datetime
from uuid import uuid4

from smoke import DEMO_PASSWORD, api, book, login, new_patient, open_schedule, remaining


def main():
    super_admin = login("admin_all")
    central = login("admin_central")
    east = login("admin_east")
    north = login("admin_north")
    username = "doctor_xa_" + uuid4().hex[:8]
    user_id = api("POST", "/admin/accounts", token=super_admin, expected=201, data={
        "username": username, "password": DEMO_PASSWORD, "display_name": "许嘉宁",
        "role": "doctor", "campus_id": 1,
    })["user_id"]
    doctor_id = api("POST", "/admin/doctors", token=central, expected=201, data={
        "user_id": user_id, "department_id": "10000000000000000000000000000001", "title": "主治医师",
    })["doctor_id"]
    assignments_path = f"/admin/all-doctors/{user_id}/assignments"

    def profile():
        return next(item for item in api("GET", "/admin/all-doctors", token=super_admin)["items"] if item["user_id"] == user_id)

    def assignments():
        return {item["campus_id"]: item for item in profile()["assignments"]}

    source_schedule = open_schedule(central, doctor_id, 2)
    patient = new_patient()
    appointment_id = book(patient, 1, source_schedule)["appointment_id"]
    transfer = {"campus_id": 2, "department_id": "10000000000000000000000000000002", "source_campus_id": 1}
    api("POST", assignments_path, token=super_admin, data=transfer, expected=409)
    assert set(assignments()) == {1} and assignments()[1]["active"] == 1
    assert profile()["campus_id"] == 1 and remaining(1, source_schedule) == 1
    print("PASS: failed transfer rolled back source schedule and destination doctor", flush=True)

    api("POST", f"/patient/appointments/1/{appointment_id}/cancel", token=patient)
    api("POST", assignments_path, token=super_admin, data=transfer, expected=201)
    assert profile()["campus_id"] == 2 and assignments()[1]["active"] == 0 and assignments()[2]["active"] == 1
    old_schedule = next(row for row in api("GET", "/admin/schedules", token=central)["items"] if row["schedule_id"] == source_schedule)
    assert old_schedule["state"] == "closed"
    print("PASS: successful transfer retained history and moved the main campus", flush=True)

    api("POST", assignments_path, token=super_admin, expected=201, data={
        "campus_id": 3, "department_id": "10000000000000000000000000000003",
    })
    update = api("PATCH", f"/admin/all-doctors/{user_id}/profile", token=super_admin, data={"title": "副主任医师"})
    assert set(update["updated_campuses"]) == {1, 2, 3}
    assert all(item["title"] == "副主任医师" for item in assignments().values())
    api("GET", "/admin/all-doctors", token=east, expected=403)
    api("PATCH", f"/admin/doctors/{assignments()[2]['doctor_id']}", token=east, data={"title": "主任医师"}, expected=409)
    print("PASS: cross-campus assignment, XA promotion and administrator permissions", flush=True)

    east_schedule = open_schedule(east, assignments()[2]["doctor_id"], 2)
    scheduled = next(row for row in api("GET", "/admin/schedules", token=east)["items"] if row["schedule_id"] == east_schedule)
    api("POST", "/admin/schedules", token=north, expected=409, data={
        "doctor_id": assignments()[3]["doctor_id"],
        "starts_at": parsedate_to_datetime(scheduled["starts_at"]).isoformat(),
        "ends_at": parsedate_to_datetime(scheduled["ends_at"]).isoformat(), "capacity": 2,
    })
    north_schedule = open_schedule(north, assignments()[3]["doctor_id"], 2, offset=360)
    doctor = login(username)
    schedules = api("GET", "/doctor/schedules", token=doctor)["items"]
    assert {row["schedule_id"] for row in schedules} >= {east_schedule, north_schedule}
    appointment_id = book(patient, 3, north_schedule)["appointment_id"]
    appointments = api("GET", f"/doctor/schedules/{north_schedule}/appointments?campus_id=3", token=doctor)["items"]
    assert any(row["appointment_id"] == appointment_id for row in appointments)
    for status in ("visiting", "completed"):
        api("PATCH", f"/doctor/appointments/{appointment_id}?campus_id=3", token=doctor, data={"status": status})
    print(f"PASS: cross-campus schedules, overlap prevention and patient visits; demo account {username}", flush=True)


if __name__ == "__main__":
    main()
