"""Prevent duplicate measurements from the same study sample."""

from alembic import op

revision = "20261104_03"
down_revision = "20261104_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("evidence_records") as batch_op:
        batch_op.create_unique_constraint(
            "uq_evidence_study_sample_endpoint",
            ["study_accession", "source_accession", "endpoint_type", "endpoint_name"],
        )


def downgrade() -> None:
    with op.batch_alter_table("evidence_records") as batch_op:
        batch_op.drop_constraint("uq_evidence_study_sample_endpoint", type_="unique")
