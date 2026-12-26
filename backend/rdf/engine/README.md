# IFCtoRDF 0.4 integration for IFC4X4

This directory contains the IFCtoRDF 0.4 source integration for IFC4X4, including the adapted reader/writer, mapping-generation script, and schema resources. The precompiled JAR and generated `ifc44.tsv` mapping table are intentionally excluded from the source release.

The upstream IFCtoRDF project is available at <https://github.com/pipauwel/IFCtoRDF>. Its license is retained in `LICENSE-upstream`; the Apache License 2.0 text is provided in `Apache-2.0.txt`. The bundled integration includes modifications for IFC4X4 support. The corresponding notice is provided in `NOTICE`.

## Build the local runtime

Install the Python requirements from the repository root and use a JDK 17 or 21. Then run:

```bash
python backend/rdf/engine/build_catalog.py
python backend/rdf/engine/build_jar.py
```

The first command generates `schema/ifc44.tsv` from the pinned EXPRESS and OWL resources. The second fetches the upstream JAR with a pinned SHA-256, compiles the adapted Java sources, and writes `IFCtoRDF-0.4-IFC4X4.jar` plus a local build manifest. These are generated build outputs and are excluded from Git.

The EXPRESS schema is attributed to buildingSMART International. The original attribution and terms are retained in the schema header. The RDF/OWL resources retain their embedded attributions. Review the applicable terms before redistributing or modifying these resources.
