"""IFC ↔ 有限元构件。分离几何证据、现有集合和用户指派，绝不按行号或命名顺序分组。"""

from collections import defaultdict, Counter
import re
import numpy as np
from .deck import topology, edge_nodes, valid_name
from ..ifc.geometry import Geometry, apply
from ..ifc.step import parse
from ..linking.ifc import attributes, GUID


def resample(points):
    # 用等弧长采样抵消 IFC 曲线与网格剖分密度差异，兼容顺序反转。
    s = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))))
    if s[-1] < 1e-9:
        return None
    return np.stack([np.interp(np.linspace(0, s[-1], 25), s, v) for v in points.T], axis=1)


def continuous(points):
    # 多条互不相接的线段不能视为同一根轴线。预览器使用连续点对表达分段线。
    if len(points) < 2 or len(points) % 2:
        return None
    if not np.allclose(points[1:-1:2], points[2::2], atol=1e-7, rtol=0):
        return None
    return resample(points)


def products(raw):
    schema, records = parse(raw)
    attrs = attributes(schema)
    counts = Counter(
        row.args[0]
        for row in records.values()
        if row.kind in attrs and row.args and isinstance(row.args[0], str)
    )
    try:
        geo = Geometry(records)
    except (KeyError, ValueError, IndexError, TypeError):
        geo = None
    for step, row in records.items():
        if row.kind not in attrs:
            continue
        entity, fields = attrs[row.kind]
        if "ObjectPlacement" not in fields or any(x in fields for x in ["CompositionType", "LongName"]):
            continue
        if entity.startswith(
            (
                "IfcAlignment",
                "IfcReferent",
                "IfcGrid",
                "IfcAnnotation",
                "IfcVirtual",
                "IfcStructuralPointConnection",
            )
        ):
            continue

        def val(name):
            i = fields.get(name)
            return row.args[i] if i is not None and i < len(row.args) else None

        name = val("Name") or ""
        guid = val("GlobalId") or ""
        if not isinstance(name, str) or not isinstance(guid, str):
            continue
        info = dict(
            name=name,
            global_id=guid,
            entity=entity,
            step=step,
            object_type=val("ObjectType") or "",
            valid=bool(GUID.fullmatch(guid) and counts[guid] == 1),
        )
        line = box = None
        if geo and val("Representation"):
            try:
                rep = records[val("Representation")]
                for rk in rep.args[2]:
                    if str(records[rk].args[1]).upper() == "AXIS":
                        chunks = geo.pieces(rk)
                        if len(chunks) == 1 and chunks[0][0] == "lines":
                            p = apply(geo.place(val("ObjectPlacement")), chunks[0][1]) * geo.scale
                            line = continuous(p)
                            break
                if line is None:
                    pieces = geo.product(row)
                    if "lines" in pieces:
                        line = continuous(pieces["lines"])
                    elif "mesh" in pieces:
                        p = pieces["mesh"]
                        box = np.array([p.min(0), p.max(0)])
            except (
                KeyError,
                ValueError,
                IndexError,
                TypeError,
                AttributeError,
                ArithmeticError,
                np.linalg.LinAlgError,
            ):
                pass  # 仍可用同名集合或明确指定的单元编号匹配
        yield info, line, box


def component_groups(deck, scale):
    # 同一实例内按节点拓扑分组，线构件不与实体网格共用连通图。
    lines = defaultdict(list)
    solids = []
    first = {}
    parent = {}

    def root(e):
        while parent[e] != e:
            parent[e] = parent[parent[e]]
            e = parent[e]
        return e

    for e, (typ, nd) in deck.cells.items():
        shape = topology(typ, len(nd))
        if shape == "other":
            continue
        s = e[0]
        if shape == "line":
            seq = edge_nodes(typ, nd)
            for a, b in zip(seq, seq[1:]):
                lines[s, a].append(((s, b), e))
                lines[s, b].append(((s, a), e))
        else:
            family = "shell" if shape in ("tri", "quad") else "solid"
            parent[e] = e
            for n in nd:
                key = family, s, n
                if key in first:
                    r, t = root(first[key]), root(e)
                    if r != t:
                        parent[t] = r
                else:
                    first[key] = e
    seen = set()
    paths = []
    for start, neighbors in lines.items():
        if start in seen or len(neighbors) != 1:
            continue
        p = start
        previous = None
        coords = []
        elems = set()
        while p not in seen:
            seen.add(p)
            coords.append(deck.nodes[p])
            if len(lines[p]) > 2:
                break
            nxt = [item for item in lines[p] if item[0] != previous]
            if not nxt:
                if len(lines[p]) == 1 and elems:
                    sample = resample(np.asarray(coords) * scale)
                    if sample is not None:
                        paths.append((sample, frozenset(elems)))
                break
            previous, p = p, nxt[0][0]
            elems.add(nxt[0][1])
        if len(paths) > 100000:
            raise ValueError("Too many connected components. Split the model.")
    groups = defaultdict(set)
    for e in parent:
        groups[root(e)].add(e)
    if len(groups) > 100000:
        raise ValueError("Too many disconnected components.")
    for members in groups.values():
        p = np.array([deck.nodes[i, n] for i, n in members for n in deck.cells[i, n][1]]) * scale
        solids.append((np.array([p.min(0), p.max(0)]), frozenset(members)))
    return paths, solids


def label_groups(members):
    result = defaultdict(list)
    for s, n in sorted(members):
        result[s].append(n)
    return [dict(instance=s, element_labels=ns) for s, ns in result.items()]


def manual(text, d):
    # 支持 @集合、instance.name 和按空格/逗号分隔的编号或区间。
    text = text.strip()
    if text.startswith("@"):
        key = text[1:]
        if key in d.sets:
            return d.sets[key]
        for (instance, name), ids in d.local.items():
            if key == instance + "." + name:
                return ids
        raise ValueError("Unknown set " + key)
    values = set()
    for part in re.split(r"[,\s]+", text):
        m = re.fullmatch(r"(?:(.+)\.)?(\d{1,9})(?:[-:](\d{1,9}))?", part)
        if not m:
            raise ValueError("Use @set, 1,4-6 or Instance.1-5.")
        s = m[1] or ""
        a = int(m[2])
        b = int(m[3] or m[2])
        if b < a or b - a >= len(d.cells):
            raise ValueError("Invalid element range.")
        for i in range(a, b + 1):
            if (s, i) not in d.cells:
                raise ValueError("Unknown element " + s + " " + str(i))
            values.add((s, i))
    return frozenset(values)


def imported_rows(data, d):
    rows = {}
    for x in data["mappings"]:
        uid = x["ifc"]["global_id"]
        y = x["finite_element"]
        if uid in rows:
            raise ValueError("Repeated GlobalId in the mapping JSON.")
        if y.get("element_set", x["ifc"]["name"]) != x["ifc"]["name"]:
            raise ValueError("Mapping ELSET and IFC Name must agree.")
        parts = y.get("members") or [y]
        values = []
        for p in parts:
            for n in p["element_labels"]:
                e = p.get("instance", p.get("instance_name", "")), n
                if type(n) != int or e not in d.cells:
                    raise ValueError("Mapping references an unknown element.")
                values.append(e)
        if (
            not values
            or len(set(values)) != len(values)
            or y.get("element_count", len(values)) != len(values)
        ):
            raise ValueError("Invalid mapping membership count.")
        observed = {d.cells[e][0] for e in values}
        if y.get("element_type") and observed != {y["element_type"]}:
            raise ValueError("Element type differs from the mapping JSON.")
        if "element_types" in y and observed != set(y["element_types"]):
            raise ValueError("Element types differ from the mapping JSON.")
        rows[uid] = (x["ifc"]["name"], frozenset(values))
    return rows


def audit(ifc, d, options, mapping=None):
    prods = list(products(ifc))
    if mapping is not None and not isinstance(mapping.get("mappings"), list):
        raise ValueError("Expected a list of member mappings.")
    if not prods:
        raise ValueError("No IFC product candidates. Choose a physical or analysis model.")
    if len(prods) > 25000:
        raise ValueError("More than 25,000 products. Split the IFC into smaller files.")
    imported = imported_rows(mapping, d) if mapping else {}
    if not imported.keys() <= {r["global_id"] for r, _, _ in prods}:
        raise ValueError("Unknown IFC GlobalId in mapping.")
    by_name = Counter(r["name"].casefold() for r, _, _ in prods)
    by_type = Counter(str(r["object_type"]).casefold() for r, _, _ in prods)
    catalog = {k.casefold(): k for k in d.sets}
    # 通过成员反查父集合。保留求解器原有分区，允许一组单元同时属于多个父集。
    parents = defaultdict(list)
    for key, group in d.sets.items():
        for e in group:
            parents[e].append(key)
    local = defaultdict(list)
    for (inst, name), members in d.local.items():
        local[name.casefold()].append((inst, members))
    by_inst = defaultdict(set)
    for e in d.cells:
        if e[0]:
            by_inst[e[0].casefold()].add(e)
    scale = {"mm": 0.001, "cm": 0.01, "m": 1.0, "in": 0.0254, "ft": 0.3048}[options.unit]
    tol = options.tolerance_mm * 0.001
    paths, solids = component_groups(d, scale) if options.geometry else ([], [])
    # 三维包围盒仅用于候选提示。线构件需逐点检查形状和端点，多个可行解转入复核。
    pindex = np.array([p[[0, -1]] for p, _ in paths])
    sindex = np.array([p for p, _ in solids])
    # 邻接的实体常共用节点。父集提供另一种分区证据，但仅包围盒吻合仍须人工确认。
    named = []
    if options.geometry and any(box is not None for _, _, box in prods):
        for group in d.sets.values():
            if not group or not all(
                topology(d.cells[e][0], len(d.cells[e][1])) not in ("line", "other") for e in group
            ):
                continue
            indices = {(s, n) for s, i in group for n in d.cells[s, i][1]}
            coords = np.asarray([d.nodes[n] for n in indices]) * scale
            named.append((np.array([coords.min(0), coords.max(0)]), group))
    bounds_for = {ids: b for b, ids in named}
    nindex = np.array([b for b, _ in named])
    line_ids = {e for e, (t, ns) in d.cells.items() if topology(t, len(ns)) == "line"}
    if len(prods) * (len(paths) + len(solids) + len(named)) > 35000000:
        raise ValueError("Many geometric candidates. Turn off geometry matching or split the deck.")

    def geometric(axis, box):
        if axis is not None and len(paths):
            results = []
            a = axis[[0, -1]]
            for direction in [1, -1]:
                diffs = pindex[:, ::direction] - a
                keep = np.flatnonzero((np.abs(diffs) <= tol + 1e-10).all(axis=(1, 2)))
                for i in keep:
                    p, es = paths[i]
                    diff = p[::direction] - axis
                    # 对采样的弧线允许少量弦高误差，端点始终服从配置的空间容差。
                    endpoint = np.linalg.norm(diff[[0, -1]], axis=1).max()
                    deviation = np.linalg.norm(diff, axis=1).max()
                    if endpoint <= tol + 1e-10 and deviation <= tol + 1e-7:
                        results.append(
                            (
                                es,
                                float(endpoint * 1000),
                                [round(float(v), 6) for v in diff[[0, -1]].mean(0) * 1000],
                            )
                        )
            return list({x[0]: x for x in results}.values())
        if axis is None and box is not None and named:
            choices = {
                named[i][1]
                for i in np.flatnonzero((np.abs(nindex - box) <= tol + 1e-10).all(axis=(1, 2)))
            }
            if choices:
                return [(choice, None, None) for choice in choices]
        if axis is None and box is not None and len(solids):
            return [
                (solids[i][1], None, None)
                for i in np.flatnonzero((np.abs(sindex - box) <= tol + 1e-10).all(axis=(1, 2)))
            ]
        return []

    chosen = {}
    out = []
    owners = defaultdict(list)
    for row, axis, box in prods:
        name, guid = row["name"], row["global_id"]
        key = name.casefold()
        step = row["step"]
        row.update(
            status="review", reason="", method="", count=0, elset=name, element_types=[], sample=[]
        )
        out.append(row)
        wanted = options.overrides.get(str(step), "").strip()
        if wanted == "!skip":
            row.update(status="skipped", reason="Excluded by user")
            continue
        if not row["valid"]:
            row["reason"] = "Missing or duplicate IFC GlobalId"
            continue
        if not valid_name(name):
            row["reason"] = (
                "Missing or unsupported IFC name. Use a unique printable ASCII label up to 80 characters."
            )
            continue
        if by_name[key] != 1:
            row["reason"] = "Duplicate IFC name. Assign distinct names in IFC."
            continue
        actual = catalog.get(key)
        existing = d.sets.get(actual)
        if actual is not None and actual != name:
            row["reason"] = (
                "ELSET spelling differs from IFC Name. Align the case before linking to avoid a second definition."
            )
            continue
        if actual is not None and not existing:
            row["reason"] = "Empty existing set. Repair its definition."
            continue
        obj = str(row["object_type"]).casefold()
        geo = geometric(axis, box)
        evidence = None
        method = ""
        approx = False
        if len(geo) == 1:
            evidence, err, delta = geo[0]
            if delta is not None:
                row.update(offset_mm=delta, endpoint_error_mm=round(err, 6))
        if wanted == "!accept" and axis is None and evidence:
            group = evidence
            method = "Confirmed bounds"
        elif wanted:
            try:
                group = manual(wanted, d)
            except ValueError as exc:
                row["reason"] = str(exc)
                continue
            method = "Manual"
        elif guid in imported:
            expected, group = imported[guid]
            if expected != name:
                raise ValueError("Mapping IFC name mismatch: " + name)
            method = "Mapping JSON"
        elif existing:
            group = existing
            method = "Existing set"
        elif len(local[key]) == 1:
            group = local[key][0][1]
            method = "Instance set"
        elif key in by_inst:
            group = frozenset(by_inst[key])
            method = "Instance name"
        elif axis is not None and evidence:
            group = evidence
            method = "Axis geometry"
        elif obj and by_type[obj] == 1 and obj in catalog:
            group = d.sets[catalog[obj]]
            method = "ObjectType alias"
        elif axis is None and evidence:
            group = evidence
            method = "Bounding box"
            approx = True
        else:
            row["reason"] = (
                "Several geometric candidates"
                if len(geo) > 1
                else (
                    "Set exists in several instances"
                    if len(local[key]) > 1
                    else "No unique membership. Assign a set or element labels."
                )
            )
            continue
        if not group:
            row["reason"] = "No elements in the candidate set."
            continue
        # 集合名相同不代表几何范围相同。已有集合的范围与可用的 IFC 实体几何独立比较。
        discrepancy = False
        if options.geometry and box is not None and group in bounds_for:
            diff = float(np.abs(bounds_for[group] - box).max()) * 1000.0
            row["bounds_error_mm"] = round(diff, 6)
            row["bounds_note"] = f"Max. bounds difference · {diff:.2f} mm"
            discrepancy = diff > options.tolerance_mm + 1e-6
        if existing and existing != group:
            row["reason"] = (
                "Existing ELSET conflicts with supplied labels. Correct or rename it before linking."
            )
            continue
        if (
            method not in ("Manual", "Mapping JSON", "Confirmed bounds")
            and axis is not None
            and options.geometry
        ):
            if evidence and evidence != group:
                row["reason"] = "Set membership disagrees with the matched IFC axis."
                continue
            if not evidence and not group.isdisjoint(line_ids):
                # 不因为集合名相同就接受包含其他杆件或离轴的集合
                if not any(item[0] == group for item in geo):
                    row["reason"] = (
                        "Check the axis, units, membership or tolerance. Manually confirm if intentional."
                    )
                    continue
        if (
            method not in ("Manual", "Mapping JSON", "Confirmed bounds")
            and axis is None
            and (discrepancy or (evidence and group != evidence))
        ):
            if method != "ObjectType alias":
                row["reason"] = "Geometry and membership disagree. Inspect and assign explicitly."
                continue
            approx = True
            row["reason"] = "ObjectType identifies a set but its bounds differ. Verify membership."
        if approx:
            row["reason"] = (
                row["reason"] or "Bounding box only. Confirm the suggested members or assign explicitly."
            )
            row["suggested"] = True
        covering = [n for n in parents[next(iter(group))] if group <= d.sets[n]]
        ref = next((n for n in covering if d.sets[n] == group), None)
        row["parent_sets"] = sorted(n for n in covering if n != name)
        row.update(
            elset=actual or name,
            method=method,
            status="review" if approx else ("existing" if existing else "create"),
            count=len(group),
            source_set=ref,
            element_types=sorted({d.cells[e][0] for e in group}),
            sample=[(s + "." if s else "") + str(n) for s, n in sorted(group)[:6]],
        )
        if approx:
            row["suggestion"] = "!accept"
            continue
        chosen[step] = group
        for e in group:
            owners[e].append(step)
    conflict = {step for v in owners.values() if len(v) > 1 for step in v}
    for row in out:
        if row["step"] in conflict:
            chosen.pop(row["step"], None)
            row.update(
                status="review",
                reason="Elements are shared by several proposed members. Resolve the overlap or skip one.",
            )
    if options.overrides.keys() - {str(r["step"]) for r in out}:
        raise ValueError("Stale IFC selection. Run the check again.")
    return out, chosen
