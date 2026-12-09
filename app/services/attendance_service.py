from datetime import datetime
from zoneinfo import ZoneInfo
from datetime import date
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.attendance import Attendance
from app.models.holiday import Holiday
from app.models.user import User
from app.schemas.attendance import AttendanceCreate, AttendanceSummary


# --------------------------------------------------
# ROLE HELPERS
# --------------------------------------------------

def _get_role(user: User) -> str:
    """
    Normalize role names.

    Examples:
    Admin     -> admin
    HR        -> hr
    TeamLead  -> teamlead
    team_lead -> teamlead
    """
    role = getattr(user.role, "value", user.role)

    return (
        str(role)
        .strip()
        .lower()
        .replace("_", "")
        .replace("-", "")
        .replace(" ", "")
    )


def _is_manager(user: User) -> bool:
    return _get_role(user) in {"admin", "hr", "teamlead"}


def _require_manager(user: User) -> None:
    if not _is_manager(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Admin, HR, or TeamLead can access this feature.",
        )


# --------------------------------------------------
# EMPLOYEE ACCESS VALIDATION
# --------------------------------------------------

def _get_authorized_employee(
    db: Session,
    current_user: User,
    employee_id: Optional[int] = None,
) -> User:
    """
    Employees can access their own attendance.

    Admin/HR can access any employee.
    TeamLead can access employees in their own team.
    """

    target_id = employee_id or current_user.id

    employee = (
        db.query(User)
        .filter(User.id == target_id)
        .first()
    )

    if not employee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found.",
        )

    # Employees can access only their own records.
    if employee.id != current_user.id:

        if not _is_manager(current_user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only access your own attendance.",
            )

        # TeamLead can access only their own team.
        if _get_role(current_user) == "teamlead":

            if employee.team_lead_id != current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can only manage employees in your team.",
                )

    return employee


def _validate_date_range(
    start_date: Optional[date],
    end_date: Optional[date],
) -> None:

    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="start_date cannot be after end_date.",
        )


# --------------------------------------------------
# MARK ATTENDANCE
# --------------------------------------------------
# Statuses allowed on a weekend or company holiday: the person worked, or it stays off.
DAY_OFF_STATUSES = {"Present", "Late", "Half-Day", "WFH", "Holiday"}


def _day_off_name(db: Session, day: date) -> Optional[str]:
    """Why ``day`` is off ("Saturday", "Sunday" or the holiday's name), or None on a working day."""
    if day.weekday() == 5:
        return "Saturday"
    if day.weekday() == 6:
        return "Sunday"
    holiday = (
        db.query(Holiday)
        .filter(Holiday.date == day, Holiday.is_working_override.is_(False))
        .first()
    )
    return holiday.name if holiday else None


def mark_attendance(db: Session, current_user: User, attendance_data: AttendanceCreate):
    # NEW RULE: Only HR or Admin can mark attendance
    role = _get_role(current_user)
    if role not in {"hr", "admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only HR or Admin can mark attendance."
        )
    
    # ... (rest of the function stays the same)
def mark_attendance(
    db: Session,
    current_user: User,
    attendance_data: AttendanceCreate,
):
    """
    Mark attendance for an employee.

    Rules:
    1. Employee can mark their own attendance.
    2. Admin/HR/TeamLead can mark for others.
    3. TeamLead is restricted to their department.
    4. Saturdays, Sundays and company holidays are days off. Someone who
       worked that day can be marked Present, Late, Half-Day or WFH;
       marking Holiday puts the day back to off.
    5. Existing records are updated instead of duplicated.
    """

    employee = _get_authorized_employee(
        db=db,
        current_user=current_user,
        employee_id=attendance_data.employee_id,
    )

    attendance_date = attendance_data.date

    existing_attendance = (
        db.query(Attendance)
        .filter(
            Attendance.employee_id == employee.id,
            Attendance.date == attendance_date,
        )
        .first()
    )

    # --------------------------------------------------
    # DAYS OFF (weekends and company holidays)
    # People sometimes work on a day off, in the office or from home.
    # On those days only "worked" statuses, or Holiday, make sense.
    # --------------------------------------------------

    day_off = _day_off_name(db, attendance_date)
    if day_off and attendance_data.status not in DAY_OFF_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"{attendance_date:%d %b %Y} is a day off ({day_off}). "
                "Mark Present, WFH or Half-Day if they worked, or Holiday if they did not."
            ),
        )

    if attendance_data.status == "Holiday":
        attendance_values = {
            "status": "Holiday",
            "check_in": None,
            "check_out": None,
            "remarks": attendance_data.remarks,
        }

    else:

        attendance_values = {
            "status": attendance_data.status,
            "check_in": attendance_data.check_in,
            "check_out": attendance_data.check_out,
            "remarks": attendance_data.remarks,
        }

    # --------------------------------------------------
    # CREATE OR UPDATE
    # --------------------------------------------------

    if existing_attendance:

        for field, value in attendance_values.items():
            setattr(existing_attendance, field, value)

        attendance = existing_attendance

    else:

        attendance = Attendance(
            employee_id=employee.id,
            date=attendance_date,
            **attendance_values,
        )

        db.add(attendance)

    try:
        db.commit()
        db.refresh(attendance)

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Attendance could not be saved because a record already exists for this employee and date.",
        )

    return attendance


# --------------------------------------------------
# GET MY ATTENDANCE
# --------------------------------------------------

def get_my_attendance(
    db: Session,
    current_user: User,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    skip: int = 0,
    limit: int = 100,
):

    _validate_date_range(start_date, end_date)

    query = db.query(Attendance).filter(
        Attendance.employee_id == current_user.id
    )

    if start_date:
        query = query.filter(Attendance.date >= start_date)

    if end_date:
        query = query.filter(Attendance.date <= end_date)

    return (
        query
        .order_by(Attendance.date.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )


# --------------------------------------------------
# GET TEAM ATTENDANCE
# --------------------------------------------------

def get_team_attendance(
    db: Session,
    current_user: User,
    department_id: Optional[int] = None,
    employee_id: Optional[int] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    skip: int = 0,
    limit: int = 100,
):

    _require_manager(current_user)
    _validate_date_range(start_date, end_date)

    role = _get_role(current_user)

    query = (
        db.query(Attendance)
        .join(User, Attendance.employee_id == User.id)
    )

    # TeamLead can only view their own team.
    if role == "teamlead":

        query = query.filter(
            User.team_lead_id == current_user.id
        )

        if department_id is not None:
            query = query.filter(User.department_id == department_id)

    # Admin and HR can optionally filter by department.
    elif department_id is not None:

        query = query.filter(
            User.department_id == department_id
        )

    # Optionally filter by one employee.
    if employee_id is not None:

        _get_authorized_employee(
            db=db,
            current_user=current_user,
            employee_id=employee_id,
        )

        query = query.filter(
            Attendance.employee_id == employee_id
        )

    if start_date:
        query = query.filter(
            Attendance.date >= start_date
        )

    if end_date:
        query = query.filter(
            Attendance.date <= end_date
        )

    return (
        query
        .order_by(Attendance.date.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )


# --------------------------------------------------
# MONTHLY ATTENDANCE SUMMARY
# --------------------------------------------------

def get_summary(
    db: Session,
    current_user: User,
    employee_id: Optional[int] = None,
) -> AttendanceSummary:

    employee = _get_authorized_employee(
        db=db,
        current_user=current_user,
        employee_id=employee_id,
    )

    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()

    first_day = today.replace(day=1)

    query = (
        db.query(
            Attendance.status,
            func.count(Attendance.id),
        )
        .filter(
            Attendance.employee_id == employee.id,
            Attendance.date >= first_day,
            Attendance.date <= today,
        )
        .group_by(Attendance.status)
    )

    counts = {
        attendance_status: count
        for attendance_status, count in query.all()
    }

    present = counts.get("Present", 0)
    absent = counts.get("Absent", 0)
    half_day = counts.get("Half-Day", 0)
    late = counts.get("Late", 0)
    holidays = counts.get("Holiday", 0)

    return AttendanceSummary(
        year=today.year,
        month=today.month,
        total_records=present + absent + half_day + late + holidays,
        present_count=present,
        absent_count=absent,
        half_day_count=half_day,
        late_arrivals=late,
        holiday_count=holidays,
    )