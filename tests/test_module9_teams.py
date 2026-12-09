"""Module 9 tests: team hierarchy (boss -> team leads -> employees) per shift."""
import pytest

from app.models import Notification
from app.models.enums import UserRole
from tests import factories as F
from tests.factories import API, bearer, login

TEAMS = f"{API}/teams"


@pytest.fixture()
def org(db):
    """Boss, two morning leads (different departments), employees, one afternoon employee."""
    boss = F.user(db, "waheed@t.com", UserRole.ADMIN, dept=None, name="Abdul Waheed")
    lead1 = F.user(db, "lead1@t.com", UserRole.TEAMLEAD, dept="Sales", name="Lead One")
    lead2 = F.user(db, "lead2@t.com", UserRole.TEAMLEAD, dept="Ops", name="Lead Two")
    lead1.shift = lead2.shift = "morning"
    emps = [F.user(db, f"e{i}@t.com", dept="Support", name=f"Emp {i}") for i in range(1, 11)]
    for e in emps:
        e.shift = "morning"
    late = F.user(db, "late@t.com", dept="Support", name="Afternoon Person")
    late.shift = "afternoon"
    db.flush()
    return dict(boss=boss, lead1=lead1, lead2=lead2, emps=emps, late=late)


@pytest.fixture()
def as_(api):
    cache = {}

    def h(email):
        if email not in cache:
            r = login(api, email)
            assert r.status_code == 200, r.text
            cache[email] = bearer(r.json()["access_token"])
        return cache[email]
    return h


def place(api, as_, uid, **body):
    return api.patch(f"{TEAMS}/people/{uid}", json=body, headers=as_("waheed@t.com"))


def test_boss_builds_flexible_teams(api, as_, org):
    lead1, lead2, emps = org["lead1"], org["lead2"], org["emps"]
    for e in emps[:8]:                       # 8 in team 1
        assert place(api, as_, e.id, team_lead_id=lead1.id).status_code == 200
    for e in emps[8:]:                       # 2 in team 2
        assert place(api, as_, e.id, team_lead_id=lead2.id).status_code == 200

    h = api.get(TEAMS, params={"shift": "morning"}, headers=as_("waheed@t.com")).json()
    assert [b["full_name"] for b in h["bosses"]] == ["Abdul Waheed"]
    sizes = {t["lead"]["full_name"]: t["member_count"] for t in h["teams"]}
    assert sizes == {"Lead One": 8, "Lead Two": 2}
    assert h["unassigned"] == []

    # shrink team 1 to 7, grow team 2 to 3 (move one person)
    assert place(api, as_, emps[0].id, team_lead_id=lead2.id).status_code == 200
    # remove one person from any team
    assert place(api, as_, emps[1].id, team_lead_id=None).status_code == 200
    h = api.get(TEAMS, headers=as_("waheed@t.com")).json()
    sizes = {t["lead"]["full_name"]: t["member_count"] for t in h["teams"]}
    assert sizes == {"Lead One": 6, "Lead Two": 3}
    assert [u["full_name"] for u in h["unassigned"]] == ["Emp 2"]

    # afternoon shift is separate
    h = api.get(TEAMS, params={"shift": "afternoon"}, headers=as_("waheed@t.com")).json()
    assert h["teams"] == [] and [u["full_name"] for u in h["unassigned"]] == ["Afternoon Person"]


def test_team_lead_manages_own_team_across_departments(api, as_, org, db):
    lead1, e = org["lead1"], org["emps"][0]          # lead in Sales, employee in Support
    me = as_("lead1@t.com")
    assert api.get(f"{API}/users/{e.id}", headers=me).status_code == 404   # not yet in reach
    assert place(api, as_, e.id, team_lead_id=lead1.id).status_code == 200

    assert api.get(f"{API}/users/{e.id}", headers=me).status_code == 200
    # team leads receive tasks; the boss assigns them
    assert api.get(f"{API}/users/assignable", headers=me).json() == []
    task = {"title": "Call 20 customers", "description": "Call and log each customer",
            "assignee_ids": [e.id], "start_date": "2026-11-27", "due_date": "2026-11-28"}
    r = api.post(f"{API}/tasks", headers=me, json=task)
    assert r.status_code == 403 and r.json()["code"] == "ROLE_NOT_ALLOWED"
    r = api.post(f"{API}/tasks", headers=as_("waheed@t.com"), json=task)
    assert r.status_code == 201, r.text
    # ...and the lead can follow their team member's task
    tid = r.json()["tasks"][0]["id"]
    assert api.get(f"{API}/tasks/{tid}", headers=me).status_code == 200
    assert api.get(f"{API}/tasks/{tid}", headers=as_("lead2@t.com")).status_code == 404

    # the lead sees only their own team in the hierarchy
    h = api.get(TEAMS, headers=me).json()
    assert [t["lead"]["id"] for t in h["teams"]] == [lead1.id] and h["unassigned"] == []
    # lead 2 cannot see lead 1's member
    assert api.get(f"{API}/users/{e.id}", headers=as_("lead2@t.com")).status_code == 404


def test_rules(api, as_, org, db):
    lead1, lead2, e, boss = org["lead1"], org["lead2"], org["emps"][0], org["boss"]
    assert place(api, as_, e.id, team_lead_id=org["emps"][1].id).status_code == 422  # not a lead
    assert place(api, as_, lead1.id, team_lead_id=lead2.id).status_code == 400       # lead in team
    assert place(api, as_, boss.id, shift="morning").status_code == 400              # admin
    r = api.patch(f"{TEAMS}/people/{e.id}", json={"team_lead_id": lead1.id},
                  headers=as_("lead1@t.com"))
    assert r.status_code == 403                                                      # admins only
    assert api.get(TEAMS, headers=as_("e1@t.com")).status_code == 403
    assert place(api, as_, e.id, shift="night").status_code == 422


def test_placement_sets_shift_and_notifies(api, as_, org, db):
    lead1, late = org["lead1"], org["late"]
    r = place(api, as_, late.id, team_lead_id=lead1.id)
    assert r.status_code == 200 and r.json()["shift"] == "morning"   # follows the lead's shift
    texts = {n.recipient_id: n.message for n in db.query(Notification).all()}
    assert "Lead One's team" in texts[late.id] and "joined your team" in texts[lead1.id]

    # becoming a team lead takes you out of a team
    r = api.patch(f"{API}/users/{late.id}", json={"role": "teamlead"}, headers=as_("waheed@t.com"))
    assert r.status_code == 200 and r.json()["team_lead_id"] is None


def test_admin_edits_email_name_department_shift(api, as_, org, db):
    lead1, boss = org["lead1"], org["boss"]
    h = as_("waheed@t.com")
    r = api.patch(f"{API}/users/{lead1.id}", headers=h, json={
        "full_name": "Team Leader 1", "email": "TeamLead1@T.com", "department": "General",
        "custom_shift_start": "09:00"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["full_name"], body["email"], body["department"]["name"], body["custom_shift_start"]) \
        == ("Team Leader 1", "teamlead1@t.com", "General", "09:00")
    assert body["role"] == "teamlead" and body["shift"] == "morning"      # untouched
    assert login(api, "teamlead1@t.com").status_code == 200              # same password, new email
    assert login(api, "lead1@t.com").status_code == 401

    # email already used -> 409, nothing changed
    r = api.patch(f"{API}/users/{lead1.id}", headers=h, json={"email": "lead2@t.com"})
    assert r.status_code == 409
    # an admin may change their OWN email, but not their own role
    r = api.patch(f"{API}/users/{boss.id}", headers=h, json={"email": "director@t.com"})
    assert r.status_code == 200 and r.json()["role"] == "admin"
    r = api.patch(f"{API}/users/{boss.id}", headers=h, json={"role": "employee"})
    assert r.json()["code"] == "CANNOT_CHANGE_OWN_ROLE"
    # bad shift time
    r = api.patch(f"{API}/users/{lead1.id}", headers=h, json={"custom_shift_start": "nine"})
    assert r.status_code == 400


def test_admin_resets_password_of_team_lead(api, as_, org):
    lead = org["lead2"]
    r = api.post(f"{API}/users/{lead.id}/reset-password", headers=as_("waheed@t.com"),
                 json={"new_password": "NewPass123"})
    assert r.status_code == 200 and r.json()["temporary_password"] is None
    assert login(api, "lead2@t.com", "NewPass123").status_code == 200
    assert login(api, "lead2@t.com").status_code == 401
