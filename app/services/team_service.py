"""
Team hierarchy, per shift:

    Boss (admin)
      -> Team leads          (role = teamlead, shift = X)
           -> Employees      (role = employee, team_lead_id = that lead)

Team size is free: a lead can have any number of employees.
Only admins change the hierarchy. A team lead can view their own team.
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError, ValidationAppError
from app.models import User
from app.models.enums import NotificationCategory, Shift, UserRole
from app.schemas.team import Hierarchy, PlacementUpdate, Team, TeamPerson
from app.services import notification_service
from app.services import permissions as P


def _people(db: Session, *conditions) -> list[User]:
    stmt = (select(User).options(selectinload(User.department))
            .where(User.is_active.is_(True), *conditions)
            .order_by(func.lower(User.full_name), User.id))
    return list(db.scalars(stmt))


def hierarchy(db: Session, actor: User, shift: Shift) -> Hierarchy:
    if not P.is_manager(actor):
        raise ForbiddenError("Only admins and team leads can view teams", code="ROLE_NOT_ALLOWED")

    bosses = _people(db, User.role == UserRole.ADMIN)
    if P.is_admin(actor):
        leads = _people(db, User.role == UserRole.TEAMLEAD, User.shift == shift.value)
    else:
        leads = [actor] if actor.shift == shift.value else []

    lead_ids = [lead.id for lead in leads]
    members = _people(db, User.role == UserRole.EMPLOYEE, User.team_lead_id.in_(lead_ids)) \
        if lead_ids else []
    by_lead: dict[int, list[User]] = {i: [] for i in lead_ids}
    for m in members:
        by_lead[m.team_lead_id].append(m)

    teams = [Team(lead=TeamPerson.model_validate(lead),
                  members=[TeamPerson.model_validate(m) for m in by_lead[lead.id]],
                  member_count=len(by_lead[lead.id])) for lead in leads]

    unassigned: list[User] = []
    if P.is_admin(actor):
        # In this shift but without a working team lead (none, deactivated, or no longer a lead)
        active_lead_ids = set(db.scalars(select(User.id).where(
            User.role == UserRole.TEAMLEAD, User.is_active.is_(True))))
        unassigned = [u for u in _people(db, User.role == UserRole.EMPLOYEE,
                                         User.shift == shift.value)
                      if u.team_lead_id not in active_lead_ids]

    return Hierarchy(shift=shift, bosses=[TeamPerson.model_validate(b) for b in bosses],
                     teams=teams, unassigned=[TeamPerson.model_validate(u) for u in unassigned])


def place(db: Session, actor: User, user_id: int, body: PlacementUpdate) -> User:
    """Admin: move someone into / out of a team, and/or set their shift."""
    if not P.is_admin(actor):
        raise ForbiddenError("Only admins can change teams", code="ROLE_NOT_ALLOWED")
    target = db.get(User, user_id)
    if target is None:
        raise NotFoundError("User not found", code="USER_NOT_FOUND")
    if target.role == UserRole.ADMIN:
        raise BadRequestError("Admins are not part of a team", code="ADMIN_HAS_NO_TEAM")

    changes = body.model_fields_set
    old_lead_id = target.team_lead_id

    if "shift" in changes:
        target.shift = body.shift.value if body.shift else None

    if "team_lead_id" in changes:
        if body.team_lead_id is None:
            target.team_lead_id = None
        else:
            if target.role != UserRole.EMPLOYEE:
                raise BadRequestError("Only employees can be placed in a team",
                                      code="NOT_AN_EMPLOYEE")
            lead = db.get(User, body.team_lead_id)
            if lead is None or lead.role != UserRole.TEAMLEAD or not lead.is_active:
                raise ValidationAppError("Choose an active team lead", code="NOT_A_TEAM_LEAD",
                                         fields={"team_lead_id": "Not an active team lead"})
            target.team_lead_id = lead.id
            # A team member works the same shift as their lead
            if lead.shift and "shift" not in changes:
                target.shift = lead.shift

    if target.team_lead_id != old_lead_id:
        _notify_move(db, actor, target, old_lead_id)

    db.commit()
    db.refresh(target, attribute_names=["department"])
    return target


def _notify_move(db: Session, actor: User, target: User, old_lead_id: int | None) -> None:
    def send(recipient_id: int, text: str) -> None:
        notification_service.notify(db, [recipient_id], text, category=NotificationCategory.ACCOUNT,
                                    entity_type="user", entity_id=target.id,
                                    exclude_user_id=actor.id)

    if target.team_lead_id is not None:
        lead = db.get(User, target.team_lead_id)
        send(target.id, f"You were added to {lead.full_name}'s team by {actor.display_name}")
        send(lead.id, f"{target.full_name} joined your team")
    else:
        send(target.id, f"You were removed from your team by {actor.display_name}")
    if old_lead_id is not None:
        send(old_lead_id, f"{target.full_name} left your team")
