# PRO-LIFE

This project is licensed under the [MIT License](LICENSE). This license
applies to the project code; third-party dependencies and datasets may have
their own terms, which should be checked separately.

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
- A separate endpoint-typed public-evidence record schema that retains
  measurement context and source provenance; imports are drafts and do not
  feed either model automatically.
- A GEO GSE287646 importer for GDF11-treated and control mesenchymal stem-cell
  RNA-seq marker evidence; these transcript measurements are not proof of
  rejuvenation and are not enough to train a general protein model.
- An optional residue-contact GNN implementation with sequence-aligned
  C-alpha inputs, protein-group holdout evaluation, and explicit unavailable
  behavior until a compatible trained artifact exists.
- An exploratory relation-aware knowledge-graph GNN that trains held-out-sample
  folds from the Neo4j projection of GSE287646 evidence; it does not produce a
  saved model or validated new-protein rejuvenation predictions.

The current sequence model is intentionally simple. It uses amino-acid
composition, sequence length, hydrophobic fraction, and charged-residue fraction.
It is designed to make the training process inspectable and replaceable, not to
serve as a validated biological predictor.

Except for the explicitly labeled GSE287646 graph experiment below, the
biological targets and public datasets described here are research directions,
not current model inputs or outputs.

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
current schema has no laboratory identity, tenant boundary, or consent model.
It uses one shared `training_examples` table and one active model artifact.
Curated public evidence is stored separately in `evidence_records`; that table
does not provide private lab separation and is not connected to training. The
disabled-by-default research-write flag is not authentication, authorization,
privacy isolation, or a public dataset release process. Do not put confidential
laboratory data in this prototype or expose its write endpoints publicly.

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
  +-- Curated evidence records, separate from model training examples
  +-- Research-only Neo4j graph import and study-context benchmark
  +-- HTTPX requests to RCSB PDB
  +-- Python binding to the C++ engine
  |
  v
C++/pybind11 geometry and PDB engine

PostgreSQL container (:5432)

Neo4j container (:7474 browser, :7687 Bolt; localhost-only ports)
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

### Structure GNN

The optional GNN uses one residue node per amino acid, one-hot amino-acid
features, sequence-neighbor and 8 Å C-alpha contact edges, and radial-basis
distance features. Message passing and graph-level pooling are implemented in
native PyTorch; PyTorch Geometric is not required. Inputs must provide a
sequence and exactly one finite C-alpha coordinate per residue.

An inference request has this shape:

```json
{
  "sequence": "ACD",
  "coordinates": [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 1.0, 0.0]],
  "coordinate_type": "c_alpha"
}
```

```text
GET  /api/v1/gnn/status
POST /api/v1/gnn/infer
POST /api/v1/gnn/train
```

Inference returns `503` when no compatible trained artifact exists; it never
falls back to the sequence baseline or produces a synthetic prediction. The
Compose build installs the optional CPU PyTorch runtime by default
(`INSTALL_ML_DEPS=true`); set it to `false` in `.env` only if you do not need
GNN training or inference. Installing PyTorch makes the implementation
executable but does not create trained weights.

The structure-GNN status, inference, and training APIs remain available, but
the frontend's research panel is now the separate Neo4j knowledge-graph GNN
benchmark described below. Structure-GNN training remains gated by
`ENABLE_RESEARCH_TRAINING=true` in `.env` because the route is unauthenticated
and is intended only for trusted local research. It requires one endpoint and
unit per request, source/study accessions for every example, at least ten
distinct proteins, and at least three independent study/protein groups.
Evaluation holds out entire connected groups before final training; examples
sharing either a protein or a study are kept in the same partition. The
endpoint is a research scaffold, not authenticated or scientifically
validated. GSE287646 cannot satisfy its training-data requirements because it
contains only one treated protein and no structure-aligned protein-level
labels.

The GNN training route accepts the curated labels, sequences, and C-alpha
coordinates in the request; it does not train directly from `evidence_records`.
Those records remain drafts and lack the structure-linked, multi-protein labels
needed for responsible training. Automatically connecting evidence releases to
GNN training is future work after data compatibility and review rules exist.
On successful training, the active and versioned PyTorch artifacts are saved to
the `modeldata` volume and loaded for inference. Rebuild and restart with the ML
runtime installed, enable the local research gate, and restart the backend to
use training:

```env
INSTALL_ML_DEPS=true
ENABLE_RESEARCH_TRAINING=true
```

Then run `docker compose up -d --build backend frontend`. Do not enable this
unauthenticated training route on a network-accessible deployment.

### Curated evidence foundation

The `evidence_records` table preserves each measurement as its own typed record
instead of collapsing clocks, markers, affinity, omics, and lifespan into one
outcome score. Records include an endpoint name, measured value and unit,
optional uncertainty, organism/tissue/cell context, assay and treatment
details, source URL/accession/license, and retrieval time. Endpoint types are
`epigenetic_clock_delta`, `senescence_marker`, `binding_affinity`,
`omics_response`, `lifespan_healthspan`, and `other`.

`POST /api/v1/evidence/import` accepts batches of up to 250 JSON records and
stores them with `review_status: "draft"`; callers cannot set review or release
status. It is disabled unless `ENABLE_RESEARCH_TRAINING=true`, which is only a
local/research feature gate, not authentication. `GET /api/v1/evidence` returns only records explicitly marked `released` with a
dataset version and release timestamp. Optional `endpoint_type`, `protein_id`,
and `limit` query parameters filter that public view. There is intentionally no
public review/promotion route; controlled curation must review provenance,
endpoint semantics, data reuse terms, and study context before release.

The evidence table has a versioned Alembic migration, applied at backend
startup; `create_all` remains in place for the existing tables. The migration
also recognizes a table already created by an earlier prototype startup.
Imported evidence remains separate from `training_examples` and does not
affect candidate predictions.

#### First treatment-linked evidence candidate: GEO GSE287646

`backend/scripts/import_geo_gdf11_senescence.py` retrieves the sample metadata
and featureCounts matrix for
[GSE287646](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE287646), a
GDF11-treatment study in human mesenchymal stem cells. It prepares 80
sample-level marker records (five genes across 16 samples): untreated, GDF11,
mitomycin-C senescence induction, and mitomycin-C plus GDF11, with four
biological replicates per group. The records cover `CDKN1A`, `CDKN2A`,
`CDKN2B`, `IL6`, and `CXCL8`. GEO sample accessions are mapped to matrix
columns through each sample's library-name metadata; import validation checks
the complete mapping, marker IDs, counts, and normalized values.

The importer computes DESeq2-style median-of-ratios size factors from the
featureCounts matrix and stores normalized counts. It does **not** run DESeq2
differential-expression analysis or calculate treatment-effect deltas or
statistical significance. These are transcript-level measurements, not
p16/p21 protein assays or definitive evidence of functional rejuvenation. The
study contains only one intervention protein (GDF11), so it cannot train a
general protein-effect predictor or a structure GNN. The associated article
(DOI `10.1186/s13104-025-07262-8`) is CC BY 4.0; the GEO series has no separate
dataset license statement. All imported records remain drafts pending source,
assay, and reuse review.

Prepare and inspect the payload without changing the database:

```powershell
docker compose exec -T backend python scripts/import_geo_gdf11_senescence.py --output /tmp/gse287646-evidence.json
```

In a trusted local/research environment only, submit the payload to the
evidence-import route. That route requires `ENABLE_RESEARCH_TRAINING=true` and
stores every record as a draft; it is not suitable for a publicly reachable
deployment:

```powershell
docker compose exec -T backend python scripts/import_geo_gdf11_senescence.py --submit
```

The previous `GSE332751` importer remains available as a **replicative
senescence reference only**. It is not a protein-treatment dataset. Neither
dataset is automatically released, used for training, or used in candidate
ranking. Public evidence reads include only explicitly reviewed and versioned
records.

##### Exploratory Neo4j benchmark (not a public efficacy score)

The Compose stack includes Neo4j. The research-only script
`backend/scripts/benchmark_gdf11_graph.py` projects GSE287646's study, sample,
condition, intervention, marker, and measurement relationships into Neo4j. It
then compares:

- **Baseline:** training-set mean for each marker.
- **Neo4j graph:** mean of the other training samples connected to the same
  study condition and marker.

Both use leave-one-sample-out evaluation: every marker value belonging to the
held-out sample is excluded from that fold. The script prints MAE/RMSE,
percentage change versus baseline, per-marker metrics, and held-out predictions.
This tests whether treatment-context neighbors help predict **replicate marker
transcript abundance within this study**. It does not predict rejuvenation
potential, compare different intervention proteins, or establish out-of-study
performance. It is a transparent graph-neighbor baseline, not a trained GNN.
Source records remain drafts; the benchmark does not release them or expose a
public prediction endpoint.

Run it locally after the draft GSE287646 records have been imported:

```powershell
docker compose up --build -d backend neo4j
docker compose exec -T backend python -m scripts.benchmark_gdf11_graph
```

The frontend's **Neo4j graph benchmark** panel runs the same evaluation through
`POST /api/v1/research/gdf11/benchmark` and displays the aggregate and
per-marker results. Each run refreshes the Neo4j projection from the current
PostgreSQL evidence records before querying graph neighbors.

The **Neo4j knowledge-graph GNN** panel runs a separate supervised,
relation-aware, two-layer GNN through
`POST /api/v1/research/gdf11/kg-gnn-benchmark`. It reads the projected graph
back from Neo4j, uses study/sample/condition/measurement/marker/protein node
types and their relations, and encodes intervention mode as an explicit feature.
It trains a fresh model for each leave-one-sample-out fold and compares against
both the training-mean and Neo4j condition-neighbor baselines. Held-out sample
measurement values are not model input features or training labels. Fold models
are discarded after scoring; no production artifact is saved.

This is only a smoke test of graph-GNN training on GSE287646's 16 samples and 80
normalized transcript measurements. The study has one administered protein
(GDF11) and no genetic-perturbation examples. Even if its within-study metrics
improve on the baselines, that does not establish performance on unseen proteins,
intervention modes, studies, or rejuvenation outcomes. Training and evaluation
remain exploratory, not a public efficacy score.
Because it runs unauthenticated training compute, the benchmark also requires
`ENABLE_RESEARCH_TRAINING=true`; the UI stays disabled while the flag is off.
Enable it only for trusted local research. The flag is not authentication and
must remain off on public deployments.

An observed run produced pooled MAE/RMSE of **26,906.95 / 66,584.75** for the
GNN, compared with **54,555.66 / 91,257.17** for the training-mean baseline
and **22,443.66 / 58,995.87** for the Neo4j neighbor baseline. Thus the GNN
improved on the mean baseline but had **19.89% higher MAE** and **12.86% higher
RMSE** than the simpler neighbor method. Macro-average per-marker improvement
versus the mean baseline was 25.25% MAE and 10.77% RMSE. The GNN also regressed
on some markers; do not describe it as outperforming the graph baseline.

Neo4j's browser and Bolt ports bind to localhost. The Compose `graphdata` volume
persists the bundled Neo4j database across container restarts and rebuilds.
The benchmark does not store proteins' sequences or structures in Neo4j: the
current graph has a GDF11 intervention node linked to study samples, plus
condition, marker, and measurement nodes. PostgreSQL remains the source of the
evidence records; each benchmark run projects those records into Neo4j.

The Neo4j Browser is a separate application and asks for Neo4j credentials. For
the bundled service, the username is `neo4j` and the password is
`NEO4J_PASSWORD` in your ignored `.env` file (default:
`local-development-only`). Neo4j only uses `NEO4J_AUTH` when initializing a
new data volume. If the volume already existed when you changed `.env`, its
stored password is unchanged; use the password set when that volume was first
initialized. Do not remove the `graphdata` volume to change credentials, since
that would delete its graph data.

You can instead connect the backend to a Neo4j instance you manage. Copy
`.env.example` to `.env`, then set:

- `NEO4J_URI`: for Neo4j installed on the same Windows machine as Docker, use
  `bolt://host.docker.internal:7687`; for Aura, use its `neo4j+s://...` URI.
- `NEO4J_USER`, `NEO4J_PASSWORD`, and `NEO4J_DATABASE`: credentials and database
  name for that instance.
- `NEO4J_BROWSER_URL`: your local Neo4j Browser URL or the browser/console URL
  for your hosted instance. The frontend's **Open Neo4j Browser** link uses it.

If your locally installed Neo4j already uses ports 7474 and 7687, avoid a port
collision with the bundled container by changing `NEO4J_BROWSER_PORT` and
`NEO4J_BOLT_PORT` in `.env` to unused host ports (for example 7475 and 7688).
The app's `NEO4J_URI` should still point to your installed instance at
`bolt://host.docker.internal:7687`, and `NEO4J_BROWSER_URL` should point to its
Browser at `http://localhost:7474`.

Restart the app after editing `.env` with `docker compose up -d --build`.
Credentials stay in the backend environment; the frontend only links to the
Browser and calls the backend API. It does not connect to Bolt directly. For a
locally installed Neo4j, keep its database service running and its Bolt port
reachable from Docker. Its own configured database storage keeps the data
persistent; the Compose `graphdata` volume applies only to the bundled service.
Never expose Neo4j ports or credentials to a public network.

Neo4j is the graph database; the backend's PyTorch implementation performs
GNN training. The knowledge-graph GNN reads the projected Neo4j evidence graph
and runs exploratory within-study leave-one-sample-out training now. Current
GSE287646 data has one intervention protein and transcript marker outcomes, so
it cannot responsibly train or validate a general protein-rejuvenation model.
A useful model still requires curated outcomes across multiple intervention
proteins, genetic perturbations, and independent studies, then evaluation on
held-out proteins or studies. Neither this exploratory GNN nor the neighbor
benchmark is suitable for public or clinical use.

An initial run on the imported records evaluated 80 measurements from 16
samples. Pooled MAE was 54,555.66 for the per-marker mean baseline and
22,443.66 for the Neo4j condition-neighbor predictor (58.86% lower); pooled
RMSE fell from 91,257.17 to 58,995.87 (35.35% lower). The macro-average
per-marker improvement was 42.67% MAE and 27.90% RMSE; CDKN2A was worse with
the graph predictor (20.99% higher MAE). These are median-ratio normalized
RNA-count units.
Pooled scores are dominated by high-count markers, so the script also reports
per-marker results and the macro-average. This small, single-study result is
not independent validation or evidence of improved protein/rejuvenation
prediction; rerun the script to refresh metrics from the current database.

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

The project does not yet have a validated scientific or ML architecture for
its long-term goals. A transparent sequence baseline is implemented for
workflow experiments, and an optional structure-GNN scaffold is now
implemented. Neither model is scientifically validated or supported by a
sufficient curated training dataset.

### What exists today

- **Sequence baseline:** `backend/app/ml/sequence_model.py` converts a sequence
  into amino-acid composition, length, hydrophobic fraction, and charged
  fraction. It fits linear models for outcome and toxicity. The training code
  supports a protein-group holdout, but the schema and endpoints are currently
  shared across all users.
- **Residue-contact GNN scaffold:** `backend/app/ml/pipeline.py` validates
  sequence-aligned per-residue C-alpha coordinates and constructs spatial
  contact plus sequential edges. `backend/app/ml/gnn_model.py` implements
  amino-acid node features, radial distance features, message passing,
  protein-group holdout evaluation, versioned artifacts, and inference.
  PyTorch is optional, and no trained artifact is included. Inference reports
  unavailable until compatible weights exist.
- **Neo4j knowledge-graph GNN:** `backend/app/ml/knowledge_graph_gnn.py`
  implements typed-node, relation-specific message passing for the exploratory
  GSE287646 leave-one-sample-out benchmark. It trains one temporary model per
  fold from the Neo4j projection, masks all held-out sample labels, and compares
  against the training-mean and condition-neighbor baselines. Its current
  single-study performance is worse than the neighbor baseline; it saves no
  production artifact and does not generalize to unseen proteins or studies.
- **Model readiness:** GSE287646 offers transcript-level response evidence for
  only one intervention protein. It is not a suitable multi-protein GNN
  training set, so the GNN training endpoint requires at least ten distinct
  protein IDs and does not train on the imported evidence table automatically.

### Candidate biological targets

These are possible measurable targets to investigate. They are not interchangeable
labels and none is currently calculated by this application:

| Candidate endpoint | Possible measurement | Interpretation and caveats |
|---|---|---|
| Epigenetic clock change | Change in a named DNA-methylation clock estimate from matched pre/post-treatment samples, preferably relative to a control | Record clock/version, tissue or cell type, assay/platform, timepoint, and uncertainty. Horvath, Hannum, and GrimAge are distinct measures; their outputs are not interchangeable. |
| Senescence-associated response | Change in specified markers such as `CDKN2A`/p16, `CDKN1A`/p21, and a defined SASP panel | Marker expression is context-dependent and individual markers do not alone establish that cells became younger or that senescence was reversed. Define assay, cell type, normalization, and timepoint. |
| Target engagement / binding | Experimentally measured affinity such as `Kd`, or a reported binding free-energy change `ΔG`, for a specified target and assay | Binding to SIRT1, TERT, Klotho, or a Yamanaka-pathway protein is a mechanistic or target-engagement endpoint—not proof of rejuvenation, safety, or beneficial downstream effects. Record method and conditions; do not treat computational docking scores as measured affinity. |
| Downstream molecular response | Differential expression or epigenomic changes from matched pre/post-treatment samples | Omics are high-dimensional intermediate outcomes. Record GEO/ArrayExpress accession, sample design, species, tissue, treatment, control, batch, and analysis provenance. Avoid treating correlated expression changes as causal rejuvenation. |
| Organism-level longevity | A pre-specified lifespan or healthspan effect from a controlled study | Potentially closer to the long-term claim, but highly dependent on organism, dose, environment, study design, and replication. DrugAge annotations are evidence leads, not interchangeable protein-level training labels. |

Before training against any endpoint, define a specific estimand (what change
the model predicts), measurement unit, direction, timepoint, control/comparator,
eligible sample types, and evidence-quality rules. Keep endpoint types separate
or model them explicitly as separate outcomes; do not combine clock deltas,
gene expression, binding affinity, and lifespan into one unlabeled `outcome`
score. Validation should respect experimental study and protein grouping, and
account for matched samples and repeated measurements where applicable.

### Candidate public data sources and their roles

- **RCSB Protein Data Bank (PDB) and AlphaFold Protein Structure Database:**
  possible sources of experimental or predicted structure inputs. AlphaFold
  structures are predictions, not experimental outcomes, and neither source
  alone supplies rejuvenation labels.
- **GenAge:** a starting point for genes associated with aging/longevity, subject
  to checking the record's evidence and organism. Association is not evidence
  that administering a protein is rejuvenating.
- **DrugAge:** a source of reported lifespan effects for compounds in particular
  model organisms. It is not automatically a protein-treatment dataset; retain
  compound, organism, dose, and experimental context.
- **CellAge:** a source of cellular-senescence gene annotations. An annotation
  does not itself quantify a treatment effect or validate a rejuvenation claim.
- **NCBI GEO and ArrayExpress:** repositories for transcriptomic and other
  omics studies. Usable training examples require relevant treatment/control
  metadata, sample context, and reproducible processing—not just raw expression
  matrices. GSE287646 is a stronger first evidence candidate because it has
  GDF11 and control groups, but it contains only one intervention protein and
  reports RNA abundance rather than definitive rejuvenation outcomes.
  GSE332751 is a separate replicative-senescence progression reference, not
  evidence of protein-treatment efficacy.

For each imported record, preserve source URL/accession, retrieval date, source
license/terms, organism, tissue or cell type, assay and protocol, treatment and
control, dose, timepoint, measured value and unit, uncertainty, and review
status. Check each repository's current access and reuse terms before building
a public dataset or redistributing derived data.

### Where a graph model could fit

The implemented structure-GNN uses amino-acid residue nodes, C-alpha
coordinates to construct spatial contacts, sequential neighbor edges, and
distance encodings. It can be trained for one explicitly named endpoint and
unit, with entire proteins held out for evaluation. This is a working
architecture scaffold, not evidence that structure predicts rejuvenation. It
still requires enough reviewed structure-linked experimental labels,
study-aware evaluation, and comparison against simpler baselines. A 3D contact
graph alone does not model epigenetics.

The phrase **“mitigation of molecular entropy” is not currently an implemented
objective or measured outcome**. The candidate endpoints above do not by
themselves define entropy. Before making an entropy-related model claim, specify
the physical or information-theoretic quantity, the system and conditions over
which it is measured, its assay or calculation, and an experimental validation
protocol. Until then, the implemented target is only the generic supplied
rejuvenation-related outcome and toxicity labels—not epigenetic-clock change,
senescence reduction, target affinity, lifespan extension, or entropy reduction.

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

The public prediction workflow first requires curated public data, a versioned
dataset, and a trained, evaluated model release. The separate lab-private
workflow additionally requires authenticated laboratory workspaces,
tenant-scoped evidence and predictions, explicit sharing consent, isolated
public and lab-specific model versions, and tests that prove one lab cannot
access or influence another lab's private data. Until those boundaries exist,
laboratory-private feedback must not be collected by this application.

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

Start the complete stack (Compose installs CPU PyTorch for the structure and
knowledge-graph GNNs by default; the first build downloads the ML runtime):

```powershell
cd D:\proyects2\pro-life
docker compose up --build
```

The first build can take a while because Docker downloads base images, installs
Node and Python dependencies, installs native C++ build tools, compiles the
Python/C++ extension, and downloads and initializes the Neo4j image. Root and
frontend `.dockerignore` files exclude local environments, dependencies, and
generated output from their build contexts.
The backend build context excludes frontend assets, documentation, images,
database files, and tests, none of which it needs. Both Dockerfiles keep npm and
pip download caches across rebuilds, and the backend installs its C++ extension
before copying application code so an ordinary Python source change does not
recompile it. Docker still reuses unchanged image layers automatically.

Use `docker compose up` when you only need to start already-built images. Use
`docker compose up --build` after changing source or dependencies; the caches
above make repeated builds faster, but the first CPU PyTorch download is still
large.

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
feature flag is enforced by the backend on example, feedback, evidence-import,
and training write routes; it is not authentication. Never enable it on a
publicly reachable deployment until authentication and authorization are
implemented.

Compose sets `INSTALL_ML_DEPS=true` by default so the GNN benchmark can run.
To omit the optional CPU PyTorch runtime and make the backend image smaller,
set `INSTALL_ML_DEPS=false` in `.env` before building:

```powershell
$env:INSTALL_ML_DEPS = "false"
docker compose up --build -d backend
Remove-Item Env:INSTALL_ML_DEPS
```

The GNN's active and versioned model artifacts are persisted in the existing
`modeldata` volume.

GitHub Actions runs a Docker Compose smoke test on pushes and pull requests,
including checks of the backend root and health endpoints.

Services:

- Frontend: http://localhost:3000
- Backend: http://localhost:8000
- FastAPI documentation: http://localhost:8000/docs
- Health endpoint: http://localhost:8000/api/v1/health
- PostgreSQL: localhost:5432
- Neo4j Browser: http://localhost:7474 (localhost only)
- Neo4j Bolt: bolt://localhost:7687 (localhost only)

The bundled Neo4j database persists in the `graphdata` Compose volume. The
backend connects to it by default; set `NEO4J_URI`, `NEO4J_USER`,
`NEO4J_PASSWORD`, and optionally `NEO4J_DATABASE` in `.env` to use another
instance. `NEO4J_BROWSER_URL` controls the frontend's Browser link, and
`NEO4J_BROWSER_PORT`/`NEO4J_BOLT_PORT` control the bundled service's host ports.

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

1. Select and define a primary measurable endpoint from the candidate targets
   above with scientific collaborators; specify controls, units, assay context,
   timepoint, and evidence-quality rules.
2. Audit licenses, provenance, coverage, and metadata for appropriate public
   protein and experimental datasets before ingestion.
3. Implement a curated import workflow and review process for the new
   endpoint-typed evidence schema; define endpoint-specific rules and
   dataset-version releases.
4. Build a curated public dataset release and baseline with study/protein-aware
   validation before serving public predictions as scientifically supported.
5. Add authentication, laboratory workspaces, roles, and audit logging.
6. Implement tenant-scoped private evidence and explicit, reviewed sharing
   consent; test cross-lab data and model isolation.
7. Version public and lab-specific datasets and models, with reproducible
   training, rollback, and promotion.
8. Add independent studies with reviewed outcomes for multiple administered
   proteins and genetic perturbations; evaluate the knowledge-graph GNN on
   held-out studies and intervention targets.
9. Compare the sequence baseline and contact-GNN scaffold with suitable
   embeddings once enough structure-linked, reviewed labels exist. Do not treat
   either model's predictions as validated biological evidence.
10. Define and measure any molecular-entropy objective before claiming entropy
    mitigation; add explainability, uncertainty, toxicity safeguards, and
    prospective validation.
