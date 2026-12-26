"""容器 API。索引与业务文件分离，导出只允许读取已经登记、摘要匹配的原件。"""

import hashlib
import json
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from ..fields.service import sha
from ..linking.rules import ID, Strict
from . import delivery, icdd
from .graphs import combined, file_path
from .registry import Registry, read


class New(Strict):
    container_id: ID


class Add(New):
    file_id: str


@contextmanager
def errors():
    try:
        yield
    except ValueError as exc:
        raise HTTPException(422, str(exc)[:300]) from exc
    except OSError as exc:
        raise HTTPException(
            409, "Files changed or disk is full. Refresh the container and retry."
        ) from exc


def write_package(path, reg, data):
    # 大型有限元结果以文件流加入 ZIP，内存中只合并索引、链接和场描述。
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=4) as z:
        z.write(reg.folder(data["id"]) / "Index.rdf", "Index.rdf")
        z.writestr("manifest.json", json.dumps(data, ensure_ascii=False, indent=2))
        for v in data["versions"]:
            p = reg.source(v)
            if not p or sha(p) != v["sha256"]:
                raise HTTPException(
                    409, "Restore the exact original before exporting: " + v["name"]
                )
            z.write(p, file_path(v))
        for r, folder in reg.folders(data):
            for name in [
                "Linkset.rdf",
                "linkset.report.json",
                "linkset.explicit.json",
                "mesh.mapping.json",
                "ResultFieldMetadata.ttl",
                "ResultFieldOntology.ttl",
                "fields.report.json",
            ]:
                p = folder / name
                if (
                    not p.exists()
                    and r["migrated"]
                    and name in ("mesh.mapping.json", "linkset.explicit.json")
                ):
                    p = reg.store / ".linksets" / r["run"] / name
                if p.is_file():
                    z.write(p, r["path"] + name)
                elif name == "Linkset.rdf" or (
                    name == "ResultFieldMetadata.ttl" and r["kind"] == "fields"
                ):
                    raise HTTPException(
                        409, "Missing saved graph. Reload the container."
                    )


def register(app, store, locate, save):
    reg = Registry(store)
    app.state.registry = reg

    @app.get("/api/containers")
    def list_containers():
        return reg.names()

    @app.post("/api/containers")
    def create(q: New):
        with errors():
            return reg.create(q.container_id)

    @app.get("/api/containers/view")
    def view(container_id: ID):
        with errors():
            return reg.snapshot(container_id)

    @app.post("/api/containers/add")
    def add(q: Add):
        with errors():
            locate(q.file_id)
            reg.add(q.container_id, q.file_id)
            return reg.snapshot(q.container_id)

    @app.get("/api/containers/index")
    def index(container_id: ID):
        from fastapi import Response

        with errors(), reg.lock:
            reg.snapshot(container_id)
            return Response(
                (reg.folder(container_id) / "Index.rdf").read_bytes(),
                media_type="application/rdf+xml",
                headers={"Content-Disposition": 'attachment; filename="Index.rdf"'},
            )

    @app.get("/api/containers/archive")
    def archive(container_id: ID):
        with errors(), reg.lock:
            data = reg.snapshot(container_id)
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp:
                path = Path(temp.name)
            try:
                write_package(path, reg, data)
                return FileResponse(
                    path,
                    filename="Hy_tunnel-" + reg.folder(container_id).name[:10] + ".zip",
                    media_type="application/zip",
                    background=BackgroundTask(path.unlink, missing_ok=True),
                )
            except Exception:
                path.unlink(missing_ok=True)
                raise

    @app.get("/api/containers/icdd/preview")
    def icdd_preview(container_id: ID):
        with errors(), reg.lock:
            return delivery.prepare(reg, container_id).preview()

    @app.post("/api/containers/icdd")
    def deliver(q: delivery.Request):
        with errors():
            with reg.lock:
                plan = delivery.prepare(reg, q.container_id)
            with tempfile.NamedTemporaryFile(suffix=".icdd", delete=False) as tmp:
                target = Path(tmp.name)
            try:
                name = icdd.pack(target, plan, q)
                return FileResponse(
                    target,
                    filename=name,
                    media_type="application/octet-stream",
                    background=BackgroundTask(target.unlink, missing_ok=True),
                )
            except BaseException:
                target.unlink(missing_ok=True)
                raise

    @app.post("/api/containers/graph")
    def graph(q: New):
        with errors(), reg.lock:
            data = reg.snapshot(q.container_id)
            # 图谱预览是快照，不作为新业务文档登记，避免重复打开导致自引用。
            stamp = hashlib.sha256(
                json.dumps(data, sort_keys=True).encode()
            ).hexdigest()
            for p in store.glob("*/meta.json"):
                if len(p.parent.name) == 32:
                    meta = read(p)
                    if meta.get("container_snapshot") == stamp:
                        return dict(meta, id=p.parent.name, sample=False)
            raw = combined(data, reg.folders(data))
            runs = [r["run"] for r in data["linksets"] if r["kind"] != "fields"]
            return save(
                uuid.uuid4().hex,
                q.container_id + " · Combined " + stamp[:7] + ".ttl",
                raw,
                rdf_meta={"container_snapshot": stamp, "container_runs": runs},
            )

    return reg
