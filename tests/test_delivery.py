"""Real API tests of the ICDD export, including renamed and versioned resources."""

import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from rdflib import OWL, RDF, RDFS, Graph, Literal, Namespace, URIRef

from backend.main import create_app

CT = Namespace("https://standards.iso.org/iso/21597/-1/ed-1/en/Container#")
LS = Namespace("https://standards.iso.org/iso/21597/-1/ed-1/en/Linkset#")
FEA = Namespace("urn:hy-tunnel:fea:v1#")
CID = {"container_id": "test-container"}


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = TestClient(create_app(self.root))
        self.addCleanup(self.client.close)
        self.client.post("/api/containers", json=CID).raise_for_status()

    def upload(self, name, data=b"{}", **args):
        response = self.client.post(
            "/api/files", params={**CID, **args}, files={"file": (name, data)}
        )
        response.raise_for_status()
        return response.json()

    def get(self, ep):
        return self.client.get("/api/containers/" + ep, params=CID)

    def draft(self, reports=True):
        r = self.get("icdd/preview")
        r.raise_for_status()
        p = r.json()
        return dict(
            **CID,
            confirmed=True,
            party="Person",
            publisher="Example Author",
            reports=reports,
            ticket=p["ticket"],
            title="试验容器.icdd",
            names={
                i["key"]: i["stem"] for i in p["rows"] if reports or not i["optional"]
            },
        )

    def export(self, q):
        return self.client.post("/api/containers/icdd", json=q)

    def test_renamed_versions_and_fixed_names(self):
        source = self.upload("model.json")
        revised = self.upload("model.json", b'{"v":2}', previous=source["document_iri"])
        s = URIRef(source["document_iri"])
        v = URIRef(revised["document_iri"])
        old = self.get("view").json()
        q = self.draft(False)
        self.assertEqual(len(set(q["names"].values())), 2)
        q["names"][str(v)] = "修订 02"
        res = self.export(q)
        res.raise_for_status()
        self.assertIn("filename*=utf-8''", res.headers["content-disposition"])
        self.assertIn(b"PK\x06\x06", res.content[-100:])
        with zipfile.ZipFile(io.BytesIO(res.content)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                {p for p in z.namelist() if p.endswith("/")},
                {"Ontology resources/", "Payload documents/", "Payload triples/"},
            )
            self.assertEqual(z.read("Payload documents/Rules/修订 02.json"), b'{"v":2}')
            g = Graph().parse(data=z.read("Index.rdf"), format="xml")
            i = next(g.subjects(RDF.type, CT.ContainerDescription))
            self.assertEqual(
                g.value(i, CT.conformanceIndicator), Literal("ICDD-Part1-Container")
            )
            self.assertEqual(g.value(i, CT.description), Literal("试验容器"))
            who = g.value(i, CT.publishedBy)
            self.assertIn((who, RDF.type, CT.Person), g)
            self.assertIn((who, CT.name, Literal("Example Author")), g)
            self.assertIn((v, CT.versionID, Literal("2")), g)
            self.assertIn((v, CT.priorVersion, s), g)
            self.assertFalse(
                any("urn:hy-tunnel:" in str(t) for triple in g for t in triple)
            )
        self.assertEqual(old, self.get("view").json())

    def test_reject_unconfirmed_stale_or_invalid(self):
        self.assertEqual(self.get("icdd/preview").status_code, 422)
        a = self.upload("abc.json")
        b = self.upload("def.json", b"[]")
        q = self.draft(False)
        for change in (
            {"confirmed": False},
            {"party": "Other"},
            {"publisher": " "},
            {"title": "../x"},
            {"names": {}},
            {"names": dict(q["names"], fake="extra")},
            {"names": {a["document_iri"]: "文件ABC", b["document_iri"]: "文件abc"}},
        ):
            with self.subTest(change=change):
                self.assertEqual(self.export(dict(q, **change)).status_code, 422)
        for bad in [
            "AUX",
            "../temp",
            "bad\\file",
            "a.json",
            "nul.bin",
            "a:foo",
            "end.",
            "",
            "a" * 101,
        ]:
            with self.subTest(bad=bad):
                ns = {**q["names"], a["document_iri"]: bad}
                self.assertEqual(self.export(dict(q, names=ns)).status_code, 422)
        self.upload("new.json", b'{"x":2}')
        self.assertIn("changed", self.export(q).json()["detail"])
        q = self.draft()
        (self.root / b["id"] / "original").write_bytes(b'{"changed":1}')
        self.assertEqual(self.export(q).status_code, 422)
