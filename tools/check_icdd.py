"""Independent check of trusted Hy_tunnel delivery files. Requires pyshacl."""

import argparse
from pathlib import Path
from zipfile import ZipFile
from rdflib import Graph, Namespace, RDF, OWL, URIRef
from pyshacl import validate

CT = Namespace("https://standards.iso.org/iso/21597/-1/ed-1/en/Container#")
LS = Namespace("https://standards.iso.org/iso/21597/-1/ed-1/en/Linkset#")


def check(path):
    if path.suffix.lower() != ".icdd":
        raise ValueError("Expected a .icdd file")
    with ZipFile(path) as z:
        names = set(z.namelist())
        required = {
            "Index.rdf",
            "Ontology resources/",
            "Payload documents/",
            "Payload triples/",
        }
        if len(z.infolist()) != len(names) or not required <= names or z.testzip():
            raise ValueError("Missing folders, duplicate archive names or CRC failure")

        def read_graph(name):
            if z.getinfo(name).file_size > 256 * 1024**2:
                raise ValueError("Graph exceeds the local check limit")
            return Graph().parse(data=z.read(name), format="xml")

        g = read_graph("Index.rdf")
        roots = set(g.subjects(RDF.type, CT.ContainerDescription))
        if len(roots) != 1:
            raise ValueError("Expected one container description")
        root = next(iter(roots))
        listed = {"Index.rdf"}
        links = 0
        for prop, base in [
            (CT.containsDocument, "Payload documents/"),
            (CT.containsLinkset, "Payload triples/"),
        ]:
            for resource in list(g.objects(root, prop)):
                name = str(g.value(resource, CT.filename, any=False))
                rel = base + name
                if (
                    rel not in names
                    or rel in listed
                    or any(part in ("", ".", "..") for part in name.split("/"))
                    or "\\" in name
                ):
                    raise ValueError("Invalid index path: " + rel)
                listed.add(rel)
                if prop == CT.containsLinkset:
                    linkset = read_graph(rel)
                    imports = set(linkset.objects(None, OWL.imports))
                    if not {root, URIRef(str(LS)[:-1])} <= imports:
                        raise ValueError("Missing linkset imports")
                    links += len(set(linkset.subjects(RDF.type, LS.DirectedBinaryLink)))
                    g += linkset
        if listed != {n for n in names if not n.endswith("/")}:
            raise ValueError(
                "Archive differs from the indexed Hy_tunnel delivery profile"
            )
        shapes = Graph().parse(
            Path(__file__).with_name("icdd_delivery.shacl.ttl"), format="turtle"
        )
        passed, _, message = validate(
            g, shacl_graph=shapes, inference="none", advanced=False
        )
        print(f"Hy_tunnel profile: {len(listed)} files, {links} directed links")
        print(message)
        return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    raise SystemExit(0 if check(args.file) else 1)
