"""容器索引和合并视图。只读取程序生成的链接图，不解析原件中的外部引用。"""

import re
from rdflib import Graph, Namespace, Literal, URIRef, RDF, RDFS, OWL, PROV
from ..linking.export import CT, HY, LS, iri

ct, hy = Namespace(CT), Namespace(HY)


def file_path(v):
    # 归档路径不使用用户提供的目录或角色名，同名文件位于各自的目录中。
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", v["name"]).strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    if len(name.encode("utf8")) > 220:
        name = name[:58] + "." + v["format"].lower()
    return f"Documents/{v['iri'][9:]}/{name or 'document'}"


def index_graph(data):
    g = Graph()
    for key, ns in [("ct", ct), ("hy", hy), ("prov", PROV), ("owl", OWL)]:
        g.bind(key, ns)
    idx = URIRef(data["index"])
    g.add((idx, RDF.type, OWL.Ontology))
    g.add((idx, OWL.imports, URIRef(CT[:-1])))
    g.add((idx, RDF.type, ct.ContainerDescription))
    g.add((idx, ct.name, Literal(data["id"])))
    g.add((idx, RDFS.label, Literal(data["id"])))
    for v in data["versions"]:
        d = URIRef(v["iri"])
        family = URIRef(v["document_id"])
        g.add((idx, ct.containsDocument, d))
        g.add((d, RDF.type, ct.InternalDocument))
        g.add((family, RDF.type, hy.LogicalDocument))
        g.add((d, hy.logicalDocument, family))
        for prop, val in [
            (ct.name, v["name"]),
            (ct.filename, file_path(v)),
            (ct.filetype, v["format"].lower()),
            (hy.sha256, v["sha256"]),
            (hy.version, v["version"]),
            (hy.available, v["available"]),
            (RDFS.label, f"{v['name']} · v{v['version']}"),
        ]:
            g.add((d, prop, Literal(val)))
        if v.get("previous"):
            g.add((d, PROV.wasRevisionOf, URIRef(v["previous"])))
        for parent in v["derived_from"]:
            g.add((d, PROV.wasDerivedFrom, URIRef(parent)))
    for r in data["linksets"]:
        obj = URIRef(r["iri"])
        g.add((idx, ct.containsLinkset, obj))
        g.add((obj, RDF.type, ct.Linkset))
        g.add((obj, ct.filename, Literal(r["path"] + "Linkset.rdf")))
        g.add((obj, RDFS.label, Literal(r["name"])))
        if r["kind"] == "fields":
            g.add(
                (obj, hy.fieldMetadata, Literal(r["path"] + "ResultFieldMetadata.ttl"))
            )
        # 角色属于某一次链接任务，不能用作全局文档的唯一标识。
        for alias, doc in r["documents"].items():
            use = URIRef(iri("use", r["iri"], alias))
            g.add((obj, hy.documentUse, use))
            g.add((use, hy.role, Literal(alias)))
            g.add((use, hy.document, URIRef(doc)))
    return g


def combined(data, folders):
    g = index_graph(data)
    g.bind("ls", Namespace(LS))
    for r, folder in folders:
        g.parse(data=(folder / "Linkset.rdf").read_bytes(), format="xml")
        if r["kind"] == "fields":
            g.parse(
                data=(folder / "ResultFieldMetadata.ttl").read_bytes(), format="turtle"
            )
    return g.serialize(format="turtle", encoding="utf-8")
