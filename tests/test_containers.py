"""检查同一文档在不同任务中的身份、修订链、历史快照和全容器归档。"""

import hashlib, io, json, tempfile, unittest, zipfile
from pathlib import Path
from fastapi.testclient import TestClient
from rdflib import Graph, RDF, Namespace, URIRef, PROV
from backend.main import create_app
from backend.linking.export import LS, CT
from backend.fields.graph import fea

ls, ct = Namespace(LS), Namespace(CT)
CID = "test-container"
PARAMS = {"container_id": CID}


class Containers(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.api = TestClient(create_app(t.name))
        self.addCleanup(self.api.close)

    def get(self, route):
        r = self.api.get("/api/containers/" + route, params=PARAMS)
        r.raise_for_status()
        return r

    def post(self, route, **options):
        r = self.api.post("/api/" + route, **options)
        if not r.is_success:
            self.fail(r.text[:400])
        return r.json()

    def upload(self, name, data=None, **params):
        return self.post(
            "files",
            files={"file": (name, data if data is not None else b"{}")},
            params={**PARAMS, **params},
        )

    def test_version_chain_reuse_and_recovery(self):
        first = self.upload("x.json", b'{"x":1}')
        raw = self.get("index").content
        self.assertIn(first["document_iri"].encode(), raw)
        clone = self.upload("renamed.json", b'{"x":1}')
        self.assertEqual(first["document_iri"], clone["document_iri"])
        self.assertNotEqual(first["id"], clone["id"])
        second = self.upload("x.json", b'{"x":2}', previous=first["document_iri"])
        self.assertEqual(first["document_id"], second["document_id"])
        self.assertNotEqual(first["document_iri"], second["document_iri"])
        self.assertEqual(second["version"], 2)
        g = Graph().parse(data=self.get("index").content, format="xml")
        self.assertIn(
            (
                URIRef(second["document_iri"]),
                PROV.wasRevisionOf,
                URIRef(first["document_iri"]),
            ),
            g,
        )
        self.assertEqual(len(set(g.subjects(RDF.type, ct.InternalDocument))), 2)
        different = self.upload("x.json", b'{"x":2}', container_id="Other")
        self.assertNotEqual(different["document_iri"], second["document_iri"])
        with TestClient(create_app(self.root)) as again:
            self.assertEqual(
                again.get("/api/containers/view", params=PARAMS).json()["versions"],
                self.get("view").json()["versions"],
            )
        self.api.delete("/api/files/" + second["id"]).raise_for_status()
        self.assertEqual(
            self.api.get("/api/containers/archive", params=PARAMS).status_code, 409
        )
        self.upload("back.json", b'{"x":2}')
        self.assertEqual(len(self.get("view").json()["versions"]), 2)
        self.get("archive")

    def test_guard_conflicts_and_brand(self):
        logo = self.api.get("/api/branding/logo")
        self.assertEqual(logo.content, self.api.get("/favicon.ico").content)
        self.assertTrue(logo.content.lstrip().startswith(b"<svg"))
        self.assertIn("Hy_tunnel", self.api.get("/").text)
        self.assertEqual(
            self.api.post(
                "/api/containers", json={"container_id": "../test"}
            ).status_code,
            422,
        )
        d = self.upload("x.json", b'{"v":1}')
        self.upload("another.json", b'{"v":2}')
        for name, data in [("new.json", b'{"v":2}'), ("other.csv", b"x,y\n1,1\n")]:
            r = self.api.post(
                "/api/files",
                params=dict(PARAMS, previous=d["document_iri"]),
                files={"file": (name, data)},
            )
            self.assertEqual(r.status_code, 422)
        self.assertEqual(len(self.get("view").json()["versions"]), 2)
