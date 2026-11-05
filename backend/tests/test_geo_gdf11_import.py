import math
import unittest
from datetime import datetime, timezone

from scripts.import_geo_gdf11_senescence import (
    GEO_ACCESSION,
    GeoImportError,
    build_evidence_records,
)


MARKERS = {
    "ENSG00000124762": "CDKN1A",
    "ENSG00000147889": "CDKN2A",
    "ENSG00000147883": "CDKN2B",
    "ENSG00000136244": "IL6",
    "ENSG00000169429": "CXCL8",
}


def make_fixture() -> tuple[str, str, dict[str, tuple[str, str]]]:
    groups = [
        ("-", "-", "no treatment"),
        ("-", "+", "GDF11"),
        ("+", "-", "MMC"),
        ("+", "+", "MMC+GDF11"),
    ]
    samples: dict[str, tuple[str, str]] = {}
    soft_lines = ["^SERIES = GSE287646"]
    columns = []
    for group_index, (mmc, gdf11, condition) in enumerate(groups):
        for replicate in range(1, 5):
            number = group_index * 4 + replicate
            accession = f"GSM{number}"
            library = f"lib_{number}"
            samples[accession] = (library, condition)
            columns.append(library)
            soft_lines.extend(
                [
                    f"^SAMPLE = {accession}",
                    f"!Sample_title = MCS, MMC{mmc}/GDF{gdf11}, rep{replicate}",
                    f"!Sample_geo_accession = {accession}",
                    f"!Sample_description = Library name: {library}",
                    "!Sample_characteristics_ch1 = tissue: Adipose",
                    "!Sample_characteristics_ch1 = cell type: MSCs",
                    "!Sample_treatment_protocol_ch1 = Cells were treated as indicated.",
                ]
            )

    matrix_lines = ["Geneid\t" + "\t".join(columns)]
    for marker_index, gene_id in enumerate(MARKERS):
        counts = [str(100 + (marker_index * 7) + index) for index in range(16)]
        matrix_lines.append(f"{gene_id}\t" + "\t".join(counts))
    return "\n".join(soft_lines), "\n".join(matrix_lines), samples


class Gdf11GeoImportTests(unittest.TestCase):
    def test_builds_all_gene_sample_records_with_gsm_mapping_and_provenance(self) -> None:
        soft, matrix, samples = make_fixture()
        records = build_evidence_records(
            soft,
            matrix,
            retrieved_at=datetime(2026, 11, 4, tzinfo=timezone.utc),
        )

        self.assertEqual(len(records), 80)
        self.assertEqual({row["study_accession"] for row in records}, {GEO_ACCESSION})
        self.assertEqual({row["unit"] for row in records}, {"median-ratio normalized counts"})
        self.assertEqual({row["source_name"] for row in records}, {"NCBI Gene Expression Omnibus"})
        self.assertTrue(all("research_only" not in row for row in records))
        for row in records:
            library, condition = samples[row["source_accession"]]
            self.assertEqual(library, f"lib_{row['source_accession'][3:]}")
            self.assertEqual(row["timepoint"], "10 days")
            self.assertTrue(math.isfinite(float(row["value"])))
            if condition in {"GDF11", "MMC+GDF11"}:
                self.assertEqual(row["protein_id"], "GDF11")
                self.assertEqual(row["intervention_mode"], "administered_protein")
            else:
                self.assertIsNone(row["protein_id"])
                self.assertEqual(row["intervention_mode"], "control")
            self.assertIn("not a DESeq2 differential-expression result", row["protocol"])

    def test_rejects_mismatched_library_name_and_duplicate_gene_rows(self) -> None:
        soft, matrix, _ = make_fixture()
        with self.assertRaisesRegex(GeoImportError, "do not match"):
            build_evidence_records(soft, matrix.replace("lib_1", "unknown", 1))

        duplicate_matrix = matrix + "\n" + matrix.splitlines()[1]
        with self.assertRaisesRegex(GeoImportError, "duplicate gene ID"):
            build_evidence_records(soft, duplicate_matrix)

    def test_rejects_negative_counts(self) -> None:
        soft, matrix, _ = make_fixture()
        with self.assertRaisesRegex(GeoImportError, "negative counts"):
            build_evidence_records(soft, matrix.replace("\t100\t", "\t-100\t", 1))


if __name__ == "__main__":
    unittest.main()
