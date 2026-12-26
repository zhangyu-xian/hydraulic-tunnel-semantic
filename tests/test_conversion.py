"""Conversion API tests use a minimal synthetic IFC header and temporary files."""
import json
from pathlib import Path
import tempfile
import time
import unittest
from fastapi.testclient import TestClient
from backend.main import create_app
from backend.conversion.configuration import classify,output_name,validate


IFC43 = b"""ISO-10303-21;
HEADER;
FILE_SCHEMA(('IFC4X3_ADD2'));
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
#14=IFCSTRUCTURALCURVEMEMBER('sample-guid',$,'TEST-MEMBER',$,'Member',#7,#13,$,$);
ENDSEC;
END-ISO-10303-21;"""


class ConversionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.client = TestClient(create_app(self.root))
        self.addCleanup(self.client.close)
        uploaded = self.client.post('/api/files', files={'file': ('synthetic.ifc', IFC43)})
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        self.source_id = uploaded.json()['id']
        self.payload = dict(action='convert', inputs={'input_ifc':self.source_id}, output_ifc='out.ifc',settings={})

    def test_workspace_paths_and_schema_are_controlled(self):
        for name in ('x/other.ifc','D:\\data.ifc','..\\out.ifc','NUL.ifc','target.py','/out.ifc'):
            with self.assertRaises(ValueError):
                output_name(name)
        self.assertEqual(output_name('洞段_44.ifc'),'洞段_44.ifc')
        for fields in ({'run_express_rules':False},{'preserve_source_scalars':False},
                       {'express':'evil.exp'},{'input_ifc':'source.ifc'},{'fail_on_validation_errors':False}):
            response=self.client.post('/api/conversions',json=dict(self.payload,settings=fields))
            self.assertEqual(response.status_code,422,response.text)
        self.assertEqual(self.client.post('/api/conversions',json=dict(self.payload,inputs={'input_ifc':'../x'})).status_code,404)
        self.assertFalse(list((self.root/'.conversions').iterdir()))

    def test_guards_and_types(self):
        for key,val in [('geometry_json',{'coordinate_frame':'RevitInternal','objects':[]}),
                        ('audit_json',{'ifc_sha256':'a','matches':[]}),
                        ('recovery_json',{'geometry_sha256':'a','source_ifc_sha256':'b'}),
                        ('expected_json',{'elements':[],'format_version':5}),
                        ('project',{'input_ifc':'a','output_ifc':'b'})]:
            self.assertEqual(classify(val),key)
        self.assertTrue(validate({})['run_express_rules'])
        for settings in ({'structural_axis':{'mode':'confirmed','direction':[0,0,0]}},
                         {'curve_transform_mm':[[0]]},{'relationships':[{'entity':'IfcBeam'}]}):
            with self.assertRaises(ValueError):
                validate(settings)

    def test_reject_mismatch_without_writing_target(self):
        source_folder = self.root/self.source_id
        before=(source_folder/'original').read_bytes()
        self.payload['settings']={'source_sha256':'0'*64}
        response=self.client.post('/api/conversions',json=self.payload)
        self.assertEqual(response.status_code,202,response.text)
        url='/api/conversions/'+response.json()['id']
        for _ in range(300):
            status=self.client.get(url).json()
            if status['status'] not in ('running','queued'):
                break
            time.sleep(.1)
        self.assertEqual(status['status'],'failed')
        report=self.client.get(url+'/report').json()
        self.assertIn('source_sha256',report['error'])
        self.assertFalse(report['output_written'])
        self.assertEqual(before,(source_folder/'original').read_bytes())
        self.assertEqual(len(self.client.get('/api/files').json()),1)

    def test_legacy_workspace_metadata(self):
        path=self.root/self.source_id/'meta.json'
        meta=json.loads(path.read_bytes())
        meta.pop('schema')
        path.write_text(json.dumps(meta),encoding='utf8')
        self.assertTrue(self.client.get('/api/files').json()[0]['schema'].startswith('IFC4X3'))
