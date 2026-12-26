"""Read-only delivery plan. Never use a client-provided path to read a source file."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from ..fields.service import sha
from ..linking.export import iri
from ..linking.rules import ID, Strict
from .graphs import file_path

DOCS = "Payload documents"
LINKS = "Payload triples"
ONTOLOGIES = "Ontology resources"
ROOTS = (ONTOLOGIES, DOCS, LINKS)
BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]')
DEVICE = re.compile(r"(?i)(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)")
LINK_NAMES = {"ifc": "GeometryLinks", "mesh": "MeshLinks", "fields": "ResultLinks"}
EXTRAS = (
    "linkset.report.json",
    "linkset.explicit.json",
    "mesh.mapping.json",
    "fields.report.json",
)
FOLDERS = {"ifc": "Models", "inp": "Meshes", "csv": "Results", "json": "Rules"}


class Request(Strict):
    container_id: ID
    ticket: str = Field(min_length=1, max_length=128)
    title: str = Field(max_length=255)
    publisher: str = Field(max_length=240)
    party: Literal["Organisation", "Person"]
    names: dict[str, str]
    reports: bool
    confirmed: Literal[True]


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def stem_ok(stem):
    return (
        stem
        and len(stem) <= 100
        and not BAD.search(stem)
        and stem == stem.strip(" .")
        and not DEVICE.fullmatch(stem.split(".")[0].rstrip())
        and not any(unicodedata.category(c) in ("Cs", "Cn") for c in stem)
        and len(stem.encode("utf8")) <= 200
    )


def user_name(value, ext):
    """Edit only a file stem. Accept an optional .icdd suffix for the archive itself."""
    s = unicodedata.normalize("NFC", value)
    if ext == ".icdd" and s.lower().endswith(".icdd"):
        s = s[:-5]
    if not stem_ok(s) or s.lower().endswith(ext.lower()):
        raise ValueError(
            "Invalid or repeated extension, unsafe or empty name. Use a file name without its extension."
        )
    return s + ext


def default_stem(raw, fallback, ext):
    s = unicodedata.normalize("NFC", BAD.sub("_", raw)).strip(" .")
    while s.lower().endswith(ext.lower()):
        s = s[: -len(ext)].strip(" .")
    s = s[:94].encode()[:184].decode("utf8", "ignore").rstrip(" .")
    return s if stem_ok(s) else fallback


@dataclass
class Item:
    key: str
    role: str
    source: str
    folder: str
    stem: str
    ext: str
    path: Path | None
    checksum: str
    info: dict
    label: str

    def public(self):
        if self.role == "source":
            original = file_path(self.info)
        elif self.role == "manifest":
            original = self.source
        else:
            original = self.info["path"] + self.source
        return dict(
            key=self.key,
            role=self.role,
            source=self.source,
            original=original,
            folder=self.folder,
            stem=self.stem,
            ext=self.ext,
            label=self.label,
            optional=self.role in ("report", "manifest"),
            size=self.path.stat().st_size if self.path else None,
        )


@dataclass
class Plan:
    data: dict
    items: list[Item]
    ticket: str
    notices: list[str]

    def preview(self):
        return dict(
            ticket=self.ticket,
            container_id=self.data["id"],
            title=default_stem(self.data["id"], "Container", ".icdd"),
            rows=[i.public() for i in self.items],
            notices=self.notices,
            links=sum(r["count"] for r in self.data["linksets"]),
        )

    def select(self, q):
        if q.ticket != self.ticket:
            raise ValueError(
                "The workspace changed after preview. Reload the preview and confirm again."
            )
        publisher = unicodedata.normalize("NFC", q.publisher.strip())
        if not publisher or any(
            unicodedata.category(c) in ("Cc", "Cs", "Cn") for c in publisher
        ):
            raise ValueError("Enter the name of the publishing organisation or person.")
        selected = [
            i for i in self.items if q.reports or i.role not in ("report", "manifest")
        ]
        if set(q.names) != {i.key for i in selected}:
            raise ValueError("The list of delivery files changed. Reload the preview.")
        paths = {}
        used = set()
        for item in selected:
            path = item.folder + "/" + user_name(q.names[item.key], item.ext)
            if path.casefold() in used:
                raise ValueError("Duplicate delivery name: " + path)
            used.add(path.casefold())
            paths[item.key] = path
        return selected, paths, user_name(q.title, ".icdd"), publisher


def prepare(reg, cid):
    data = reg.snapshot(cid)
    if not data["versions"]:
        raise ValueError("Add at least one document to the active container first.")
    rows = []
    used = set()
    notices = []

    def add(key, role, source, folder, name, path, checksum, info, label):
        if path is not None and not path.is_file():
            raise ValueError("Missing source: " + source)
        ext = Path(name).suffix
        if not re.fullmatch(r"\.[a-zA-Z0-9]{1,16}", ext):
            raise ValueError("Unsupported file extension: " + name)
        stem = default_stem(name[: -len(ext)], "File", ext)
        base = stem
        n = 1
        while (folder + "/" + stem + ext).casefold() in used:
            n += 1
            stem = f"{base}_{n}"
        used.add((folder + "/" + stem + ext).casefold())
        rows.append(
            Item(key, role, source, folder, stem, ext, path, checksum, info, label)
        )

    for v in data["versions"]:
        path = reg.source(v)
        if not path:
            raise ValueError(
                "Restore this exact document version before delivery: " + v["name"]
            )
        folder = FOLDERS.get(Path(v["name"]).suffix[1:].lower(), "Other")
        add(
            v["iri"],
            "source",
            v["name"],
            DOCS + "/" + folder,
            v["name"],
            path,
            v["sha256"],
            v,
            "v" + str(v["version"]) + " · " + v["sha256"][:10],
        )

    for r, folder in reg.folders(data):
        kind = r["kind"]
        short = LINK_NAMES.get(kind, "Links")

        def attach(file, role, dest, name, label):
            p = folder / file
            if not p.is_file() and r["migrated"] and role == "report":
                p = reg.store / ".linksets" / r["run"] / file
            if not p.is_file():
                if role == "report":
                    return
                raise ValueError(
                    "Missing "
                    + file
                    + " for "
                    + r["name"]
                    + ". Regenerate this linkset."
                )
            key = r["iri"] if role == "linkset" else iri("attachment", r["iri"], file)
            add(key, role, file, dest, name, p, sha(p), r, label)

        attach(
            "Linkset.rdf",
            "linkset",
            LINKS,
            short + ".rdf",
            str(r["count"]) + " links · " + r["name"],
        )
        if kind == "fields":
            for file, role in [
                ("ResultFieldMetadata.ttl", "metadata"),
                ("ResultFieldOntology.ttl", "ontology"),
            ]:
                attach(
                    file,
                    role,
                    DOCS + "/Semantic resources",
                    file,
                    "Result fields · " + r["iri"][-8:],
                )
            if (folder / "fields.report.json").is_file():
                warnings = json.loads((folder / "fields.report.json").read_bytes()).get(
                    "warnings", []
                )
                notices.extend(str(t) for t in warnings if t not in notices)
        for file in EXTRAS:
            attach(
                file,
                "report",
                DOCS + "/Reports",
                short + "." + file,
                short + " · original report",
            )
    add(
        iri("delivery-manifest", cid),
        "manifest",
        "manifest.json",
        DOCS + "/Reports",
        "manifest.json",
        None,
        "",
        {},
        "Generated name and path map",
    )
    ticket = digest([data, [(x.key, x.checksum) for x in rows]])
    return Plan(data, rows, ticket, notices)
