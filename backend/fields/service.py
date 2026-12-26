"""结果检查、发布、场读取和单元取样。通过本地索引复用同一组查询。"""

import csv, hashlib, json, sqlite3, shutil, tempfile, uuid
from pathlib import Path
from functools import lru_cache
from threading import RLock
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from typing import Literal
import numpy as np
from pydantic import Field
from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from ..linking.service import read, write, digest
from ..containers import DEFAULT
from ..linking.rules import ID, Strict
from ..mesh.service import Key
from . import graph, catalog

LOCK = RLock()


class Input(Strict):
    mesh: Key
    frames: Key
    results: list[Key] = Field(min_length=1, max_length=12)
    container_id: ID = DEFAULT
    instance_map: dict[str, str] = Field(default_factory=dict, max_length=2000)


class Save(Input):
    ticket: str = Field(pattern="^[a-f0-9]{64}$")
    acknowledged: bool = False


class Query(Strict):
    mesh: Key
    field: int = Field(ge=0)
    component: str = Field(min_length=1, max_length=64)
    reduction: Literal["max", "min", "mean"] = "max"
    ip: int | None = Field(default=None, ge=1)
    sp: int | None = Field(default=None, ge=0)


class Probe(Query):
    indices: list[int] = Field(min_length=1, max_length=128)
    offset: int = Field(ge=0, default=0)


def sha(path):
    with path.open("rb") as s:
        return hashlib.file_digest(s, "sha256").hexdigest()


# 工作区原件由文件 ID 隔离且只读。切换帧时复用未改变文件的摘要。
@lru_cache(maxsize=256)
def cached_sha(path, identity):
    return sha(path)


def revision(path):
    stat = path.stat()
    return cached_sha(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))


def hash_obj(data):
    return digest(
        json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
    )


@contextmanager
def guard():
    try:
        with LOCK:
            yield
    except (ValueError, csv.Error) as e:
        raise HTTPException(422, str(e)[:480]) from e
    except (OSError, sqlite3.Error) as e:
        raise HTTPException(
            409, "Result index or source unavailable. Check the files and relink."
        ) from e


def invalidate(store, key):
    # 删除原件时同步清理本地数值缓存，独立导出的 RDF 文件仍可保留。
    with LOCK:
        for p in (store / ".fields").glob("*/summary.json"):
            if key in read(p)["files"]:
                shutil.rmtree(p.parent)


def register(app, store, locate, files, save):
    router = APIRouter(prefix="/api/fields")
    base = store / ".fields"
    base.mkdir(exist_ok=True)

    def prepare(q, folder):
        ids = [q.mesh, q.frames, *q.results]
        if len(set(ids)) != len(ids):
            raise ValueError("Choose different source files for the mesh, frame table and results.")
        documents = {}
        sources = []
        fingerprints = set()
        for i, key in enumerate(ids):
            src = locate(key)
            info = read(src / "meta.json")
            if info["format"] not in (("INP",) if i == 0 else ("CSV", "TSV")):
                raise ValueError("Choose an INP and frame / result CSV files.")
            path = src / "original"
            rev = sha(path)
            if rev in fingerprints:
                raise ValueError("Duplicate files. Choose each table once.")
            fingerprints.add(rev)
            alias = "solver_model" if i == 0 else "frames" if i == 1 else "result_" + rev[:16]
            documents[alias] = dict(
                file_id=key, filename=info["name"], filetype=info["format"].lower(), sha256=rev
            )
            if i > 1:
                sources.append((info["name"], path))
        if len({d["filename"].casefold() for d in documents.values()}) != len(ids):
            raise ValueError(
                "Use distinct document names for portable links. Rename duplicate source files before upload."
            )
        frames = catalog.read_frames(
            locate(q.frames) / "original", documents["solver_model"]["sha256"]
        )
        preview = locate(q.mesh) / "preview.json"
        mesh = read(preview)
        with closing(sqlite3.connect(folder / "results.sqlite")) as db:
            report = catalog.build(db, mesh, frames, sources, q.instance_map)
        for t, alias in zip(report["tables"], list(documents)[2:]):
            t["alias"] = alias
        rev = hash_obj([q.container_id, sorted(fingerprints), report["bindings"]])
        report.update(
            documents=documents,
            revision=rev,
            container_id=q.container_id,
            mesh=q.mesh,
            preview_sha256=sha(preview),
        )
        report["ticket"] = hash_obj([report, q.instance_map])
        return report

    @router.post("/check")
    def check(q: Input):
        with guard(), tempfile.TemporaryDirectory(dir=base) as tmp:
            return prepare(q, Path(tmp))

    @router.post("/generate", status_code=201)
    def generate(q: Save):
        with guard():
            folder = Path(tempfile.mkdtemp(dir=base, prefix=".new-"))
            try:
                r = prepare(q, folder)
                if r["ticket"] != q.ticket:
                    raise ValueError(
                        "The source revision or options changed. Run Check fields again."
                    )
                if r["warnings"] and not q.acknowledged:
                    raise ValueError("Review and acknowledge the warnings first.")
                run = uuid.uuid4().hex
                created = datetime.now(timezone.utc).isoformat()
                r.update(id=run, created=created, acknowledged=q.acknowledged)
                graph.export(folder, r)
                summary = dict(
                    id=run,
                    created=created,
                    container_id=q.container_id,
                    mesh=q.mesh,
                    mesh_sha256=r["documents"]["solver_model"]["sha256"],
                    name=r["documents"]["solver_model"]["filename"],
                    files=[q.mesh, q.frames, *q.results],
                    links=len(q.results),
                    warnings=len(r["warnings"]),
                    verified=r["hash_verified"],
                    frames=len({x["frame"] for x in r["fields"]}),
                    codes=list(dict.fromkeys(x["code"] for x in r["fields"])),
                )
                write(folder / "summary.json", summary)
                folder.rename(base / run)
                app.state.registry.sync()
                return r
            finally:
                shutil.rmtree(folder, ignore_errors=True)

    def saved(run):
        folder = base / run
        if not (folder / graph.REPORT).is_file():
            raise HTTPException(404, "Field collection unavailable. Recheck the original files.")
        return folder

    @router.get("")
    def history():
        with guard():
            def item(p):
                data=read(p)
                if 'mesh_sha256' not in data:
                    data['mesh_sha256']=read(p.parent/graph.REPORT)['documents']['solver_model']['sha256']
                return data
            return sorted(
                (item(p) for p in base.glob("*/summary.json") if not p.parent.name.startswith(".")),
                key=lambda x: x["created"],
                reverse=True,
            )

    @router.get("/{run}")
    def report(run: Key):
        with guard():
            return read(saved(run) / graph.REPORT)

    @router.delete("/{run}")
    def remove(run: Key):
        with guard():
            shutil.rmtree(saved(run))
            app.state.registry.sync()
            return {"removed": run}

    @router.get("/{run}/download")
    def download(run: Key):
        return FileResponse(
            saved(run) / graph.ARCHIVE, filename=graph.ARCHIVE, media_type="application/zip"
        )

    @router.post("/{run}/graph")
    def open_graph(run: Key):
        with guard():
            folder = saved(run)
            entries = files()
            result = []
            info = read(folder / graph.REPORT)
            for part in graph.GRAPHS:
                existing = next(
                    (v for v in entries if v.get("field_run") == run and v.get("part") == part),
                    None,
                )
                result.append(
                    existing
                    or save(
                        uuid.uuid4().hex,
                        info["container_id"] + " · " + part,
                        (folder / part).read_bytes(),
                        rdf_meta=dict(field_run=run, part=part, field_focus=info["graph"]["focus"]),
                    )
                )
            return result

    @contextmanager
    def select(run, q):
        folder = saved(run)
        r = read(folder / graph.REPORT)
        if (q.field >= len(r["fields"]) or
            revision(locate(q.mesh) / "original") != r["documents"]["solver_model"]["sha256"]):
            raise ValueError("Select a field on its linked mesh.")
        # 序号绑定到此版本的预览。摘要变化必须重新核验，防止缓存指向旧网格。
        for d in r["documents"].values():
            if revision(locate(d["file_id"]) / "original") != d["sha256"]:
                raise ValueError("A source file changed. Rebuild the field links.")
        if revision(locate(q.mesh) / "preview.json") != r["preview_sha256"]:
            raise ValueError("Mesh ordering changed. Rebuild the field links.")
        field = r["fields"][q.field]
        i = field["table"]
        t = r["tables"][i]
        if q.component not in field["columns"]:
            raise ValueError("Unavailable component for this frame.")
        names = ["v" + str(t["columns"].index(c)) for c in field["columns"]]
        col = names[field["columns"].index(q.component)]
        cond = " FROM r" + str(i) + " WHERE f=?"
        args = [next(n for n, f in enumerate(r["frames"]) if f["frame_id"] == field["frame"])]
        for pos in ["ip", "sp"]:
            n = getattr(q, pos)
            if n is not None:
                if n not in field[pos]:
                    raise ValueError("Point unavailable for this frame.")
                cond += " AND " + pos + "=?"
                args.append(n)
        with closing(
            sqlite3.connect((folder / "results.sqlite").as_uri() + "?mode=ro", uri=True)
        ) as db:
            yield db, field, names, col, cond, args

    @router.post("/{run}/values")
    def values(run: Key, q: Query):
        with guard(), select(run, q) as (db, field, names, col, cond, args):
            agg = {"min": "min", "max": "max", "mean": "avg"}[q.reduction]
            sql = f"SELECT idx,{agg}({col})" + cond + " GROUP BY idx"
            # 仅传输选定帧 / 分量的一个标量数组。NaN 是显示缺测的哨兵，不替代源值。
            data = np.full(field["size"], np.nan, dtype="<f8")
            for idx, val in db.execute(sql, args):
                if val is not None:
                    data[idx] = val
            return Response(data.tobytes(), media_type="application/octet-stream")

    @router.post("/{run}/probe")
    def probe(run: Key, q: Probe):
        with guard(), select(run, q) as (db, field, names, col, cond, args):
            if any(idx < 0 or idx >= field["size"] for idx in q.indices):
                raise ValueError("Outside the mesh.")
            sql = (
                "SELECT idx,ip,sp,line,"
                + ",".join(names)
                + cond
                + " AND idx IN ("
                + ",".join("?" for _ in q.indices)
                + ") ORDER BY idx,ip,sp LIMIT 101 OFFSET ?"
            )
            data = db.execute(sql, [*args, *q.indices, q.offset]).fetchall()
            return dict(columns=field["columns"], rows=data[:100], more=len(data) > 100)

    app.include_router(router)
