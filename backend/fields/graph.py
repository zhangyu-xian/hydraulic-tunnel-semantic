"""标准词汇的文档关联与应用层场目录分文件保存。所有 IRI 随文档版本而变化。"""

from rdflib import Graph, Namespace, URIRef, Literal, RDF, RDFS, OWL
from ..linking.export import CT, LS, HY, iri, document_iri
from ..rdf.index import iri_key
from ..linking.service import write
from zipfile import ZipFile, ZIP_DEFLATED

ct = Namespace(CT)
ls = Namespace(LS)
fea = Namespace("urn:hy-tunnel:fea:v1#")
GRAPHS = ["ResultFieldMetadata.ttl", "Index.rdf", "Linkset.rdf", "ResultFieldOntology.ttl"]
REPORT = "fields.report.json"
ARCHIVE = "field-links.zip"


def uid(*parts):
    return URIRef(iri(*parts))


def ontology():
    g = Graph()
    g.bind("fea", fea)
    g.add((URIRef(str(fea)[:-1]), RDF.type, OWL.Ontology))
    for k in ("AnalysisFrame", "ResultField", "Component", "InstanceBinding", "FieldCollection"):
        g.add((fea[k], RDF.type, OWL.Class))
    for k in ("Displacement", "Stress", "Strain", "Temperature", "Scalar"):
        node = fea[k + "Field"]
        g.add((node, RDF.type, OWL.Class))
        g.add((node, RDFS.subClassOf, fea.ResultField))
    for k in (
        "hasAvailableField",
        "hasSourceDocument",
        "hasComponent",
        "hasDerivedQuantity",
        "hasAnalysisFrame",
        "hasFrameDocument",
        "describedByLink",
        "inCollection",
        "hasInstanceBinding",
        "hasMesh",
    ):
        g.add((fea[k], RDF.type, OWL.ObjectProperty))
    g.add((fea.hasAvailableField, RDFS.range, fea.ResultField))
    g.add((fea.hasAnalysisFrame, RDFS.range, fea.AnalysisFrame))
    for k in (
        "fieldCode",
        "fieldName",
        "unit",
        "valueType",
        "resultPosition",
        "coordinateBasis",
        "identifierField",
        "instanceField",
        "frameField",
        "integrationPointField",
        "sectionPointField",
        "frameId",
        "runId",
        "stepName",
        "frameIndex",
        "frameValue",
        "frameUnit",
        "domain",
        "sha256",
        "bindingStatus",
        "resultInstance",
        "meshInstance",
        "reviewNotice",
        "columnName",
    ):
        g.add((fea[k], RDF.type, OWL.DatatypeProperty))
    return g


def export(folder, report):
    index = Graph()
    linkset = Graph()
    meta = Graph()
    index.bind("ct", ct)
    linkset.bind("ls", ls)
    meta.bind("fea", fea)
    container = report["container_id"]
    stamp = report["revision"]
    idx = uid("index", container)
    links = uid("field-linkset", container, stamp)
    graph = uid("field-links-ontology", links)
    index.add((idx, RDF.type, OWL.Ontology))
    index.add((idx, RDF.type, ct.ContainerDescription))
    index.add((idx, OWL.imports, URIRef(CT[:-1])))
    index.add((idx, ct.name, Literal(container)))
    index.add((idx, ct.containsLinkset, links))
    index.add((links, RDF.type, ct.Linkset))
    index.add((links, ct.filename, Literal("Linkset.rdf")))
    linkset.add((graph, RDF.type, OWL.Ontology))
    linkset.add((graph, OWL.imports, idx))
    linkset.add((graph, OWL.imports, URIRef(LS[:-1])))
    docs = {}
    for alias, d in report["documents"].items():
        # solver_model 的 IRI 与已有 IFC → ELSET 导出一致，可直接联合查询。
        doc = URIRef(document_iri(container, d["sha256"]))
        docs[alias] = doc
        index.add((idx, ct.containsDocument, doc))
        index.add((doc, RDF.type, ct.InternalDocument))
        for prop, value in [
            (ct.name, d["filename"]),
            (ct.filename, d["filename"]),
            (ct.filetype, d["filetype"]),
        ]:
            index.add((doc, prop, Literal(value)))
        meta.add((doc, fea.sha256, Literal(d["sha256"])))
        meta.add((doc, RDFS.label, Literal(d["filename"])))
    mesh = docs["solver_model"]
    collection = uid("field-collection", stamp)
    meta.add((collection, RDF.type, fea.FieldCollection))
    meta.add((collection, fea.hasMesh, mesh))
    meta.add((collection, RDFS.label, Literal("Result fields · " + container)))
    status = "INP hash matched" if report["hash_verified"] else "Label match only"
    meta.add((collection, fea.bindingStatus, Literal(status)))
    for w in report["warnings"]:
        meta.add((collection, fea.reviewNotice, Literal(w)))
    for src, dst in report["bindings"].items():
        m = uid("instance-map", collection, src, dst)
        meta.add((collection, fea.hasInstanceBinding, m))
        meta.add((m, RDF.type, fea.InstanceBinding))
        meta.add((m, fea.resultInstance, Literal(src)))
        meta.add((m, fea.meshInstance, Literal(dst)))
    targets = []
    for i, t in enumerate(report["tables"]):
        doc = docs[t["alias"]]
        edge = uid("field-link", links, mesh, doc)
        linkset.add((edge, RDF.type, ls.DirectedBinaryLink))
        linkset.add((edge, URIRef(HY+"inLinkset"), links))
        for prop, d in ((ls.hasFromLinkElement, mesh), (ls.hasToLinkElement, doc)):
            element = uid("document-endpoint", d)
            linkset.add((edge, prop, element))
            linkset.add((element, RDF.type, ls.LinkElement))
            linkset.add((element, ls.hasDocument, d))
        targets.append((doc, edge))
    frames = {f["frame_id"]: f for f in report["frames"]}
    focus = {}
    for field in report["fields"]:
        table = report["tables"][field["table"]]
        doc, edge = targets[field["table"]]
        fid = field["frame"]
        fr = frames[fid]
        frame = uid("frame", docs["frames"], fid)
        meta.add((frame, RDF.type, fea.AnalysisFrame))
        meta.add((frame, fea.hasFrameDocument, docs["frames"]))
        meta.add((frame, RDFS.label, Literal(fid)))
        for k, p in [
            ("frame_id", "frameId"),
            ("step_name", "stepName"),
            ("frame_index", "frameIndex"),
            ("run_id", "runId"),
            ("frame_value", "frameValue"),
            ("frame_unit", "frameUnit"),
            ("domain", "domain"),
        ]:
            if fr.get(k):
                meta.add((frame, fea[p], Literal(fr[k])))
        item = uid("available", collection, doc, frame, field["code"], field["columns"])
        field["iri"] = str(item)
        focus[iri_key(item)] = len(focus)
        meta.add((mesh, fea.hasAvailableField, item))
        kind = (
            field["name"]
            if field["name"] in ("Displacement", "Stress", "Temperature", "Strain")
            and field["code"] in ("U", "S", "NT", "E")
            else "Scalar"
        )
        meta.add((item, RDF.type, fea[kind + "Field"]))
        meta.add((item, RDFS.label, Literal(field["name"] + " · " + fid)))
        for p, v in [
            (fea.inCollection, collection),
            (fea.hasSourceDocument, doc),
            (fea.describedByLink, edge),
            (fea.hasAnalysisFrame, frame),
        ]:
            meta.add((item, p, v))
        for prop, key in [
            ("fieldCode", "code"),
            ("fieldName", "name"),
            ("unit", "unit"),
            ("coordinateBasis", "basis"),
            ("valueType", "kind"),
            ("resultPosition", "position"),
            ("identifierField", "key"),
        ]:
            if field[key]:
                meta.add((item, fea[prop], Literal(field[key])))
        meta.add((item, fea.frameField, Literal("frame_id")))
        meta.add((item, fea.instanceField, Literal("instance")))
        if field["ip"]:
            meta.add((item, fea.integrationPointField, Literal("integration_point")))
        if table["has_section"]:
            meta.add((item, fea.sectionPointField, Literal("section_point")))
        for c in field["columns"]:
            term = uid("field-column", doc, c)
            meta.add(
                (item, fea.hasDerivedQuantity if c in field["derived"] else fea.hasComponent, term)
            )
            meta.add((term, RDF.type, fea.Component))
            meta.add((term, RDFS.label, Literal(c)))
            meta.add((term, fea.columnName, Literal(c)))
    report["graph"] = {
        "mesh": str(mesh),
        "linkset": str(links),
        "documents": {k:str(v) for k,v in docs.items()},
        "index": str(idx),
        "focus": iri_key(mesh),
        "fields": focus,
        "links": [str(e) for _, e in targets],
    }
    for name, g in zip(GRAPHS, [meta, index, linkset, ontology()]):
        g.serialize(
            destination=str(folder / name),
            format="xml" if name.endswith("rdf") else "turtle",
            encoding="utf-8",
        )
    write(folder / REPORT, report)
    with ZipFile(folder / ARCHIVE, "w", compression=ZIP_DEFLATED) as z:
        for name in [*GRAPHS, REPORT]:
            z.write(folder / name, name)
