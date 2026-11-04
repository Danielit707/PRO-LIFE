import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import import_geo_senescence_reference as importer
from scripts.import_geo_senescence_reference import (
    GEO_ACCESSION,
    GeoImportError,
    build_evidence_records,
)


SOFT_FIXTURE = """^SERIES = GSE332751
^SAMPLE = GSM1
!Sample_title = UC-MSC P2 biological replicate 1
!Sample_geo_accession = GSM1
!Sample_characteristics_ch1 = tissue: Umbilical cord
!Sample_characteristics_ch1 = cell type: Mesenchymal stem cell
!Sample_treatment_protocol_ch1 = No external treatment.
!Sample_data_processing = TPM normalization.
^SAMPLE = GSM2
!Sample_title = UC-MSC P8 biological replicate 1
!Sample_geo_accession = GSM2
!Sample_characteristics_ch1 = tissue: Umbilical cord
!Sample_characteristics_ch1 = cell type: Mesenchymal stem cell
!Sample_treatment_protocol_ch1 = No external treatment.
!Sample_data_processing = TPM normalization.
"""

MATRIX_FIXTURE = """gene_id\tgene_symbol\tP2_1\tP8_1
ENSG1\tCDKN1A\t10\t12
ENSG2\tCDKN2A\t5\t6
ENSG3\tCDKN2B\t2\t3
ENSG4\tIL6\t20\t25
ENSG5\tCXCL8\t30\t35
"""


class GeoSenescenceImportTests(unittest.TestCase):
    def test_builds_gene_resolved_draft_evidence_per_sample(self) -> None:
        records = build_evidence_records(
            SOFT_FIXTURE,
            MATRIX_FIXTURE,
            retrieved_at=datetime(2026, 11, 4, tzinfo=timezone.utc),
        )

        self.assertEqual(len(records), 10)
        p21_p8 = next(
            record
            for record in records
            if record["endpoint_name"].startswith("CDKN1A")
            and record["source_accession"] == "GSM2"
        )
        self.assertEqual(p21_p8["value"], 12.0)
        self.assertEqual(p21_p8["unit"], "TPM")
        self.assertEqual(p21_p8["study_accession"], GEO_ACCESSION)
        self.assertEqual(p21_p8["tissue"], "Umbilical cord")
        self.assertEqual(p21_p8["cell_type"], "Mesenchymal stem cell")
        self.assertEqual(
            p21_p8["treatment"],
            "Serial passage, P8; no external treatment",
        )
        self.assertIn("not a protein-treatment", p21_p8["protocol"])
        self.assertIn("No external treatment", p21_p8["protocol"])
        self.assertIn("no separate data license stated", p21_p8["source_license"])
        cdkn2a = next(
            record for record in records if record["endpoint_name"].startswith("CDKN2A")
        )
        self.assertIn("not isoform-specific", cdkn2a["endpoint_name"])

    def test_requires_exact_sample_and_matrix_column_mapping(self) -> None:
        with self.assertRaisesRegex(GeoImportError, "does not match"):
            build_evidence_records(
                SOFT_FIXTURE.replace("UC-MSC P8", "UC-MSC P9"),
                MATRIX_FIXTURE,
            )

    def test_rejects_missing_marker_and_invalid_tpm(self) -> None:
        with self.assertRaisesRegex(GeoImportError, "missing required markers"):
            build_evidence_records(
                SOFT_FIXTURE,
                MATRIX_FIXTURE.replace("ENSG5\tCXCL8\t30\t35\n", ""),
            )

        with self.assertRaisesRegex(GeoImportError, "is invalid"):
            build_evidence_records(
                SOFT_FIXTURE,
                MATRIX_FIXTURE.replace("ENSG4\tIL6\t20\t25", "ENSG4\tIL6\tNaN\t25"),
            )

    def test_rejects_duplicate_samples_mapped_to_same_matrix_column(self) -> None:
        duplicate_soft = SOFT_FIXTURE + """^SAMPLE = GSM3
!Sample_geo_accession = GSM3
!Sample_title = UC-MSC P8 biological replicate 1
"""
        with self.assertRaisesRegex(GeoImportError, "Multiple GEO samples"):
            build_evidence_records(duplicate_soft, MATRIX_FIXTURE)

    def test_cli_can_save_payload_for_review_without_submitting(self) -> None:
        with TemporaryDirectory() as directory:
            output_path = Path(directory) / "evidence.json"
            with patch.object(
                importer,
                "prepare_payload",
                return_value={"records": [{"review_status": "draft"}]},
            ):
                result = importer.main(["--output", str(output_path)])

            self.assertEqual(result, 0)
            self.assertEqual(
                json.loads(output_path.read_text(encoding="utf-8")),
                {"records": [{"review_status": "draft"}]},
            )


if __name__ == "__main__":
    unittest.main()
