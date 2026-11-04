"""Optional PyTorch residue-contact GNN for one endpoint-specific regression task."""

from __future__ import annotations

import math
import os
import random
import tempfile
from pathlib import Path
from typing import Any

AMINO_ACIDS = "ACDEFGHIKLMNPQRSTVWY"
HIDDEN_DIMENSION = 64
MESSAGE_PASSING_LAYERS = 3
RADIAL_BASIS_COUNT = 8
TRAINING_EPOCHS = 100
MIN_DISTINCT_PROTEINS = 10
DEFAULT_CONTACT_CUTOFF_ANGSTROM = 8.0


class GNNUnavailableError(RuntimeError):
    pass


class GNNArtifactError(RuntimeError):
    pass


def _torch_module():
    try:
        import torch
        from torch import nn
    except ImportError as exc:
        raise GNNUnavailableError(
            "The optional PyTorch runtime is not installed. Install backend/requirements-ml.txt "
            "and rebuild the backend with INSTALL_ML_DEPS=true."
        ) from exc

    class ContactMessageLayer(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.message = nn.Linear(HIDDEN_DIMENSION + RADIAL_BASIS_COUNT, HIDDEN_DIMENSION)
            self.update = nn.Linear(HIDDEN_DIMENSION * 2, HIDDEN_DIMENSION)
            self.norm = nn.LayerNorm(HIDDEN_DIMENSION)

        def forward(self, nodes, edge_index, edge_features):
            source, target = edge_index
            messages = torch.relu(
                self.message(torch.cat((nodes[source], edge_features), dim=1))
            )
            aggregated = torch.zeros_like(nodes)
            aggregated.index_add_(0, target, messages)
            degree = torch.zeros(
                (nodes.shape[0], 1), dtype=nodes.dtype, device=nodes.device
            )
            degree.index_add_(
                0,
                target,
                torch.ones((target.shape[0], 1), dtype=nodes.dtype, device=nodes.device),
            )
            aggregated = aggregated / degree.clamp(min=1.0)
            update = torch.relu(self.update(torch.cat((nodes, aggregated), dim=1)))
            return self.norm(nodes + update)

    class ProteinContactGNN(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.input = nn.Linear(len(AMINO_ACIDS), HIDDEN_DIMENSION)
            self.layers = nn.ModuleList(
                ContactMessageLayer() for _ in range(MESSAGE_PASSING_LAYERS)
            )
            self.output = nn.Sequential(
                nn.Linear(HIDDEN_DIMENSION, HIDDEN_DIMENSION // 2),
                nn.ReLU(),
                nn.Linear(HIDDEN_DIMENSION // 2, 1),
            )

        def forward(self, node_features, edge_index, edge_features):
            nodes = torch.relu(self.input(node_features))
            for layer in self.layers:
                nodes = layer(nodes, edge_index, edge_features)
            pooled = nodes.mean(dim=0)
            return self.output(pooled).squeeze(-1)

    return torch, ProteinContactGNN


def _node_tensor(sequence: str, torch):
    indices = {amino_acid: index for index, amino_acid in enumerate(AMINO_ACIDS)}
    features = torch.zeros((len(sequence), len(AMINO_ACIDS)), dtype=torch.float32)
    for row, amino_acid in enumerate(sequence):
        features[row, indices[amino_acid]] = 1.0
    return features


def _edge_tensors(graph, torch):
    directed_edges = []
    distances = []
    for left, right in graph.edges:
        distance = graph.edge_distances[(left, right)]
        directed_edges.extend(((left, right), (right, left)))
        distances.extend((distance, distance))
    if not directed_edges:
        raise ValueError("protein graph has no edges")

    edge_index = torch.tensor(directed_edges, dtype=torch.long).t().contiguous()
    distance_tensor = torch.tensor(distances, dtype=torch.float32).unsqueeze(1)
    centers = torch.linspace(
        0.0, graph.cutoff_angstrom, RADIAL_BASIS_COUNT, dtype=torch.float32
    ).unsqueeze(0)
    width = graph.cutoff_angstrom / max(RADIAL_BASIS_COUNT - 1, 1)
    edge_features = torch.exp(-((distance_tensor - centers) / width) ** 2)
    return edge_index, edge_features


def _prepare_graph(example: dict[str, Any], graph_builder, torch):
    sequence = "".join(str(example["sequence"]).upper().split())
    graph = graph_builder(sequence=sequence, coords=example["coordinates"])
    return (
        _node_tensor(sequence, torch),
        *_edge_tensors(graph, torch),
    )


def _metrics(actual: list[float], predicted: list[float]) -> dict[str, float]:
    if not actual or len(actual) != len(predicted):
        raise ValueError("actual and predicted values must have the same nonzero length")
    errors = [target - prediction for target, prediction in zip(actual, predicted)]
    return {
        "mae": round(sum(abs(error) for error in errors) / len(errors), 6),
        "rmse": round(math.sqrt(sum(error * error for error in errors) / len(errors)), 6),
    }


def _target_scaling(examples: list[dict[str, Any]]) -> tuple[float, float]:
    values = [float(example["value"]) for example in examples]
    center = sum(values) / len(values)
    variance = sum((value - center) ** 2 for value in values) / len(values)
    scale = math.sqrt(variance)
    return center, scale if scale > 1e-12 else 1.0


def _split_examples_by_study_and_protein(
    examples: list[dict[str, Any]], seed: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    parent = list(range(len(examples)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(first: int, second: int) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parent[second_root] = first_root

    protein_rows: dict[str, int] = {}
    study_rows: dict[str, int] = {}
    for index, example in enumerate(examples):
        protein_id = str(example["protein_id"]).strip()
        study_accession = str(example.get("study_accession", "")).strip()
        source_accession = str(example.get("source_accession", "")).strip()
        if not protein_id or not study_accession or not source_accession:
            raise ValueError(
                "every training example requires protein_id, study_accession, "
                "and source_accession"
            )
        for value, rows in (
            (protein_id, protein_rows),
            (study_accession, study_rows),
        ):
            if value in rows:
                union(index, rows[value])
            else:
                rows[value] = index

    groups: dict[int, list[dict[str, Any]]] = {}
    for index, example in enumerate(examples):
        groups.setdefault(find(index), []).append(example)
    if len(groups) < 3:
        return list(examples), []

    group_values = list(groups.values())
    random.Random(seed).shuffle(group_values)
    validation_count = min(max(1, math.ceil(len(group_values) * 0.2)), len(group_values) - 1)
    validation_groups = group_values[:validation_count]
    training_groups = group_values[validation_count:]
    training = [example for group in training_groups for example in group]
    validation = [example for group in validation_groups for example in group]
    return training, validation


class ProteinContactGNN:
    def __init__(
        self,
        artifact_path: str | Path,
        cutoff_angstrom: float = DEFAULT_CONTACT_CUTOFF_ANGSTROM,
    ) -> None:
        self.artifact_path = Path(artifact_path)
        self.cutoff_angstrom = cutoff_angstrom
        self.version: str | None = None
        self.endpoint_type: str | None = None
        self.endpoint_name: str | None = None
        self.unit: str | None = None
        self.validation_rmse: float | None = None
        self.target_center: float | None = None
        self.target_scale: float | None = None
        self.load_error: str | None = None
        self._model = None
        if self.artifact_path.is_file():
            try:
                self._load()
            except GNNUnavailableError as exc:
                self.load_error = str(exc)

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def train(
        self,
        examples: list[dict[str, Any]],
        *,
        graph_builder,
        version: str,
        endpoint_type: str,
        endpoint_name: str,
        unit: str,
        seed: int = 42,
        epochs: int = TRAINING_EPOCHS,
    ) -> dict[str, Any]:
        if len({str(example["protein_id"]) for example in examples}) < MIN_DISTINCT_PROTEINS:
            raise ValueError(
                f"At least {MIN_DISTINCT_PROTEINS} distinct proteins are required "
                "for a protein-group holdout."
            )
        if not endpoint_name.strip() or not unit.strip():
            raise ValueError("endpoint_name and unit are required.")
        values = [float(example["value"]) for example in examples]
        if any(not math.isfinite(value) for value in values):
            raise ValueError("training values must be finite.")

        training_examples, validation_examples = _split_examples_by_study_and_protein(
            examples, seed
        )
        if not validation_examples:
            raise ValueError(
                "A study- and protein-group validation split requires at least three "
                "independent groups with no shared study or protein IDs."
            )
        torch, model_factory = _torch_module()
        validation_center, validation_scale = _target_scaling(training_examples)
        torch.manual_seed(seed)
        validation_model = model_factory()
        self._fit_model(
            validation_model,
            training_examples,
            graph_builder=graph_builder,
            torch=torch,
            epochs=epochs,
            target_center=validation_center,
            target_scale=validation_scale,
        )
        validation_predictions = self._predict_examples(
            validation_model,
            validation_examples,
            graph_builder=graph_builder,
            torch=torch,
            target_center=validation_center,
            target_scale=validation_scale,
        )
        validation_values = [float(example["value"]) for example in validation_examples]
        validation_metrics = _metrics(validation_values, validation_predictions)

        torch.manual_seed(seed)
        model = model_factory()
        target_center, target_scale = _target_scaling(examples)
        training_metrics = self._fit_model(
            model,
            examples,
            graph_builder=graph_builder,
            torch=torch,
            epochs=epochs,
            target_center=target_center,
            target_scale=target_scale,
        )
        versioned_path = self.artifact_path.with_name(
            f"{self.artifact_path.stem}-{version}{self.artifact_path.suffix}"
        )
        training_sources = sorted(
            {
                f"{example['study_accession']}:{example['source_accession']}"
                for example in examples
                if example.get("study_accession") and example.get("source_accession")
            }
        )
        self._save(
            model,
            torch=torch,
            version=version,
            endpoint_type=endpoint_type,
            endpoint_name=endpoint_name,
            unit=unit,
            validation_rmse=validation_metrics["rmse"],
            protein_count=len({str(example["protein_id"]) for example in examples}),
            example_count=len(examples),
            training_sources=training_sources,
            versioned_path=versioned_path,
            target_center=target_center,
            target_scale=target_scale,
            cutoff_angstrom=self.cutoff_angstrom,
        )
        self._model = model
        self.version = version
        self.endpoint_type = endpoint_type
        self.endpoint_name = endpoint_name
        self.unit = unit
        self.validation_rmse = validation_metrics["rmse"]
        self.target_center = target_center
        self.target_scale = target_scale
        return {
            "version": version,
            "endpoint_type": endpoint_type,
            "endpoint_name": endpoint_name,
            "unit": unit,
            "example_count": len(examples),
            "protein_count": len({str(example["protein_id"]) for example in examples}),
            "validation": {
                "method": "deterministic split grouped by connected study/protein IDs",
                "seed": seed,
                "example_count": len(validation_examples),
                "protein_count": len({str(row["protein_id"]) for row in validation_examples}),
                "study_count": len(
                    {str(row["study_accession"]) for row in validation_examples}
                ),
                "metrics": validation_metrics,
            },
            "final_training_metrics": training_metrics,
            "training_sources": training_sources,
            "artifact_path": str(self.artifact_path),
            "versioned_artifact_path": str(versioned_path),
            "scientific_status": "research_only",
        }

    def predict(
        self,
        *,
        sequence: str,
        coordinates: list[list[float]],
        graph_builder,
    ) -> dict[str, Any]:
        if self._model is None:
            raise GNNArtifactError("No trained GNN artifact is available.")
        torch, _ = _torch_module()
        graph = {
            "sequence": "".join(sequence.upper().split()),
            "coordinates": coordinates,
        }
        inputs = _prepare_graph(graph, graph_builder, torch)
        self._model.eval()
        with torch.no_grad():
            normalized_value = float(self._model(*inputs).item())
        value = normalized_value * float(self.target_scale) + float(self.target_center)
        return {
            "value": round(value, 6),
            "unit": self.unit,
            "endpoint_type": self.endpoint_type,
            "endpoint_name": self.endpoint_name,
            "uncertainty_rmse": self.validation_rmse,
            "model_version": self.version,
            "scientific_status": "research_only",
        }

    def _fit_model(
        self,
        model,
        examples: list[dict[str, Any]],
        *,
        graph_builder,
        torch,
        epochs: int,
        target_center: float,
        target_scale: float,
        cutoff_angstrom: float,
    ) -> dict[str, float]:
        optimizer = torch.optim.Adam(model.parameters(), lr=0.001, weight_decay=1e-4)
        prepared = [
            (_prepare_graph(example, graph_builder, torch), float(example["value"]))
            for example in examples
        ]
        model.train()
        for _ in range(epochs):
            for inputs, target in prepared:
                optimizer.zero_grad()
                prediction = model(*inputs)
                normalized_target = (target - target_center) / target_scale
                loss = (
                    prediction - torch.tensor(normalized_target, dtype=torch.float32)
                ) ** 2
                loss.backward()
                optimizer.step()
        predictions = self._predict_prepared(model, prepared, torch=torch)
        return _metrics(
            [target for _, target in prepared],
            [prediction * target_scale + target_center for prediction in predictions],
        )

    @staticmethod
    def _predict_examples(
        model,
        examples,
        *,
        graph_builder,
        torch,
        target_center: float,
        target_scale: float,
    ) -> list[float]:
        prepared = [
            (_prepare_graph(example, graph_builder, torch), float(example["value"]))
            for example in examples
        ]
        normalized = ProteinContactGNN._predict_prepared(model, prepared, torch=torch)
        return [value * target_scale + target_center for value in normalized]

    @staticmethod
    def _predict_prepared(model, prepared, *, torch) -> list[float]:
        model.eval()
        with torch.no_grad():
            return [float(model(*inputs).item()) for inputs, _ in prepared]

    def _save(
        self,
        model,
        *,
        torch,
        version: str,
        endpoint_type: str,
        endpoint_name: str,
        unit: str,
        validation_rmse: float,
        protein_count: int,
        example_count: int,
        training_sources: list[str],
        versioned_path: Path,
        target_center: float,
        target_scale: float,
        cutoff_angstrom: float,
    ) -> None:
        payload = {
            "metadata": {
                "version": version,
                "endpoint_type": endpoint_type,
                "endpoint_name": endpoint_name,
                "unit": unit,
                "validation_rmse": validation_rmse,
                "target_center": target_center,
                "target_scale": target_scale,
                "cutoff_angstrom": cutoff_angstrom,
                "protein_count": protein_count,
                "example_count": example_count,
                "training_sources": training_sources,
                "node_features": f"one-hot amino acid ({len(AMINO_ACIDS)} standard residues)",
                "edges": "C-alpha spatial contacts plus sequential neighbors",
                "edge_features": "Gaussian radial basis of C-alpha distance",
                "hidden_dimension": HIDDEN_DIMENSION,
                "message_passing_layers": MESSAGE_PASSING_LAYERS,
            },
            "state_dict": model.state_dict(),
        }
        self._save_payload(versioned_path, payload, torch=torch)
        self._save_payload(self.artifact_path, payload, torch=torch)

    @staticmethod
    def _save_payload(path: Path, payload: dict[str, Any], *, torch) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        file_descriptor, temporary_path = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
        )
        os.close(file_descriptor)
        try:
            torch.save(payload, temporary_path)
            os.replace(temporary_path, path)
        finally:
            if os.path.exists(temporary_path):
                os.unlink(temporary_path)

    def _load(self) -> None:
        torch, model_factory = _torch_module()
        try:
            payload = torch.load(
                self.artifact_path,
                map_location="cpu",
                weights_only=True,
            )
            metadata = payload["metadata"]
            if metadata.get("node_features") != (
                f"one-hot amino acid ({len(AMINO_ACIDS)} standard residues)"
            ):
                raise GNNArtifactError("GNN artifact uses an incompatible node-feature schema.")
            if float(metadata["cutoff_angstrom"]) != self.cutoff_angstrom:
                raise GNNArtifactError(
                    "GNN artifact contact cutoff does not match the configured pipeline."
                )
            model = model_factory()
            model.load_state_dict(payload["state_dict"])
        except GNNUnavailableError:
            raise
        except GNNArtifactError:
            raise
        except Exception as exc:
            raise GNNArtifactError(f"Unable to load GNN artifact: {exc}") from exc
        self._model = model
        self.version = str(metadata["version"])
        self.endpoint_type = str(metadata["endpoint_type"])
        self.endpoint_name = str(metadata["endpoint_name"])
        self.unit = str(metadata["unit"])
        self.validation_rmse = float(metadata["validation_rmse"])
        self.target_center = float(metadata["target_center"])
        self.target_scale = float(metadata["target_scale"])
