"""局部工作区接口。规则来源、文件解析、匹配和输出相互独立。"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
from threading import Semaphore
import uuid
from datetime import datetime,timezone
from zipfile import ZipFile,ZIP_DEFLATED
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .rules import Strict, contract_schema, parse_rules
from .ifc import Model
from .matcher import match
from .export import write_graphs, explicit

LIMIT=Semaphore(1)
OUTPUTS={'linked.inp':'application/octet-stream','mesh.mapping.json':'application/json','Index.rdf':'application/rdf+xml','Linkset.rdf':'application/rdf+xml',
         'linkset.explicit.json':'application/json','linkset.report.json':'application/json',
         'linkset.results.zip':'application/zip'}


class Inspect(Strict):
    rules_file: str


class Generate(Inspect):
    from_file: str
    to_file: str
    rules_sha256: str | None = None


def read(path):
    return json.loads(path.read_bytes())


def write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf-8')


def sides(plan):
    return [('from',plan.linkset.from_document),('to',plan.linkset.to_document)]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def reference(options,doc):
    """摘要优先。重名、同一文件多个副本时，留给用户明确选择。"""
    if doc.sha256:
        matches=[f for f in options if f['sha256']==doc.sha256.lower()]
        exact=[f for f in matches if f['name']==doc.filename]
        if exact:
            matches=exact
    else:
        matches=[f for f in options if f['name']==doc.filename]
    return matches[0]['id'] if len(matches)==1 else ''


def register(app,store,locate,files):
    router=APIRouter(prefix='/api/linksets')
    base=store/'.linksets'
    base.mkdir(exist_ok=True)

    def file(key,kind):
        folder=locate(key)
        meta=read(folder/'meta.json')
        if meta['format']!=kind:
            raise ValueError('Select a workspace '+kind+' file.')
        return meta,folder/'original'

    def load_plan(key):
        meta,path=file(key,'JSON')
        raw=path.read_bytes()
        return parse_rules(raw),dict(id=key,filename=meta['name'],sha256=digest(raw))

    def saved(key):
        if not re.fullmatch('[0-9a-f]{32}',key) or not (base/key/'summary.json').is_file():
            raise HTTPException(404,'Saved linkset not found.')
        return base/key

    @router.get('/schema')
    def contract():
        return contract_schema()

    @router.post('/inspect')
    def inspect(payload: Inspect):
        try:
            plan,origin=load_plan(payload.rules_file)
            options=[]
            for entry in files():
                if entry['format']!='IFC':
                    continue
                _,path=file(entry['id'],'IFC')
                with path.open('rb') as stream:
                    sha=hashlib.file_digest(stream,'sha256').hexdigest()
                options.append(dict(id=entry['id'],name=entry['name'],schema=entry.get('schema'),sha256=sha))
            selected={side:reference(options,plan.documents[alias]) for side,alias in sides(plan)}
            return dict(plan=plan.model_dump(exclude_none=True),origin=origin,files=options,selected=selected)
        except ValueError as e:
            raise HTTPException(422,str(e)[:720]) from e
        except OSError as e:
            raise HTTPException(409,'The workspace changed. Reload the files.') from e

    @router.post('',status_code=201)
    def generate(payload: Generate):
        try:
            if payload.from_file==payload.to_file:
                raise ValueError('Choose two different IFC files.')
            # 再读原始字节检查版本。即便直接调用 API，也不能绕过预检或提供服务器路径。
            plan,origin=load_plan(payload.rules_file)
            if payload.rules_sha256 is not None and payload.rules_sha256!=origin['sha256']:
                raise ValueError('The rules file changed after inspection. Reopen Rules & files.')
            docs,models={},[]
            with LIMIT:
                for side,alias in sides(plan):
                    key=getattr(payload,side+'_file')
                    meta,path=file(key,'IFC')
                    raw=path.read_bytes()
                    sha=digest(raw)
                    spec=plan.documents[alias]
                    if spec.sha256 and sha!=spec.sha256.lower():
                        raise ValueError(f'{alias} — SHA-256 mismatch. Select the exact IFC revision in your rules.')
                    if not spec.sha256 and meta['name']!=spec.filename:
                        raise ValueError(f'{alias} — the file name differs from the rules and there is no SHA-256.')
                    requests=[(r.id,getattr(r,side+'_filter'),r.match_by) for r in plan.rules]
                    model=Model(raw,requests,alias)
                    models.append(model)
                    docs[alias]=dict(filename=meta['name'],file_id=key,sha256=sha,schema=model.schema)
                result=match(plan.rules,*models)
                run=uuid.uuid4().hex
                summary=dict(id=run,created=datetime.now(timezone.utc).isoformat(),container_id=plan.container_id,
                             linkset_id=plan.linkset.id,**result.pop('summary'))
                folder=Path(tempfile.mkdtemp(dir=base,prefix='.building-'))
                try:
                    links=result['links']
                    iris={}
                    if links:
                        iris=write_graphs(folder,plan,docs,links)
                        write(folder/'linkset.explicit.json',explicit(plan,docs,links))
                    report=dict(summary=summary,origin=origin,config=plan.model_dump(exclude_none=True),
                                documents=docs,resources=iris,**result)
                    write(folder/'linkset.report.json',report)
                    with ZipFile(folder/'linkset.results.zip','w',compression=ZIP_DEFLATED) as archive:
                        for name in OUTPUTS:
                            if not name.endswith('.zip') and (folder/name).is_file():
                                archive.write(folder/name,name)
                    write(folder/'summary.json',summary)
                    folder.rename(base/run)
                    app.state.registry.sync()
                finally:
                    shutil.rmtree(folder,ignore_errors=True)
            return report
        except (ValueError,OverflowError) as e:
            raise HTTPException(422,str(e)[:720]) from e
        except OSError as e:
            raise HTTPException(409,'Could not read or save files. Check the workspace and retry.') from e

    @router.get('')
    def history():
        entries=[read(p/'summary.json') for p in base.iterdir()
                 if re.fullmatch('[0-9a-f]{32}',p.name) and (p/'summary.json').exists()]
        return sorted(entries,key=lambda item:item['created'],reverse=True)

    @router.get('/{key}')
    def get_report(key:str):
        return FileResponse(saved(key)/'linkset.report.json',media_type='application/json')

    @router.get('/{key}/download/{artifact}')
    def download(key:str,artifact:str):
        folder=saved(key)
        if artifact not in OUTPUTS or not (folder/artifact).is_file():
            raise HTTPException(404,'No such result for this run.')
        filename=read(folder/'linkset.report.json')['documents']['solver_model']['filename'] if artifact=='linked.inp' else artifact
        return FileResponse(folder/artifact,media_type=OUTPUTS[artifact],filename=filename)

    @router.delete('/{key}')
    def remove(key:str):
        shutil.rmtree(saved(key))
        app.state.registry.sync()
        return {'removed':key}

    app.include_router(router)
