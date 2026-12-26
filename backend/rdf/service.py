"""本地 RDF 导入、IFC4X4 转换、图谱查询。所有客户端文件引用都为工作区 ID。"""
from contextlib import contextmanager, ExitStack,closing
import json
import re
import sqlite3
import uuid
from pathlib import Path
from threading import Semaphore
from typing import Literal,Annotated
from fastapi import APIRouter,HTTPException,Response
from pydantic import BaseModel,ConfigDict,Field
from ..linking.rules import ID
from ..containers import DEFAULT
from . import convert,query,index

SERIAL=Semaphore(1)
Key=Annotated[str,Field(pattern='^[0-9a-f]{32}$')]


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)


class Source(Strict):
    container_id: ID=DEFAULT
    file_id: Key


class Graph(Strict):
    files:list[Key]=Field(min_length=1,max_length=12)


class Search(Graph):
    query:str=Field(default='',max_length=250)
    offset:int=Field(default=0,ge=0,le=2500000)


class View(Graph):
    focus:Key|None=None
    direction:Literal['in','out','both']='both'
    predicate:str=Field(default='',max_length=200)
    offset:int=Field(default=0,ge=0,le=2500000)
    limit:int=Field(default=12,ge=1,le=50)


@contextmanager
def errors():
    try:
        yield
    except ValueError as exc:
        raise HTTPException(422,str(exc)[:720]) from exc
    except (sqlite3.Error,OSError) as exc:
        raise HTTPException(409,'Could not access the graph or engine files. Check the workspace and retry.') from exc


def register(app,store,locate,files,save):
    router=APIRouter(prefix='/api/rdf')

    @contextmanager
    def open_graphs(request):
        with errors(),ExitStack() as stack:
            dbs=[]
            for key in dict.fromkeys(request.files):
                folder=locate(key)
                meta=json.loads((folder/'meta.json').read_bytes())
                if meta['kind']!='rdf':
                    raise ValueError('Select RDF files only.')
                db=stack.enter_context(closing(sqlite3.connect((folder/'graph.sqlite').as_uri()+'?mode=ro',uri=True)))
                db.row_factory=sqlite3.Row
                dbs.append((db,dict(meta,id=key)))
            yield dbs

    def report(run):
        if not re.fullmatch('[a-f0-9]{32}',run):
            raise ValueError('Invalid linkset ID.')
        path=store/'.linksets'/run/'linkset.report.json'
        return json.loads(path.read_bytes()) if path.is_file() else None

    @router.get('/engine')
    def capabilities():
        try:
            convert.runtime()
            return dict(available=True,ontology=convert.IFC[:-1])
        except ValueError as exc:
            return dict(available=False,error=str(exc))

    @router.get('/schema')
    def bundle():
        with errors():
            return Response(convert.schema_bundle(),media_type='application/zip',
                            headers={'Content-Disposition':'attachment; filename="IFC4X4_ifcOWL_schema.zip"'})

    @router.post('/convert',status_code=201)
    def to_rdf(request:Source):
        with errors(),SERIAL:
            folder=locate(request.file_id)
            meta=json.loads((folder/'meta.json').read_bytes())
            if meta['format']!='IFC' or meta.get('schema') not in (None,'IFC4X4'):
                raise ValueError('Select an IFC4X4 model. Use IFC Conversion for IFC4.3 first.')
            raw=(folder/'original').read_bytes()
            ttl,details=convert.convert(raw)
            details.update(source_id=request.file_id,source_name=meta['name'],ttl_sha256=convert.digest(ttl))
            name=Path(meta['name']).stem+'.ttl'
            row=save(uuid.uuid4().hex,name,ttl,rdf_meta={'owl':details})
            app.state.registry.add(request.container_id,row['id'],source=request.file_id)
            return row

    @router.post('/linksets/{run}')
    def load_links(run:str):
        # 生成图谱副本，与原结果分开保存。重复打开不会重复导入未改变的文件。
        with errors(),SERIAL:
            snapshot=report(run)
            if not snapshot or not snapshot['links']:
                raise ValueError('This linkset has no RDF result.')
            existing=files()
            output=[]
            for name in ['Linkset.rdf','Index.rdf']:
                prev=next((f for f in existing if f.get('run')==run and f.get('part')==name),None)
                if prev:
                    output.append(prev)
                else:
                    raw=(store/'.linksets'/run/name).read_bytes()
                    title=snapshot['summary']['linkset_id']+' · '+name
                    output.append(save(uuid.uuid4().hex,title,raw,rdf_meta={'run':run,'part':name}))
            return output

    @router.post('/search')
    def search(request:Search):
        with open_graphs(request) as sources:
            return query.search(sources,request.query)

    @router.post('/view')
    def view(request:View):
        with open_graphs(request) as sources:
            key=request.focus
            if not key:
                key=json.loads((locate(request.files[0])/'preview.json').read_bytes())['focus']
            return query.view(sources,key,request.direction,request.predicate,request.offset,request.limit)

    @router.post('/links')
    def links(request:Search):
        with open_graphs(request) as sources:
            reports={}
            for _,doc in sources:
                group=doc.get('run') or doc.get('container_snapshot')
                if not group or group in reports:
                    continue
                reports[group]={}
                for run in doc.get('container_runs',[group]):
                    data=report(run)
                    if doc.get('container_snapshot') and data:
                        migrated=app.state.registry.folder(data['summary']['container_id'])/'migrated'/run/'linkset.report.json'
                        if migrated.is_file():
                            data=json.loads(migrated.read_bytes())
                    if not data:
                        continue
                    desc=data['config']['linkset']
                    def enrich(item,side):
                        d=data['documents'][desc[side+'_document']]
                        return dict(item,ifc=d['file_id'],sha=d['sha256'])
                    reports[group].update({r['iri']:dict(id=r['id'],source=enrich(r['source'],'from'),target=enrich(r['target'],'to')) for r in data['links']})
            return query.links(sources,reports,request.query,request.offset,5)

    app.include_router(router)
