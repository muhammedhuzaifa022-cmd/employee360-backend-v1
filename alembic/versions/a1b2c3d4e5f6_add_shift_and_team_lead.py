"""Add users.shift and users.team_lead_id (team hierarchy)

Revision ID: a1b2c3d4e5f6
Revises: 6d5623199f54
Create Date: 2026-11-27 00:00:00+00:00

Only adds new, empty (NULL) columns. Existing data is not changed.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '6d5623199f54'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('shift', sa.String(length=20), nullable=True))
    op.add_column('users', sa.Column('team_lead_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_users_shift'), 'users', ['shift'], unique=False)
    op.create_index(op.f('ix_users_team_lead_id'), 'users', ['team_lead_id'], unique=False)
    op.create_foreign_key(op.f('fk_users_team_lead_id_users'), 'users', 'users',
                          ['team_lead_id'], ['id'], ondelete='SET NULL')
    op.create_check_constraint(op.f('ck_users_shift_allowed'), 'users',
                               "shift IS NULL OR shift IN ('morning', 'afternoon', 'other')")
    op.create_check_constraint(op.f('ck_users_not_own_team_lead'), 'users',
                               "team_lead_id IS NULL OR team_lead_id <> id")


def downgrade() -> None:
    op.drop_constraint(op.f('ck_users_not_own_team_lead'), 'users', type_='check')
    op.drop_constraint(op.f('ck_users_shift_allowed'), 'users', type_='check')
    op.drop_constraint(op.f('fk_users_team_lead_id_users'), 'users', type_='foreignkey')
    op.drop_index(op.f('ix_users_team_lead_id'), table_name='users')
    op.drop_index(op.f('ix_users_shift'), table_name='users')
    op.drop_column('users', 'team_lead_id')
    op.drop_column('users', 'shift')
