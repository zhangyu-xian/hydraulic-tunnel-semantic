"""场链接的端到端测试。使用不同实例共用相同编号、乱序行、分帧缺测和截面点。"""

import io
import hashlib
import unittest
import zipfile
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np
from fastapi.testclient import TestClient
from rdflib import Graph, Namespace, URIRef, RDF
from backend.main import create_app
from backend.linking.export import CT, LS, iri
from backend.fields.graph import fea

# Synthetic fixtures are generated in this test module; no engineering case files are required.
MESH = b"""*Heading
*Part, name=Solid
*Node
11,0.,0.,0.
23,1.,0.,0.
42,1.,1.,0.
55,0.,1.,0.
74,0.,0.,1.
88,1.,0.,1.
91,1.,1.,1.
97,0.,1.,1.
*Element, type=C3D8, elset=Cells
401,11,23,42,55,74,88,91,97
*End Part
*Assembly, name=Assembly
*Instance, name=Left, part=Solid
*End Instance
*Instance, name=Right, part=Solid
1.35,0.,0.
*End Instance
*Elset, elset=Pair
Left.401,Right.401
*End Assembly
"""
TIMELINE = (
    "frame_id,run_id,mesh_sha256,step_name,frame_index,displacement_unit,stress_unit,temperature_unit,u_basis,s_basis\n"
    + f"A,synthetic,{hashlib.sha256(MESH).hexdigest()},Initial,0,mm,MPa,K,GLOBAL,GLOBAL\n"
    + f"B,synthetic,{hashlib.sha256(MESH).hexdigest()},Load,1,mm,MPa,K,GLOBAL,GLOBAL\n"
)
MOTION = """frame_id,instance,node_label,U1,U2,U3,U_mag,NT11
B,Right,97,0,0,-16,16,312
B,Right,91,0,0,-14,14,308
B,Right,88,0,0,-12,12,304
B,Right,74,0,0,-10,10,300
B,Right,55,0,0,-8,8,296
B,Right,42,0,0,-6,6,292
B,Right,23,0,0,-4,4,288
B,Right,11,0,0,-2,2,284
B,Left,97,0,0,-8,8,296
B,Left,91,0,0,-7,7,294
B,Left,88,0,0,-6,6,292
B,Left,74,0,0,-5,5,290
B,Left,55,0,0,-4,4,288
B,Left,42,0,0,-3,3,286
B,Left,23,0,0,-2,2,284
B,Left,11,0,0,-1,1,282
A,Right,97,0,0,0,0,280
A,Right,91,0,0,0,0,280
A,Right,88,0,0,0,0,280
A,Right,74,0,0,0,0,280
A,Right,55,0,0,0,0,280
A,Right,42,0,0,0,0,280
A,Right,23,0,0,0,0,280
A,Right,11,0,0,0,0,280
A,Left,97,0,0,0,0,280
A,Left,91,0,0,0,0,280
A,Left,88,0,0,0,0,280
A,Left,74,0,0,0,0,280
A,Left,55,0,0,0,0,280
A,Left,42,0,0,0,0,280
A,Left,23,0,0,0,0,280
A,Left,11,0,0,0,0,280
"""
SOLID = """frame_id,instance,element_label,integration_point,section_point,S11,S_mises
B,Right,401,8,,-28,28
B,Right,401,7,,-27,27
B,Right,401,6,,-26,26
B,Right,401,5,,-25,25
B,Right,401,4,,-24,24
B,Right,401,3,,-23,23
B,Right,401,2,,-22,22
B,Right,401,1,,-21,21
B,Left,401,8,,-18,18
B,Left,401,7,,-17,17
B,Left,401,6,,-16,16
B,Left,401,5,,-15,15
B,Left,401,4,,-14,14
B,Left,401,3,,-13,13
B,Left,401,2,,-12,12
B,Left,401,1,,-11,11
A,Right,401,8,,0,0
A,Right,401,7,,0,0
A,Right,401,6,,0,0
A,Right,401,5,,0,0
A,Right,401,4,,0,0
A,Right,401,3,,0,0
A,Right,401,2,,0,0
A,Right,401,1,,0,0
A,Left,401,8,,0,0
A,Left,401,7,,0,0
A,Left,401,6,,0,0
A,Left,401,5,,0,0
A,Left,401,4,,0,0
A,Left,401,3,,0,0
A,Left,401,2,,0,0
A,Left,401,1,,0,0
"""
H = "frame_id,instance,element_label,integration_point,section_point,S11,S22,S_mises\n"
S = H + "B,Left,401,1,1,-1,,1\nB,Left,401,1,5,-8,,8\nB,Left,401,2,1,3,,3\nB,Right,401,1,1,7,,7\n"
FLAT = b"*Node\n1,0,0,0\n2,5,0,0\n*Element,type=T3D2,elset=Wire\n22,1,2\n"
FIXTURES = {"mesh.inp": MESH, "frames.csv": TIMELINE.encode(), "displacements.csv": MOTION.encode(), "stresses.csv": SOLID.encode()}


class Fields(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.c = TestClient(create_app(self.root))
        self.q = dict(
            mesh=self.put("mesh.inp"),
            frames=self.put("frames.csv"),
            results=[self.put("displacements.csv"), self.put("stresses.csv")],
            container_id="test-workspace",
        )

    def put(self, name, text=None):
        data = FIXTURES[name] if text is None else (text.encode("utf-8") if isinstance(text, str) else text)
        a = self.c.post("/api/files", files={"file": (name, data)})
        self.assertEqual(a.status_code, 201, a.text)
        return a.json()["id"]

    def send(self, where, q, status=200):
        r = self.c.post("/api/fields/" + where, json=q)
        self.assertEqual(r.status_code, status, r.text[:500])
        return r.json()

    def generate(self, q=None):
        q = q or self.q
        a = self.send("check", q)
        self.r = self.send(
            "generate", dict(q, ticket=a["ticket"], acknowledged=bool(a["warnings"])), 201
        )
        self.id = self.r["id"]
        self.path = "/api/fields/" + self.id
        return self.r

    def values(self, component, frame="B", **kw):
        row = next(
            i
            for i, f in enumerate(self.r["fields"])
            if f["frame"] == frame and component in f["columns"]
        )
        request = dict(mesh=self.r["mesh"], field=row, component=component, **kw)
        res = self.c.post(self.path + "/values", json=request)
        self.assertEqual(res.status_code, 200, res.content[:120])
        return np.frombuffer(res.content, dtype="<f8")

    def test_two_frames_reused_labels_scalar_and_restart(self):
        r = self.generate()
        self.assertEqual(r["warnings"], [])
        self.assertEqual(len(r["fields"]), 6)
        self.assertEqual([*self.values("U_mag", "A")], [0] * 16)
        np.testing.assert_equal(self.values("U_mag"), np.r_[1:9, 2:17:2])
        np.testing.assert_equal(self.values("NT11"), 280 + 2 * self.values("U_mag"))
        self.c = TestClient(create_app(self.root))
        self.assertEqual(self.c.get("/api/fields").json()[0]["frames"], 2)
        self.assertEqual([*self.values("S_mises")], [18, 28])
        self.assertEqual([*self.values("S_mises", reduction="min")], [11, 21])
        self.assertEqual([*self.values("S_mises", reduction="mean")], [14.5, 24.5])
        self.assertEqual([*self.values("S11", ip=2)], [-12, -22])

    def test_document_links_and_field_only_rdf(self):
        r = self.generate()
        g = Graph()
        ls = Namespace(LS)
        ct = Namespace(CT)
        with zipfile.ZipFile(io.BytesIO(self.c.get(self.path + "/download").content)) as z:
            self.assertEqual(len(z.namelist()), 5)
            for name in z.namelist():
                self.assertFalse(name.endswith((".csv", ".sqlite", ".inp")))
                if name.endswith((".rdf", ".ttl")):
                    g.parse(data=z.read(name), format="xml" if name.endswith(".rdf") else "turtle")
        mesh = URIRef(
            iri(
                "document",
                "test-workspace",
                hashlib.sha256(MESH).hexdigest(),
            )
        )
        self.assertEqual(len(set(g.subjects(RDF.type, ls.DirectedBinaryLink))), 2)
        self.assertEqual(len(set(g.subjects(RDF.type, ct.InternalDocument))), 4)
        self.assertFalse(list(g.triples((None, ls.hasIdentifier, None))))
        self.assertEqual(len(list(g.objects(mesh, fea.hasAvailableField))), 6)
        for field in g.objects(mesh, fea.hasAvailableField):
            edge = g.value(field, fea.describedByLink)
            self.assertEqual(g.value(g.value(edge, ls.hasFromLinkElement), ls.hasDocument), mesh)
            self.assertEqual(
                g.value(g.value(edge, ls.hasToLinkElement), ls.hasDocument),
                g.value(field, fea.hasSourceDocument),
            )
        self.assertNotIn("296", set(str(o) for o in g.objects()))
        docs = self.send(self.id + "/graph", {})
        self.assertEqual(docs, self.send(self.id + "/graph", {}))
        self.assertEqual(len(docs), 4)
        self.assertEqual(sum(d["links"] for d in docs), 2)
        graph_req = dict(
            files=[d["id"] for d in docs], focus=r["graph"]["focus"], predicate="hasAvailableField"
        )
        self.assertEqual(self.c.post("/api/rdf/view", json=graph_req).json()["total"], 6)

    def test_section_filters_absent_components_and_probe(self):
        self.generate(dict(self.q, results=[self.put("beam.csv", S)]))
        self.assertEqual(len(self.r["fields"]), 1)
        self.assertEqual(self.r["fields"][0]["columns"], ["S11", "S_mises"])
        self.assertEqual([*self.values("S11", sp=1)], [3, 7])
        self.assertEqual([*self.values("S11", reduction="min")], [-8, 7])
        self.assertEqual([*self.values("S11", ip=1, reduction="mean")], [-4.5, 7])
        np.testing.assert_equal(self.values("S11", sp=5), [-8, np.nan])
        q = dict(mesh=self.q["mesh"], field=0, component="S11")
        self.assertEqual(
            self.send(self.id + "/probe", dict(q, indices=[0], sp=5))["rows"],
            [[0, 1, 5, 3, -8.0, 8.0]],
        )
        for patch in [dict(component="S22"), dict(field=-1), dict(ip=55), dict(reduction="sum")]:
            self.send(self.id + "/values", {**q, **patch}, 422)

    def test_reject_wrong_frame_id_unknown_labels_and_nonfinite(self):
        for wrong in [
            "B,Unknown,401,1,1,2,,2",
            "B,Right,222,1,1,1,,1",
            "C,Right,401,1,1,1,,1",
            "B,Left,401,1,1,4,,4",
            "B,Left,401,5,1,NaN,,1",
            "A,Left,401,1,1,inf,,2",
        ]:
            with self.subTest(wrong=wrong):
                self.send(
                    "check", dict(self.q, results=[self.put("invalid.csv", S + wrong + "\n")]), 422
                )
        self.assertEqual(self.c.get("/api/fields").json(), [])

    def test_flat_binding_requires_review_and_mismatched_hash_fails(self):
        m = self.put("flat.inp", FLAT)
        self.send("check", dict(self.q, mesh=m), 422)
        csv = self.put(
            "load.tsv", "instance\tframe_id\telement_label\tDamage\nPART-3\tf\t22\t0.319\n"
        )
        q = dict(
            mesh=m,
            frames=self.put("index.csv", "run_id,frame_id,Damage_unit\nx,f,ratio\n"),
            results=[csv],
        )
        info = self.send("check", q)
        self.assertIn("PART-3", info["bindings"])
        self.assertFalse(info["hash_verified"])
        self.send("generate", dict(q, ticket=info["ticket"]), 422)
        self.send(
            "generate", dict(q, ticket=info["ticket"], acknowledged=True, container_id="Change"), 422
        )
        r = self.generate(q)
        self.assertEqual(r["fields"][0]["position"], "ELEMENT")
        self.assertEqual(r["fields"][0]["unit"], "ratio")
        self.assertEqual(self.values("Damage", "f")[0], 0.319)
        self.send(self.id + "/values", dict(mesh=self.q["mesh"], field=0, component="Damage"), 422)
        self.c.delete("/api/files/" + csv)
        self.assertEqual(self.c.get(self.path).status_code, 404)
        self.assertEqual(self.c.get("/api/files/" + m + "/original").content, FLAT)

    def test_partial_coverage_and_explicit_instance_aliases(self):
        u = self.put("abc.csv", "frame_id,instance,node_label,U3,U_mag\nB,L,11,0,0\nB,R,11,-1,1\n")
        q = dict(self.q, results=[u])
        self.send("check", q, 422)
        self.send("check", dict(q, instance_map={"L": "Left", "R": "Left"}), 422)
        self.generate(dict(q, instance_map={"L": "Right", "R": "Left"}))
        v = self.values("U_mag")
        self.assertEqual(np.count_nonzero(np.isnan(v)), 14)
        self.assertEqual([v[0], v[8]], [1, 0])

    def test_more_than_preview_limit_and_stale_source(self):
        rows = 100002
        data = "frame_id,instance,element_label,integration_point,section_point,S11\n" + "".join(
            f"B,Left,401,{i//500+1},{i%500+1},{i}\n" for i in range(rows)
        )
        key = self.put("rows.csv", data)
        sheet = self.c.get("/api/files/" + key + "/preview").json()["sheets"][0]
        self.assertEqual((len(sheet["rows"]), sheet["total"]), (500, rows))
        self.generate(dict(self.q, results=[key]))
        self.assertEqual(self.values("S11")[0], rows - 1)
        (self.root / key / "original").write_text(data + "\n")
        self.send(self.id + "/values", dict(mesh=self.q["mesh"], field=0, component="S11"), 422)
