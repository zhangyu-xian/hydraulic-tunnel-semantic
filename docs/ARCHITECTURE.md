# Architecture overview

Hy_tunnel is a local web application that organizes heterogeneous engineering documents and creates semantic associations between their contents.

## Application layers

1. **User interface** — React components provide document management, model inspection, link review, RDF graph exploration, and result visualization.
2. **API layer** — FastAPI exposes local HTTP endpoints and coordinates processing services.
3. **Model processing** — format-specific modules parse IFC, INP, tabular, JSON, and RDF resources while preserving the uploaded originals.
4. **Semantic integration** — matching services generate object-level and document-level links; RDF modules index and query the resulting graphs.
5. **Data management** — document versions, linksets, metadata, temporary processing files, and generated deliverables are stored in the local workspace.

## Main backend modules

| Module | Responsibility |
|---|---|
| `backend/containers/` | ICDD container registry, document versions, linksets, and package delivery |
| `backend/conversion/` | IFC conversion workflow, schema validation, and conversion resources |
| `backend/fields/` | Result-field metadata, table parsing, and numerical record retrieval |
| `backend/ifc/` | IFC STEP parsing, geometry extraction, and preview generation |
| `backend/linking/` | Matching rules, object associations, and linkset export |
| `backend/mesh/` | INP parsing, element-set handling, and mesh association |
| `backend/rdf/` | IFC-to-RDF integration, RDF indexing, graph queries, and graph export |
| `backend/documents.py` | File-type dispatch and document import |
| `backend/main.py` | FastAPI application assembly and local file APIs |

## Frontend modules

- `frontend/app/` — application bootstrap, file state, and API requests.
- `frontend/ui/` — shared workspace layout and UI components.
- `frontend/features/containers/` — ICDD container and delivery workflows.
- `frontend/features/conversion/` — IFC conversion interface.
- `frontend/features/fields/` — result-field metadata and visualization controls.
- `frontend/features/linking/` — IFC object-linking interface.
- `frontend/features/mesh/` — FE mesh association and inspection.
- `frontend/features/rdf/` — RDF graph exploration.
- `frontend/features/viewer/` — 3D model rendering and camera controls.

## Data flow

1. A user imports files into a local workspace.
2. Format-specific readers extract preview information and searchable metadata without replacing the original files.
3. Matching services identify candidate correspondences between model objects and mesh entities.
4. The application records document-level and object-level associations as RDF/ICDD linksets.
5. Result-field metadata connects numerical tables to the relevant mesh and identifies the columns and mesh locations used for retrieval.
6. Graph queries and local result indexes support cross-model navigation and visualization.

## Runtime data

The default workspace is `workspace/` under the application root. Set `HY_TUNNEL_DATA` to use another local directory. The workspace is deliberately excluded from version control. Do not commit project models, result files, local indexes, or generated ICDD packages.

The server binds to `127.0.0.1` by default. It is designed for local use and does not implement user authentication.
