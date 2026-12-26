"""本地接口回归测试。使用临时文件夹，不读取开发者工作区。"""
import io
import re
import tempfile
import unittest
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from openpyxl import Workbook

from backend.ifc.step import parse, Ref
from backend.main import create_app


# 用毫米和两级局部坐标构造线段及端点，故意重复一份线表达。
GEOMETRY = b"""ISO-10303-21;
HEADER;
FILE_SCHEMA(('IFC4X4'));
ENDSEC;
DATA;
#1=IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.);
#2=IFCCARTESIANPOINT((1000.,0.,0.));
#3=IFCAXIS2PLACEMENT3D(#2,$,$);
#4=IFCLOCALPLACEMENT($,#3);
#5=IFCCARTESIANPOINT((0.,200.,0.));
#6=IFCAXIS2PLACEMENT3D(#5,$,$);
#7=IFCLOCALPLACEMENT(#4,#6);
#8=IFCCARTESIANPOINT((0.,0.,0.));
#9=IFCCARTESIANPOINT((0.,0.,4000.));
#10=IFCPOLYLINE((#8,#9));
#11=IFCSHAPEREPRESENTATION($,'Axis','Curve3D',(#10));
#12=IFCSHAPEREPRESENTATION($,'Reference','Curve3D',(#10));
#13=IFCPRODUCTDEFINITIONSHAPE($,$,(#11,#12));
#14=IFCSTRUCTURALCURVEMEMBER('sample-guid',$,'TEST-BOLT',$,'Bolt',#7,#13,$,$);
#15=IFCSHAPEREPRESENTATION($,'Reference','Point',(#8));
#16=IFCPRODUCTDEFINITIONSHAPE($,$,(#15));
#17=IFCREFERENT('ref-id',$,'Start',$,$,#7,#16,$);
ENDSEC;
END-ISO-10303-21;"""


class WorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.api = TestClient(create_app(cls.root))

    @classmethod
    def tearDownClass(cls):
        cls.api.close()
        cls.tmp.cleanup()

    def upload(self, name, content, status=201):
        res = self.api.post('/api/files', files={'file': (name, content)})
        self.assertEqual(res.status_code, status, res.text)
        return res.json()

    def preview(self, key):
        res = self.api.get(f'/api/files/{key}/preview')
        self.assertEqual(res.status_code, 200)
        return res.json()

    def test_ui_and_empty_workspace(self):
        self.assertIn('lang="en"', self.api.get('/').text)
        html = self.api.get('/').text
        script = re.search(r'<script [^>]*src="([^"]+)"', html)[1]
        self.assertIn('javascript', self.api.get(script).headers['content-type'])
        self.assertEqual(self.api.get('/package.json').status_code, 404)
        self.assertEqual(self.api.get('/node_modules/three/package.json').status_code, 404)
        assets = Path(__file__).resolve().parents[1] / 'frontend' / 'dist' / 'assets'
        wasm = next(assets.glob('web-ifc-*.wasm'))
        response = self.api.get('/assets/' + wasm.name)
        self.assertEqual(response.headers['content-type'], 'application/wasm')
        self.assertEqual(response.content[:4], bytes([0,97,115,109]))
        self.assertEqual(self.api.get('/api/files').json(), [])
        self.assertEqual(self.api.get('/api/branding/logo').status_code, 200)

    def test_placements_units_and_representations(self):
        key = self.upload('线模型.IFC', GEOMETRY)['id']
        data = self.preview(key)
        a, b = data['items']
        self.assertEqual(data['unit'], 'mm')
        self.assertEqual(a['entity'], 'IfcStructuralCurveMember')
        self.assertEqual(a['lines'], [0, 2])
        self.assertEqual(b['points'], [2, 1])
        np.testing.assert_allclose(a['box'], [[1, 0.2, 0], [1, 0.2, 4]])
        self.assertEqual(b['box'][0], a['box'][0])

    def test_partial_supported_geometry_is_reported(self):
        raw = GEOMETRY.replace(b'IFCPOLYLINE', b'IFCUNSUPPORTED')
        data = self.preview(self.upload('partial.ifc', raw)['id'])
        self.assertEqual(len(data['items']), 1)
        self.assertEqual(data['skipped'], 1)
        self.assertIn('IFCUNSUPPORTED', str(data['warnings']))

    def test_csv_and_tsv(self):
        raw = '编号,内容\n001,"测试构件"\n'.encode('gb18030')
        sheet = self.preview(self.upload('明细.csv', raw)['id'])['sheets'][0]
        self.assertEqual(sheet['rows'], [['001', '测试构件']])
        raw = '标识\tValue\nA1\t0\n'.encode('utf-16')
        sheet = self.preview(self.upload('values.tsv', raw)['id'])['sheets'][0]
        self.assertEqual(sheet['columns'], ['标识', 'Value'])
        self.assertEqual(sheet['rows'], [['A1', '0']])

    def test_xlsx_formula_is_text(self):
        wb = Workbook()
        wb.active.append(['Key', 'Formula'])
        wb.active.append(['0007', '=2+3'])
        wb.create_sheet('空表')
        raw = io.BytesIO()
        wb.save(raw)
        wb.close()
        sheets = self.preview(self.upload('book.xlsx', raw.getvalue())['id'])['sheets']
        self.assertEqual(sheets[0]['rows'], [['0007', '=2+3']])
        self.assertEqual(sheets[1]['rows'], [])

    def test_original_persistence_and_duplicate_names(self):
        raw = '{"名称":"测试对象"}'.encode()
        a, b = [self.upload('test.json', raw)['id'] for _ in range(2)]
        self.assertNotEqual(a, b)
        self.assertIn('测试对象', self.preview(a)['text'])
        with TestClient(create_app(self.root)) as new:
            self.assertEqual(new.get(f'/api/files/{a}/original').content, raw)
            self.assertEqual(new.delete(f'/api/files/{a}').status_code, 200)
        self.assertEqual(self.api.get(f'/api/files/{a}/preview').status_code, 404)
        self.assertEqual(self.api.get(f'/api/files/{b}/original').content, raw)
        self.assertEqual(self.api.get(f'/api/files/{b}/geometry').status_code, 404)

    def test_invalid_upload_does_not_publish_files(self):
        before = set(self.root.iterdir())
        for name, raw in [('bad.ifc', b'junk'), ('test.json', b'NaN'), ('bad.xls', b'a'),
                          ('empty.csv', b''), ('bad.xlsx', b'no spreadsheet')]:
            with self.subTest(name=name):
                self.upload(name, raw, 422)
        self.assertEqual(before, set(self.root.iterdir()))
        self.assertEqual(self.api.post('/api/files', headers={'Origin': 'https://example.com'},
                                       files={'file': ('x.csv', b'a,b')}).status_code, 403)

    def test_step_strings_and_refs(self):
        raw = GEOMETRY.replace(b"'TEST-BOLT'", rb"'RB; (A), ''1'' \X2\951A6746\X0\'")
        _, entities = parse(raw)
        self.assertEqual(entities[14].args[2], "RB; (A), '1' 锚杆")
        self.assertIsInstance(entities[14].args[5], Ref)
        with self.assertRaises(ValueError):
            parse(GEOMETRY.replace(b'#17=', b'#14='))


if __name__ == '__main__':
    unittest.main()
