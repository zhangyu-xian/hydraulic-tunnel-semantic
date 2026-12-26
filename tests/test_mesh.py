"""通用 INP、装配体、集合修复和跨模型端点的回归测试。单元编号不依赖特定隧洞。"""

import hashlib, io, json, unittest, zipfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from fastapi.testclient import TestClient
from rdflib import Graph, Namespace, RDF
from backend.main import create_app
from backend.linking.export import LS
from backend.mesh.deck import Deck, preview
from backend.mesh.match import audit


def model(*names, axis=False, schema="IFC4X4"):
    data = "ISO-10303-21;HEADER;FILE_SCHEMA(('" + schema + "'));ENDSEC;DATA;"
    for i, name in enumerate(names, 1):
        rep = "#10" if axis else "$"
        data += f"#{i}=IFCSTRUCTURALCURVEMEMBER('0{i:021d}',$,'{name}',$,'Rod',$,{rep},.RIGID_JOINED_MEMBER.,$);"
    if axis:
        data += """
#10=IFCPRODUCTDEFINITIONSHAPE($,$,(#11));
#11=IFCSHAPEREPRESENTATION($,'Axis','Curve3D',(#12));
#12=IFCPOLYLINE((#13,#14));
#13=IFCCARTESIANPOINT((2.,0.,0.));
#14=IFCCARTESIANPOINT((0.,0.,0.));
"""
    return (data + "ENDSEC;END-ISO-10303-21;").encode()


def match(data, raw, **kwargs):
    base = dict(geometry=True, unit="mm", tolerance_mm=0.1, overrides={})
    return audit(data, Deck(raw), SimpleNamespace(**{**base, **kwargs}))


FLAT = b"""*Heading
** includes unordered labels and one beam orientation node
*Node
5,0.,0.,0.
8,1D3,0.,0.
13,2000.,0.,0.
16,0.,0.,100.
*Element,type=B31,elset=Frames
72,8,13,16
18,5,8,16
"""
ASM = b"""*Part, name=Piece
*Node
1,0.,0.,0.
2,2000.,0.,0.
*Element,type=T3D2,elset=Inside
7,1,2
*End Part
*Assembly,name=World
*Instance,name=West,part=Piece
*End Instance
*Instance,name=East,part=Piece
2000.,0.,0.
0.,0.,0.,0.,0.,1.,90.
*End Instance
*Elset,elset=Both
West.7,East.Inside
*End Assembly
*Step
*Static
*End Step
"""


class MeshParserTest(unittest.TestCase):
    def test_flat_ranges_repeated_nested_newline(self):
        raw = (
            FLAT
            + b"*ELSET,ELSET=Series,generate\n18,72,54\n*Elset, ELSET=Group\nSeries\n*elset,elset=Group\n18,\n*STEP,\n NAME=A\n*End Step\n"
        ).replace(b"\n", b"\r\n")
        d = Deck(raw)
        self.assertEqual(d.sets["Group"], d.sets["Frames"])
        new = d.with_sets({"Column A": d.sets["Series"]})
        self.assertTrue(new.endswith(raw[raw.index(b"*STEP") :]))
        self.assertIn(b'ELSET="Column A"\r\n', new)
        self.assertEqual(Deck(new).sets["Column A"], d.sets["Frames"])
        self.assertEqual(d.with_sets({}), raw)
        self.assertEqual(Deck(FLAT.replace(b"8,13,16", b"8,13,")).cells["", 72][1], (8, 13))

    def test_instances_transform_local_labels_reused(self):
        d = Deck(ASM)
        self.assertEqual(len(d.cells), 2)
        self.assertAlmostEqual(d.nodes["East", 2][1], 4000)
        self.assertEqual(d.local["East", "Inside"], {("East", 7)})
        self.assertEqual(d.sets["Both"], {("East", 7), ("West", 7)})
        rows, chosen = match(model("West", "East"), ASM)
        self.assertEqual(chosen, {1: {("West", 7)}, 2: {("East", 7)}})
        self.assertTrue(all(r["status"] == "create" for r in rows))
        result = d.with_sets({"first": chosen[1], "Combined": d.sets["Both"]})
        self.assertLess(result.index(b"ELSET=first"), result.index(b"*End Assembly"))
        self.assertEqual(Deck(result).sets["Combined"], d.sets["Both"])
        self.assertEqual(preview(ASM, None)["instances"], ["West", "East"])
        rows, _ = match(model("Inside"), ASM)
        self.assertEqual(rows[0]["status"], "review")

    def test_reject_bad_deck(self):
        for suffix in [
            b"*Include,input=mesh.inp",
            b"*Elset,elset=A\nB\n*Elset,elset=B\nA",
            b"*Elset,elset=s\n111",
            b"*NODE\n5,0,0,0",
            b"*Element, type=B31\n72,5,8",
            b"*Element,type=S4\n9,1,2,3",
            b"*Elset, elset=X, generate\n1,999999999,1",
            b"*System",
            b"*Element,type=T3D2\n88,1,8",
        ]:
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                Deck(FLAT + suffix)

    def test_axis_reverse_units_renumber_and_existing_conflict(self):
        for schema in ["IFC4X4", "IFC4X3_ADD2"]:
            data = model("Member-Q", axis=True, schema=schema)
            r, g = match(data, FLAT)
            self.assertEqual(g[1], {("", 72), ("", 18)})
            self.assertEqual(r[0]["method"], "Axis geometry")
            self.assertEqual(match(data, FLAT, unit="m")[0][0]["status"], "review")
            self.assertEqual(match(data, FLAT.replace(b"72,", b"8484,"))[1][1], {("", 8484), ("", 18)})
            conflict = FLAT + b"*ELSET,ELSET=Member-Q\n18\n"
            self.assertFalse(match(data, conflict)[1])
            self.assertFalse(match(data, conflict, overrides={"1": "18,72"})[1])

    def test_reject_duplicates_branches_and_overlap(self):
        data = model("Member-Q", axis=True)
        branch = FLAT + b"21,8,16\n"
        self.assertFalse(match(data, branch)[1])
        self.assertFalse(match(model("X", "x"), FLAT, overrides={"1": "18", "2": "72"})[1])
        self.assertFalse(match(model("X", "Y"), FLAT, overrides={"1": "18", "2": "@Frames"})[1])
        self.assertFalse(match(model("Frame,2"), FLAT, overrides={"1": "18"})[1])
        self.assertEqual(match(data, branch, overrides={"1": "18,72"})[1][1], {("", 18), ("", 72)})

    def test_disconnected_solid_candidate_requires_confirmation(self):
        raw = b"*NODE\n1,0,0,0\n2,1000,0,0\n3,0,1000,0\n4,0,0,1000\n*Element,type=C3D4\n42,1,2,3,4"
        data = (
            model("Block", axis=True)
            .replace(b"'Axis'", b"'Body'")
            .replace(
                b"IFCPOLYLINE((#13,#14))",
                b"IFCTRIANGULATEDFACESET(#15,$,.T.,((1,2,3),(1,4,2),(2,4,3),(1,3,4)),$)",
            )
            .replace(
                b"#13=",
                b"#15=IFCCARTESIANPOINTLIST3D(((0.,0.,0.),(1.,0.,0.),(0.,1.,0.),(0.,0.,1.)),$);#13=",
            )
        )
        rows, chosen = match(data, raw)
        self.assertFalse(chosen)
        self.assertTrue(rows[0]["suggested"])
        self.assertEqual(match(data, raw, overrides={"1": "!accept"})[1][1], {("", 42)})


class MeshServiceTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.c = TestClient(create_app(tmp.name))
        self.addCleanup(self.c.close)

    def upload(self, name, raw):
        r = self.c.post("/api/files", files={"file": (name, raw)})
        self.assertEqual(r.status_code, 201, r.text[:160])
        return r.json()["id"]

    def api(self, path, q, code=200):
        r = self.c.post("/api/mesh/" + path, json=q)
        self.assertEqual(r.status_code, code, r.text[:170])
        return r.json()

    def test_assembly_rdf_version_binding_and_roundtrip(self):
        q = {
            "ifc_file": self.upload("model.ifc", model("West", "East")),
            "inp_file": self.upload("mesh.inp", ASM),
        }
        audit = self.api("check", q)
        self.api("generate", dict(q, unit="m", ticket=audit["ticket"]), 422)
        result = self.api("generate", dict(q, ticket=audit["ticket"]), 201)
        run = result["report"]["summary"]["id"]
        root = "/api/linksets/" + run + "/download/"
        archive = zipfile.ZipFile(io.BytesIO(self.c.get(root + "linkset.results.zip").content))
        raw = archive.read("mesh_members.inp")
        self.assertEqual(self.c.get("/api/files/" + q["inp_file"] + "/original").content, ASM)
        self.assertEqual(Deck(raw).sets["East"], {("East", 7)})
        data = archive.read("mesh.mapping.json")
        self.assertEqual(
            json.loads(data)["documents"]["solver_model"]["sha256"], hashlib.sha256(raw).hexdigest()
        )
        l = Namespace(LS)
        graph = Graph().parse(data=archive.read("Linkset.rdf"), format="xml")
        ids = [graph.value(x, l.hasIdentifier) for x in graph.objects(None, l.hasToLinkElement)]
        self.assertEqual({str(graph.value(x, l.identifierField)) for x in ids}, {"ELSET"})
        self.assertEqual({str(graph.value(x, l.identifier)) for x in ids}, {"West", "East"})
        q.update(inp_file=result["created_file"]["id"], mapping_file=self.upload("map.json", data))
        again = self.api("check", q)
        self.assertEqual(again["counts"]["existing"], 2)
        self.assertIsNone(self.api("generate", dict(q, ticket=again["ticket"]), 201)["created_file"])
        q.update(inp_file=self.upload("mesh.inp", ASM + b"** revision\n"))
        self.api("check", q, 422)
        self.api("generate", dict(q, mapping_file=None, ticket=audit["ticket"]), 422)

    def test_partial_opt_in_no_unconfirmed_set(self):
        q = {
            "ifc_file": self.upload("m.ifc", model("Upper", "Lower")),
            "inp_file": self.upload("mesh.inp", FLAT),
            "overrides": {"1": "@Frames"},
        }
        ticket = self.api("check", q)["ticket"]
        self.api("generate", dict(q, ticket=ticket), 422)
        out = self.api("generate", dict(q, ticket=ticket, allow_partial=True), 201)
        self.assertEqual(out["report"]["summary"]["link_count"], 1)
        self.assertEqual(out["report"]["summary"]["issue_count"], 1)
        raw = self.c.get("/api/files/" + out["created_file"]["id"] + "/original").content
        self.assertEqual(set(Deck(raw).sets), {"Frames", "Upper"})

