"""
Team hierarchy endpoints.

  GET   /teams?shift=morning          boss -> team leads -> employees   (admin: all, lead: own team)
  PATCH /teams/people/{user_id}       move someone into/out of a team, or set their shift (admin)
"""
from app.api.deps import AdminUser, CurrentUser, DbSession
from app.models.enums import Shift
from app.schemas.team import Hierarchy, PlacementUpdate, TeamPerson
from app.services import team_service
from fastapi import APIRouter

router = APIRouter(prefix="/teams", tags=["Teams"])


@router.get("", response_model=Hierarchy, summary="Team hierarchy for one shift")
def get_hierarchy(user: CurrentUser, db: DbSession, shift: Shift = Shift.MORNING):
    return team_service.hierarchy(db, user, shift)


@router.patch("/people/{user_id}", response_model=TeamPerson,
              summary="Place someone in a team / set their shift (admin)")
def place_person(user_id: int, body: PlacementUpdate, admin: AdminUser, db: DbSession):
    return team_service.place(db, admin, user_id, body)
