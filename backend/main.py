"""FastAPI layer. Start from the project root via python run.py."""
import json
import mimetypes
import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from threading import Semaphore
from fastapi import FastAPI, UploadFile, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .containers import service as containers
from .containers import DEFAULT
from .linking.rules import ID
from .fields import reader, service as fields
from .documents import import_document
from .conversion import service
from .linking import service as linking
from .rdf import service as rdf
from .mesh import service as mesh
from .conversion.configuration import describe

# Windows 注册表可能把模块脚本识别为纯文本，浏览器会拒绝加载。
mimetypes.add_type('text/javascript', '.js')
mimetypes.add_type('text/css', '.css')
mimetypes.add_type('application/wasm', '.wasm')

BASE=Path(__file__).resolve().parents[1]
MAX_BYTES=60*1024*1024
VALID=re.compile(r'[a-f0-9]{32}$')
LIMIT=Semaphore(2)

def create_app(root=None):
    store=Path(root or os.environ.get('HY_TUNNEL_DATA') or BASE/'workspace').resolve()
    store.mkdir(parents=True,exist_ok=True)
    app=FastAPI(title='Hy_tunnel | Model workspace',version='0.8.0',docs_url=None,redoc_url=None)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1','testserver'])

    @app.middleware('http')
    async def local_only(req: Request,call_next):
        if req.method not in ('GET','HEAD'):
            if req.headers.get('origin') not in (None, str(req.base_url).rstrip('/')):
                return JSONResponse({'detail':'Use the local application.'},403)
            cap=reader.MAX_RESULT if req.url.path=='/api/files' else MAX_BYTES
            if int(req.headers.get('content-length','0'))>cap+128*1024:
                return JSONResponse({'detail':f'The request exceeds {cap//1024**2} MiB.'},413)
        result=await call_next(req)
        result.headers['X-Content-Type-Options']='nosniff'
        result.headers['Cache-Control']='no-store'
        result.headers['Content-Security-Policy']="default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'"
        return result

    def save(key,name,raw,conversion=None,rdf_meta=None):
        # 落盘目录只用内部 ID。解析异常时清理临时目录，原有文件和列表不受影响。
        temp=Path(tempfile.mkdtemp(dir=store,prefix='.pending-'))
        try:
            with LIMIT:
                meta=import_document(name,raw,temp,conversion,rdf_meta)
            temp.rename(store/key)
            if meta.get('kind')=='mesh':
                meta['sha256']=fields.revision(store/key/'original')
            return dict(meta,id=key,sample=False)
        finally:
            shutil.rmtree(temp,ignore_errors=True)


    def locate(key):
        if not VALID.fullmatch(key) or not (store/key/'meta.json').is_file():
            raise HTTPException(404,'File not found.')
        return store/key

    registry=containers.register(app,store,locate,save)

    @app.get('/api/branding/logo')
    @app.get('/favicon.ico')
    def logo():
        # The optional application icon is served separately from the frontend bundle.
        for filename,mime in [('logo.svg','image/svg+xml'),('logo.png','image/png'),('logo.jpg','image/jpeg')]:
            path=BASE/'branding'/filename
            if path.is_file():
                return FileResponse(path,media_type=mime)
        raise HTTPException(404,'No application icon is configured.')

    @app.get('/api/files')
    def files():
        def metadata(f):
            meta=describe(f)
            if meta.get('kind')=='mesh':
                meta['sha256']=fields.revision(f/'original')
            return meta
        return [dict(metadata(f),id=f.name,sample=False)
                for f in sorted((d for d in store.iterdir() if VALID.fullmatch(d.name) and (d/'meta.json').exists()),
                               key=lambda d: -d.stat().st_mtime_ns)]

    @app.post('/api/files',status_code=201)
    def upload(file:UploadFile,container_id: ID=DEFAULT,previous: str|None=None):
        def record(row):
            # 只在文件成功落盘、通过预览检查后登记。失败时撤回本次临时副本。
            try:
                v=registry.add(container_id,row['id'],parent=previous)
                return dict(row,document_iri=v['iri'],document_id=v['document_id'],version=v['version'])
            except Exception:
                shutil.rmtree(store/row['id'],ignore_errors=True)
                raise
        name=Path((file.filename or '').replace('\\','/')).name.strip()
        if Path(name).suffix.lower() in ('.csv','.tsv') and reader.detect(file.file):
            try:
                with LIMIT:
                    row=reader.import_result(store,name,file.file)
                return record(row)
            except (ValueError,OSError) as e:
                raise HTTPException(422,str(e)[:240]) from e
        raw=file.file.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:
            raise HTTPException(413,'The file exceeds 60 MiB.')
        try:
            return record(save(uuid.uuid4().hex,name,raw))
        except ValueError as e:
            raise HTTPException(422,str(e)[:200] or 'Invalid document.') from e
        except OSError as e:
            raise HTTPException(422,'Unable to read or save this file.') from e
        except Exception as e:
            raise HTTPException(422,'Invalid, encrypted or unsupported document.') from e

    @app.get('/api/files/{key}/preview')
    def get_preview(key:str):
        return FileResponse(locate(key)/'preview.json',media_type='application/json')

    @app.get('/api/files/{key}/geometry')
    def geometry(key:str):
        path=locate(key)/'positions.bin'
        if not path.exists():
            raise HTTPException(404,'No geometry available.')
        return FileResponse(path,media_type='application/octet-stream')

    @app.get('/api/files/{key}/original')
    def download(key:str):
        loc=locate(key)
        meta=json.loads((loc/'meta.json').read_text('utf8'))
        return FileResponse(loc/'original',filename=meta['name'],media_type='application/octet-stream')

    @app.delete('/api/files/{key}')
    def remove(key:str):
        loc=locate(key)
        conversion=describe(loc).get('conversion')
        fields.invalidate(store,key)
        shutil.rmtree(loc)
        if conversion and re.fullmatch('[a-f0-9]{32}',conversion):
            shutil.rmtree(store/'.conversions'/conversion,ignore_errors=True)
        registry.sync()
        return {'removed':key}

    service.register(app,store,locate,save)
    linking.register(app,store,locate,files)
    mesh.register(app,store,locate,save)
    rdf.register(app,store,locate,files,save)
    fields.register(app,store,locate,files,save)

    # 只公开 Vite 构建目录，源码、npm 依赖和工作区原件不作为静态文件暴露。
    public = BASE / 'frontend' / 'dist'
    if not (public / 'index.html').is_file():
        raise RuntimeError("Missing frontend/dist. Run npm ci and npm run build in frontend.")
    app.mount('/', StaticFiles(directory=public, html=True))
    return app
