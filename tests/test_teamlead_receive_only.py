"""
Team leads RECEIVE tasks; only admins create, assign and manage them.

Pure permission checks - no database needed.
"""
from types import SimpleNamespace as N

from app.models.enums import UserRole as R
from app.services import permissions as P

ADMIN = N(id=1, role=R.ADMIN, is_active=True, team_lead_id=None)
LEAD = N(id=2, role=R.TEAMLEAD, is_active=True, team_lead_id=None)
EMP = N(id=3, role=R.EMPLOYEE, is_active=True, team_lead_id=LEAD.id)
OTHER_ADMIN = N(id=4, role=R.ADMIN, is_active=True, team_lead_id=None)
GONE = N(id=5, role=R.EMPLOYEE, is_active=False, team_lead_id=None)

LEAD_TASK = N(assignee_id=LEAD.id, assignee=LEAD)
EMP_TASK = N(assignee_id=EMP.id, assignee=EMP)


def test_admin_assigns_to_team_leads_and_employees():
    assert P.can_assign_task_to(ADMIN, LEAD)
    assert P.can_assign_task_to(ADMIN, EMP)
    assert not P.can_assign_task_to(ADMIN, OTHER_ADMIN)
    assert not P.can_assign_task_to(ADMIN, GONE)


def test_team_lead_cannot_assign_tasks():
    assert not P.can_assign_task_to(LEAD, EMP)
    assert not P.can_assign_task_to(LEAD, LEAD)


def test_team_lead_sees_but_cannot_manage_tasks():
    assert P.can_view_task(LEAD, LEAD_TASK)
    assert not P.can_manage_task(LEAD, LEAD_TASK)
    assert not P.can_manage_task(LEAD, EMP_TASK)
    assert P.can_manage_task(ADMIN, LEAD_TASK)


def test_only_the_director_approves():
    assert P.can_review_task(ADMIN, LEAD_TASK)
    assert P.can_review_task(ADMIN, EMP_TASK)
    assert not P.can_review_task(LEAD, LEAD_TASK)    # not their own task
    assert not P.can_review_task(LEAD, EMP_TASK)     # not their team's task either
    assert not P.can_review_task(ADMIN, N(assignee_id=ADMIN.id, assignee=ADMIN))
