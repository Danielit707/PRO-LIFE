# PRO-LIFE

![PRO-LIFE main interface](images/main_section.png)

PRO-LIFE is an early research prototype for organizing protein evidence and
estimating potential rejuvenation-related outcomes. The intended product will
use known protein data and reviewed experimental feedback to help researchers
prioritize candidate proteins. Its planned learning design separates evidence
available to everyone from private laboratory feedback.

The project is an exploratory decision-support system, not a medical device and
not evidence that a protein can rejuvenate an organism. Model scores are
hypotheses that require expert review, controlled experiments, safety assessment,
and reproducible evidence.

## Current capabilities

The current application provides:

- 3D protein coordinate input through built-in samples, raw coordinates, PDB IDs,
  and uploaded files.
- PDB retrieval through the RCSB Protein Data Bank.
- High-performance centroid, radius-of-gyration, maximum-distance, and bounding-box
  calculations through a C++ extension.
- Interactive 3D visualization with Three.js.
- A FastAPI backend with PostgreSQL persistence.
- A transparent baseline sequence model that estimates:
  - `benefit_score`: estimated rejuvenation-related outcome.
  - `toxicity_risk`: estimated toxicity-related risk.
  - `uncertainty`: an estimate of model uncertainty.
  - `ranking_score`: a combined ranking value.
- An initial feedback/training workflow for adding experimental example data,
  retraining the baseline, and ranking supplied candidate sequences. The app
  does not verify or approve submitted evidence.
- A browser-based sequence workbench for candidate ranking and model-run
  evaluation history, with training and data-write routes disabled by default
  behind a backend feature flag.

The current sequence model is intentionally simple. It uses amino-acid
composition, sequence length, hydrophobic fraction, and charged-residue fraction.
It is designed to make the training process inspectable and replaceable, not to
serve as a validated biological predictor.

## Product vision and data boundaries

The planned public product is a **prediction service**, not a public feedback
submission platform. It will make predictions from a released public model
trained on known protein data and publicly available laboratory results that
have been curated and reviewed before inclusion:

```text
Known protein data + publicly released lab results
                         |
              Curate, review, version
                         |
                         v
                 Public dataset/model
                         |
             +-----------+-----------+
             |                       |
             v                       v
      Public user submits       Public model version,
      candidate sequence        score and uncertainty
```

Public users can request predictions; they do not submit experimental feedback
to the public service. Publicly available lab results enter only through a
curated dataset/model release, with source provenance and review—not as
automatic online learning.

The separate future laboratory product may provide predictions based on the
public model plus that laboratory's own private feedback:

```text
Released public model + one lab's private feedback
                         |
                         v
              Lab-specific prediction

Private data and derived model artifacts stay within that lab by default.
They never train the public model or appear to another lab unless there is
explicit authorization and an independently reviewed sharing process.
```

Lab signup alone is not sufficient to establish that a user represents a real
laboratory. Private workspaces therefore require a future identity-verification
and authorization design before private research data is accepted.

These are **product requirements, not features currently delivered**. The
current schema has no laboratory identity, tenant boundary, visibility or
consent status. It uses one shared `training_examples` table and one active
model artifact. The disabled-by-default research-write flag is not
authentication, authorization, privacy isolation, or a public dataset release
process. Do not put confidential laboratory data in this prototype or expose
its write endpoints publicly.

## Architecture

```text
Browser
  |
  | Next.js, React, TypeScript, Tailwind CSS, Three.js
  v
Frontend container (:3000)
  |
  | /api/* rewrite
  v
Backend container (:8000)
  |
  +-- FastAPI routes and Pydantic validation
  +-- SQLAlchemy/PostgreSQL persistence
  +-- HTTPX requests to RCSB PDB
  +-- Python binding to the C++ engine
  |
  v
C++/pybind11 geometry and PDB engine

PostgreSQL container (:5432)
```

## Repository layout

```text
backend/
  app/
    api/                 Future API modules
    ml/                  Sequence model and graph pipeline
    models/              Future model-specific modules
    pipelines/           Future data/training pipelines
    db.py                SQLAlchemy engine and persistence helpers
    main.py              FastAPI application and routes
  csrc/                  Future backend-native source files
  Dockerfile
  pyproject.toml
  requirements.txt
  requirements-ml.txt
  setup.py

database/                Future database migrations/seeds

engine_cpp/
  include/
  src/
    geometry.cpp         pybind11 geometry/PDB extension
  tests/                 Future C++ tests
  CMakeLists.txt

frontend/
  src/
    components/          React UI components
    data/                Built-in sample structures
    pages/               Next.js Pages Router
    services/             Future frontend API/service modules
    styles/               Global Tailwind stylesheet
    utils/                PDB and coordinate parsers
    types.ts             Shared frontend types
  Dockerfile
  package.json
  tsconfig.json

docker-compose.yml
docs/
```

## Frontend

The frontend is a Next.js 14 application using the Pages Router.

Important files:

- `frontend/src/pages/index.tsx`: main PRO-LIFE interface.
- `frontend/src/pages/_app.tsx`: imports global CSS.
- `frontend/src/components/viewport3D.tsx`: Three.js molecular viewport.
- `frontend/src/components/coordinateInput.tsx`: sample, PDB, raw-coordinate,
  and file-upload input.
- `frontend/src/components/metricsOverview.tsx`: displays analysis metrics.
- `frontend/src/components/apiInspector.tsx`: displays the geometry API payload.
- `frontend/src/styles/globals.css`: Tailwind base, components, and utilities.

The frontend dependencies include:

- React and React DOM for UI rendering.
- Next.js for routing and bundling.
- TypeScript for static typing.
- Tailwind CSS and PostCSS for styling.
- Three.js for WebGL-based 3D rendering.
- `lucide-react` for interface icons.
- `pdbe-molstar`/Mol* dependencies for future molecular visualization work.

Next.js rewrites browser requests such as:

```text
/api/v1/geometry/analysis
```

to the backend service:

```text
http://backend:8000/api/v1/geometry/analysis
```

## Backend API

The backend is a FastAPI application in `backend/app/main.py`.

### Structure and geometry

```text
GET  /api/v1/health
POST /api/v1/geometry/centroid
POST /api/v1/geometry/analysis
GET  /api/v1/pdb/{code}
GET  /api/v1/structures
```

`POST /api/v1/geometry/analysis` accepts:

```json
{
  "coordinates": [
    [0.0, 0.0, 0.0],
    [1.3, 1.1, 1.5]
  ],
  "name": "optional structure name",
  "pdb_id": "optional PDB ID"
}
```

It returns the centroid, atom count, radius of gyration, maximum distance from
the centroid, and bounding-box dimensions.

`GET /api/v1/pdb/{code}` validates a four-character PDB code, downloads the PDB
file from RCSB, parses its `ATOM`/`HETATM` records through the native engine,
and returns the PDB text.

### Baseline learning and feedback

The current learning workflow is:

```text
1. Add reviewed examples or experimental feedback.
2. Train a new model version.
3. Rank explicitly supplied candidate sequences.
4. Review results and perform experiments.
5. Add the new results as feedback.
6. Train again.
```

Current endpoints:

```text
POST /api/v1/training/examples
POST /api/v1/training/run
POST /api/v1/candidates/rank
POST /api/v1/feedback
GET  /api/v1/training/runs
```

Training examples contain:

- Protein identifier
- Amino-acid sequence
- Organism, cell type, and tissue context
- Assay name
- Outcome score
- Toxicity score
- Evidence quality
- Source

The model does not silently update after a prediction. New evidence is stored,
and a separate training run creates a new versioned artifact. This is safer and
more reproducible than changing production weights immediately after one report.

Each training run writes an immutable versioned artifact under
`backend/models/`; the active model is also updated at
`rejuvenation-baseline.json`. Docker Compose mounts this directory as the
`modeldata` named volume so active and versioned artifacts survive container
recreation. Set `MODEL_DIR` to use a different artifact directory.

Each training run uses a deterministic 80/20 holdout grouped by protein ID when
at least three distinct proteins are available. This prevents examples for one
protein from appearing in both training and validation. The saved model is
retrained on all submitted examples after evaluation. Run records include
training and validation MAE/RMSE for outcome and toxicity, the split seed,
protein/example counts, and a validation status. Fewer than three distinct
proteins disables holdout evaluation; fewer than ten validation proteins marks
the evaluation as limited. Even larger holdouts are exploratory and do not
establish biological validity.

For example, `POST /api/v1/training/run` returns training metrics and a
`metrics.validation` object containing its status, split details, and held-out
metrics. The same object is stored in the model-run record and returned by
`GET /api/v1/training/runs`.

### Current limitations of the learning API

The feedback and training endpoints are an early baseline and should not yet be
exposed to the public internet. Before production use, they need:

- Authentication and authorization.
- Researcher roles and explicit permissions.
- Audit logs recording who submitted or approved evidence.
- Dataset versioning and provenance checks.
- Duplicate and conflict handling for contradictory results.
- Review or approval workflows before data enters a training run.
- Rate limiting and input-size limits.
- Secure secret and database configuration.
- Model rollback and promotion controls.

In particular, a user should not be able to submit arbitrary feedback and
immediately influence a production model. A safer workflow is:

```text
Researcher submits result
        |
        v
Evidence is stored as pending
        |
        v
Authorized reviewer verifies source, assay, and result
        |
        v
Evidence is marked approved
        |
        v
A controlled training job creates a candidate model
        |
        v
Metrics and review approve or reject promotion
```

## Prediction and model approach

The project does not yet have a validated scientific or ML architecture for its
long-term goals. A transparent sequence baseline is currently implemented so
the evidence, training, and evaluation workflow can be exercised. A graph neural
network is one possible future model, not a requirement already established by
the code or by validation results.

### What exists today

- **Sequence baseline:** `backend/app/ml/sequence_model.py` converts a sequence
  into amino-acid composition, length, hydrophobic fraction, and charged
  fraction. It fits linear models for outcome and toxicity. The training code
  supports a protein-group holdout, but the schema and endpoints are currently
  shared across all users.
- **Graph construction stub:** `backend/app/ml/pipeline.py` regards each input
  coordinate as a node and connects pairs within an 8 Å distance cutoff. It
  reports graph statistics; it does not train a graph model or make a GNN
  prediction.
- **Neural networks:** PyTorch and PyTorch Geometric are listed as optional
  dependencies in `backend/requirements-ml.txt`, but no trained neural network,
  learned protein embedding, or GNN weights are implemented or loaded.

### Where a graph model could fit

A future structure-aware model could represent a protein as a graph: nodes
could represent residues (or atoms), and edges could represent sequence
neighborhoods or spatial contacts. Node and edge features would need to be
defined from data that is actually available—for example, amino-acid identity,
structure-derived geometry, and experimentally measured epigenetic marks or
states if those become part of the project's evidence.

A GNN could then learn from relationships between local protein structure and
reviewed experimental outcomes. It should be compared against simpler sequence
and structure baselines on the same protein-separated validation splits. It is
worth adopting only if there is sufficient appropriate data, a well-defined
prediction target, and reproducible evidence that it improves held-out
performance. A 3D contact graph alone does not model epigenetics.

The phrase **“mitigation of molecular entropy” is not currently an implemented
objective or measured outcome**. Before making it part of a model claim, define
what kind of entropy is meant, how it is measured from an assay or structure,
and how a predicted change would be validated experimentally. Until then, the
implemented target is only the supplied rejuvenation-related outcome and
toxicity labels—not entropy reduction.

## Intended public evidence-to-prediction workflow

The planned public workflow is:

```text
Known protein data + publicly released lab results
        |
        | Curated, reviewed, and versioned by maintainers
        v
Released public dataset and model
        |
        v
Public user submits candidate sequence
        |
        v
Prediction with model/dataset version and uncertainty
```

Candidate suggestions should include explanations such as:

- Which training examples or sources influenced the ranking.
- Which sequence or structural features were important.
- How similar the candidate is to known proteins.
- Expected benefit and toxicity risk.
- Uncertainty and out-of-distribution warnings.
- The model and dataset versions used.

The current `/api/v1/candidates/rank` endpoint only ranks candidates supplied by
the caller. It does not yet discover new proteins automatically. It currently
uses the one active local model artifact; a first-time deployment has no
scientifically trained public artifact unless one is supplied. Candidate
generation, curated public data ingestion, and reproducible public model
releases are future work.

Implementing this workflow safely will require authenticated laboratory
workspaces, tenant-scoped evidence and predictions, explicit sharing consent,
review and provenance records, isolated public and lab-specific datasets and
model versions, and tests that prove one lab cannot access or influence another
lab's private data. Until that exists, the public service should remain
prediction-only and laboratory-private feedback must not be collected by this
application.

## Native engine

The C++ engine in `engine_cpp/src/geometry.cpp` is compiled as the
`prolife_engine` Python extension using pybind11 and C++17.

It exposes:

```text
compute_centroid()
compute_analysis()
parse_pdb()
```

`compute_analysis()` calculates:

- Centroid
- Coordinate count
- Radius of gyration
- Maximum distance from centroid
- Bounding-box minimum and maximum
- Bounding-box dimensions

Keeping these operations in C++ provides a fast native implementation while
allowing the FastAPI application to call them as ordinary Python functions.

## Running with Docker

Requirements:

- Docker Desktop with the Linux engine running.

Start the complete stack:

```powershell
cd D:\proyects2\pro-life
docker compose up --build
```

The first build can take a while because Docker downloads base images, installs
Node and Python dependencies, installs native C++ build tools, and compiles the
Python/C++ extension. Root and frontend `.dockerignore` files exclude local
environments, dependencies, and generated output from their build contexts.
The backend Dockerfile installs Python dependencies before copying application
code so those dependencies can be reused from cache on source-only changes.

For local development, Compose uses its PostgreSQL service by default. To use a
Neon database instead, copy `.env.example` to `.env` and replace `DATABASE_URL`
with the PostgreSQL connection string from Neon Console's **Connect** dialog.
Use the pooled connection string for the application and retain Neon’s
`sslmode=require` parameter. The connection string contains the host, database
name, username, and password; treat it as a secret. Keep `.env` untracked and
never paste the URL or password into issues, commits, or chat. The separate
Neon AI Gateway credential is not a PostgreSQL database credential.

Research-data writes and model training are disabled by default through
`ENABLE_RESEARCH_TRAINING`. For trusted local experimentation only, set it to
`true` in the Compose environment (for example, in your ignored `.env.local`
file and start with `docker compose --env-file .env.local up --build`). The
feature flag is enforced by the backend on example, feedback, and training
write routes; it is not authentication. Never enable it on a publicly reachable
deployment until authentication and authorization are implemented.

GitHub Actions runs a Docker Compose smoke test on pushes and pull requests,
including checks of the backend root and health endpoints.

Services:

- Frontend: http://localhost:3000
- Backend: http://localhost:8000
- FastAPI documentation: http://localhost:8000/docs
- Health endpoint: http://localhost:8000/api/v1/health
- PostgreSQL: localhost:5432

The backend root URL (`http://localhost:8000/`) returns API information and
links to the interactive documentation and health endpoint. Use `/docs` to
explore and try the API routes.

Useful commands:

```powershell
docker compose ps
docker compose logs -f frontend
docker compose logs -f backend
docker compose build --no-cache frontend
docker compose up -d --force-recreate frontend
docker compose exec frontend npm ls three
```

## Safety and scientific use

PRO-LIFE is intended to organize hypotheses and prioritize research, not to
replace biological validation. A high score is not proof of efficacy, and a low
score is not proof of safety or ineffectiveness.

Any real-world use should include qualified scientific review, appropriate
biosafety and ethics procedures, controlled experiments, negative results, and
complete provenance for every training example. Experimental feedback should be
reviewed before it is allowed to influence a future model version.

## Development roadmap

1. Define measurable rejuvenation-related outcome labels, assay normalization,
   evidence quality, and data provenance with scientific collaborators.
2. Add authentication, laboratory workspaces, roles, and audit logging.
3. Implement tenant-scoped private evidence and explicit, reviewed sharing
   consent; test cross-lab data and model isolation.
4. Version public and lab-specific datasets and models, with reproducible
   training, rollback, and promotion.
5. Build curated public evidence ingestion with source provenance and review.
6. Compare the current sequence baseline with suitable sequence embeddings and
   structure-aware models on the same protein-separated evaluation.
7. Implement and validate a GNN only if the graph features, sample size, and
   held-out results justify it.
8. Define and measure any molecular-entropy objective before claiming entropy
   mitigation.
9. Add explainable candidate generation, uncertainty, out-of-distribution,
   toxicity, and novelty safeguards.
10. Add a human-reviewed experimental prioritization workflow and prospective
    validation.
