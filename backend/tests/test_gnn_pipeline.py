import importlib.util
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.ml.gnn_model import (
    GNNArtifactError,
    GNNUnavailableError,
    ProteinContactGNN,
    _split_examples_by_study_and_protein,
)
from app.ml.pipeline import GNNPipeline


class ProteinContactGraphTests(unittest.TestCase):
    def test_creates_residue_contact_graph_and_sequential_edges(self) -> None:
        pipeline = GNNPipeline(artifact_path="missing-model.pt")

        graph = pipeline.coords_to_graph(
            "ACD",
            [[0, 0, 0], [1, 0, 0], [20, 0, 0]],
        )

        self.assertEqual(graph.num_nodes, 3)
        self.assertEqual(graph.edges, [(0, 1), (1, 2)])
        self.assertEqual(graph.edge_distances[(0, 1)], 1.0)
        self.assertEqual(graph.edge_distances[(1, 2)], 19.0)

    def test_rejects_invalid_sequence_coordinate_alignment_and_nonfinite_values(self) -> None:
        pipeline = GNNPipeline(artifact_path="missing-model.pt")
        with self.assertRaisesRegex(ValueError, "standard one-letter"):
            pipeline.coords_to_graph("ACX", [[0, 0, 0]] * 3)
        with self.assertRaisesRegex(ValueError, "one C-alpha"):
            pipeline.coords_to_graph("ACD", [[0, 0, 0]] * 2)
        with self.assertRaisesRegex(ValueError, "finite"):
            pipeline.coords_to_graph("AC", [[0, 0, 0], [math.inf, 0, 0]])

    def test_rejects_unreasonably_dense_graphs(self) -> None:
        pipeline = GNNPipeline(artifact_path="missing-model.pt")
        sequence = "A" * 450
        coordinates = [[0, 0, 0] for _ in sequence]

        with self.assertRaisesRegex(ValueError, "safety limit"):
            pipeline.coords_to_graph(sequence, coordinates)

    def test_inference_is_explicitly_unavailable_without_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            pipeline = GNNPipeline(artifact_path=Path(directory) / "missing.pt")

            self.assertFalse(pipeline.status()["available"])
            with self.assertRaisesRegex(GNNArtifactError, "No compatible trained"):
                pipeline.infer("AC", [[0, 0, 0], [1, 0, 0]])

    def test_training_rejects_too_few_distinct_proteins_before_loading_torch(self) -> None:
        model = ProteinContactGNN("missing.pt")
        examples = [
            {"protein_id": f"p{i}", "sequence": "AC", "coordinates": [], "value": 0.5}
            for i in range(9)
        ]

        with self.assertRaisesRegex(ValueError, "At least 10 distinct proteins"):
            model.train(
                examples,
                graph_builder=lambda **_: None,
                version="test",
                endpoint_type="senescence_marker",
                endpoint_name="p21",
                unit="normalized counts",
            )

    def test_validation_split_keeps_studies_and_proteins_disjoint(self) -> None:
        examples = [
            {
                "protein_id": f"protein-{study}-{replicate}",
                "study_accession": f"study-{study}",
                "source_accession": f"sample-{study}-{replicate}",
                "value": 0.1 * (study + replicate),
            }
            for study in range(5)
            for replicate in range(2)
        ]

        training, validation = _split_examples_by_study_and_protein(examples, seed=7)

        self.assertTrue(
            {row["protein_id"] for row in training}.isdisjoint(
                row["protein_id"] for row in validation
            )
        )
        self.assertTrue(
            {row["study_accession"] for row in training}.isdisjoint(
                row["study_accession"] for row in validation
            )
        )

    def test_single_study_cannot_be_used_for_independent_validation(self) -> None:
        examples = [
            {
                "protein_id": f"protein-{index}",
                "study_accession": "one-study",
                "source_accession": f"sample-{index}",
                "value": 0.5,
            }
            for index in range(10)
        ]

        training, validation = _split_examples_by_study_and_protein(examples, seed=7)

        self.assertEqual(len(training), len(examples))
        self.assertEqual(validation, [])

    def test_missing_optional_torch_has_actionable_error(self) -> None:
        real_import = __import__

        def import_without_torch(name, *args, **kwargs):
            if name == "torch":
                raise ImportError("torch unavailable for test")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=import_without_torch):
            with self.assertRaisesRegex(GNNUnavailableError, "requirements-ml.txt"):
                from app.ml.gnn_model import _torch_module

                _torch_module()

    def test_existing_artifact_without_optional_runtime_is_reported_not_hidden(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "model.pt"
            artifact.write_bytes(b"placeholder")
            with patch(
                "app.ml.gnn_model._torch_module",
                side_effect=GNNUnavailableError("Install the optional runtime."),
            ):
                model = ProteinContactGNN(artifact)

        self.assertFalse(model.is_loaded)
        self.assertEqual(model.load_error, "Install the optional runtime.")

    @unittest.skipUnless(importlib.util.find_spec("torch"), "optional PyTorch runtime is absent")
    def test_training_saves_reloadable_versioned_model_and_predicts_in_target_units(self) -> None:
        examples = [
            {
                "protein_id": f"protein-{index}",
                "study_accession": f"study-{index}",
                "source_accession": f"sample-{index}",
                "sequence": "ACD",
                "coordinates": [[0, 0, 0], [1, 0, 0], [2, 1, 0]],
                "value": 10.0 + index,
            }
            for index in range(10)
        ]
        with tempfile.TemporaryDirectory() as directory:
            active_artifact = Path(directory) / "protein.pt"
            pipeline = GNNPipeline(artifact_path=active_artifact)
            result = pipeline.train(
                examples,
                version="integration-test",
                endpoint_type="senescence_marker",
                endpoint_name="CDKN1A",
                unit="normalized counts",
                seed=7,
            )
            reloaded_pipeline = GNNPipeline(artifact_path=active_artifact)

            prediction = reloaded_pipeline.infer(
                "ACD",
                [[0, 0, 0], [1, 0, 0], [2, 1, 0]],
            )
            active_artifact_exists = active_artifact.is_file()
            versioned_artifact_exists = Path(result["versioned_artifact_path"]).is_file()

        self.assertTrue(active_artifact_exists)
        self.assertTrue(versioned_artifact_exists)
        self.assertEqual(prediction["unit"], "normalized counts")
        self.assertEqual(prediction["model_version"], "integration-test")
        self.assertTrue(math.isfinite(prediction["value"]))
        self.assertGreaterEqual(prediction["uncertainty_rmse"], 0.0)


if __name__ == "__main__":
    unittest.main()
