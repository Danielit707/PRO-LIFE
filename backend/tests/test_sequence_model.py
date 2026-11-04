import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from app.main import require_research_training_enabled
from app.ml.sequence_model import (
    SequenceRejuvenationModel,
    split_examples_by_protein,
    versioned_artifact_path,
)


def make_examples(protein_count: int) -> list[dict[str, object]]:
    amino_acids = "ACDEFGHIKLMNPQRSTVWY"
    return [
        {
            "protein_id": f"protein-{protein_id}",
            "sequence": amino_acids[protein_id % len(amino_acids)] * 40
            + amino_acids[(protein_id + 1) % len(amino_acids)] * 10,
            "outcome": protein_id / max(protein_count, 1),
            "toxicity": (protein_count - protein_id) / max(protein_count, 1),
            "evidence_quality": 1.0,
        }
        for protein_id in range(protein_count)
    ]


class ProteinGroupSplitTests(unittest.TestCase):
    def test_split_is_deterministic_and_keeps_proteins_disjoint(self) -> None:
        examples = make_examples(12)
        first_training, first_validation = split_examples_by_protein(examples)
        second_training, second_validation = split_examples_by_protein(examples)

        self.assertEqual(first_training, second_training)
        self.assertEqual(first_validation, second_validation)
        self.assertTrue(first_validation)
        self.assertTrue(
            {example["protein_id"] for example in first_training}.isdisjoint(
                example["protein_id"] for example in first_validation
            )
        )
        self.assertEqual(len(first_training) + len(first_validation), len(examples))

    def test_all_rows_for_protein_stay_in_same_partition(self) -> None:
        examples = make_examples(10)
        examples.append({**examples[0], "assay": "second-assay"})

        training, validation = split_examples_by_protein(examples)
        partitions: dict[object, set[str]] = {}
        for example in training:
            partitions.setdefault(example["protein_id"], set()).add("training")
        for example in validation:
            partitions.setdefault(example["protein_id"], set()).add("validation")

        self.assertTrue(all(len(partition) == 1 for partition in partitions.values()))
        self.assertEqual(len(training) + len(validation), len(examples))

    def test_fewer_than_three_proteins_has_no_holdout(self) -> None:
        examples = make_examples(2)

        training, validation = split_examples_by_protein(examples)

        self.assertEqual(training, examples)
        self.assertEqual(validation, [])

    def test_validation_fraction_must_be_between_zero_and_one(self) -> None:
        with self.assertRaises(ValueError):
            split_examples_by_protein(make_examples(3), validation_fraction=1.0)


class ModelEvaluationTests(unittest.TestCase):
    def test_fit_and_holdout_metrics_cover_outcome_and_toxicity(self) -> None:
        examples = make_examples(12)
        training, validation = split_examples_by_protein(examples)
        model = SequenceRejuvenationModel()

        training_metrics = model.fit(training, "test-model")
        validation_metrics = model.evaluate(validation)

        self.assertIn("training_outcome_mae", training_metrics)
        self.assertIn("training_outcome_rmse", training_metrics)
        self.assertIn("training_toxicity_mae", training_metrics)
        self.assertIn("training_toxicity_rmse", training_metrics)
        self.assertEqual(
            set(validation_metrics),
            {"outcome_mae", "outcome_rmse", "toxicity_mae", "toxicity_rmse"},
        )
        self.assertTrue(all(value >= 0.0 for value in validation_metrics.values()))

    def test_evaluation_requires_examples(self) -> None:
        model = SequenceRejuvenationModel()

        with self.assertRaises(ValueError):
            model.evaluate([])

    def test_versioned_artifact_paths_are_distinct(self) -> None:
        with patch("app.ml.sequence_model.default_artifact_path") as default_path:
            default_path.return_value = Path("models/rejuvenation-baseline.json")
            first = versioned_artifact_path("run-one")
            second = versioned_artifact_path("run-two")

        self.assertNotEqual(first, second)
        self.assertEqual(first.name, "rejuvenation-baseline-run-one.json")

    def test_saved_model_can_be_loaded_for_candidate_ranking(self) -> None:
        examples = make_examples(3)
        model = SequenceRejuvenationModel()
        model.fit(examples, "persisted-model")

        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "model.json"
            model.save(artifact)
            loaded = SequenceRejuvenationModel(str(artifact))

        self.assertEqual(loaded.version, "persisted-model")
        sequence = str(examples[0]["sequence"])
        self.assertEqual(loaded.predict(sequence), model.predict(sequence))


class ResearchTrainingGateTests(unittest.TestCase):
    def test_training_is_rejected_when_feature_flag_is_disabled(self) -> None:
        with patch("app.main.RESEARCH_TRAINING_ENABLED", False):
            with self.assertRaises(HTTPException) as raised:
                require_research_training_enabled()

        self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
