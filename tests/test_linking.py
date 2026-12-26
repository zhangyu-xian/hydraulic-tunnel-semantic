"""语义链接的端到端回归测试。使用微型 STEP 数据，无需实际项目 IFC。"""
from copy import deepcopy
import hashlib
import io
import json
from tempfile import TemporaryDirectory
import unittest
import zipfile

from fastapi.testclient import TestClient
from rdflib import Graph, Namespace, RDF

from backend.main import create_app
from backend.linking.rules import parse_rules, contract_schema
from backend.linking.ifc import Model
from backend.linking.matcher import match
from backend.linking.export import LS, CT

A, B, C = ('0' + str(i)*21 for i in range(1,4))
LS, CT = Namespace(LS), Namespace(CT)


def raw(*rows, schema='IFC4X4'):
    start = "ISO-10303-21;HEADER;FILE_SCHEMA(('"+schema+"'));ENDSEC;DATA;"
    lines = []
    for i, (guid, name, *extra) in enumerate(rows, start=1):
        tag = extra[0] if extra else 'Support'
        kind = extra[1] if len(extra)>1 else 'IFCSTRUCTURALCURVEMEMBER'
        n = '$' if name is None else "'"+name+"'"
        lines.append(f"#{i}={kind}('{guid}',$,{n},$,'{tag}',$,$,.RIGID_JOINED_MEMBER.,$);")
    return (start+''.join(lines)+'ENDSEC;END-ISO-10303-21;').encode()


def fixture():
    selector = {'entity':'IfcStructuralCurveMember'}
    return {
        'schema_version':'1.0',
        'mode':'rules',
        'container_id':'test-container',
        'documents': {'detail':{'filename':'source.ifc'}, 'analysis':{'filename':'target.ifc'}},
        'linkset': {
            'id':'test-linkset',
            'link_type':'DirectedBinaryLink',
            'from_document':'detail',
            'to_document':'analysis',
            'identifier_type':'StringBasedIdentifier',
            'identifier_field':'GlobalId',
        },
        'rules': [dict(id='r',from_filter=selector.copy(),to_filter=selector.copy(),match_by='Name')],
    }


def run_rules(plan, left, right):
    rules = parse_rules(plan).rules
    return match(rules, Model(left,[(r.id,r.from_filter,r.match_by) for r in rules],'detail'),
                 Model(right,[(r.id,r.to_filter,r.match_by) for r in rules],'analysis'))


class LinkingTest(unittest.TestCase):
    def test_schema_and_independent_input_provider(self):
        original=json.dumps(fixture()).encode('utf-8')
        self.assertEqual(parse_rules(original),parse_rules(json.loads(original)))
        self.assertEqual(parse_rules(original),parse_rules(original.decode()))
        self.assertEqual(len(parse_rules(original).rules),1)
        schema=contract_schema()
        self.assertEqual(schema['properties']['mode']['const'],'rules')
        self.assertEqual(schema['properties']['documents']['additionalProperties'],{'$ref':'#/$defs/Document'})
        self.assertEqual(schema['required'],['schema_version','mode','container_id','documents','linkset','rules'])

    def test_unknowns_duplicate_keys_and_bad_references(self):
        config=fixture()
        for value in ['{"mode":"rules","mode":"rules"}',dict(config,mode='explicit'),
                      dict(config,extra=True),dict(config,linkset=dict(config['linkset'],to_document='nowhere')),
                      dict(config,rules=config['rules']*2),dict(config,rules=[]),
                      dict(config,rules=[dict(config['rules'][0],match_by='execute()')]),
                      dict(config,rules=[dict(config['rules'][0],from_filter={'entity':'IfcWall','Name':None})]),
                      dict(config,documents={'detail':{'filename':'../a.ifc'},'analysis':{'filename':'b.ifc'}})]:
            with self.subTest(value=value),self.assertRaises(ValueError):
                parse_rules(value)

    def test_blank_missing_ambiguous_and_bad_id(self):
        for left,right,why in [
            (raw((A,None)),raw((B,None)),'missing_value'),
            (raw((A,'Beam')),raw((B,'beam')),'unmatched'),
            (raw((A,'Beam'),(C,'Beam')),raw((B,'Beam')),'ambiguous'),
            (raw(('bad-guid','Beam')),raw((B,'Beam')),'invalid_identifier'),
            (raw((A,'Beam'),(A,'Other','Other','IFCWALL')),raw((B,'Beam')),'invalid_identifier')
        ]:
            with self.subTest(why=why):
                out=run_rules(fixture(),left,right)
                self.assertFalse(out['links'])
                self.assertIn(why,out['summary']['reasons'])

    def test_schema_filters_and_matching(self):
        plan=fixture()
        plan['rules'][0]['from_filter'].update(PredefinedType='RIGID_JOINED_MEMBER',ObjectType='Support')
        for schema in ('IFC4X4','IFC4X3','IFC4X3_ADD2','IFC4'):
            res=run_rules(plan,raw((A,'X'),(C,'X','Excluded'),schema=schema),raw((B,'X')))
            self.assertEqual(res['links'][0]['source']['global_id'],A)
        plan['rules'][0]['from_filter']['Tag']='1'
        with self.assertRaisesRegex(ValueError,'no Tag'):
            run_rules(plan,raw((A,'X')),raw((B,'X')))

    def test_cross_rule_conflict_and_deduplication(self):
        plan=fixture()
        plan['rules'].append(dict(deepcopy(plan['rules'][0]),id='r2',match_by='GlobalId'))
        res=run_rules(plan,raw((A,'X')),raw((A,'X')))
        self.assertEqual(len(res['links']),1)
        self.assertEqual(res['links'][0]['rule_ids'],['r','r2'])
        res=run_rules(plan,raw((A,'X')),raw((A,'Y'),(B,'X')))
        self.assertFalse(res['links'])
        self.assertEqual(res['summary']['reasons']['conflict'],2)

    def test_api_rdf_history_and_version_checks(self):
        a=raw((A,'Beam'))
        b=raw((A,'Beam'),(C,'Other'))
        plan=fixture()
        plan['documents']['detail']['sha256']=hashlib.sha256(a).hexdigest()
        with TemporaryDirectory() as folder:
            with TestClient(create_app(folder)) as api:
                def post(name,data):
                    res=api.post('/api/files',files={'file':(name,data)})
                    self.assertEqual(res.status_code,201,res.text)
                    return res.json()['id']
                first=post('renamed.ifc',a)
                second=post('b.ifc',b)
                rules=post('linkset.rules.json',json.dumps(plan).encode())
                body={'rules_file':rules}
                base='/api/linksets'
                self.assertEqual(api.get(base+'/schema').json(),contract_schema())
                self.assertEqual(api.post(base+'/inspect',json=body).json()['selected'],{'from':first,'to':second})
                post('b.ifc',b)
                self.assertEqual(api.post(base+'/inspect',json=body).json()['selected']['to'],'')
                body.update(from_file=first,to_file=second)
                wrong=post('a.ifc',raw((C,'Beam')))
                for args in [dict(body,rules_sha256='bad'),dict(body,from_file=wrong),dict(body,to_file=first),dict(body,to_file=wrong)]:
                    self.assertEqual(api.post(base,json=args).status_code,422)
                self.assertEqual(api.get(base).json(),[])
                answer=api.post(base,json=body)
                self.assertEqual(answer.status_code,201,answer.text[:200])
                report=answer.json()
                self.assertEqual(report['summary']['link_count'],1)
                self.assertEqual(report['summary']['issue_count'],1)
                url=base+'/'+report['summary']['id']
                self.assertEqual(api.get('/api/files/'+first+'/original').content,a)
                archive=zipfile.ZipFile(io.BytesIO(api.get(url+'/download/linkset.results.zip').content))
                self.assertEqual(set(archive.namelist()),{'Index.rdf','Linkset.rdf','linkset.explicit.json','linkset.report.json'})
                self.assertEqual(report,json.loads(archive.read('linkset.report.json')))
                g=Graph()
                for filename in ['Index.rdf','Linkset.rdf']:
                    g.parse(data=archive.read(filename),format='xml')
                link,=g.subjects(RDF.type,LS.DirectedBinaryLink)
                ends=[g.value(link,p) for p in [LS.hasFromLinkElement,LS.hasToLinkElement]]
                self.assertNotEqual(*ends)
                for end,filename in zip(ends,['renamed.ifc','b.ifc']):
                    self.assertEqual(str(g.value(g.value(end,LS.hasDocument),CT.filename)),filename)
                    ident=g.value(end,LS.hasIdentifier)
                    self.assertEqual(g.value(ident,RDF.type),LS.StringBasedIdentifier)
                    self.assertEqual(str(g.value(ident,LS.identifierField)),'GlobalId')
                    self.assertEqual(str(g.value(ident,LS.identifier)),A)
                self.assertEqual(api.get(url+'/download/unknown').status_code,404)
                bad=post('b.ifc',raw((B,'Unrelated')))
                empty=api.post(base,json=dict(body,to_file=bad)).json()
                empty_url=base+'/'+empty['summary']['id']
                self.assertEqual(empty['summary']['link_count'],0)
                self.assertEqual(api.get(empty_url+'/download/Linkset.rdf').status_code,404)
                self.assertEqual(api.get(empty_url+'/download/linkset.report.json').status_code,200)
            with TestClient(create_app(folder)) as reopened:
                self.assertEqual(reopened.get(url).json(),report)
                self.assertEqual(reopened.delete(url).status_code,200)
                self.assertEqual(reopened.get(url).status_code,404)
                self.assertEqual(reopened.get('/api/files/'+first+'/original').content,a)
