"""Add study accession to evidence records."""

from alembic import op
import sqlalchemy as sa

revision = "20261104_02"
down_revision = "20261104_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "evidence_records",
        sa.Column("study_accession", sa.String(length=32), nullable=True),
    )
    op.create_index(
        "ix_evidence_records_study_accession",
        "evidence_records",
        ["study_accession"],
    )


def downgrade() -> None:
    op.drop_index("ix_evidence_records_study_accession", table_name="evidence_records")
    op.drop_column("evidence_records", "study_accession")
