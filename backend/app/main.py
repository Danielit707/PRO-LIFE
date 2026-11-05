from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from enum import Enum
from typing import Any, Literal

import httpx
import prolife_engine
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy.orm import Session

from .db import SessionLocal, init_db, ping_db, upsert_pdb_index, upsert_structure
from .ml.pipeline import (
    GNNArtifactError,
    GNNUnavailableError,
    gnn_pipeline,
)
from .ml.sequence_model import (
    MIN_VALIDATION_PROTEINS,
    VALIDATION_FRACTION,
    VALIDATION_SEED,
    SequenceRejuvenationModel,
    default_artifact_path,
    sequence_features,
    split_examples_by_protein,
    versioned_artifact_path,
)
from .models import EvidenceRecord, ModelRun, PdbIndex, Prediction, Structure, TrainingExample

RCSB_PDB_URL = "https://files.rcsb.org/download/{code}.pdb"
PDB_ID_RE = re.compile(r"^[A-Za-z0-9]{4}$")
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:3000")
RESEARCH_TRAINING_ENABLED = os.getenv(
    "ENABLE_RESEARCH_TRAINING", "false"
).strip().lower() in {"1", "true", "yes", "on"}


class ProteinCoords(BaseModel):
    coordinates: list[list[float]]
    name: str | None = None
    pdb_id: str | None = None


class EvidenceEndpointType(str, Enum):
    EPIGENETIC_CLOCK_DELTA = "epigenetic_clock_delta"
    SENESCENCE_MARKER = "senescence_marker"
    BINDING_AFFINITY = "binding_affinity"
    OMICS_RESPONSE = "omics_response"
    LIFESPAN_HEALTHSPAN = "lifespan_healthspan"
    OTHER = "other"


class InterventionMode(str, Enum):
    ADMINISTERED_PROTEIN = "administered_protein"
    GENETIC_PERTURBATION = "genetic_perturbation"
    CONTROL = "control"


class GnnInferRequest(BaseModel):
    sequence: str = Field(min_length=2, max_length=1500)
    coordinates: list[list[float]] = Field(min_length=2, max_length=1500)
    coordinate_type: Literal["c_alpha"]


class GnnTrainingExampleInput(BaseModel):
    protein_id: str = Field(min_length=1, max_length=32)
    sequence: str = Field(min_length=2, max_length=1500)
    coordinates: list[list[float]] = Field(min_length=2, max_length=1500)
    coordinate_type: Literal["c_alpha"]
    value: float = Field(allow_inf_nan=False)
    study_accession: str = Field(min_length=1, max_length=32)
    source_accession: str = Field(min_length=1, max_length=255)


class GnnTrainingRequest(BaseModel):
    endpoint_type: EvidenceEndpointType
    endpoint_name: str = Field(min_length=1, max_length=128)
    unit: str = Field(min_length=1, max_length=64)
    examples: list[GnnTrainingExampleInput] = Field(min_length=10, max_length=250)


class TrainingExampleInput(BaseModel):
    protein_id: str = Field(min_length=1, max_length=32)
    sequence: str = Field(min_length=1)
    organism: str | None = None
    cell_type: str | None = None
    tissue: str | None = None
    assay: str = Field(min_length=1, max_length=128)
    outcome: float = Field(ge=0.0, le=1.0)
    toxicity: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_quality: float = Field(default=1.0, ge=0.0, le=1.0)
    source: str = Field(min_length=1, max_length=255)


class TrainingExamplesRequest(BaseModel):
    examples: list[TrainingExampleInput] = Field(min_length=1)


class CandidateInput(BaseModel):
    protein_id: str = Field(min_length=1, max_length=32)
    sequence: str = Field(min_length=1)


class CandidateRankRequest(BaseModel):
    candidates: list[CandidateInput] = Field(min_length=1)


class EvidenceRecordInput(BaseModel):
    class Config:
        extra = "forbid"

    protein_id: str | None = Field(default=None, max_length=32)
    intervention_mode: InterventionMode | None = None
    endpoint_type: EvidenceEndpointType
    endpoint_name: str = Field(min_length=1, max_length=128)
    value: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=64)
    uncertainty: float | None = Field(default=None, ge=0.0, allow_inf_nan=False)
    uncertainty_type: str | None = Field(default=None, max_length=64)
    organism: str | None = Field(default=None, max_length=128)
    tissue: str | None = Field(default=None, max_length=128)
    cell_type: str | None = Field(default=None, max_length=128)
    assay: str | None = Field(default=None, max_length=255)
    protocol: str | None = None
    treatment: str | None = Field(default=None, max_length=255)
    control: str | None = Field(default=None, max_length=255)
    dose: str | None = Field(default=None, max_length=128)
    timepoint: str | None = Field(default=None, max_length=128)
    source_name: str = Field(min_length=1, max_length=128)
    source_url: HttpUrl
    study_accession: str | None = Field(default=None, max_length=32)
    source_accession: str | None = Field(default=None, max_length=255)
    source_license: str = Field(min_length=1, max_length=255)
    source_retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EvidenceImportRequest(BaseModel):
    records: list[EvidenceRecordInput] = Field(min_length=1, max_length=250)


def _model_data(model: BaseModel) -> dict[str, Any]:
    dump = getattr(model, "model_dump", None)
    return dump() if dump else model.dict()


def _evidence_data(row: EvidenceRecord) -> dict[str, Any]:
    return {
        "id": row.id,
        "proteinId": row.protein_id,
        "interventionMode": row.intervention_mode,
        "endpointType": row.endpoint_type,
        "endpointName": row.endpoint_name,
        "value": row.value,
        "unit": row.unit,
        "uncertainty": row.uncertainty,
        "uncertaintyType": row.uncertainty_type,
        "organism": row.organism,
        "tissue": row.tissue,
        "cellType": row.cell_type,
        "assay": row.assay,
        "protocol": row.protocol,
        "treatment": row.treatment,
        "control": row.control,
        "dose": row.dose,
        "timepoint": row.timepoint,
        "sourceName": row.source_name,
        "sourceUrl": row.source_url,
        "studyAccession": row.study_accession,
        "sourceAccession": row.source_accession,
        "sourceLicense": row.source_license,
        "sourceRetrievedAt": row.source_retrieved_at.isoformat(),
        "datasetVersion": row.dataset_version,
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        init_db()
    except Exception as exc:
        print(f"[pro-life] database init skipped: {exc}")
    yield


app = FastAPI(title="PRO-LIFE Engine API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN, "http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "name": "PRO-LIFE Engine API",
        "version": "0.1.0",
        "docs": "/docs",
        "health": "/api/v1/health",
    }


def _analysis_or_400(coordinates: list[list[float]]) -> dict[str, Any]:
    try:
        return prolife_engine.compute_analysis(coordinates)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _safe_db(fn) -> None:
    session: Session | None = None
    try:
        session = SessionLocal()
        fn(session)
    except Exception as exc:
        print(f"[pro-life] database write skipped: {exc}")
        if session is not None:
            session.rollback()
    finally:
        if session is not None:
            session.close()


@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    engine_ok = True
    try:
        prolife_engine.compute_centroid([[0.0, 0.0, 0.0]])
    except Exception:
        engine_ok = False
    db_ok = ping_db()
    if engine_ok and db_ok:
        status = "ok"
    elif engine_ok:
        status = "degraded"
    else:
        status = "error"
    return {
        "status": status,
        "engine": engine_ok,
        "database": db_ok,
        "gnn_model": gnn_pipeline.status(),
        "research_training_enabled": RESEARCH_TRAINING_ENABLED,
        "version": "0.1.0",
    }


def require_research_training_enabled() -> None:
    if not RESEARCH_TRAINING_ENABLED:
        raise HTTPException(
            status_code=403,
            detail="Research training is disabled. Enable it only in a trusted local or research environment.",
        )


@app.post("/api/v1/geometry/centroid")
def calculate_centroid(payload: ProteinCoords) -> dict[str, Any]:
    analysis = _analysis_or_400(payload.coordinates)
    return {"centroid": analysis["centroid"]}


@app.post("/api/v1/geometry/analysis")
def geometry_analysis(payload: ProteinCoords) -> dict[str, Any]:
    analysis = _analysis_or_400(payload.coordinates)
    name = payload.name or payload.pdb_id or f"structure-{analysis['count']}-atoms"

    def persist(session: Session) -> None:
        upsert_structure(
            session,
            name=name,
            atom_count=int(analysis["count"]),
            centroid=list(analysis["centroid"]),
            radius_of_gyration=float(analysis["radiusOfGyration"]),
            pdb_id=payload.pdb_id.upper() if payload.pdb_id else None,
        )

    _safe_db(persist)
    return analysis


@app.get("/api/v1/pdb/{code}")
async def fetch_pdb(code: str):
    if not PDB_ID_RE.match(code):
        raise HTTPException(status_code=400, detail="PDB code must be 4 alphanumeric characters.")
    pdb_id = code.upper()
    url = RCSB_PDB_URL.format(code=pdb_id)
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Failed to reach RCSB: {exc}") from exc

    if response.status_code == 404:
        raise HTTPException(status_code=404, detail=f"PDB {pdb_id} not found at RCSB.")
    if response.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"RCSB returned HTTP {response.status_code} for {pdb_id}.",
        )

    pdb_text = response.text
    atoms = list(prolife_engine.parse_pdb(pdb_text))
    if not atoms:
        raise HTTPException(status_code=422, detail=f"No ATOM/HETATM records parsed in {pdb_id}.")

    def persist(session: Session) -> None:
        upsert_pdb_index(session, pdb_id=pdb_id, atom_count=len(atoms), source="rcsb")

    _safe_db(persist)
    return PlainTextResponse(content=pdb_text, media_type="chemical/x-pdb")


@app.exception_handler(HTTPException)
async def http_exception_handler(_request, exc: HTTPException):
    detail = exc.detail
    if isinstance(detail, str):
        return JSONResponse(status_code=exc.status_code, content={"error": detail, "detail": detail})
    return JSONResponse(status_code=exc.status_code, content={"detail": detail, "error": str(detail)})


@app.get("/api/v1/structures")
def list_structures(limit: int = 50) -> dict[str, Any]:
    session = SessionLocal()
    try:
        rows = (
            session.query(Structure)
            .order_by(Structure.created_at.desc())
            .limit(min(limit, 200))
            .all()
        )
        index_rows = session.query(PdbIndex).order_by(PdbIndex.fetched_at.desc()).limit(50).all()
        return {
            "structures": [
                {
                    "id": row.id,
                    "pdbId": row.pdb_id,
                    "name": row.name,
                    "atomCount": row.atom_count,
                    "centroid": row.centroid,
                    "radiusOfGyration": row.radius_of_gyration,
                    "createdAt": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ],
            "pdbIndex": [
                {
                    "pdbId": row.pdb_id,
                    "source": row.source,
                    "atomCount": row.atom_count,
                    "fetchedAt": row.fetched_at.isoformat() if row.fetched_at else None,
                }
                for row in index_rows
            ],
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database unavailable: {exc}") from exc
    finally:
        session.close()


@app.post("/api/v1/evidence/import")
def import_evidence(payload: EvidenceImportRequest) -> dict[str, Any]:
    require_research_training_enabled()
    if any(record.source_retrieved_at.utcoffset() is None for record in payload.records):
        raise HTTPException(
            status_code=422,
            detail="source_retrieved_at must include a timezone.",
        )
    session = SessionLocal()
    try:
        rows = []
        for record in payload.records:
            data = _model_data(record)
            data["endpoint_type"] = record.endpoint_type.value
            data["intervention_mode"] = (
                record.intervention_mode.value if record.intervention_mode else None
            )
            data["source_url"] = str(record.source_url)
            rows.append(EvidenceRecord(**data, review_status="draft"))
        session.add_all(rows)
        session.commit()
        return {
            "imported": len(rows),
            "review_status": "draft",
            "record_ids": [row.id for row in rows],
        }
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=f"Evidence import was not saved: {exc}") from exc
    finally:
        session.close()


@app.get("/api/v1/evidence")
def list_public_evidence(
    endpoint_type: EvidenceEndpointType | None = None,
    protein_id: str | None = Query(default=None, min_length=1, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    session = SessionLocal()
    try:
        query = session.query(EvidenceRecord).filter(
            EvidenceRecord.review_status == "released",
            EvidenceRecord.dataset_version.is_not(None),
            EvidenceRecord.released_at.is_not(None),
        )
        if endpoint_type is not None:
            query = query.filter(EvidenceRecord.endpoint_type == endpoint_type.value)
        if protein_id is not None:
            query = query.filter(EvidenceRecord.protein_id == protein_id)
        rows = query.order_by(EvidenceRecord.id.asc()).limit(limit).all()
        return {
            "records": [_evidence_data(row) for row in rows],
            "count": len(rows),
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Evidence store unavailable: {exc}") from exc
    finally:
        session.close()


@app.post("/api/v1/research/gdf11/benchmark")
def run_gdf11_graph_benchmark() -> dict[str, Any]:
    try:
        from scripts.benchmark_gdf11_graph import run_benchmark

        return run_benchmark()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        print(f"[pro-life] GSE287646 Neo4j benchmark failed: {exc}")
        raise HTTPException(
            status_code=503,
            detail=f"GSE287646 Neo4j benchmark unavailable: {exc}",
        ) from exc


@app.post("/api/v1/research/gdf11/kg-gnn-benchmark")
def run_gdf11_kg_gnn_benchmark() -> dict[str, Any]:
    require_research_training_enabled()
    try:
        from scripts.benchmark_gdf11_kg_gnn import run_knowledge_graph_gnn_benchmark

        return run_knowledge_graph_gnn_benchmark()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        print(f"[pro-life] GSE287646 Neo4j knowledge-graph GNN failed: {exc}")
        raise HTTPException(
            status_code=503,
            detail=f"GSE287646 Neo4j knowledge-graph GNN unavailable: {exc}",
        ) from exc


@app.post("/api/v1/gnn/infer")
def gnn_infer(payload: GnnInferRequest) -> dict[str, Any]:
    try:
        return gnn_pipeline.infer(payload.sequence, payload.coordinates)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GNNUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except GNNArtifactError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/v1/gnn/status")
def gnn_status() -> dict[str, Any]:
    return gnn_pipeline.status()


@app.post("/api/v1/gnn/train")
def train_gnn(payload: GnnTrainingRequest) -> dict[str, Any]:
    require_research_training_enabled()
    examples = [_model_data(example) for example in payload.examples]
    try:
        for example in examples:
            gnn_pipeline.coords_to_graph(example["sequence"], example["coordinates"])
        return gnn_pipeline.train(
            examples,
            version=datetime.now(timezone.utc).strftime("contact-gnn-%Y%m%d%H%M%S%f"),
            endpoint_type=payload.endpoint_type.value,
            endpoint_name=payload.endpoint_name,
            unit=payload.unit,
            seed=VALIDATION_SEED,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GNNUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/training/examples")
def add_training_examples(payload: TrainingExamplesRequest) -> dict[str, Any]:
    require_research_training_enabled()
    session = SessionLocal()
    try:
        for example in payload.examples:
            sequence_features(example.sequence)
        rows = [
            TrainingExample(**_model_data(example))
            for example in payload.examples
        ]
        session.add_all(rows)
        session.commit()
        return {"added": len(rows)}
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=f"Training examples were not saved: {exc}") from exc
    finally:
        session.close()


@app.post("/api/v1/training/run")
def run_training() -> dict[str, Any]:
    require_research_training_enabled()
    session = SessionLocal()
    try:
        rows = session.query(TrainingExample).order_by(TrainingExample.id.asc()).all()
        examples = [
            {
                "protein_id": row.protein_id,
                "sequence": row.sequence,
                "outcome": row.outcome,
                "toxicity": row.toxicity,
                "evidence_quality": row.evidence_quality,
            }
            for row in rows
        ]
        version = datetime.now(timezone.utc).strftime("baseline-%Y%m%d%H%M%S%f")
        current_artifact_path = default_artifact_path()
        artifact_path = versioned_artifact_path(version)
        training_examples, validation_examples = split_examples_by_protein(
            examples,
            validation_fraction=VALIDATION_FRACTION,
            seed=VALIDATION_SEED,
        )
        training_proteins = {example["protein_id"] for example in training_examples}
        validation_proteins = {example["protein_id"] for example in validation_examples}

        validation: dict[str, Any] = {
            "status": "unavailable",
            "reason": "At least 3 distinct protein IDs are required for a protein-group holdout.",
            "seed": VALIDATION_SEED,
            "fraction": VALIDATION_FRACTION,
            "training_protein_count": len(training_proteins),
            "validation_protein_count": 0,
            "training_example_count": len(training_examples),
            "validation_example_count": 0,
            "metrics": None,
        }
        if validation_examples:
            evaluation_model = SequenceRejuvenationModel()
            evaluation_model.fit(training_examples, version)
            validation["status"] = (
                "available"
                if len(validation_proteins) >= MIN_VALIDATION_PROTEINS
                else "limited"
            )
            validation["reason"] = (
                None
                if validation["status"] == "available"
                else (
                    f"Validation uses only {len(validation_proteins)} distinct protein IDs; "
                    f"at least {MIN_VALIDATION_PROTEINS} are recommended for a less limited estimate."
                )
            )
            validation["metrics"] = evaluation_model.evaluate(validation_examples)

        model = SequenceRejuvenationModel()
        metrics = model.fit(examples, version)
        metrics["validation"] = validation
        model.save(artifact_path)
        model.save(current_artifact_path)
        run = ModelRun(
            version=version,
            example_count=len(rows),
            metrics=metrics,
            artifact_path=str(artifact_path),
        )
        session.add(run)
        session.commit()
        return {
            "version": version,
            "example_count": len(rows),
            "protein_count": len({row.protein_id for row in rows}),
            "metrics": metrics,
            "artifact_path": str(artifact_path),
        }
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=500, detail=f"Training failed: {exc}") from exc
    finally:
        session.close()


@app.post("/api/v1/candidates/rank")
def rank_candidates(payload: CandidateRankRequest) -> dict[str, Any]:
    model = SequenceRejuvenationModel(str(default_artifact_path()))
    try:
        ranked = [
            {"protein_id": candidate.protein_id, **model.predict(candidate.sequence)}
            for candidate in payload.candidates
        ]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    ranked.sort(key=lambda candidate: float(candidate["ranking_score"]), reverse=True)
    return {"model_version": model.version, "candidates": ranked}


@app.post("/api/v1/feedback")
def add_experiment_feedback(payload: TrainingExampleInput) -> dict[str, Any]:
    """Record a reviewed experimental result for the next training run."""
    require_research_training_enabled()
    session = SessionLocal()
    try:
        sequence_features(payload.sequence)
        row = TrainingExample(**_model_data(payload))
        session.add(row)
        session.commit()
        return {"accepted": True, "training_example_id": row.id}
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=f"Feedback was not saved: {exc}") from exc
    finally:
        session.close()


@app.get("/api/v1/training/runs")
def list_training_runs(limit: int = 20) -> dict[str, Any]:
    session = SessionLocal()
    try:
        rows = session.query(ModelRun).order_by(ModelRun.created_at.desc()).limit(min(limit, 100)).all()
        return {
            "runs": [
                {
                    "version": row.version,
                    "exampleCount": row.example_count,
                    "metrics": row.metrics,
                    "artifactPath": row.artifact_path,
                    "createdAt": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ]
        }
    finally:
        session.close()
