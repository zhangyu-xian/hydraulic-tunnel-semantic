"""ISO 21597-1 delivery profile for Hy_tunnel. No changes to workspace records."""

from __future__ import annotations

import hashlib
import json
import struct
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from rdflib import OWL, PROV, RDF, RDFS, Graph, Literal, Namespace, URIRef

from ..fields.graph import fea
from ..linking.export import CT, HY, LS, iri
from .delivery import DOCS, LINKS, ROOTS

ct, ls, hy = Namespace(CT), Namespace(LS), Namespace(HY)
CT_ONTO, LS_ONTO = URIRef(CT[:-1]), URIRef(LS[:-1])
INDICATOR = Literal("ICDD-Part1-Container")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def xml(g):
    return g.serialize(format="xml", encoding="utf-8")


def parse(raw, fmt, subject):
    # Only the application's own generated RDF is parsed here. Uploaded resources are opaque.
    try:
        return Graph().parse(data=raw, format=fmt)
    except Exception as exc:
        raise ValueError("Cannot read the generated RDF for " + subject) from exc


def make_index(data, rows, paths, title, party, publisher):
    g = Graph()
    g.bind("ct", ct)
    root = URIRef(data["index"])
    who = URIRef(iri("publisher", party, publisher))
    for predicate, obj in [
        (RDF.type, OWL.Ontology),
        (RDF.type, ct.ContainerDescription),
        (OWL.imports, CT_ONTO),
        (ct.conformanceIndicator, INDICATOR),
        (ct.publishedBy, who),
        (RDFS.label, Literal(title)),
        (ct.description, Literal(title)),
    ]:
        g.add((root, predicate, obj))
    g.add((who, RDF.type, ct[party]))
    g.add((who, ct.name, Literal(publisher)))
    for row in rows:
        ref = URIRef(row.key)
        is_link = row.role == "linkset"
        rel = paths[row.key].split("/", 1)[1]
        g.add((root, ct.containsLinkset if is_link else ct.containsDocument, ref))
        g.add((ref, RDF.type, ct.Linkset if is_link else ct.InternalDocument))
        g.add((ref, ct.filename, Literal(rel)))
        if is_link:
            continue
        g.add((ref, ct.name, Literal(rel.split("/")[-1])))
        g.add((ref, ct.filetype, Literal(row.ext[1:].lower())))
        if row.role == "source":
            v = row.info
            g.add((ref, ct.versionID, Literal(str(v["version"]))))
            if v.get("previous"):
                g.add((ref, ct.priorVersion, URIRef(v["previous"])))
            for parent in v.get("derived_from", []):
                g.add((ref, PROV.wasDerivedFrom, URIRef(parent)))
    return xml(g)


def resource(row, paths, title):
    raw = row.path.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == row.checksum, "Source changed: " + row.source
    )
    if row.role == "linkset":
        g = parse(raw, "xml", row.source)
        g.remove((None, hy.inLinkset, None))
        return xml(g)
    if row.role == "metadata":
        g = parse(raw, "turtle", row.source)
        for ref in set(g.subjects(RDFS.label, None)):
            if str(ref) in paths:
                g.set((ref, RDFS.label, Literal(paths[str(ref)].split("/")[-1])))
            if (ref, RDF.type, fea.FieldCollection) in g:
                g.set((ref, RDFS.label, Literal("Result fields · " + title)))
        return g.serialize(format="turtle", encoding="utf-8")
    return raw


def zip64_end(path):
    """Emit ZIP64 v1 EOCD and locator even for small, single-disk archives.

    zipfile uses ZIP64 local headers with force_zip64, but omits the directory
    extension for small archives. Retain a compatible classic EOCD. No comment.
    """
    with path.open("r+b") as stream:
        stream.seek(-22, 2)
        pos = stream.tell()
        end = stream.read(22)
        sig, disk, start, n, all_n, size, offset, comment = struct.unpack(
            "<4s4H2IH", end
        )
        require(
            sig == b"PK\x05\x06" and not (disk or start or comment) and n == all_n,
            "Unexpected end of the ZIP directory.",
        )
        if pos != offset + size:
            stream.seek(pos - 20)
            require(stream.read(4) == b"PK\x06\x07", "Missing ZIP64 locator.")
            return
        stream.seek(pos)
        stream.write(
            struct.pack(
                "<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, n, n, size, offset
            )
        )
        stream.write(struct.pack("<4sIQI", b"PK\x06\x07", 0, pos, 1))
        stream.write(end)


def pack(path, plan, request):
    rows, paths, filename, publisher = plan.select(request)
    title = filename[:-5]
    index = make_index(plan.data, rows, paths, title, request.party, publisher)
    with ZipFile(
        path, "w", compression=ZIP_DEFLATED, allowZip64=True, compresslevel=4
    ) as z:
        for root in ROOTS:
            z.mkdir(root + "/")
        with z.open("Index.rdf", "w", force_zip64=True) as out:
            out.write(index)
        for row in rows:
            name = paths[row.key]
            if row.role == "source":
                # Copy in chunks so large result files never need to fit in RAM.
                with (
                    row.path.open("rb") as src,
                    z.open(name, "w", force_zip64=True) as out,
                ):
                    for block in iter(lambda: src.read(1024 * 1024), b""):
                        out.write(block)
            elif row.role == "manifest":
                mapping = [
                    dict(
                        iri=x.key,
                        source=x.public()["original"],
                        path=paths[x.key],
                        role=x.role,
                    )
                    for x in rows
                ]
                manifest = dict(
                    container=title, workspace=plan.data["id"], files=mapping
                )
                z.writestr(
                    name, json.dumps(manifest, indent=2, ensure_ascii=False).encode()
                )
            else:
                z.writestr(name, resource(row, paths, title))
    zip64_end(path)
    try:
        verify(path, plan, rows, paths, publisher, request.party)
    except BadZipFile as exc:
        raise ValueError("The created archive failed ZIP integrity checks.") from exc
    return filename


def one(g, subject, predicate):
    values = list(g.objects(subject, predicate))
    require(len(values) == 1, "Expected one value for " + str(predicate).split("#")[-1])
    return values[0]


def verify_links(g, root, docs, info):
    graphs = set(g.subjects(RDF.type, OWL.Ontology))
    require(
        len(graphs) == 1
        and {root, LS_ONTO} == set(g.objects(next(iter(graphs)), OWL.imports)),
        "A linkset has incorrect ontology imports.",
    )
    require(
        set(g.objects(None, RDF.type))
        <= {
            OWL.Ontology,
            ls.DirectedBinaryLink,
            ls.LinkElement,
            ls.StringBasedIdentifier,
        },
        "A linkset contains a class outside the delivery profile.",
    )
    links = set(g.subjects(RDF.type, ls.DirectedBinaryLink))
    require(len(links) == info["count"], "Link count changed for " + info["name"])
    endpoints = set()
    allowed = {URIRef(v) for v in info["documents"].values()}
    for link in links:
        a = one(g, link, ls.hasFromLinkElement)
        b = one(g, link, ls.hasToLinkElement)
        require(a != b, "A binary link has identical endpoints.")
        for endpoint in (a, b):
            endpoints.add(endpoint)
            require((endpoint, RDF.type, ls.LinkElement) in g, "Missing link endpoint.")
            doc = one(g, endpoint, ls.hasDocument)
            require(
                doc in docs and doc in allowed, "A link references an unknown document."
            )
            if info["kind"] == "fields":
                continue
            ident = one(g, endpoint, ls.hasIdentifier)
            field = "ELSET" if info["kind"] == "mesh" and endpoint == b else "GlobalId"
            require(
                (ident, RDF.type, ls.StringBasedIdentifier) in g
                and one(g, ident, ls.identifierField) == Literal(field)
                and bool(str(one(g, ident, ls.identifier)).strip()),
                "Invalid " + field + " endpoint.",
            )
    require(
        endpoints == set(g.subjects(RDF.type, ls.LinkElement)), "Orphan link endpoint."
    )
    return links


def verify(path, plan, rows, paths, publisher, party):
    """Read back and check this exporter’s Part 1 subset, without network I/O."""
    root = URIRef(plan.data["index"])
    docs = {URIRef(x.key) for x in rows if x.role != "linkset"}
    sets = {URIRef(x.key) for x in rows if x.role == "linkset"}
    with ZipFile(path) as z:
        expected = {"Index.rdf", *(r + "/" for r in ROOTS), *paths.values()}
        require(
            set(z.namelist()) == expected and len(z.infolist()) == len(expected),
            "Archive layout does not match the approved preview.",
        )
        g = parse(z.read("Index.rdf"), "xml", "Index.rdf")
        require(
            list(g.subjects(RDF.type, ct.ContainerDescription)) == [root]
            and one(g, root, ct.conformanceIndicator) == INDICATOR
            and one(g, root, OWL.imports) == CT_ONTO,
            "Invalid index header.",
        )
        who = one(g, root, ct.publishedBy)
        require(
            (who, RDF.type, ct[party]) in g
            and one(g, who, ct.name) == Literal(publisher),
            "Invalid publisher.",
        )
        require(
            set(g.objects(root, ct.containsDocument)) == docs
            and set(g.objects(root, ct.containsLinkset)) == sets,
            "The index does not cover all files.",
        )
        require(
            set(g.objects(None, ct.priorVersion)) <= docs
            and set(g.objects(None, PROV.wasDerivedFrom)) <= docs,
            "A referenced earlier document is missing.",
        )
        fields = {}
        for row in rows:
            ref = URIRef(row.key)
            name = paths[row.key]
            folder = LINKS if ref in sets else DOCS
            require(
                folder + "/" + str(one(g, ref, ct.filename)) == name,
                "Incorrect index path: " + name,
            )
            if ref in docs:
                require(
                    str(one(g, ref, ct.name)) == name.split("/")[-1],
                    "Name mismatch: " + name,
                )
            if row.role in ("report", "source", "ontology"):
                with z.open(name) as src:
                    require(
                        hashlib.file_digest(src, "sha256").hexdigest() == row.checksum,
                        "File changed during export: " + row.source,
                    )
            elif row.role == "linkset":
                links = verify_links(
                    parse(z.read(name), "xml", name), root, docs, row.info
                )
                if row.info["kind"] == "fields":
                    fields[row.info["iri"]] = links
            elif row.role == "metadata":
                meta = parse(z.read(name), "turtle", name)
                require(
                    set(meta.objects(None, fea.describedByLink))
                    == fields[row.info["iri"]],
                    "Result fields do not match the delivery links.",
                )
                for pred in (fea.hasSourceDocument, fea.hasMesh, fea.hasFrameDocument):
                    require(
                        set(meta.objects(None, pred)) <= docs,
                        "Result fields reference an unknown document.",
                    )
            else:
                json.loads(z.read(name))
