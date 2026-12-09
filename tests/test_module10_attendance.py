"""Module 10 tests: marking people who work on a weekend or a company holiday."""
from datetime import date

import pytest

from app.models import Attendance
from app.models.enums import UserRole
from app.models.holiday import Holiday
from tests import factories as F
from tests.factories import API, bearer, login

MARK = f"{API}/attendance/mark"

SATURDAY = date(2026, 12, 5)
SUNDAY = date(2026, 12, 6)
MONDAY = date(2026, 12, 7)
FOUNDERS_DAY = date(2026, 12, 9)    # a Wednesday, made a company holiday below


@pytest.fixture()
def people(db):
    admin = F.user(db, "boss@t.com", UserRole.ADMIN, dept=None, name="Boss")
    worker = F.user(db, "worker@t.com", name="Worker")
    db.add(Holiday(date=FOUNDERS_DAY, name="Founders Day", is_working_override=False))
    db.flush()
    return dict(admin=admin, worker=worker)


@pytest.fixture()
def auth(api, people):
    r = login(api, "boss@t.com")
    assert r.status_code == 200, r.text
    return bearer(r.json()["access_token"])


def mark(api, auth, who, day, status, check_in=None):
    body = {"employee_id": who.id, "date": day.isoformat(), "status": status}
    if check_in:
        body["check_in"] = check_in
    return api.post(MARK, json=body, headers=auth)


def saved(db, who, day):
    return db.query(Attendance).filter_by(employee_id=who.id, date=day).one_or_none()


def test_wfh_on_saturday_is_kept_with_its_time(api, auth, people, db):
    r = mark(api, auth, people["worker"], SATURDAY, "WFH", "09:30:00")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "WFH"
    assert r.json()["check_in"] == "09:30:00"
    assert saved(db, people["worker"], SATURDAY).status == "WFH"


def test_present_on_sunday_is_kept(api, auth, people):
    r = mark(api, auth, people["worker"], SUNDAY, "Present", "10:05:00")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["check_in"]) == ("Present", "10:05:00")


def test_present_and_wfh_on_a_company_holiday(api, auth, people, db):
    assert mark(api, auth, people["worker"], FOUNDERS_DAY, "Present", "09:00:00").status_code == 200
    r = mark(api, auth, people["worker"], FOUNDERS_DAY, "WFH")
    assert r.status_code == 200, r.text
    assert saved(db, people["worker"], FOUNDERS_DAY).status == "WFH"


@pytest.mark.parametrize("day", [SATURDAY, SUNDAY, FOUNDERS_DAY])
@pytest.mark.parametrize("bad", ["Absent", "Sick Leave", "Casual Leave"])
def test_absent_or_leave_on_a_day_off_is_refused(api, auth, people, db, day, bad):
    r = mark(api, auth, people["worker"], day, bad)
    assert r.status_code == 400, r.text
    assert "day off" in r.text
    assert saved(db, people["worker"], day) is None


def test_holiday_puts_a_worked_day_back_to_off(api, auth, people, db):
    assert mark(api, auth, people["worker"], SATURDAY, "WFH", "09:30:00").status_code == 200
    r = mark(api, auth, people["worker"], SATURDAY, "Holiday", "09:30:00")
    assert r.status_code == 200, r.text
    row = saved(db, people["worker"], SATURDAY)
    assert (row.status, row.check_in, row.check_out) == ("Holiday", None, None)


def test_holiday_unlocked_as_working_day_accepts_absent(api, auth, people, db):
    db.query(Holiday).filter_by(date=FOUNDERS_DAY).one().is_working_override = True
    db.flush()
    assert mark(api, auth, people["worker"], FOUNDERS_DAY, "Absent").status_code == 200


def test_normal_weekday_is_unchanged(api, auth, people):
    assert mark(api, auth, people["worker"], MONDAY, "Absent").status_code == 200
    r = mark(api, auth, people["worker"], MONDAY, "Late", "09:40:00")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "Late"
