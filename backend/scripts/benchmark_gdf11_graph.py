"""Research-only leave-one-sample-out comparison of GSE287646 graph predictions."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
from collections import defaultdict
from typing import Any, Callable

from app.db import SessionLocal
from app.models import EvidenceRecord

GEO_ACCESSION = "GSE287646"
EXPECTED_SAMPLE_COUNT = 16
EXPECTED_MARKER_COUNT = 5


def build_graph_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not records:
        raise ValueError(f"No evidence records found for {GEO_ACCESSION}.")
    if any(record.get("study_accession") != GEO_ACCESSION for record in records):
        raise ValueError(f"Only {GEO_ACCESSION} records can be loaded by this benchmark.")

    sample_markers: dict[str, set[str]] = defaultdict(set)
    sample_conditions: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    for record in records:
        sample_accession = str(record.get("source_accession") or "").strip()
        endpoint_name = str(record.get("endpoint_name") or "").strip()
        treatment = str(record.get("treatment") or "").strip()
        control = str(record.get("control") or "").strip()
        protein_id = record.get("protein_id")
        intervention_mode = record.get("intervention_mode") or (
            "administered_protein" if protein_id else "control"
        )
        if intervention_mode not in {
            "administered_protein",
            "genetic_perturbation",
            "control",
        }:
            raise ValueError(f"Unsupported intervention mode: {intervention_mode}.")
        value = float(record["value"])
        if not sample_accession or not endpoint_name or not treatment:
            raise ValueError("Every measurement requires sample, endpoint, and treatment metadata.")
        if not math.isfinite(value):
            raise ValueError(f"Non-finite measurement for {sample_accession}/{endpoint_name}.")
        if sample_accession in sample_conditions and sample_conditions[sample_accession] != (
            treatment + "\0" + control + "\0" + intervention_mode
        ):
            raise ValueError(f"Sample {sample_accession} has inconsistent treatment metadata.")
        sample_conditions[sample_accession] = (
            treatment + "\0" + control + "\0" + intervention_mode
        )
        if endpoint_name in sample_markers[sample_accession]:
            raise ValueError(f"Duplicate measurement for {sample_accession}/{endpoint_name}.")
        sample_markers[sample_accession].add(endpoint_name)

        condition_identity = json.dumps(
            [GEO_ACCESSION, treatment, control, intervention_mode],
            ensure_ascii=True,
            separators=(",", ":"),
        )
        condition_key = hashlib.sha256(condition_identity.encode("utf-8")).hexdigest()
        rows.append(
            {
                "study_accession": GEO_ACCESSION,
                "sample_accession": sample_accession,
                "condition_key": condition_key,
                "treatment": treatment,
                "control": control,
                "protein_id": protein_id,
                "intervention_mode": intervention_mode,
                "endpoint_name": endpoint_name,
                "value": value,
                "unit": record.get("unit"),
                "review_status": record.get("review_status", "draft"),
                "source_url": record.get("source_url"),
                "source_license": record.get("source_license"),
            }
        )

    if len(sample_markers) != EXPECTED_SAMPLE_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_SAMPLE_COUNT} samples, found {len(sample_markers)}."
        )
    marker_names = set().union(*sample_markers.values())
    if len(marker_names) != EXPECTED_MARKER_COUNT:
        raise ValueError(
            f"Expected {EXPECTED_MARKER_COUNT} endpoints, found {len(marker_names)}."
        )
    if any(markers != marker_names for markers in sample_markers.values()):
        raise ValueError("Each study sample must have exactly one measurement per marker.")
    return rows


def _regression_metrics(pairs: list[dict[str, Any]], prediction_key: str) -> dict[str, float]:
    errors = [
        float(pair["actual"]) - float(pair[prediction_key])
        for pair in pairs
    ]
    if not errors:
        raise ValueError("Cannot calculate performance metrics without held-out predictions.")
    return {
        "mae": round(sum(abs(error) for error in errors) / len(errors), 6),
        "rmse": round(math.sqrt(sum(error * error for error in errors) / len(errors)), 6),
    }


def evaluate_leave_one_sample_out(
    rows: list[dict[str, Any]],
    graph_predictor: Callable[[dict[str, Any], str], tuple[float, int]],
) -> dict[str, Any]:
    samples = sorted({str(row["sample_accession"]) for row in rows})
    predictions: list[dict[str, Any]] = []
    for held_out_sample in samples:
        training_rows = [
            row for row in rows if row["sample_accession"] != held_out_sample
        ]
        if not training_rows:
            raise ValueError("The benchmark requires training samples outside each holdout.")
        baseline_by_marker: dict[str, list[float]] = defaultdict(list)
        for row in training_rows:
            baseline_by_marker[str(row["endpoint_name"])].append(float(row["value"]))

        for target in (row for row in rows if row["sample_accession"] == held_out_sample):
            marker = str(target["endpoint_name"])
            baseline_values = baseline_by_marker.get(marker, [])
            if not baseline_values:
                raise ValueError(f"No baseline training values for endpoint {marker}.")
            baseline = sum(baseline_values) / len(baseline_values)
            graph_prediction, neighbor_count = graph_predictor(target, held_out_sample)
            if neighbor_count <= 0 or not math.isfinite(float(graph_prediction)):
                raise ValueError(
                    f"Graph prediction lacks valid training neighbors for "
                    f"{held_out_sample}/{marker}."
                )
            predictions.append(
                {
                    "sample_accession": held_out_sample,
                    "condition": target["treatment"],
                    "endpoint_name": marker,
                    "actual": float(target["value"]),
                    "baseline_prediction": baseline,
                    "graph_prediction": float(graph_prediction),
                    "graph_neighbor_count": neighbor_count,
                    "unit": target.get("unit"),
                }
            )

    baseline_metrics = _regression_metrics(predictions, "baseline_prediction")
    graph_metrics = _regression_metrics(predictions, "graph_prediction")
    per_marker = {}
    for marker in sorted({str(row["endpoint_name"]) for row in predictions}):
        marker_pairs = [row for row in predictions if row["endpoint_name"] == marker]
        marker_baseline = _regression_metrics(marker_pairs, "baseline_prediction")
        marker_graph = _regression_metrics(marker_pairs, "graph_prediction")
        per_marker[marker] = {
            "measurement_count": len(marker_pairs),
            "baseline": marker_baseline,
            "neo4j_graph": marker_graph,
            "mae_improvement_percent": _improvement_percent(
                marker_baseline["mae"], marker_graph["mae"]
            ),
            "rmse_improvement_percent": _improvement_percent(
                marker_baseline["rmse"], marker_graph["rmse"]
            ),
        }

    mae_improvements = [
        metrics["mae_improvement_percent"]
        for metrics in per_marker.values()
        if metrics["mae_improvement_percent"] is not None
    ]
    rmse_improvements = [
        metrics["rmse_improvement_percent"]
        for metrics in per_marker.values()
        if metrics["rmse_improvement_percent"] is not None
    ]
    graph_condition_samples: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in rows:
        graph_condition_samples[
            (str(row["treatment"]), str(row["control"]))
        ].add(str(row["sample_accession"]))
    improvement = {
        "mae_improvement_percent": _improvement_percent(
            baseline_metrics["mae"], graph_metrics["mae"]
        ),
        "rmse_improvement_percent": _improvement_percent(
            baseline_metrics["rmse"], graph_metrics["rmse"]
        ),
    }
    return {
        "study_accession": GEO_ACCESSION,
        "task": "predict held-out normalized marker transcript abundance",
        "validation": "leave-one-GEO-sample-out; all markers for the held-out sample excluded",
        "sample_count": len(samples),
        "measurement_count": len(predictions),
        "independent_studies": 1,
        "intervention_proteins": ["GDF11"],
        "conditions": [
            {"treatment": treatment, "control": control, "sample_count": count}
            for (treatment, control), samples in sorted(graph_condition_samples.items())
            for count in (len(samples),)
        ],
        "baseline": {
            "method": "training-set mean per marker",
            **baseline_metrics,
        },
        "neo4j_graph": {
            "method": "mean of held-out-condition neighbors in the Neo4j study graph",
            **graph_metrics,
        },
        **improvement,
        "macro_average_marker_improvement_percent": {
            "mae": round(sum(mae_improvements) / len(mae_improvements), 2),
            "rmse": round(sum(rmse_improvements) / len(rmse_improvements), 2),
        },
        "aggregate_metric_caveat": (
            "Pooled MAE/RMSE weight markers by their raw count scale; use the "
            "per-marker and macro-average improvements for cross-marker comparison."
        ),
        "per_marker": per_marker,
        "first_gdf11_condition_predictions": [
            row
            for row in predictions
            if "GDF11" in str(row["condition"])
        ][:5],
        "scientific_scope": (
            "Exploratory within-study interpolation only. Transcript-level marker "
            "predictions for one intervention are not protein rejuvenation predictions, "
            "and this single-study holdout does not establish external generalization."
        ),
        "review_status": "research_only; source records remain drafts",
    }


def _improvement_percent(baseline: float, graph: float) -> float | None:
    if baseline == 0:
        return None
    return round(100.0 * (baseline - graph) / baseline, 2)


def _neo4j_graph_prediction(driver, target: dict[str, Any], held_out_sample: str) -> tuple[float, int]:
    query = """
    MATCH (study:Study {accession: $study_accession})-[:HAS_SAMPLE]->(neighbor:Sample)
    WHERE neighbor.accession <> $held_out_sample
    MATCH (neighbor)-[:IN_CONDITION]->(condition:Condition {key: $condition_key})
    MATCH (neighbor)-[:HAS_MEASUREMENT]->(measurement:Measurement)
          -[:MEASURES]->(marker:Marker {name: $endpoint_name})
    RETURN avg(measurement.value) AS prediction, count(measurement) AS neighbors
    """
    with driver.session(database=os.getenv("NEO4J_DATABASE", "neo4j")) as session:
        result = session.run(
            query,
            study_accession=target["study_accession"],
            held_out_sample=held_out_sample,
            condition_key=target["condition_key"],
            endpoint_name=target["endpoint_name"],
        ).single()
    if result is None or result["prediction"] is None:
        raise ValueError(
            f"Neo4j has no training neighbors for {held_out_sample}/"
            f"{target['endpoint_name']}."
        )
    return float(result["prediction"]), int(result["neighbors"])


def _load_database_rows() -> list[dict[str, Any]]:
    session = SessionLocal()
    try:
        records = (
            session.query(EvidenceRecord)
            .filter(EvidenceRecord.study_accession == GEO_ACCESSION)
            .order_by(EvidenceRecord.source_accession, EvidenceRecord.endpoint_name)
            .all()
        )
        return [
            {
                "study_accession": record.study_accession,
                "source_accession": record.source_accession,
                "protein_id": record.protein_id,
                "intervention_mode": record.intervention_mode,
                "endpoint_name": record.endpoint_name,
                "value": record.value,
                "unit": record.unit,
                "treatment": record.treatment,
                "control": record.control,
                "review_status": record.review_status,
                "source_url": record.source_url,
                "source_license": record.source_license,
            }
            for record in records
        ]
    finally:
        session.close()


def _store_graph(driver, rows: list[dict[str, Any]]) -> None:
    constraints = (
        "CREATE CONSTRAINT prolife_study_accession IF NOT EXISTS "
        "FOR (node:Study) REQUIRE node.accession IS UNIQUE",
        "CREATE CONSTRAINT prolife_sample_key IF NOT EXISTS "
        "FOR (node:Sample) REQUIRE node.key IS UNIQUE",
        "CREATE CONSTRAINT prolife_condition_key IF NOT EXISTS "
        "FOR (node:Condition) REQUIRE node.key IS UNIQUE",
        "CREATE CONSTRAINT prolife_marker_name IF NOT EXISTS "
        "FOR (node:Marker) REQUIRE node.name IS UNIQUE",
        "CREATE CONSTRAINT prolife_measurement_key IF NOT EXISTS "
        "FOR (node:Measurement) REQUIRE node.key IS UNIQUE",
        "CREATE CONSTRAINT prolife_protein_id IF NOT EXISTS "
        "FOR (node:Protein) REQUIRE node.identifier IS UNIQUE",
    )
    with driver.session(database=os.getenv("NEO4J_DATABASE", "neo4j")) as session:
        for statement in constraints:
            session.run(statement).consume()
        session.run(
            """
            UNWIND $rows AS row
            MERGE (study:Study {accession: row.study_accession})
            SET study.source = 'NCBI GEO',
                study.review_status = row.review_status,
                study.source_url = row.source_url
            MERGE (sample:Sample {key: row.study_accession + ':' + row.sample_accession})
            SET sample.accession = row.sample_accession,
                sample.review_status = row.review_status,
                sample.treatment = row.treatment,
                sample.control = row.control,
                sample.intervention_mode = row.intervention_mode
            MERGE (study)-[:HAS_SAMPLE]->(sample)
            MERGE (condition:Condition {key: row.condition_key})
            SET condition.study_accession = row.study_accession,
                condition.treatment = row.treatment,
                condition.control = row.control,
                condition.intervention_mode = row.intervention_mode
            WITH row, sample, condition
            OPTIONAL MATCH (sample)-[old_condition:IN_CONDITION]->(old:Condition)
            WHERE old.key <> condition.key
            DELETE old_condition
            MERGE (sample)-[:IN_CONDITION]->(condition)
            MERGE (marker:Marker {name: row.endpoint_name})
            MERGE (measurement:Measurement {
                key: row.study_accession + ':' + row.sample_accession + ':' + row.endpoint_name
            })
            SET measurement.value = row.value,
                measurement.unit = row.unit,
                measurement.review_status = row.review_status,
                measurement.source_license = row.source_license
            MERGE (sample)-[:HAS_MEASUREMENT]->(measurement)
            MERGE (measurement)-[:MEASURES]->(marker)
            FOREACH (_ IN CASE WHEN row.protein_id IS NULL THEN [] ELSE [1] END |
                MERGE (protein:Protein {identifier: row.protein_id})
                MERGE (protein)-[:INTERVENTION_IN]->(sample)
            )
            """,
            rows=rows,
        ).consume()


def run_benchmark() -> dict[str, Any]:
    from neo4j import GraphDatabase

    rows = build_graph_rows(_load_database_rows())
    database_uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    username = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD")
    if not password:
        raise ValueError("NEO4J_PASSWORD must be set to access the graph database.")
    driver = GraphDatabase.driver(database_uri, auth=(username, password))
    try:
        driver.verify_connectivity()
        _store_graph(driver, rows)
        report = evaluate_leave_one_sample_out(
            rows,
            lambda target, held_out: _neo4j_graph_prediction(
                driver, target, held_out
            ),
        )
        report["graph_database"] = {
            "engine": "Neo4j",
            "uri": database_uri,
            "graph_nodes": {
                "studies": 1,
                "samples": report["sample_count"],
                "conditions": len(report["conditions"]),
                "markers": EXPECTED_MARKER_COUNT,
                "measurements": report["measurement_count"],
            },
        }
        return report
    finally:
        driver.close()


def main() -> int:
    try:
        print(json.dumps(run_benchmark(), indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        print(f"GDF11 graph benchmark failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
