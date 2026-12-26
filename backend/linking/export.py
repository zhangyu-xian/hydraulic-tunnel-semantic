"""导出独立的 Container 索引和 Linkset。仅引用原文档，不向两个 IFC 回写任何关系。"""
from __future__ import annotations
import json, hashlib
from uuid import uuid5, UUID
import xml.etree.ElementTree as ET

NS=UUID('24f235d4-54a8-4f64-848c-e4b1136748f1')
RDF='http://www.w3.org/1999/02/22-rdf-syntax-ns#'
OWL='http://www.w3.org/2002/07/owl#'
ISO='https://standards.iso.org/iso/21597/-1/ed-1/en/'
CT=ISO+'Container#'
LS=ISO+'Linkset#'

for prefix,ns in [('rdf',RDF),('owl',OWL),('ct',CT),('ls',LS)]:
    ET.register_namespace(prefix,ns)


def iri(*values):
    # 相同文档版本与端点的 IRI 保持稳定，避免重排规则后把另一对象错当作原对象。
    return uuid5(NS,json.dumps(values,ensure_ascii=False,separators=(',',':'))).urn


HY='urn:hy-tunnel:container:v1#'
RDFS='http://www.w3.org/2000/01/rdf-schema#'
ET.register_namespace('hy',HY)
ET.register_namespace('rdfs',RDFS)


def document_iri(container,sha256):
    # 文档版本不依赖上传顺序、文件名或任务中的角色别名。
    return iri('document',container,sha256.lower())


def obj(root,ns,kind,resource):
    return ET.SubElement(root,'{'+ns+'}'+kind,{'{'+RDF+'}about':resource})


def ref(node,ns,prop,resource):
    ET.SubElement(node,'{'+ns+'}'+prop,{'{'+RDF+'}resource':resource})


def literal(node,ns,prop,value):
    ET.SubElement(node,'{'+ns+'}'+prop).text=value


def write_graphs(folder,plan,documents,links):
    # ct:Linkset 登记文件，ls:DirectedBinaryLink 每个实例只表达一对有向端点。
    container=plan.container_id
    group=plan.linkset.id
    graph=ET.Element('{'+RDF+'}RDF')
    index_id=iri('index',container)
    index=obj(graph,OWL,'Ontology',index_id)
    ref(index,OWL,'imports',CT[:-1])
    ref(index,RDF,'type',CT+'ContainerDescription')
    literal(index,CT,'name',container)
    doc_ids={}
    for alias,doc in documents.items():
        key=document_iri(container,doc['sha256'])
        doc_ids[alias]=key
        ref(index,CT,'containsDocument',key)
        entry=obj(graph,CT,'InternalDocument',key)
        for field,value in [('name',doc['filename']),('filename',doc['filename']),('filetype',doc.get('filetype','ifc'))]:
            literal(entry,CT,field,value)
    a,b=doc_ids[plan.linkset.from_document],doc_ids[plan.linkset.to_document]
    # 同一组模型用不同规则产生不同配对时，两个链接集应能共存。
    pairs=sorted((p['source']['global_id'],p['target'].get('element_set') or p['target']['global_id']) for p in links)
    fingerprint=hashlib.sha256(json.dumps(pairs,ensure_ascii=False).encode()).hexdigest()
    dataset=iri('linkset',container,group,a,b,fingerprint)
    ref(index,CT,'containsLinkset',dataset)
    resource=obj(graph,CT,'Linkset',dataset)
    literal(resource,CT,'filename','Linkset.rdf')
    triples=ET.Element('{'+RDF+'}RDF')
    ontology=obj(triples,OWL,'Ontology',iri('ontology',dataset))
    ref(ontology,OWL,'imports',index_id)
    ref(ontology,OWL,'imports',LS[:-1])
    for pair in links:
        left=pair['source']['global_id']
        right=pair['target'].get('element_set') or pair['target']['global_id']
        pair['iri']=iri('link',dataset,left,right)
        link=obj(triples,LS,'DirectedBinaryLink',pair['iri'])
        ref(link,HY,'inLinkset',dataset)
        for prop,document,guid in [('hasFromLinkElement',a,left),('hasToLinkElement',b,right)]:
            field='ELSET' if documents[plan.linkset.to_document].get('filetype')=='inp' and prop=='hasToLinkElement' else 'GlobalId'
            end=iri('element',document,field,guid)
            identifier=iri('identifier',document,field,guid)
            ref(link,LS,prop,end)
            node=obj(triples,LS,'LinkElement',end)
            ref(node,LS,'hasDocument',document)
            item=pair['source' if prop=='hasFromLinkElement' else 'target']
            literal(node,RDFS,'label',item.get('name') or guid)
            ref(node,LS,'hasIdentifier',identifier)
            value=obj(triples,LS,'StringBasedIdentifier',identifier)
            literal(value,LS,'identifierField',field)
            literal(value,LS,'identifier',guid)
    for name,root in [('Index.rdf',graph),('Linkset.rdf',triples)]:
        ET.indent(root)
        ET.ElementTree(root).write(folder/name,encoding='utf-8',xml_declaration=True)
    return {'index':index_id,'documents':doc_ids,'linkset':dataset}


def explicit(plan,documents,links):
    rows=[]
    for link in links:
        left,right=link['source'],link['target']
        row=dict(id=link['id'],from_identifier=left['global_id'],to_identifier=right['global_id'])
        if left['name'] and left['name']==right['name']:
            row['expected_name']=left['name']
        rows.append(row)
    return dict(schema_version=plan.schema_version,mode='explicit',container_id=plan.container_id,
                documents={k:{f:v[f] for f in ('filename','sha256')} for k,v in documents.items()},
                linkset=plan.linkset.model_dump(),links=rows)
