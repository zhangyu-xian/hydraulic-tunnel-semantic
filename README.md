# Hy_tunnel

**Hy_tunnel** is a local web application for multi-model information management and semantic linking in tunnel engineering. It connects IFC-based geometric models, finite-element mesh files, and numerical result tables while preserving the original files and their formats.

The application combines a Python/FastAPI backend with a React/Vite frontend. RDF, ICDD linksets, SPARQL, and application-defined result-field metadata support cross-model navigation, query, and traceability.

> **Source release:** This repository contains application source code and runtime/schema resources only. Project-specific engineering models, analysis files, monitoring records, and case-study datasets are intentionally excluded.

## Main capabilities

- Import and preview IFC, INP, CSV/TSV, XLSX, JSON, RDF, Turtle, OWL, and related files.
- Inspect IFC entities, properties, geometry, and selected line/point representations.
- Convert supported IFC models using the bundled IFC4X4 schema resources.
- Generate semantic links between IFC objects and between analytical objects and FE element sets.
- Describe displacement and stress result fields and associate them with source tables and mesh documents.
- Organize document versions and linksets in ICDD containers.
- Explore RDF graphs and query linked resources.
- Retrieve component-related numerical records and visualize supported result fields on FE meshes.
- Export ICDD packages while retaining source documents in their original formats.

## Architecture

```text
Hy_tunnel/
├── backend/             FastAPI application and processing services
│   ├── containers/      ICDD container, version, and delivery services
│   ├── conversion/      IFC conversion and schema resources
│   ├── fields/          Result-field metadata and numerical retrieval
│   ├── ifc/             IFC parsing, geometry, and preview
│   ├── linking/         Cross-model matching and link generation
│   ├── mesh/            INP parsing and FE element-set association
│   └── rdf/             RDF conversion, indexing, and querying
├── frontend/            React/Vite interface source
├── branding/            Neutral application icon; optional custom branding
├── docs/                Architecture and development notes
├── tests/               Backend and frontend tests
├── tools/               Schema and ICDD maintenance utilities
├── requirements.txt
└── run.py
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the module responsibilities and data flow.

## Requirements

- Python 3.12 (64-bit recommended)
- Java 17 or 21 for the IFC-to-RDF conversion function
- Node.js 22.12+ or 24 to build the frontend from source
- A recent Chromium-based browser (Edge or Chrome recommended)

The repository contains frontend source only. Build the frontend before starting the application; the generated `frontend/dist` directory is excluded from version control.

## Run on Windows

1. Download and extract the repository to a writable local directory.
2. Install Python 3.12 (64-bit) and Node.js 22.12+ or 24.
3. Double-click `start_windows.bat`. The script installs Python dependencies and builds the frontend when needed.
4. The browser opens the local application at `http://127.0.0.1:8765/`.

## Run manually

Create and activate a virtual environment, then install the dependencies. Build the frontend before launching the backend:

```bash
python -m venv .venv
```

Windows:

```powershell
.venv\Scripts\activate
python -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python run.py
```

macOS/Linux:

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
cd frontend
npm ci
npm run build
cd ..
python run.py
```

To use another port:

```bash
python run.py --port 8780
```

To keep the browser from opening automatically:

```bash
python run.py --no-browser
```

## Frontend development

The production build is generated locally and is not committed. Install the locked dependencies and build it:

```bash
cd frontend
npm ci
npm test
npm run build
```

Then start or restart the Python application.

## Optional IFC-to-RDF engine build

The precompiled IFC-to-RDF JAR and generated mapping table are not included in this source-only release. To enable IFC4X4-to-RDF conversion, install the Python requirements and a 64-bit JDK 17 or 21, then run from the repository root:

```bash
python backend/rdf/engine/build_catalog.py
python backend/rdf/engine/build_jar.py
```

These commands generate the local `ifc44.tsv`, JAR, and build manifest. They are build outputs and are excluded from Git. The upstream JAR is pinned by SHA-256 in the build script.

## Tests

Install development dependencies and run the backend tests from the repository root:

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

Run frontend tests from `frontend/` after `npm ci`:

```bash
npm test
```

Tests use small synthetic inputs created in the test code or temporary directories. No project case files are required.

## Local data and privacy

- Imported files and generated work products are stored in the local `workspace/` directory by default.
- Set `HY_TUNNEL_DATA` to use a separate local data directory.
- The workspace, uploaded engineering file formats, local databases, logs, and environment files are excluded by `.gitignore`.
- **Review `git status` before every commit.** Do not force-add project IFC/IFCZIP, INP, ODB, CSV, XLSX, RVT/RFA, ICDD, or other engineering deliverables to the repository.
- The application binds to `127.0.0.1` and is intended for local use. It does not provide user authentication; do not expose it directly to a shared network or the public internet without adding appropriate authentication and access controls.

## Third-party resources and licensing

Third-party notices are retained with the relevant components, including `backend/rdf/engine/LICENSE-upstream`, `backend/rdf/engine/NOTICE`, `backend/rdf/engine/Apache-2.0.txt`, and `frontend/NOTICE.md`. The IFC schema resources retain their buildingSMART attribution and notices. Check the applicable third-party terms before redistributing or modifying those resources.

No license has yet been assigned to the Hy_tunnel source code. Add a project-level `LICENSE` file before granting others permission to reuse, modify, or redistribute that code.
