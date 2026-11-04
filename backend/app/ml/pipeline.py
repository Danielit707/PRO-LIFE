"""Residue-level protein contact graphs and optional GNN inference."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any

from .gnn_model import (
    DEFAULT_CONTACT_CUTOFF_ANGSTROM,
    GNNArtifactError,
    GNNUnavailableError,
    ProteinContactGNN,
)
from .sequence_model import AMINO_ACIDS

MAX_CONTACT_EDGES = 100_000


@dataclass
class ProteinGraph:
    num_nodes: int
    num_edges: int
    cutoff_angstrom: float
    edges: list[tuple[int, int]]
    edge_distances: dict[tuple[int, int], float]


class GNNPipeline:
    def __init__(
        self,
        cutoff_angstrom: float = DEFAULT_CONTACT_CUTOFF_ANGSTROM,
        artifact_path: str | Path | None = None,
    ) -> None:
        if not math.isfinite(cutoff_angstrom) or cutoff_angstrom <= 0:
            raise ValueError("cutoff_angstrom must be a positive finite number")
        self.cutoff_angstrom = cutoff_angstrom
        self.artifact_path = Path(
            artifact_path
            or os.getenv("GNN_MODEL_PATH", "models/gnn/protein_contact_gnn.pt")
        )
        self.model = ProteinContactGNN(self.artifact_path, cutoff_angstrom)

    def coords_to_graph(
        self,
        sequence: str,
        coords: list[list[float]],
    ) -> ProteinGraph:
        normalized_sequence = "".join(sequence.upper().split())
        if not normalized_sequence or any(
            residue not in AMINO_ACIDS for residue in normalized_sequence
        ):
            raise ValueError(
                "sequence must contain only standard one-letter amino-acid codes"
            )
        if len(coords) != len(normalized_sequence):
            raise ValueError("one C-alpha coordinate is required for every sequence residue")
        if len(coords) > 3000:
            raise ValueError("protein structures are limited to 3000 residues")
        for index, coordinate in enumerate(coords):
            if len(coordinate) != 3 or any(
                not math.isfinite(float(value)) or abs(float(value)) > 1e6
                for value in coordinate
            ):
                raise ValueError(f"coordinate {index} must contain three finite values")

        edges: list[tuple[int, int]] = []
        edge_distances: dict[tuple[int, int], float] = {}
        buckets: dict[tuple[int, int, int], list[int]] = {}
        neighbor_offsets = tuple(product((-1, 0, 1), repeat=3))
        for right, coordinate in enumerate(coords):
            x2, y2, z2 = (float(value) for value in coordinate)
            cell = (
                math.floor(x2 / self.cutoff_angstrom),
                math.floor(y2 / self.cutoff_angstrom),
                math.floor(z2 / self.cutoff_angstrom),
            )
            candidates = {
                left
                for dx, dy, dz in neighbor_offsets
                for left in buckets.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ())
            }
            if right > 0:
                candidates.add(right - 1)
            for left in sorted(candidates):
                x1, y1, z1 = (float(value) for value in coords[left])
                distance = math.sqrt(
                    (x1 - x2) ** 2 + (y1 - y2) ** 2 + (z1 - z2) ** 2
                )
                if distance <= self.cutoff_angstrom or right == left + 1:
                    if len(edges) >= MAX_CONTACT_EDGES:
                        raise ValueError(
                            f"protein graph exceeds the {MAX_CONTACT_EDGES}-edge safety limit"
                        )
                    edges.append((left, right))
                    edge_distances[(left, right)] = distance
            buckets.setdefault(cell, []).append(right)
        return ProteinGraph(
            num_nodes=len(normalized_sequence),
            num_edges=len(edges),
            cutoff_angstrom=self.cutoff_angstrom,
            edges=edges,
            edge_distances=edge_distances,
        )

    def status(self) -> dict[str, Any]:
        return {
            "available": self.model.is_loaded,
            "model_version": self.model.version,
            "endpoint_type": self.model.endpoint_type,
            "endpoint_name": self.model.endpoint_name,
            "unit": self.model.unit,
            "artifact_path": str(self.artifact_path),
            "reason": None
            if self.model.is_loaded
            else self.model.load_error
            or "No compatible trained structure-GNN artifact is available.",
        }

    def infer(self, sequence: str, coords: list[list[float]]) -> dict[str, Any]:
        graph = self.coords_to_graph(sequence, coords)
        if not self.model.is_loaded:
            if self.model.load_error:
                raise GNNUnavailableError(self.model.load_error)
            raise GNNArtifactError("No compatible trained structure-GNN artifact is available.")
        prediction = self.model.predict(
            sequence=sequence,
            coordinates=coords,
            graph_builder=self.coords_to_graph,
        )
        prediction["graph"] = {
            "num_nodes": graph.num_nodes,
            "num_edges": graph.num_edges,
            "cutoff_angstrom": graph.cutoff_angstrom,
        }
        return prediction

    def train(
        self,
        examples: list[dict[str, Any]],
        *,
        version: str,
        endpoint_type: str,
        endpoint_name: str,
        unit: str,
        seed: int,
    ) -> dict[str, Any]:
        return self.model.train(
            examples,
            graph_builder=self.coords_to_graph,
            version=version,
            endpoint_type=endpoint_type,
            endpoint_name=endpoint_name,
            unit=unit,
            seed=seed,
        )


gnn_pipeline = GNNPipeline()
