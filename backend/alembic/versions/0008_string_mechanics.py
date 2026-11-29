"""tabel buckling dan string_stress (panel String mechanics)

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29

Data tampilan dari sheet WellPlan 'Rotary/Slide Drill Buckling Outputs' dan
'Backreaming Stress Outputs' (K-57). Sumur lama diisi dengan `python -m app.cli refresh-mechanics`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base() -> list:
    return [
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("well_id", sa.Integer(), nullable=False),
        sa.Column("file_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["well_id"], ["wells.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["file_id"], ["uploaded_files.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    ]


def upgrade() -> None:
    op.create_table(
        "buckling",
        *_base(),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("md_m", sa.Float(), nullable=False),
        sa.Column("buckled", sa.Boolean(), nullable=True),
        sa.Column("sin_margin_kn", sa.Float(), nullable=True),
        sa.Column("hel_margin_kn", sa.Float(), nullable=True),
        sa.Column("point_from_bit_m", sa.Float(), nullable=True),
        sa.Column("hookload_kn", sa.Float(), nullable=True),
        sa.Column("torque_knm", sa.Float(), nullable=True),
    )
    op.create_index("ix_buckling_well_md", "buckling", ["well_id", "md_m"], unique=False)
    op.create_table(
        "string_stress",
        *_base(),
        sa.Column("component", sa.String(length=128), nullable=False),
        sa.Column("md_m", sa.Float(), nullable=False),
        sa.Column("dist_from_bit_m", sa.Float(), nullable=True),
        sa.Column("axial_mpa", sa.Float(), nullable=True),
        sa.Column("bending_mpa", sa.Float(), nullable=True),
        sa.Column("torsional_mpa", sa.Float(), nullable=True),
        sa.Column("von_mises_mpa", sa.Float(), nullable=True),
        sa.Column("pct_torsional_yield", sa.Float(), nullable=True),
        sa.Column("pct_tensile_yield", sa.Float(), nullable=True),
        sa.Column("od_in", sa.Float(), nullable=True),
        sa.Column("id_in", sa.Float(), nullable=True),
        sa.Column("bending_moment_knm", sa.Float(), nullable=True),
    )
    op.create_index("ix_string_stress_well_md", "string_stress", ["well_id", "md_m"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_string_stress_well_md", table_name="string_stress")
    op.drop_table("string_stress")
    op.drop_index("ix_buckling_well_md", table_name="buckling")
    op.drop_table("buckling")
