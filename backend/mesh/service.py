"""INP 预检与保存。接口只接受工作区 ID，生成前重新读取并比对完整检查快照。"""

import json, uuid, tempfile, shutil
from pathlib import Path
from contextlib import contextmanager
from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Annotated, Literal
from zipfile import ZipFile, ZIP_DEFLATED
from fastapi import APIRouter, HTTPException
from pydantic import Field
from ..containers import DEFAULT
from ..linking.rules import Strict, ID
from ..linking.service import LIMIT, read, write, digest, OUTPUTS
from ..linking.export import write_graphs
from .deck import Deck
from .match import audit, label_groups

Key = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Selection(Strict):
    ifc_file: Key
    inp_file: Key
    mapping_file: Key | None = None
    container_id: ID = DEFAULT
    unit: Literal["mm", "cm", "m", "ft", "in"] = "mm"
    tolerance_mm: float = Field(default=75, ge=0, le=1e6)
    geometry: bool = True
    overrides: dict[str, str] = Field(default_factory=dict, max_length=25000)


class Generate(Selection):
    ticket: str = Field(pattern=r"^[a-f0-9]{64}$")
    allow_partial: bool = False


@contextmanager
def guard():
    try:
        with LIMIT:
            yield
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        OverflowError,
        AttributeError,
        RecursionError,
    ) as e:
        raise HTTPException(422, str(e)[:400] or "Invalid mesh or mapping.") from e
    except OSError as e:
        raise HTTPException(409, "The workspace changed. Check both files again.") from e


def register(app, store, locate, save):
    router = APIRouter(prefix="/api/mesh")
    base = store / ".linksets"

    def load(key, fmt):
        folder = locate(key)
        meta = read(folder / "meta.json")
        if meta["format"] != fmt:
            raise ValueError("Expected a workspace " + fmt + " document.")
        raw = (folder / "original").read_bytes()
        return raw, dict(
            filename=meta["name"],
            file_id=key,
            sha256=digest(raw),
            schema=meta.get("schema", fmt),
            filetype=fmt.lower(),
        )

    def inspect(q):
        raw, a = load(q.ifc_file, "IFC")
        inp, b = load(q.inp_file, "INP")
        deck = Deck(inp)
        mapping = None
        origin = None
        if q.mapping_file:
            data, origin = load(q.mapping_file, "JSON")
            mapping = json.loads(data)
            if (
                not isinstance(mapping, dict)
                or mapping.get("mapping_kind") != "ifc_finite_element_members"
                or mapping.get("schema_version") != "1.0"
            ):
                raise ValueError("Choose an IFC–mesh member mapping JSON or leave it blank.")
            docs = mapping["documents"]
            if docs["analysis_geometry"]["sha256"] != a["sha256"] or b["sha256"] not in (
                docs["solver_model"]["sha256"],
                mapping.get("provenance", {}).get("original_mesh_sha256"),
            ):
                raise ValueError(
                    "The mapping does not match this IFC or INP revision. Check without it or select the original files."
                )
        rows, chosen = audit(raw, deck, q, mapping)
        totals = Counter(r["status"] for r in rows)
        for k in ("existing", "create", "skipped", "review"):
            totals.setdefault(k, 0)
        # 文件、单位、容差和人工修改共同决定检查结果。修改选项需重新核验。
        config = q.model_dump(exclude={"ticket", "allow_partial"})
        stamp = digest(
            json.dumps([a, b, origin, config, rows], sort_keys=True, ensure_ascii=True).encode()
        )
        info = dict(
            ticket=stamp,
            rows=rows,
            counts=totals,
            source=a,
            original=b,
            options=config,
            mapping=origin,
            sets=[dict(name=n, count=len(ids)) for n, ids in deck.sets.items()]
            + [dict(name=i + "." + n, count=len(ids)) for (i, n), ids in deck.local.items()],
            node_count=len(deck.nodes),
            element_count=len(deck.cells),
        )
        return info, chosen, deck

    @router.post("/check")
    def check(q: Selection):
        with guard():
            return inspect(q)[0]

    @router.post("/generate", status_code=201)
    def generate(q: Generate):
        with guard():
            info, members, deck = inspect(q)
            if q.ticket != info["ticket"]:
                raise ValueError("Files or options changed. Run Check sets again.")
            if info["counts"]["review"] and not q.allow_partial:
                raise ValueError(
                    "Resolve pending members or explicitly choose to export checked members only."
                )
            if not members:
                raise ValueError("No verified members to link.")
            valid = [r for r in info["rows"] if r["step"] in members]
            additions = {r["elset"]: members[r["step"]] for r in valid if r["status"] == "create"}
            raw = deck.with_sets(additions)
            if len(raw) > 60 * 1024 * 1024:
                raise ValueError("Corrected INP exceeds 60 MiB. Split the mesh.")
            # 回读最终文件，防止集合定义被写到错误装配层级，原有集合和几何须保持不变。
            if additions:
                final = Deck(raw)
                if (
                    final.nodes != deck.nodes
                    or final.cells != deck.cells
                    or final.local != deck.local
                    or final.sets != {**deck.sets, **additions}
                ):
                    raise ValueError("Verification of the corrected deck failed.")
            else:
                final = deck
            if any(final.sets[r["elset"]] != members[r["step"]] for r in valid):
                raise ValueError("Membership verification failed.")
            b = info["original"].copy()
            a = info["source"]
            if additions:
                b.update(
                    filename=b["filename"][:-4][:175] + "_members.inp",
                    sha256=digest(raw),
                    file_id=uuid.uuid4().hex,
                )
            docs = {"analysis_geometry": a, "solver_model": b}
            links = []
            issues = []
            mappings = []
            pairs = []
            desc = dict(
                id="ifc-mesh",
                from_document="analysis_geometry",
                to_document="solver_model",
                link_type="DirectedBinaryLink",
                identifier_type="StringBasedIdentifier",
                from_identifier_field="GlobalId",
                to_identifier_field="ELSET",
            )
            for r in info["rows"]:
                source = {k: r[k] for k in ("name", "step", "global_id", "entity")}
                if r["status"] in ("skipped", "review"):
                    issues.append(
                        dict(
                            rule_id="Member",
                            source=[source],
                            target=[],
                            reason=r["reason"],
                            value=r["status"],
                        )
                    )
                    continue
                ident = "M-" + str(r["step"])
                name = r["elset"]
                groups = label_groups(members[r["step"]])
                target = dict(
                    name=name,
                    entity="ELSET",
                    element_set=name,
                    element_count=r["count"],
                    element_types=r["element_types"],
                    instances=[item["instance"] for item in groups if item["instance"]],
                )
                links.append(
                    dict(
                        id=ident,
                        source=source,
                        target=target,
                        rule_ids=["Member"],
                        values={"Member": r["method"]},
                    )
                )
                pairs.append(dict(id=ident, from_identifier=r["global_id"], to_identifier=name))
                fe = {k: v for k, v in target.items() if k not in ("name", "entity", "instances")}
                fe["parent_elsets"] = r.get("parent_sets", [])
                fe["parent_elset"] = fe["parent_elsets"][0] if len(fe["parent_elsets"]) == 1 else None
                if len(groups) == 1 and not groups[0]["instance"]:
                    fe.update(element_labels=groups[0]["element_labels"])
                else:
                    fe.update(members=groups)
                if len(fe["element_types"]) == 1:
                    fe["element_type"] = fe["element_types"][0]
                mappings.append(
                    dict(
                        mapping_id=ident,
                        category=r["object_type"] or r["entity"],
                        ifc=dict(
                            name=r["name"],
                            entity=r["entity"],
                            global_id=r["global_id"],
                            step_id=r["step"],
                        ),
                        finite_element=fe,
                        match_method=r["method"],
                        offset_mm=r.get("offset_mm"),
                    )
                )
            run = uuid.uuid4().hex
            summary = dict(
                id=run,
                created=datetime.now(timezone.utc).isoformat(),
                container_id=q.container_id,
                linkset_id="ifc-mesh",
                link_count=len(links),
                issue_count=len(issues),
                kind="mesh",
            )
            config = dict(
                schema_version="1.0",
                mode="mesh",
                container_id=q.container_id,
                linkset=desc,
                rules=[dict(id="Member", match_by="IFC GlobalId → ELSET")],
            )
            report = dict(
                summary=summary,
                config=config,
                documents=docs,
                links=links,
                issues=issues,
                rule_stats=[
                    dict(
                        rule_id="Member",
                        matched=len(links),
                        source=len(info["rows"]),
                        target=len(final.sets),
                        issues=len(issues),
                    )
                ],
                origin=info["mapping"] or info["original"],
                audit=info,
            )
            details = dict(
                schema_version="1.0",
                container_id=q.container_id,
                documents=docs,
                mapping_kind="ifc_finite_element_members",
                mappings=mappings,
                mesh=dict(
                    mesh_id=b["sha256"],
                    length_unit=q.unit,
                    label_scope="assembly" if deck.assembly else "model",
                    solver="Abaqus",
                ),
                provenance=dict(
                    original_mesh_sha256=info["original"]["sha256"],
                    coordinate_changes=False,
                    added_sets=len(additions),
                ),
            )
            folder = tempfile.mkdtemp(prefix=".mesh-", dir=base)
            folder = Path(folder)
            published = None
            try:
                report["resources"] = write_graphs(
                    folder,
                    SimpleNamespace(container_id=q.container_id, linkset=SimpleNamespace(**desc)),
                    docs,
                    links,
                )
                write(
                    folder / "linkset.explicit.json",
                    dict(**{**config, "mode": "explicit"}, documents=docs, links=pairs),
                )
                write(folder / "mesh.mapping.json", details)
                write(folder / "linkset.report.json", report)
                write(folder / "summary.json", summary)
                (folder / "linked.inp").write_bytes(raw)
                with ZipFile(folder / "linkset.results.zip", "w", compression=ZIP_DEFLATED) as z:
                    for name in OUTPUTS:
                        if name.endswith(".zip") or not (folder / name).is_file():
                            continue
                        z.write(folder / name, b["filename"] if name == "linked.inp" else name)
                if additions:
                    published = save(b["file_id"], b["filename"], raw)
                folder.rename(base / run)
                app.state.registry.sync()
            except Exception:
                if published:
                    shutil.rmtree(store / b["file_id"], ignore_errors=True)
                raise
            finally:
                shutil.rmtree(folder, ignore_errors=True)
            return dict(report=report, created_file=published)

    app.include_router(router)
