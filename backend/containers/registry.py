"""每个容器一份独立、可持久化的文档版本表，Index.rdf 由该表生成。"""

import json, re, hashlib
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from datetime import datetime, timezone
from pydantic import TypeAdapter
from ..linking.rules import ID
from ..linking.export import document_iri, iri, write_graphs
from ..fields import graph as fields_graph
from ..fields.service import revision
from .graphs import index_graph
from . import DEFAULT

KEY = re.compile(r"[0-9a-f]{32}\Z")
VALIDATE = TypeAdapter(ID).validate_python


def read(file):
    return json.loads(file.read_bytes())


def atomic(path, raw):
    stage = path.with_name("." + path.name + ".tmp")
    stage.write_bytes(raw)
    stage.replace(path)


class Registry:
    def __init__(self, store):
        self.store = store
        self.base = store / ".containers"
        self.base.mkdir(exist_ok=True)
        self.lock = RLock()
        self.create(DEFAULT)
        self.sync()

    def folder(self, cid):
        # 不信任容器名及文件名，磁盘目录使用固定长度散列。
        return self.base / hashlib.sha256(VALIDATE(cid).encode()).hexdigest()

    def create(self, cid):
        with self.lock:
            folder = self.folder(cid)
            folder.mkdir(exist_ok=True)
            if not (folder / "registry.json").exists():
                self.persist(
                    dict(id=cid, index=iri("index", cid), versions=[], linksets=[])
                )
            return self.load(cid)

    def load(self, cid):
        path = self.folder(cid) / "registry.json"
        if not path.exists():
            raise ValueError("Unknown container. Create it first.")
        return read(path)

    def names(self):
        with self.lock:
            return sorted(read(p)["id"] for p in self.base.glob("*/registry.json"))

    def source(self, v):
        for key in v["copies"]:
            if KEY.fullmatch(key):
                p = self.store / key / "original"
                if p.is_file() and revision(p) == v["sha256"]:
                    return p
        return None

    def persist(self, data):
        for v in data["versions"]:
            v["available"] = self.source(v) is not None
        folder = self.folder(data["id"])
        raw = index_graph(data).serialize(format="xml", encoding="utf-8")
        atomic(
            folder / "registry.json",
            json.dumps(data, ensure_ascii=False, indent=2).encode(),
        )
        atomic(folder / "Index.rdf", raw)

    def descriptor(self, key):
        if not KEY.fullmatch(key):
            raise ValueError("Invalid file ID.")
        folder = self.store / key
        if not (folder / "meta.json").is_file():
            raise ValueError("This file is not in the workspace.")
        meta = read(folder / "meta.json")
        return dict(
            file_id=key,
            filename=meta["name"],
            filetype=meta["format"],
            sha256=revision(folder / "original"),
        )

    def _add(self, data, spec, parent=None, derived=None):
        sha = spec["sha256"].lower()
        name = spec["filename"]
        fmt = spec.get("filetype", Path(name).suffix[1:]).upper()
        key = spec.get("file_id", spec.get("id", ""))
        versions = data["versions"]
        v = next((x for x in versions if x["sha256"] == sha), None)
        prev = None
        if parent:
            prev = next((x for x in versions if x["iri"] == parent), None)
            if not prev or prev["format"] != fmt:
                raise ValueError("Choose a previous version of the same format.")
            if v and v["document_id"] != prev["document_id"]:
                raise ValueError(
                    "These bytes already belong to another document in this container."
                )
            if not v and any(x.get("previous") == parent for x in versions):
                raise ValueError(
                    "A newer revision exists. Refresh and select the latest version."
                )
        if not v:
            v = dict(
                iri=document_iri(data["id"], sha),
                sha256=sha,
                name=name,
                format=fmt,
                document_id=(
                    prev["document_id"] if prev else iri("logical", data["id"], sha)
                ),
                version=prev["version"] + 1 if prev else 1,
                previous=parent,
                created=datetime.now(timezone.utc).isoformat(),
                derived_from=[],
                copies=[],
                names=[],
            )
            versions.append(v)
        if name not in v["names"]:
            v["names"].append(name)
        if key and KEY.fullmatch(key) and key not in v["copies"]:
            v["copies"].append(key)
        if derived and derived != v["iri"] and derived not in v["derived_from"]:
            v["derived_from"].append(derived)
        return v

    def add(self, cid, key, parent=None, source=None):
        with self.lock:
            data = self.create(cid)
            derived = (
                self._add(data, self.descriptor(source))["iri"] if source else None
            )
            v = self._add(data, self.descriptor(key), parent, derived)
            self.persist(data)
            return v

    def run_folder(self, cid, r):
        if not KEY.fullmatch(r["run"]):
            raise ValueError("Invalid run ID.")
        if r["migrated"]:
            return self.folder(cid) / "migrated" / r["run"]
        return (
            self.store
            / (".fields" if r["kind"] == "fields" else ".linksets")
            / r["run"]
        )

    def register_run(self, data, folder, summary):
        cid = data["id"]
        is_field = folder.parent.name == ".fields"
        kind = "fields" if is_field else summary.get("kind", "ifc")
        report = read(
            folder / ("fields.report.json" if is_field else "linkset.report.json")
        )
        docs = report["documents"]
        origin = report.get("origin")
        if origin and origin.get("sha256"):
            self._add(data, origin)
        base = report.get("audit", {}).get("original")
        parent = self._add(data, base)["iri"] if base else None
        ids = {
            role: self._add(
                data, d, derived=parent if role == "solver_model" else None
            )["iri"]
            for role, d in docs.items()
        }
        refs = report["graph" if is_field else "resources"]
        old = refs.get("documents") != ids
        if old:
            # 旧版按角色计算 IRI。由原始配对快照重建副本，既不重算配对，也不替换旧报告。
            out = self.folder(cid) / "migrated" / folder.name
            out.mkdir(exist_ok=True, parents=True)
            if is_field:
                fields_graph.export(out, report)
                refs = report["graph"]
            else:
                plan = SimpleNamespace(
                    container_id=cid,
                    linkset=SimpleNamespace(**report["config"]["linkset"]),
                )
                refs = write_graphs(out, plan, docs, report["links"])
                report["resources"] = refs
                (out / "linkset.report.json").write_text(
                    json.dumps(report, ensure_ascii=False), encoding="utf8"
                )
        dataset = refs["linkset"]
        return dict(
            run=folder.name,
            iri=dataset,
            path="Linksets/" + dataset[9:] + "/",
            kind=kind,
            name=summary.get("linkset_id", "Result fields"),
            documents=ids,
            count=summary["links" if is_field else "link_count"],
            created=summary["created"],
            migrated=old,
        )

    def sync(self):
        # 每次成功发布或删除后更新，启动时也扫描，兼容旧工作区和中断的任务。
        with self.lock:
            jobs = {}
            for base in [".linksets", ".fields"]:
                for file in (self.store / base).glob("*/summary.json"):
                    if (
                        not KEY.fullmatch(file.parent.name)
                        or not (file.parent / "Linkset.rdf").is_file()
                    ):
                        continue
                    summary = read(file)
                    jobs.setdefault(summary["container_id"], []).append(
                        (file.parent, summary)
                    )
            for cid in sorted(set(self.names()) | set(jobs)):
                data = self.create(cid)
                cached = {r["run"]: r for r in data["linksets"]}
                unique = {}
                for folder, summary in sorted(
                    jobs.get(cid, []), key=lambda x: x[1]["created"]
                ):
                    r = cached.get(folder.name)
                    if not r or not (self.run_folder(cid, r) / "Linkset.rdf").exists():
                        r = self.register_run(data, folder, summary)
                    # 同一配对集重复执行时，保留任务历史，容器只列一次。
                    unique[r["iri"]] = r
                data["linksets"] = list(unique.values())
                self.persist(data)

    def snapshot(self, cid):
        with self.lock:
            data = self.load(cid)
            if any(
                v["available"] != (self.source(v) is not None) for v in data["versions"]
            ):
                self.persist(data)
            return data

    def folders(self, data):
        return [(r, self.run_folder(data["id"], r)) for r in data["linksets"]]
