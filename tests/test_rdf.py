"""RDF 索引、跨图解析与原 IFC4X4 引擎回归。所有测试均使用临时工作区。"""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from rdflib import Graph, Namespace, RDF, OWL, URIRef
from backend.main import create_app
from backend.rdf import convert
from backend.rdf.index import iri_key

START="ISO-10303-21;HEADER;FILE_SCHEMA(('IFC4X4'));ENDSEC;DATA;"
END='ENDSEC;END-ISO-10303-21;'
GUID='0VhZxJ6pn4ox$2C4WJ31TW'
MODEL=(START+f"""
#1=IFCDIRECTION((1.,0.,0.));
#2=IFCSTRUCTURALCURVEMEMBER('{GUID}',$,'Member-X',$,'Example',$,$,.RIGID_JOINED_MEMBER.,#1);
#3=IFCARCHELEMENT('02Z4LbtqrCcfC8sdqMfagM',$,'Support',$,$,$,$,$,.LINING.);
#4=IFCRELAGGREGATES('1uzCMXPYH8Su1hDxR_oGpf',$,$,$,#3,(#2));
"""+END).encode()


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.api=TestClient(create_app(self.temp.name))
        self.addCleanup(self.api.close)

    def upload(self,name,data,code=201):
        reply=self.api.post('/api/files',files={'file':(name,data)})
        self.assertEqual(code,reply.status_code,reply.text[:300])
        return reply.json()

    def rpc(self,route,code=200,**kw):
        reply=self.api.post('/api/rdf/'+route,json=kw)
        self.assertEqual(code,reply.status_code,reply.text[:300])
        return reply.json()

    def test_connected_graphs_blank_scope_and_language(self):
        a=self.upload('one.ttl','@prefix x: <urn:t:> . x:a x:p _:a, "Test"@de, "Test"@fr, "Test"@fr .')
        b=self.upload('two.nt','<urn:t:b> <urn:t:p> <urn:t:a> .\n<urn:t:a> <urn:t:p> _:a .')
        self.assertEqual(a['triples'],3)
        group=[a['id'],b['id']]
        page=self.rpc('view',files=group,focus=iri_key('urn:t:a'))
        self.assertEqual(page['total'],5)
        self.assertEqual(len({x['key'] for x in page['nodes'] if x['kind']=='blank'}),2)
        self.assertEqual({x['lang'] for x in page['nodes'] if x['kind']=='literal'},{'de','fr'})
        self.assertEqual(self.rpc('view',files=group,focus=page['focus'],direction='in')['total'],1)
        with TestClient(create_app(self.temp.name)) as api:
            self.assertEqual(api.post('/api/rdf/view',json=dict(files=group,focus=page['focus'])).json(),page)

    def test_owl_rdf_and_named_graphs(self):
        ttl=b'@prefix x: <urn:test:> . x:a x:b "test" .'
        for name in ['terms.owl','terms.rdf']:
            self.assertEqual(self.upload(name,ttl)['syntax'],'Turtle')
        xml=Graph().parse(data=ttl,format='turtle').serialize(format='xml')
        self.assertEqual(self.upload('input.owl',xml)['syntax'],'RDF/XML')
        for name,data in [('a.trig','<urn:g> { <urn:s> <urn:p> <urn:o> . }'),
                          ('b.nq','<urn:s> <urn:p> <urn:o> <urn:g> .')]:
            graph=self.upload(name,data)
            self.assertEqual(self.rpc('view',files=[graph['id']])['edges'][0]['graph'],'<urn:g>')

    def test_hub_pagination_and_predicate_search(self):
        data='\n'.join('<urn:t> <urn:p> <urn:n'+str(i)+'> .' for i in range(125))
        doc=self.upload('hub.ttl',data)
        req=dict(files=[doc['id']],focus=iri_key('urn:t'),predicate='urn:p',limit=10)
        self.assertEqual(len(self.rpc('view',**req,offset=120)['edges']),5)
        self.assertEqual(self.rpc('view',**req)['total'],125)
        self.assertEqual(self.rpc('view',**dict(req,predicate='unmatched'))['total'],0)
        self.assertEqual(self.rpc('search',files=req['files'],query='urn:n87')[0]['value'],'urn:n87')
        self.rpc('view',files=['../bad'],code=422)
        self.rpc('view',code=422,**dict(req,limit=400))

    def test_invalid_upload_and_dtd_do_not_publish(self):
        before=self.api.get('/api/files').json()
        for f,raw in [('invalid.ttl','[broken'),('invalid.rdf','<!DOCTYPE rdf:RDF><r/>'),('empty.nt','# comment')]:
            self.upload(f,raw,422)
        self.assertEqual(before,self.api.get('/api/files').json())

    def test_schema_and_rejections(self):
        archive=zipfile.ZipFile(io.BytesIO(self.api.get('/api/rdf/schema').content))
        self.assertEqual(set(archive.namelist()),set(convert.FILES))
        for name,sha in convert.FILES.items():
            self.assertEqual(convert.digest(archive.read(name)),sha)
        self.assertEqual(convert.digest(archive.read('IFC4X4.exp')),convert.digest(
            (Path(__file__).parents[1]/'backend/conversion/engine/lib/schema/IFC4X4.exp').read_bytes()))
        self.assertIn(convert.IFC.encode(),archive.read('IFC4X4.owl'))
        legacy=self.upload('legacy.ifc',MODEL.replace(b'IFC4X4',b'IFC4X3_ADD2'))
        self.rpc('convert',file_id=legacy['id'],code=422)
        source=self.upload('test.ifc',MODEL)
        with patch.object(convert,'runtime',side_effect=ValueError(convert.JAVA_HELP)):
            self.assertFalse(self.api.get('/api/rdf/engine').json()['available'])
            self.rpc('convert',file_id=source['id'],code=422)
        self.assertFalse(any(x['kind']=='rdf' for x in self.api.get('/api/files').json()))

    def test_ifc4x4_real_writer_and_readback(self):
        if not self.api.get('/api/rdf/engine').json()['available']:
            self.skipTest('Java is required only for this conversion test')
        source=self.upload('隧洞.ifc',MODEL)
        graph=self.rpc('convert',file_id=source['id'],code=201)
        self.assertEqual(graph['owl']['instances'],4)
        self.assertEqual(graph['owl']['sha256'],convert.digest(MODEL))
        output=self.api.get('/api/files/'+graph['id']+'/original').content
        g=Graph().parse(data=output,format='turtle')
        inst=Namespace(graph['owl']['base'])
        ifc=Namespace(convert.IFC)
        self.assertEqual(graph['triples'],len(g))
        self.assertIn((URIRef(str(inst)),OWL.imports,URIRef(convert.IFC[:-1])),g)
        self.assertIn((inst.IfcArchElement_3,RDF.type,ifc.IfcArchElement),g)
        self.assertIn((inst.IfcRelAggregates_4,ifc.relatedObjects_IfcRelAggregates,inst.IfcStructuralCurveMember_2),g)
        self.assertIn((inst.IfcStructuralCurveMember_2,ifc.axis_IfcStructuralCurveMember,inst.IfcDirection_1),g)
        for term in ['Member-X','#2',GUID]:
            hits=self.rpc('search',files=[graph['id']],query=term)
            self.assertEqual(hits[0]['guid'],GUID)
            self.assertEqual(hits[0]['ifc'],source['id'])
        self.assertEqual(self.api.get('/api/files/'+source['id']+'/original').content,MODEL)
        bad=self.upload('broken.ifc',MODEL.replace(b',#1);',b',#92);'))
        self.rpc('convert',file_id=bad['id'],code=422)
        self.assertEqual(len([x for x in self.api.get('/api/files').json() if x['kind']=='rdf']),1)
