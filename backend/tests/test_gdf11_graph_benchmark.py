import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.main import run_gdf11_graph_benchmark
from scripts.benchmark_gdf11_graph import (
    GEO_ACCESSION,
    build_graph_rows,
    evaluate_leave_one_sample_out,
)


MARKERS = [f"marker-{index}" for index in range(5)]
CONDITIONS = [
    ("No treatment", "No-treatment control"),
    ("GDF11", "Non-senescent matched control"),
    ("MMC", "No-GDF11 senescent control"),
    ("MMC + GDF11", "MMC-induced no-GDF11 control"),
]


def make_records() -> list[dict[str, object]]:
    records = []
    for condition_index, (treatment, control) in enumerate(CONDITIONS):
        for replicate in range(4):
            accession = f"GSM-{condition_index}-{replicate}"
            for marker_index, marker in enumerate(MARKERS):
                records.append(
                    {
                        "study_accession": GEO_ACCESSION,
                        "source_accession": accession,
                        "endpoint_name": marker,
                        "value": marker_index * 10 + condition_index * 5 + replicate * 0.1,
                        "unit": "normalized counts",
                        "treatment": treatment,
                        "control": control,
                        "review_status": "draft",
                        "source_url": "https://example.test/geo",
                        "source_license": "review pending",
                    }
                )
    return records


class Gdf11GraphBenchmarkTests(unittest.TestCase):
    def test_graph_rows_preserve_condition_and_metadata(self) -> None:
        rows = build_graph_rows(make_records())

        self.assertEqual(len(rows), 80)
        self.assertEqual(len({row["sample_accession"] for row in rows}), 16)
        self.assertEqual(len({row["condition_key"] for row in rows}), 4)
        self.assertTrue(all(row["review_status"] == "draft" for row in rows))

    def test_graph_holdout_excludes_entire_sample_and_beats_global_mean_on_fixture(self) -> None:
        rows = build_graph_rows(make_records())
        graph_calls = []

        def condition_neighbor_prediction(target, held_out_sample):
            graph_calls.append(held_out_sample)
            neighbors = [
                row
                for row in rows
                if row["sample_accession"] != held_out_sample
                and row["condition_key"] == target["condition_key"]
                and row["endpoint_name"] == target["endpoint_name"]
            ]
            return (
                sum(float(row["value"]) for row in neighbors) / len(neighbors),
                len(neighbors),
            )

        report = evaluate_leave_one_sample_out(rows, condition_neighbor_prediction)

        self.assertEqual(report["sample_count"], 16)
        self.assertEqual(report["measurement_count"], 80)
        self.assertEqual(len(set(graph_calls)), 16)
        self.assertTrue(
            all(condition["sample_count"] == 4 for condition in report["conditions"])
        )
        self.assertGreater(report["mae_improvement_percent"], 0)
        self.assertIn("mae", report["macro_average_marker_improvement_percent"])
        self.assertIn("raw count scale", report["aggregate_metric_caveat"])
        self.assertEqual(report["independent_studies"], 1)
        self.assertEqual(report["review_status"], "research_only; source records remain drafts")
        self.assertEqual(len(report["first_gdf11_condition_predictions"]), 5)

    def test_rejects_incomplete_or_wrong_study_data(self) -> None:
        with self.assertRaisesRegex(ValueError, "Expected 16 samples"):
            build_graph_rows(make_records()[:-5])

        wrong_study = make_records()
        wrong_study[0]["study_accession"] = "GSE-other"
        with self.assertRaisesRegex(ValueError, "Only GSE287646"):
            build_graph_rows(wrong_study)

    def test_api_route_runs_benchmark_and_returns_report(self) -> None:
        expected = {"study_accession": GEO_ACCESSION, "measurement_count": 80}
        with patch(
            "scripts.benchmark_gdf11_graph.run_benchmark", return_value=expected
        ):
            self.assertEqual(run_gdf11_graph_benchmark(), expected)

    def test_api_route_reports_unavailable_neo4j(self) -> None:
        with patch(
            "scripts.benchmark_gdf11_graph.run_benchmark",
            side_effect=RuntimeError("Neo4j is offline"),
        ):
            with self.assertRaises(HTTPException) as raised:
                run_gdf11_graph_benchmark()

        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("benchmark unavailable", raised.exception.detail)


if __name__ == "__main__":
    unittest.main()
