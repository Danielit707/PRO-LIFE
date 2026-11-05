"""Small relational GNN for exploratory Neo4j evidence-graph benchmarks."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

NODE_TYPES = ("Study", "Sample", "Condition", "Marker", "Measurement", "Protein")
RELATIONS = (
    "HAS_SAMPLE",
    "IN_CONDITION",
    "HAS_MEASUREMENT",
    "MEASURES",
    "INTERVENTION_IN",
)
INTERVENTION_MODES = ("administered_protein", "genetic_perturbation", "control")
HIDDEN_DIMENSION = 16
MESSAGE_PASSING_LAYERS = 2
DEFAULT_EPOCHS = 30


@dataclass
class KnowledgeGraphTensors:
    features: Any
    edge_indices: list[Any]
    measurement_indices: dict[tuple[str, str], int]
    labels: dict[tuple[str, str], float]
    sample_conditions: dict[str, str]
    sample_modes: dict[str, str]
    relation_count: int


def build_knowledge_graph_tensors(
    rows: list[dict[str, Any]],
) -> KnowledgeGraphTensors:
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError(
            "The optional PyTorch runtime is required for the knowledge-graph GNN."
        ) from exc

    if not rows:
        raise ValueError("Cannot build a knowledge graph without measurement rows.")
    studies = sorted({str(row["study_accession"]) for row in rows})
    conditions = sorted(
        {
            str(row["condition_key"])
            for row in rows
        }
    )
    markers = sorted({str(row["endpoint_name"]) for row in rows})
    proteins = sorted(
        {str(row["protein_id"]) for row in rows if row.get("protein_id")}
    )
    condition_indices = {key: index for index, key in enumerate(conditions)}
    marker_indices = {key: index for index, key in enumerate(markers)}
    protein_indices = {key: index for index, key in enumerate(proteins)}
    mode_indices = {key: index for index, key in enumerate(INTERVENTION_MODES)}
    feature_size = len(NODE_TYPES) + len(conditions) + len(markers) + len(
        INTERVENTION_MODES
    ) + len(proteins)

    node_ids: dict[tuple[str, str], int] = {}
    node_features: list[list[float]] = []
    relation_edges: list[list[tuple[int, int]]] = [[] for _ in RELATIONS]

    def add_node(
        node_type: str,
        key: str,
        *,
        condition_key: str | None = None,
        marker: str | None = None,
        mode: str | None = None,
        protein_id: str | None = None,
    ) -> int:
        identity = (node_type, key)
        if identity in node_ids:
            return node_ids[identity]
        features = [0.0] * feature_size
        type_index = NODE_TYPES.index(node_type)
        features[type_index] = 1.0
        offset = len(NODE_TYPES)
        if condition_key is not None:
            features[offset + condition_indices[condition_key]] = 1.0
        offset += len(conditions)
        if marker is not None:
            features[offset + marker_indices[marker]] = 1.0
        offset += len(markers)
        if mode is not None:
            if mode not in mode_indices:
                raise ValueError(f"Unsupported intervention mode: {mode}.")
            features[offset + mode_indices[mode]] = 1.0
        offset += len(INTERVENTION_MODES)
        if protein_id is not None:
            features[offset + protein_indices[protein_id]] = 1.0
        node_id = len(node_ids)
        node_ids[identity] = node_id
        node_features.append(features)
        return node_id

    def add_relation(relation: str, source: int, target: int) -> None:
        relation_index = RELATIONS.index(relation)
        relation_edges[relation_index].append((source, target))
        relation_edges[relation_index].append((target, source))

    study_nodes: dict[str, int] = {}
    sample_nodes: dict[str, int] = {}
    condition_nodes: dict[str, int] = {}
    marker_nodes: dict[str, int] = {}
    protein_nodes: dict[str, int] = {}
    measurement_indices: dict[tuple[str, str], int] = {}
    labels: dict[tuple[str, str], float] = {}
    sample_conditions: dict[str, str] = {}
    sample_modes: dict[str, str] = {}

    for row in rows:
        study = str(row["study_accession"])
        sample = str(row["sample_accession"])
        condition = str(row["condition_key"])
        marker = str(row["endpoint_name"])
        mode = str(row.get("intervention_mode") or "control")
        protein = str(row.get("protein_id") or "")
        sample_key = f"{study}:{sample}"
        measurement_key = f"{sample_key}:{marker}"
        if sample in sample_conditions and sample_conditions[sample] != condition:
            raise ValueError(f"Sample {sample} has inconsistent conditions.")
        if sample in sample_modes and sample_modes[sample] != mode:
            raise ValueError(f"Sample {sample} has inconsistent intervention modes.")
        if mode not in mode_indices:
            raise ValueError(f"Unsupported intervention mode: {mode}.")
        if measurement_key in measurement_indices:
            raise ValueError(f"Duplicate measurement for {sample}/{marker}.")
        sample_conditions[sample] = condition
        sample_modes[sample] = mode

        if study not in study_nodes:
            study_nodes[study] = add_node("Study", study)
        if condition not in condition_nodes:
            condition_nodes[condition] = add_node(
                "Condition",
                condition,
                condition_key=condition,
                mode=mode,
            )
        if sample_key not in sample_nodes:
            sample_nodes[sample_key] = add_node(
                "Sample",
                sample_key,
                condition_key=condition,
                mode=mode,
            )
            add_relation("HAS_SAMPLE", study_nodes[study], sample_nodes[sample_key])
            add_relation(
                "IN_CONDITION",
                sample_nodes[sample_key],
                condition_nodes[condition],
            )
        if marker not in marker_nodes:
            marker_nodes[marker] = add_node("Marker", marker, marker=marker)
        measurement_id = add_node(
            "Measurement",
            measurement_key,
            condition_key=condition,
            marker=marker,
            mode=mode,
        )
        measurement_indices[(sample, marker)] = measurement_id
        labels[(sample, marker)] = float(row["value"])
        add_relation("HAS_MEASUREMENT", sample_nodes[sample_key], measurement_id)
        add_relation("MEASURES", measurement_id, marker_nodes[marker])
        if protein:
            if protein not in protein_nodes:
                protein_nodes[protein] = add_node(
                    "Protein",
                    protein,
                    protein_id=protein,
                )
            add_relation("INTERVENTION_IN", protein_nodes[protein], sample_nodes[sample_key])

    edge_indices = []
    for edges in relation_edges:
        if edges:
            edge_indices.append(torch.tensor(edges, dtype=torch.long).t().contiguous())
        else:
            edge_indices.append(torch.empty((2, 0), dtype=torch.long))

    return KnowledgeGraphTensors(
        features=torch.tensor(node_features, dtype=torch.float32),
        edge_indices=edge_indices,
        measurement_indices=measurement_indices,
        labels=labels,
        sample_conditions=sample_conditions,
        sample_modes=sample_modes,
        relation_count=len(RELATIONS),
    )


def _model_factory(torch, relation_count: int):
    from torch import nn
    from torch.nn import functional as functional

    class RelationalGraphLayer(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.self_projection = nn.Linear(HIDDEN_DIMENSION, HIDDEN_DIMENSION)
            self.relation_projections = nn.ModuleList(
                nn.Linear(HIDDEN_DIMENSION, HIDDEN_DIMENSION, bias=False)
                for _ in range(relation_count)
            )
            self.normalization = nn.LayerNorm(HIDDEN_DIMENSION)

        def forward(self, nodes, edge_indices):
            messages = torch.zeros_like(nodes)
            for relation_index, edge_index in enumerate(edge_indices):
                source, target = edge_index
                if source.numel() == 0:
                    continue
                relation_messages = self.relation_projections[relation_index](nodes[source])
                aggregate = torch.zeros_like(nodes)
                aggregate.index_add_(0, target, relation_messages)
                degree = torch.zeros(
                    (nodes.shape[0], 1), dtype=nodes.dtype, device=nodes.device
                )
                degree.index_add_(
                    0,
                    target,
                    torch.ones((target.shape[0], 1), dtype=nodes.dtype, device=nodes.device),
                )
                messages = messages + aggregate / degree.clamp(min=1.0)
            return self.normalization(
                nodes + functional.relu(self.self_projection(nodes) + messages)
            )

    class KnowledgeGraphRegressor(nn.Module):
        def __init__(self, feature_size: int) -> None:
            super().__init__()
            self.input = nn.Linear(feature_size, HIDDEN_DIMENSION)
            self.layers = nn.ModuleList(
                RelationalGraphLayer() for _ in range(MESSAGE_PASSING_LAYERS)
            )
            self.output = nn.Linear(HIDDEN_DIMENSION, 1)

        def forward(self, features, edge_indices):
            nodes = functional.relu(self.input(features))
            for layer in self.layers:
                nodes = layer(nodes, edge_indices)
            return self.output(nodes).squeeze(-1)

    return KnowledgeGraphRegressor


def predict_held_out_sample(
    rows: list[dict[str, Any]],
    held_out_sample: str,
    *,
    epochs: int = DEFAULT_EPOCHS,
    seed: int = 42,
) -> dict[str, float]:
    if epochs < 1:
        raise ValueError("epochs must be positive.")
    graph = build_knowledge_graph_tensors(rows)
    if held_out_sample not in graph.sample_conditions:
        raise ValueError(f"Unknown held-out sample: {held_out_sample}.")

    training_keys = [
        key for key in graph.labels if key[0] != held_out_sample
    ]
    held_out_keys = [
        key for key in graph.labels if key[0] == held_out_sample
    ]
    if not training_keys or not held_out_keys:
        raise ValueError("Holdout needs both training and target measurements.")

    try:
        import torch
    except ImportError as exc:
        raise RuntimeError(
            "The optional PyTorch runtime is required for the knowledge-graph GNN."
        ) from exc

    random.seed(seed)
    torch.manual_seed(seed)
    model_factory = _model_factory(torch, graph.relation_count)
    model = model_factory(graph.features.shape[1])
    optimizer = torch.optim.Adam(model.parameters(), lr=0.005, weight_decay=1e-4)

    training_values = [graph.labels[key] for key in training_keys]
    training_targets = [math.copysign(math.log1p(abs(value)), value) for value in training_values]
    target_center = sum(training_targets) / len(training_targets)
    target_variance = sum((value - target_center) ** 2 for value in training_targets) / len(
        training_targets
    )
    target_scale = math.sqrt(target_variance) or 1.0
    normalized_targets = torch.tensor(
        [(value - target_center) / target_scale for value in training_targets],
        dtype=torch.float32,
    )
    training_indices = torch.tensor(
        [graph.measurement_indices[key] for key in training_keys],
        dtype=torch.long,
    )
    model.train()
    for _ in range(epochs):
        optimizer.zero_grad()
        predictions = model(graph.features, graph.edge_indices)
        loss = torch.nn.functional.mse_loss(
            predictions[training_indices],
            normalized_targets,
        )
        loss.backward()
        optimizer.step()

    model.eval()
    with torch.no_grad():
        predictions = model(graph.features, graph.edge_indices)
    result = {}
    for key in held_out_keys:
        node_index = graph.measurement_indices[key]
        normalized_value = float(predictions[node_index].item())
        transformed = normalized_value * target_scale + target_center
        value = math.copysign(math.expm1(abs(transformed)), transformed)
        result[key[1]] = value
    return result
