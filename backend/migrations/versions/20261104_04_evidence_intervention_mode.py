"""Add an explicit intervention modality to evidence records."""

from alembic import op
import sqlalchemy as sa

revision = "20261104_04"
down_revision = "20261104_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "evidence_records",
        sa.Column("intervention_mode", sa.String(length=32), nullable=True),
    )
    op.create_check_constraint(
        "ck_evidence_intervention_mode",
        "evidence_records",
        "intervention_mode IS NULL OR intervention_mode IN "
        "('administered_protein', 'genetic_perturbation', 'control')",
    )
    op.execute(
        """
        UPDATE evidence_records
        SET intervention_mode = CASE
            WHEN protein_id IS NOT NULL THEN 'administered_protein'
            ELSE 'control'
        END
        WHERE study_accession = 'GSE287646'
          AND intervention_mode IS NULL
        """
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_evidence_intervention_mode",
        "evidence_records",
        type_="check",
    )
    op.drop_column("evidence_records", "intervention_mode")
