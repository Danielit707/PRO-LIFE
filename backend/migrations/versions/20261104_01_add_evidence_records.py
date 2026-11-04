"""Add endpoint-typed public evidence records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261104_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    if inspect(op.get_bind()).has_table("evidence_records"):
        return

    op.create_table(
        "evidence_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("protein_id", sa.String(length=32), nullable=True),
        sa.Column("endpoint_type", sa.String(length=32), nullable=False),
        sa.Column("endpoint_name", sa.String(length=128), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=64), nullable=False),
        sa.Column("uncertainty", sa.Float(), nullable=True),
        sa.Column("uncertainty_type", sa.String(length=64), nullable=True),
        sa.Column("organism", sa.String(length=128), nullable=True),
        sa.Column("tissue", sa.String(length=128), nullable=True),
        sa.Column("cell_type", sa.String(length=128), nullable=True),
        sa.Column("assay", sa.String(length=255), nullable=True),
        sa.Column("protocol", sa.Text(), nullable=True),
        sa.Column("treatment", sa.String(length=255), nullable=True),
        sa.Column("control", sa.String(length=255), nullable=True),
        sa.Column("dose", sa.String(length=128), nullable=True),
        sa.Column("timepoint", sa.String(length=128), nullable=True),
        sa.Column("source_name", sa.String(length=128), nullable=False),
        sa.Column("source_url", sa.String(length=2048), nullable=False),
        sa.Column("source_accession", sa.String(length=255), nullable=True),
        sa.Column("source_license", sa.String(length=255), nullable=False),
        sa.Column("source_retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("review_status", sa.String(length=16), nullable=False),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("dataset_version", sa.String(length=64), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
        sa.CheckConstraint(
            "endpoint_type IN ('epigenetic_clock_delta', 'senescence_marker', "
            "'binding_affinity', 'omics_response', 'lifespan_healthspan', 'other')",
            name="ck_evidence_endpoint_type",
        ),
        sa.CheckConstraint(
            "review_status IN ('draft', 'reviewed', 'released', 'rejected')",
            name="ck_evidence_review_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_evidence_records_protein_id", "evidence_records", ["protein_id"])
    op.create_index("ix_evidence_records_endpoint_type", "evidence_records", ["endpoint_type"])
    op.create_index("ix_evidence_records_review_status", "evidence_records", ["review_status"])


def downgrade() -> None:
    op.drop_index("ix_evidence_records_review_status", table_name="evidence_records")
    op.drop_index("ix_evidence_records_endpoint_type", table_name="evidence_records")
    op.drop_index("ix_evidence_records_protein_id", table_name="evidence_records")
    op.drop_table("evidence_records")
