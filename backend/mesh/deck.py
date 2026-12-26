"""Abaqus 网格读取和增量写回。只处理上传的字节，不让 INP 访问服务器路径。"""

from __future__ import annotations
import re
import math
from collections import defaultdict
from dataclasses import dataclass, field
import numpy as np

MAX_N = 1_600_000
MAX_E = 1_000_000
MAX_MEMBERS = 4_000_000


def fields(text):
    # 保留双引号内的逗号，标题和注释不作为网格数据。
    if '"' not in text:
        return [v.strip() for v in text.split(",")]
    out = []
    cur = ""
    inside = False
    for c in text:
        if c == '"':
            inside = not inside
        if c == "," and not inside:
            out.append(cur.strip())
            cur = ""
        else:
            cur += c
    if inside:
        raise ValueError("Unclosed quoted label.")
    return out + [cur.strip()]


def label(value):
    if value and value[0] == value[-1] == '"':
        return value[1:-1]
    return "".join(value.split())


def positive(x):
    n = int(x)
    if not 1 <= n <= 999999999:
        raise ValueError("Invalid node or element number.")
    return n


def real(v):
    x = float((v or "0").upper().replace("D", "E"))
    if not math.isfinite(x) or abs(x) > 1e20:
        raise ValueError("Invalid coordinate.")
    return x


def topology(t, n):
    """根据类型及节点数返回预览形状。高阶单元的全部节点另行保留。"""
    if re.match(r"^(B[23][1-3]|T[23]D[23]|PIPE[23][1-2]|FRAME|CONN[23]D|DASHPOT|SPRING|TRUSS)", t):
        return "line" if n >= 2 else "other"
    if re.match(r"^(C3D|DC3D|AC3D|CIN3D|EC3D|CAXA3D|COH3D|SC[68]|DCC3D)", t):
        return {
            4: "tet",
            5: "pyramid",
            6: "wedge",
            8: "hex",
            10: "tet",
            15: "wedge",
            20: "hex",
            27: "hex",
        }.get(n, "other")
    if re.match(r"^(S|M[23]D|R[23]D|CPE|CPS|CAX|CPEG|DC2D|AC2D|COH2D|STRI|SAX|BAX)", t):
        return {2: "line", 3: "tri", 4: "quad", 6: "tri", 8: "quad", 9: "quad"}.get(n, "other")
    return "other"


def edge_nodes(t, nd):
    if re.match(r"^(B[23]2|T[23]D3|PIPE[23]2)", t) and len(nd) >= 3:
        return nd[:3]
    return nd[:2]  # B31 可多写一个截面方向节点，不能并入杆件轴线


@dataclass
class Block:
    name: str = ""
    part: str = ""
    coords: dict = field(default_factory=dict)
    elements: dict = field(default_factory=dict)
    sets: dict = field(default_factory=dict)
    pose: list = field(default_factory=list)

    def add(self, name, values):
        if not name:
            raise ValueError("Empty set name.")
        key = name.casefold()
        old, items = self.sets.setdefault(key, (name, []))
        if old != name and (" " in old or " " in name):
            raise ValueError("Ambiguous quoted set spelling.")
        items.extend(values)


def transform(rows):
    r = np.eye(3)
    t = np.zeros(3)
    for row in rows:
        if len(row) == 3:
            t += row
        elif len(row) == 7:
            a = np.array(row[:3])
            u = row[3:6] - a
            if np.linalg.norm(u) < 1e-14:
                raise ValueError("Zero-length instance rotation axis.")
            x, y, z = u / np.linalg.norm(u)
            w = math.radians(row[6])
            k = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
            rot = np.eye(3) + math.sin(w) * k + (1 - math.cos(w)) * (k @ k)
            t = rot @ (t - a) + a
            r = rot @ r
        else:
            raise ValueError("Invalid instance transform.")
    return r, t


class Deck:
    def __init__(self, raw):
        self.raw = raw
        self.eol = b"\r\n" if b"\r\n" in raw else b"\n"
        self.at = len(raw)
        self.root = Block()
        self.parts = {}
        self.instances = {}
        self.assembly = False
        self.sets = {}
        self.local = {}
        self.nodes = {}
        self.cells = {}
        self.resources = 0
        try:
            self.scan()
            self.expand()
        except (ValueError, IndexError, OverflowError, KeyError, RecursionError) as exc:
            raise ValueError(f'INP line {self.line}: {str(exc)[:175] or "Incomplete data."}') from exc

    def scan(self):
        self.line = 1
        if b"\0" in self.raw:
            raise ValueError("Use a text .inp file.")
        try:
            text = self.raw.decode("utf-8-sig")
            enc = "utf-8"
        except UnicodeError:
            text = self.raw.decode("latin1")
            enc = "latin1"
        offset = 3 if self.raw.startswith(b"\xef\xbb\xbf") else 0
        state = ""
        block = self.root
        asm = False
        kw = ""
        params = {}
        pending = ""
        current = ""
        nt = ne = 0
        for self.line, line in enumerate(text.splitlines(True), 1):
            pos = offset
            offset += len(line.encode(enc))
            s = line.strip()
            if not s or s.startswith("**"):
                continue
            if len(s) > 200000:
                raise ValueError("Too many characters on a line.")
            if s.startswith("*") or current:
                if pending:
                    raise ValueError("Unfinished element connectivity.")
                if not current:
                    keyword_at = pos
                current += s
                if len(current) > 10000:
                    raise ValueError("Keyword too long.")
                if current.endswith(","):
                    continue
                first, *opts = fields(current[1:])
                current = ""
                kw = "".join(first.upper().split())
                params = {}
                for pair in opts:
                    k, _, v = pair.partition("=")
                    params[k.upper().strip()] = label(v.strip())
                if kw == "STEP":
                    if not self.assembly:
                        self.at = keyword_at
                    break
                if kw in (
                    "INCLUDE",
                    "SYSTEM",
                    "NGEN",
                    "NFILL",
                    "NCOPY",
                    "ELGEN",
                    "ELCOPY",
                    "IMPORT",
                    "PARAMETER",
                    "NMAP",
                    "ELEMENTIMPORT",
                    "INSTANCEIMPORT",
                ):
                    raise ValueError("*" + kw + " requires an expanded, self-contained mesh export.")
                if kw in ("NODE", "ELEMENT", "ELSET") and ("INPUT" in params or "FILE" in params):
                    raise ValueError("Export nodes, elements and sets inline in a single INP.")
                if kw == "PART":
                    name = params["NAME"]
                    if state or asm or name.casefold() in self.parts:
                        raise ValueError("Invalid or duplicate part.")
                    block = self.parts[name.casefold()] = Block(name)
                    state = "PART"
                elif kw == "ASSEMBLY":
                    if state or self.assembly:
                        raise ValueError("Unexpected assembly.")
                    asm = self.assembly = True
                elif kw == "INSTANCE":
                    name = params["NAME"]
                    if not asm or state or not name or name.casefold() in self.instances:
                        raise ValueError("Invalid or duplicate instance.")
                    block = self.instances[name.casefold()] = Block(name, params.get("PART", ""))
                    state = "INSTANCE"
                elif kw in ("ENDPART", "ENDINSTANCE"):
                    if "END" + state != kw:
                        raise ValueError("Mismatched block.")
                    state = ""
                    block = self.root
                elif kw == "ENDASSEMBLY":
                    if not asm or state:
                        raise ValueError("Unbalanced assembly.")
                    self.at = keyword_at
                    asm = False
                elif kw == "NODE" and params.get("SYSTEM", "R").upper() != "R":
                    raise ValueError("Export nodes in rectangular coordinates.")
                elif kw == "ELEMENT":
                    typ = params["TYPE"].upper()
                elif kw == "ELSET":
                    if "ELSET" not in params:
                        raise ValueError("Missing ELSET name.")
                    if "INSTANCE" in params and (not asm or state):
                        raise ValueError("Invalid ELSET instance scope.")
                    block.add(params["ELSET"], [])
                continue
            if kw not in ("NODE", "ELEMENT", "INSTANCE", "ELSET"):
                continue
            # 常见梁、桁架导出器可在末尾留下空的方向节点。高阶面和实体单元允许续行。
            if (
                kw == "ELEMENT"
                and s.endswith(",")
                and not (re.match(r"^(?:B[23][13]|T[23]D2|PIPE[23]1)", typ) and len(s.split(",")) >= 4)
            ):
                pending += s
                if len(pending) > 20000:
                    raise ValueError("Element connectivity too long.")
                continue
            row = fields(pending + s)
            pending = ""
            if kw == "NODE":
                if len(row) < 2:
                    raise ValueError("Node coordinates are missing.")
                idx = positive(row[0])
                if idx in block.coords:
                    raise ValueError("Duplicate node label.")
                block.coords[idx] = tuple(real(x) for x in (row[1:4] + ["0"] * 3)[:3])
                nt += 1
            elif kw == "INSTANCE":
                block.pose.append([real(v) for v in row if v])
            elif kw == "ELEMENT":
                eid = positive(row[0])
                if eid in block.elements:
                    raise ValueError("Duplicate element label.")
                nd = tuple(positive(x) for x in row[1:] if x)
                if not nd:
                    raise ValueError("Missing element connectivity.")
                if re.match(r"^(B[23][13]|PIPE[23]1)", typ) and len(nd) not in (2, 3):
                    raise ValueError("Incomplete beam connectivity.")
                if re.match(r"^(B[23]2|PIPE[23]2)", typ) and len(nd) not in (3, 4):
                    raise ValueError("Incomplete beam connectivity.")
                truss = re.match(r"^T[23]D([23])", typ)
                if truss and len(nd) != int(truss[1]):
                    raise ValueError("Incomplete truss connectivity.")
                if re.match(r"^(C3D|DC3D|AC3D|CPS|CPE|CAX|S|M3D|B)", typ):
                    check = re.match(r"^(?:C3D|DC3D|AC3D|CPS|CPE|CAX|S|M3D)(\d+)", typ)
                    if check and int(check[1]) != len(nd):
                        raise ValueError("Connectivity does not match " + typ)
                block.elements[eid] = (typ, nd)
                ne += 1
                if params.get("ELSET"):
                    block.add(params["ELSET"], [eid])
            else:
                scope = params.get("INSTANCE", "")
                if "GENERATE" in params:
                    nums = list(map(positive, [v for v in row if v]))
                    if len(nums) not in (2, 3):
                        raise ValueError("Expected first, last and optional increment.")
                    a, b, inc = (nums + [1])[:3]
                    if b < a or (b - a) % inc or (b - a) // inc > MAX_E:
                        raise ValueError("Invalid ELSET range.")
                    vals = range(a, b + 1, inc)
                else:
                    vals = [label(x) for x in row if x]
                self.resources += len(vals)
                if self.resources > MAX_MEMBERS:
                    raise ValueError("Too many set entries.")
                block.add(params["ELSET"], [(scope, x) for x in vals])
            if nt > MAX_N or ne > MAX_E:
                raise ValueError("Mesh exceeds workspace limits.")
        if pending or current or state or asm:
            raise ValueError("Unfinished INP block.")
        if self.parts and not self.instances:
            raise ValueError("Export a complete assembly with instances.")

    def expand(self):
        # 以 (实例名, 局部编号) 为键，避免重复实例中同号单元被覆盖。
        pools = {"": self.root.sets}
        for b in [self.root, *self.instances.values()]:
            name = b.name
            part = self.parts.get(b.part.casefold())
            if b.part and part is None:
                raise ValueError("Missing part " + b.part)
            layers = [part, b] if part else [b]
            if name:
                pools[name] = {}
                for layer in layers:
                    for key, (nm, vals) in layer.sets.items():
                        self.resources += len(vals)
                        if self.resources > MAX_MEMBERS * 2:
                            raise ValueError("Too many instanced memberships.")
                        pools[name].setdefault(key, (nm, []))[1].extend(vals)
            r, t = transform(b.pose)
            for layer in layers:
                if (
                    len(self.nodes) + len(layer.coords) > MAX_N
                    or len(self.cells) + len(layer.elements) > MAX_E
                ):
                    raise ValueError("Expanded mesh exceeds workspace limits.")
                for nid, p in layer.coords.items():
                    if (name, nid) in self.nodes:
                        raise ValueError("Repeated node in instance.")
                    self.nodes[name, nid] = tuple(r @ p + t) if b.pose else p
                for eid, (typ, nds) in layer.elements.items():
                    if (name, eid) in self.cells:
                        raise ValueError("Repeated element in instance.")
                    if any((name, n) not in self.nodes for n in nds):
                        raise ValueError(f"Element {name} {eid} has missing nodes.")
                    self.cells[name, eid] = (typ, nds)
        if not self.cells:
            raise ValueError("No mesh elements found.")
        cache = {}
        seen = set()
        self.resources = 0

        def resolve(scope, key, depth=0):
            if depth > 48 or (scope, key) in seen:
                raise ValueError("Cyclic or deeply nested ELSET.")
            if (scope, key) in cache:
                return cache[scope, key]
            if key not in pools[scope]:
                raise ValueError(f"Undefined ELSET {key}.")
            seen.add((scope, key))
            ans = set()
            for entry in pools[scope][key][1]:
                if isinstance(entry, int):
                    ans.add((scope, entry))
                    continue
                inst, token = entry
                if not inst and isinstance(token, str) and "." in token and not scope:
                    prefix, tail = token.split(".", 1)
                    if prefix.casefold() in self.instances:
                        inst, token = prefix, tail
                loc = self.instances[inst.casefold()].name if inst else scope
                if isinstance(token, int) or token.isdigit():
                    e = loc, positive(token)
                    if e not in self.cells:
                        raise ValueError(f"Unknown element {token} in set {key}.")
                    ans.add(e)
                else:
                    ans.update(resolve(loc, token.casefold(), depth + 1))
            seen.remove((scope, key))
            self.resources += len(ans)
            if self.resources > MAX_MEMBERS:
                raise ValueError("Expanded ELSETs exceed the limit.")
            cache[scope, key] = frozenset(ans)
            return cache[scope, key]

        for scope, table in pools.items():
            for key, (name, _) in table.items():
                entries = resolve(scope, key)
                if scope:
                    self.local[scope, name] = entries
                else:
                    self.sets[name] = entries

    def with_sets(self, additions):
        if not additions:
            return self.raw
        lines = ["** Hy_tunnel | Additional member sets. Original labels and coordinates retained."]
        occupied = {s.casefold() for s in self.sets}
        for name, items in sorted(additions.items()):
            if name.casefold() in occupied or not items:
                raise ValueError("Duplicate or empty ELSET " + name)
            occupied.add(name.casefold())
            grouped = defaultdict(list)
            for inst, num in items:
                grouped[inst].append(num)
            for inst, nums in sorted(grouped.items()):
                tail = ", INSTANCE=" + quoted(inst) if inst else ""
                lines.append("*ELSET, ELSET=" + quoted(name) + tail)
                labels = sorted(nums)
                for i in range(0, len(labels), 12):
                    lines.append(", ".join(map(str, labels[i : i + 12])))
        if any(len(s) > 256 for s in lines):
            raise ValueError("ELSET header too long.")
        head = self.raw[: self.at]
        end = self.raw[self.at :]
        if head and not head.endswith((b"\r", b"\n")):
            head += self.eol
        return head + self.eol.join(s.encode("ascii") for s in lines) + self.eol + end


def valid_name(s):
    return bool(
        s
        and s == s.strip()
        and len(s) <= 80
        and s.isascii()
        and s.isprintable()
        and not re.search(r'["*,=]', s)
        and not (s.startswith("__") and s.endswith("__"))
    )


def quoted(s):
    if not valid_name(s):
        raise ValueError("Unsupported Abaqus label: " + s[:85])
    return s if re.fullmatch("[A-Za-z][A-Za-z0-9_-]*", s) else '"' + s + '"'


def preview(raw, folder):
    d = Deck(raw)
    ids = {k: i for i, k in enumerate(d.nodes)}
    eid = {k: i for i, k in enumerate(d.cells)}
    cells = []
    types = {}
    warnings = set()
    for (instance, number), (t, nd) in d.cells.items():
        kind = topology(t, len(nd))
        types[t] = types.get(t, 0) + 1
        if kind == "other":
            warnings.add(t)
        cells.append([instance, number, t, kind, *[ids[instance, n] for n in nd]])
    sets = [
        dict(name=n, instance=s, indices=sorted(eid[e] for e in group))
        for (s, n), group in [*((("", nm), g) for nm, g in d.sets.items()), *d.local.items()]
    ]
    return dict(
        kind="mesh",
        nodes=[[s, n, *p] for (s, n), p in d.nodes.items()],
        cells=cells,
        sets=sets,
        types=types,
        instances=[b.name for b in d.instances.values()],
        unsupported=sorted(warnings),
    )
