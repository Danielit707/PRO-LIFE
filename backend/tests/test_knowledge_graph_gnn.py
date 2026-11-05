import importlib.util
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.main import run_gdf11_kg_gnn_benchmark
from app.ml.knowledge_graph_gnn import build_knowledge_graph_tensors, predict_held_out_sample
from scripts.benchmark_gdf11_graph import GEO_ACCESSION
from scripts.benchmark_gdf11_kg_gnn import evaluate_knowledge_graph_gnn


TORCH_AVAILABLE = importlib.util.find_spec("torch") is not None


def make_rows() -> list[dict[str, object]]:
    rows = []
    for condition_index in range(2):
        condition = f"condition-{condition_index}"
        mode = "administered_protein" if condition_index else "control"
        for replicate in range(4):
            sample = f"sample-{condition_index}-{replicate}"
            for marker_index in range(5):
                rows.append(
                    {
                        "study_accession": GEO_ACCESSION,
                        "sample_accession": sample,
                        "condition_key": condition,
                        "treatment": condition,
                        "control": "matched control",
                        "protein_id": "GDF11" if mode == "administered_protein" else None,
                        "intervention_mode": mode,
                        "endpoint_name": f"marker-{marker_index}",
                        "value": float(marker_index * 10 + condition_index * 5 + replicate),
                        "unit": "normalized counts",
                    }
                )
    return rows


@unittest.skipUnless(TORCH_AVAILABLE, "PyTorch runtime is not installed")
class KnowledgeGraphGNNTests(unittest.TestCase):
    def test_graph_encodes_intervention_modes_and_relation_edges(self) -> None:
        graph = build_knowledge_graph_tensors(make_rows())

        self.assertEqual(graph.sample_modes["sample-1-0"], "administered_protein")
        self.assertEqual(graph.sample_modes["sample-0-0"], "control")
        self.assertEqual(graph.relation_count, 5)
        self.assertEqual(len(graph.measurement_indices), 40)
        self.assertTrue(all(edge.ndim == 2 and edge.shape[0] == 2 for edge in graph.edge_indices))

    def test_held_out_measurements_do_not_influence_predictions(self) -> None:
        rows = make_rows()
        held_out = "sample-1-0"

        predictions = predict_held_out_sample(rows, held_out, epochs=3)
        changed_rows = [
            {
                **row,
                "value": float(row["value"]) + 100000
                if row["sample_accession"] == held_out
                else row["value"],
            }
            for row in rows
        ]
        changed_predictions = predict_held_out_sample(
            changed_rows, held_out, epochs=3
        )

        self.assertEqual(predictions, changed_predictions)
        self.assertEqual(set(predictions), {f"marker-{index}" for index in range(5)})

    def test_reports_gnn_metrics_separately_from_graph_neighbor_baseline(self) -> None:
        rows = make_rows()

        def neighbor_predictor(target, held_out):
            neighbors = [
                row
                for row in rows
                if row["sample_accession"] != held_out
                and row["condition_key"] == target["condition_key"]
                and row["endpoint_name"] == target["endpoint_name"]
            ]
            return sum(float(row["value"]) for row in neighbors) / len(neighbors), len(
                neighbors
            )

        report = evaluate_knowledge_graph_gnn(rows, neighbor_predictor, epochs=2)

        self.assertEqual(report["measurement_count"], 40)
        self.assertTrue(report["knowledge_graph_gnn"]["method"].startswith("two-layer"))
        self.assertFalse(report["knowledge_graph_gnn"]["saved_model_artifact"])
        self.assertEqual(
            report["intervention_mode_counts"],
            {"administered_protein": 4, "control": 4},
        )
        self.assertEqual(len(report["per_marker"]), 5)


class KnowledgeGraphGNNRouteTests(unittest.TestCase):
    def test_api_route_returns_report(self) -> None:
        expected = {"study_accession": GEO_ACCESSION, "measurement_count": 80}
        with patch(
            "scripts.benchmark_gdf11_kg_gnn.run_knowledge_graph_gnn_benchmark",
            return_value=expected,
        ), patch("app.main.RESEARCH_TRAINING_ENABLED", True):
            self.assertEqual(run_gdf11_kg_gnn_benchmark(), expected)

    def test_api_route_surfaces_unavailable_backend(self) -> None:
        with patch(
            "scripts.benchmark_gdf11_kg_gnn.run_knowledge_graph_gnn_benchmark",
            side_effect=RuntimeError("Neo4j is offline"),
        ), patch("app.main.RESEARCH_TRAINING_ENABLED", True):
            with self.assertRaises(HTTPException) as raised:
                run_gdf11_kg_gnn_benchmark()

        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("knowledge-graph GNN unavailable", raised.exception.detail)

    def test_api_route_requires_local_research_flag(self) -> None:
        with (
            patch("app.main.RESEARCH_TRAINING_ENABLED", False),
            patch(
                "scripts.benchmark_gdf11_kg_gnn.run_knowledge_graph_gnn_benchmark"
            ) as benchmark,
        ):
            with self.assertRaises(HTTPException) as raised:
                run_gdf11_kg_gnn_benchmark()

        self.assertEqual(raised.exception.status_code, 403)
        benchmark.assert_not_called()


if __name__ == "__main__":
    unittest.main()
