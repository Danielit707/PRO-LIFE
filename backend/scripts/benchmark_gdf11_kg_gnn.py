"""Train/evaluate a relational GNN on Neo4j's GSE287646 evidence graph."""

from __future__ import annotations

import os
from collections import Counter, defaultdict
from typing import Any

from app.ml.knowledge_graph_gnn import (
    DEFAULT_EPOCHS,
    INTERVENTION_MODES,
    predict_held_out_sample,
)
from scripts.benchmark_gdf11_graph import (
    EXPECTED_MARKER_COUNT,
    GEO_ACCESSION,
    _improvement_percent,
    _load_database_rows,
    _neo4j_graph_prediction,
    _regression_metrics,
    _store_graph,
    build_graph_rows,
    evaluate_leave_one_sample_out,
)


def _load_neo4j_rows(driver) -> list[dict[str, Any]]:
    query = """
    MATCH (study:Study {accession: $study_accession})-[:HAS_SAMPLE]->(sample:Sample)
    MATCH (sample)-[:IN_CONDITION]->(condition:Condition)
    WHERE condition.intervention_mode = sample.intervention_mode
    MATCH (sample)-[:HAS_MEASUREMENT]->(measurement:Measurement)
          -[:MEASURES]->(marker:Marker)
    OPTIONAL MATCH (protein:Protein)-[:INTERVENTION_IN]->(sample)
    RETURN study.accession AS study_accession,
           sample.accession AS source_accession,
           protein.identifier AS protein_id,
           sample.intervention_mode AS intervention_mode,
           marker.name AS endpoint_name,
           measurement.value AS value,
           measurement.unit AS unit,
           condition.treatment AS treatment,
           condition.control AS control,
           sample.review_status AS review_status,
           study.source_url AS source_url,
           measurement.source_license AS source_license
    ORDER BY source_accession, endpoint_name
    """
    with driver.session(database=os.getenv("NEO4J_DATABASE", "neo4j")) as session:
        return [dict(record) for record in session.run(query, study_accession=GEO_ACCESSION)]


def evaluate_knowledge_graph_gnn(
    rows: list[dict[str, Any]],
    graph_predictor,
    *,
    epochs: int = DEFAULT_EPOCHS,
) -> dict[str, Any]:
    sample_predictions: dict[str, dict[str, float]] = {}
    condition_samples: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        condition_samples[str(row["condition_key"])].add(str(row["sample_accession"]))

    def cached_gnn_prediction(target: dict[str, Any], held_out_sample: str) -> tuple[float, int]:
        if held_out_sample not in sample_predictions:
            sample_predictions[held_out_sample] = predict_held_out_sample(
                rows,
                held_out_sample,
                epochs=epochs,
            )
        neighbor_count = len(condition_samples[str(target["condition_key"])]) - 1
        return sample_predictions[held_out_sample][str(target["endpoint_name"])], neighbor_count

    baseline_report = evaluate_leave_one_sample_out(rows, graph_predictor)
    gnn_report = evaluate_leave_one_sample_out(rows, cached_gnn_prediction)

    per_marker = {}
    macro_mae_improvements = []
    macro_rmse_improvements = []
    for marker, baseline_marker in baseline_report["per_marker"].items():
        all_pairs = []
        for sample in sorted(sample_predictions):
            actual_rows = {
                str(row["endpoint_name"]): float(row["value"])
                for row in rows
                if str(row["sample_accession"]) == sample
            }
            all_pairs.extend(
                {
                    "actual": actual_rows[endpoint],
                    "prediction": prediction,
                }
                for endpoint, prediction in sample_predictions[sample].items()
                if endpoint == marker
            )
        if len(all_pairs) != baseline_marker["measurement_count"]:
            raise ValueError(f"Incomplete GNN holdout predictions for {marker}.")
        gnn_marker = _regression_metrics(all_pairs, "prediction")
        mae_improvement = _improvement_percent(
            baseline_marker["baseline"]["mae"], gnn_marker["mae"]
        )
        rmse_improvement = _improvement_percent(
            baseline_marker["baseline"]["rmse"], gnn_marker["rmse"]
        )
        if mae_improvement is not None:
            macro_mae_improvements.append(mae_improvement)
        if rmse_improvement is not None:
            macro_rmse_improvements.append(rmse_improvement)
        per_marker[marker] = {
            "measurement_count": len(all_pairs),
            "baseline": baseline_marker["baseline"],
            "neo4j_graph_neighbors": baseline_marker["neo4j_graph"],
            "knowledge_graph_gnn": gnn_marker,
            "mae_improvement_vs_baseline_percent": mae_improvement,
            "rmse_improvement_vs_baseline_percent": rmse_improvement,
        }

    sample_modes = {
        str(row["sample_accession"]): str(row["intervention_mode"])
        for row in rows
    }
    modes = Counter(sample_modes.values())
    if not set(modes).issubset(INTERVENTION_MODES):
        raise ValueError("Graph contains an unsupported intervention mode.")
    return {
        "study_accession": GEO_ACCESSION,
        "task": "predict held-out normalized marker transcript abundance",
        "validation": (
            "leave-one-GEO-sample-out; all marker labels from each held-out sample "
            "are excluded from that fold's loss"
        ),
        "sample_count": baseline_report["sample_count"],
        "measurement_count": baseline_report["measurement_count"],
        "independent_studies": 1,
        "intervention_proteins": ["GDF11"],
        "intervention_mode_counts": dict(sorted(modes.items())),
        "baseline": baseline_report["baseline"],
        "neo4j_graph_neighbors": baseline_report["neo4j_graph"],
        "knowledge_graph_gnn": {
            **gnn_report["neo4j_graph"],
            "method": (
                "two-layer, relation-specific message passing over Study, Sample, "
                "Condition, Measurement, Marker, and Protein nodes; intervention "
                "mode is a categorical node feature"
            ),
            "improvement_vs_baseline_mae_percent": _improvement_percent(
                baseline_report["baseline"]["mae"],
                gnn_report["neo4j_graph"]["mae"],
            ),
            "improvement_vs_baseline_rmse_percent": _improvement_percent(
                baseline_report["baseline"]["rmse"],
                gnn_report["neo4j_graph"]["rmse"],
            ),
            "improvement_vs_neighbor_mae_percent": _improvement_percent(
                baseline_report["neo4j_graph"]["mae"],
                gnn_report["neo4j_graph"]["mae"],
            ),
            "improvement_vs_neighbor_rmse_percent": _improvement_percent(
                baseline_report["neo4j_graph"]["rmse"],
                gnn_report["neo4j_graph"]["rmse"],
            ),
            "epochs_per_fold": epochs,
            "saved_model_artifact": False,
        },
        "per_marker": per_marker,
        "macro_average_marker_improvement_percent": {
            "mae": round(sum(macro_mae_improvements) / len(macro_mae_improvements), 2),
            "rmse": round(sum(macro_rmse_improvements) / len(macro_rmse_improvements), 2),
        },
        "graph_database": {
            "engine": "Neo4j",
            "graph_nodes": {
                "studies": 1,
                "samples": baseline_report["sample_count"],
                "conditions": len({str(row["condition_key"]) for row in rows}),
                "markers": EXPECTED_MARKER_COUNT,
                "measurements": baseline_report["measurement_count"],
            },
        },
        "scientific_scope": (
            "Exploratory transductive interpolation in one study. The graph contains "
            "one administered protein and no genetic-perturbation examples. This "
            "does not validate generalization to unseen proteins, intervention modes, "
            "studies, or rejuvenation outcomes."
        ),
        "review_status": "research_only; source records remain drafts",
    }


def run_knowledge_graph_gnn_benchmark(epochs: int = DEFAULT_EPOCHS) -> dict[str, Any]:
    from neo4j import GraphDatabase

    source_rows = build_graph_rows(_load_database_rows())
    database_uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    username = os.getenv("NEO4J_USER", "neo4j")
    password = os.getenv("NEO4J_PASSWORD")
    if not password:
        raise ValueError("NEO4J_PASSWORD must be set to access the graph database.")
    driver = GraphDatabase.driver(database_uri, auth=(username, password))
    try:
        driver.verify_connectivity()
        _store_graph(driver, source_rows)
        rows = build_graph_rows(_load_neo4j_rows(driver))
        report = evaluate_knowledge_graph_gnn(
            rows,
            lambda target, held_out: _neo4j_graph_prediction(
                driver, target, held_out
            ),
            epochs=epochs,
        )
        report["graph_database"]["uri"] = database_uri
        return report
    finally:
        driver.close()
