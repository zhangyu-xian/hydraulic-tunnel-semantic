"""分析场的统一键和可用性。数值仅进入可删除的本地索引，不进入 RDF。"""

import math
import re
import sqlite3
from .reader import rows, KEYS

# 每种场的列名与描述只在此处声明，未知的数值列单独作为标量场。
TYPES = {
    "U": ("Displacement", "Vector", ["U1", "U2", "U3"], ["U_mag"], "displacement_unit"),
    "S": (
        "Stress",
        "SymmetricTensor",
        ["S11", "S22", "S33", "S12", "S13", "S23"],
        ["S_mises"],
        "stress_unit",
    ),
    "E": (
        "Strain",
        "SymmetricTensor",
        ["E11", "E22", "E33", "E12", "E13", "E23"],
        [],
        "strain_unit",
    ),
    "NT": ("Temperature", "Scalar", ["NT11"], [], "temperature_unit"),
}


def read_frames(path, mesh_sha):
    frames = {}
    with rows(path) as (role, h, records):
        if role != "frames":
            raise ValueError(
                "Choose the frame table. Include frame_id and step_name, run_id or frame_index."
            )
        for line, values in records:
            row = {k: v.strip() for k, v in zip(h, values)}
            fid = row["frame_id"]
            if not fid or fid in frames:
                raise ValueError(
                    f"Line {line}: missing or repeated frame_id. Use unique frame IDs across runs."
                )
            sha = row.get("mesh_sha256", "").lower()
            if sha and sha != mesh_sha:
                raise ValueError(
                    f"{fid}: mesh_sha256 differs from the selected INP. Choose its matching revision."
                )
            if len(frames) >= 5000:
                raise ValueError("Use up to 5,000 frames per result set.")
            frames[fid] = row
    if not frames:
        raise ValueError("The frame table is empty.")
    return frames


def integer(v):
    if not v.isascii() or not v.isdigit() or not 0 < int(v) <= 999999999:
        raise ValueError("Expected a positive integer label or point number.")
    return int(v)


def numeric(v):
    if not v:
        return None
    x = float(v.replace("D", "E").replace("d", "e"))
    if not math.isfinite(x) or abs(x) > 1e100:
        raise ValueError("Use finite numbers or blank cells for missing results.")
    return x


def import_table(db, table, path, mesh, lookup, bindings, frames, overrides, warnings):
    with rows(path) as (role, h, records):
        if role == "frames":
            raise ValueError("Choose a result table with node_label or element_label.")
        node = role == "nodal"
        if node and any(c in h for c in ("element_label", "integration_point", "section_point")):
            raise ValueError("Nodal tables cannot mix element or point keys.")
        key = "node_label" if node else "element_label"
        columns = [c for c in h if c not in KEYS]
        if not 1 <= len(columns) <= 48 or any(
            not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,63}", c) for c in columns
        ):
            raise ValueError(
                "Use 1–48 numeric result columns with short names containing letters, digits and underscores."
            )
        where = "NODAL" if node else "INTEGRATION_POINT" if "integration_point" in h else "ELEMENT"
        col = [h.index(k) for k in columns]
        fi, inst, ix = map(h.index, ("frame_id", "instance", key))
        ip = h.index("integration_point") if "integration_point" in h else None
        sp = h.index("section_point") if "section_point" in h else None
        scopes = {s.casefold(): s for s in lookup["scopes"]}
        # SQL 列名全部由内部序号构造，上传的列名和值不作为 SQL 片段。
        schema = ",".join(f"v{i} REAL" for i in range(len(columns)))
        db.execute(
            f"CREATE TABLE r{table}(f INTEGER, idx INTEGER,ip INTEGER,sp INTEGER,line INTEGER,{schema}, PRIMARY KEY(f,idx,ip,sp)) WITHOUT ROWID"
        )
        sql = (
            f"INSERT INTO r{table} VALUES (" + ",".join("?" for _ in range(5 + len(columns))) + ")"
        )
        counts = {}
        extra = set()
        total = 0
        for line, values in records:
            try:
                fid = values[fi].strip()
                if fid not in frames:
                    raise ValueError(f"Unknown frame_id {fid}.")
                scope = values[inst].strip()
                if scope not in bindings:
                    target = overrides.get(scope, scopes.get(scope.casefold()))
                    if target is None and len(scopes) == 1:
                        target = next(iter(scopes.values()))
                    if target not in lookup["scopes"]:
                        raise ValueError(
                            f'No unique INP instance for "{scope}". Set the instance mapping.'
                        )
                    if target in bindings.values():
                        raise ValueError(
                            f'Multiple CSV instances point to "{target or "flat mesh"}". Bind them individually to distinct instances.'
                        )
                    bindings[scope] = target
                label = integer(values[ix].strip())
                index = lookup[key].get((bindings[scope], label))
                if index is None:
                    raise ValueError(f"Unknown {key} {scope}.{label} in this INP.")
                point = integer(values[ip].strip()) if ip is not None else 0
                section = (
                    integer(values[sp].strip()) if sp is not None and values[sp].strip() else 0
                )
                if point > 1 and mesh["cells"][index][2] in ("C3D8R", "C3D8RH"):
                    extra.add(index)
                data = [numeric(values[k].strip()) for k in col]
                f = lookup["frames"][fid]
                db.execute(sql, (f, index, point, section, line, *data))
                if fid not in counts:
                    counts[fid] = [0] * len(col)
                counter = counts[fid]
                for i, v in enumerate(data):
                    if v is not None:
                        counter[i] += 1
                total += 1
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    f"Line {line}: duplicate frame, instance, {key} and point key."
                ) from exc
            except ValueError as exc:
                raise ValueError(f"Line {line}: {exc}") from exc
        if not total or not any(any(c) for c in counts.values()):
            raise ValueError("No numeric results found in the selected table.")
        if extra:
            warnings.append(
                f"{len(extra):,} C3D8R / C3D8RH elements have integration point numbers above 1. Verify the solver mesh. Contours use labels only, without reconstructing IP coordinates."
            )
        db.commit()
        # 单元积分点和截面点分别保留，按帧统计。空列不对外发布为可查询分量。
        coverage = {
            f: (n, unique)
            for f, n, unique in db.execute(
                f"SELECT f,count(*),count(DISTINCT idx) FROM r{table} GROUP BY f"
            )
        }
        choices = {}
        for point_name in ("ip", "sp"):
            for f, n in db.execute(
                f"SELECT DISTINCT f,{point_name} FROM r{table} ORDER BY f,{point_name}"
            ):
                group = choices.setdefault(f, {"ip": [], "sp": []})[point_name]
                if len(group) >= 2048:
                    raise ValueError("Too many distinct point IDs for a frame.")
                group.append(n)
        size = len(lookup[key])
        fields = []
        for fid in frames:
            if fid not in counts:
                continue
            frame = frames[fid]
            f = lookup["frames"][fid]
            count, matched = coverage[f]
            cols = {c: n for c, n in zip(columns, counts[fid]) if n}
            remaining = set(cols)

            def add(code, name, kind, components, derived, unit):
                names = components + derived
                if not names:
                    return
                remaining.difference_update(names)
                fields.append(
                    dict(
                        frame=fid,
                        code=code,
                        name=name,
                        kind=kind,
                        columns=names,
                        derived=derived,
                        counts={c: cols[c] for c in names},
                        basis=frame.get(code.lower() + "_basis", ""),
                        unit=frame.get(unit, "")
                        or frame.get(code + "_unit", "")
                        or frame.get(code.lower() + "_unit", ""),
                        ip=choices[f]["ip"] if ip is not None else [],
                        sp=choices[f]["sp"] if sp is not None else [],
                        matched=matched,
                        size=size,
                        records=count,
                        table=table,
                        position=where,
                        key=key,
                    )
                )

            for code, (name, kind, base, derived, unit) in TYPES.items():
                add(
                    code,
                    name,
                    kind,
                    [k for k in base if k in cols],
                    [k for k in derived if k in cols],
                    unit,
                )
            for k in sorted(remaining):
                add(k, k, "Scalar", [k], [], k + "_unit")
        return (
            dict(
                role=role,
                key=key,
                rows=total,
                columns=columns,
                position=where,
                has_section=sp is not None,
            ),
            fields,
        )


def build(db, mesh, frames, sources, overrides):
    lookup = {"frames": {fid: i for i, fid in enumerate(frames)}, "scopes": set()}
    for label, group in [("node_label", "nodes"), ("element_label", "cells")]:
        lookup[label] = {(v[0], v[1]): i for i, v in enumerate(mesh[group])}
        lookup["scopes"].update(v[0] for v in mesh[group])
    warnings = []
    fields = []
    tables = []
    bindings = {}
    db.executescript("PRAGMA synchronous=OFF; PRAGMA journal_mode=OFF; PRAGMA cache_size=-32768;")
    for i, (name, path) in enumerate(sources):
        try:
            table, found = import_table(
                db, i, path, mesh, lookup, bindings, frames, overrides, warnings
            )
        except ValueError as e:
            raise ValueError(f"{name} · {e}") from e
        tables.append(table)
        fields.extend(found)
        if len(fields) > 10000:
            raise ValueError("Split the result set into fewer frames or fields.")
    if set(overrides) - bindings.keys():
        raise ValueError("Unused CSV instance mapping. Check the selected files.")
    if any(s != t for s, t in bindings.items()):
        warnings.append("Result and mesh instance names differ. Check the proposed mapping.")
    used = {f["frame"] for f in fields}
    if len(used) < len(frames):
        warnings.append(
            f"{len(frames)-len(used)} frame(s) have no numeric results and will be excluded from the viewer."
        )
    hashed = all(frames[f].get("mesh_sha256") for f in used)
    if not hashed:
        warnings.append(
            "No INP hash for one or more frames. Matching labels cannot verify the mesh revision or coordinates."
        )
    if any(not f["unit"] for f in fields):
        warnings.append("Some fields have no declared units. Hy_tunnel does not infer units.")
    return dict(
        tables=tables,
        fields=fields,
        frames=list(frames.values()),
        bindings=bindings,
        warnings=warnings,
        hash_verified=hashed,
    )
