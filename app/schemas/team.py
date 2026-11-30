"""Request and response shapes for the team hierarchy (boss -> team leads -> employees)."""
from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import Shift, UserRole
from app.schemas.user import DepartmentOut


class TeamPerson(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    email: str
    role: UserRole
    designation: str
    department: DepartmentOut | None
    shift: Shift | None = None
    team_lead_id: int | None = None


class Team(BaseModel):
    lead: TeamPerson
    members: list[TeamPerson]
    member_count: int


class Hierarchy(BaseModel):
    shift: Shift
    bosses: list[TeamPerson] = Field(description="Active admins (the top of the hierarchy)")
    teams: list[Team]
    unassigned: list[TeamPerson] = Field(
        description="Active employees in this shift who are not in any team (admins only)")


class PlacementUpdate(BaseModel):
    """Send only what you want to change. `team_lead_id: null` removes them from their team."""
    team_lead_id: int | None = Field(default=None, ge=1)
    shift: Shift | None = None
