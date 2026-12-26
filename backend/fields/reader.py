"""根据表头区分有限元结果，按流读取原件，预览行数不参与计算。"""

import csv
import io
import json
import shutil
import uuid
from pathlib import Path
from contextlib import contextmanager

MAX_RESULT = 512 * 1024**2
SAMPLE = 500
KEYS = {"frame_id", "instance", "node_label", "element_label", "integration_point", "section_point"}


def detect(source):
    # 只接受明确的键列，不按文件名或模型名称判断。
    try:
        line = source.readline(32768).decode("utf-8-sig")
        for sep in (",", "\t", ";", "|"):
            h = {s.strip() for s in next(csv.reader([line], delimiter=sep))}
            if "frame_id" not in h:
                continue
            if "instance" in h and ("node_label" in h or "element_label" in h):
                return ("nodal" if "node_label" in h else "element", sep)
            if "step_name" in h or "run_id" in h or "frame_index" in h:
                return ("frames", sep)
    except (UnicodeError, StopIteration, csv.Error):
        pass
    finally:
        source.seek(0)
    return None


@contextmanager
def rows(path):
    with path.open("rb") as raw:
        kind = detect(raw)
        if not kind:
            raise ValueError(
                "Expected a UTF-8 table with frame_id and result keys or frame details."
            )
        with io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as text:
            r = csv.reader(text, delimiter=kind[1], strict=True)
            h = [s.strip() for s in next(r)]
            if not all(h) or len(set(h)) != len(h) or len(h) > 128 or max(map(len, h)) > 100:
                raise ValueError("Use 1–128 unique non-empty headers, up to 100 characters each.")

            def records():
                for row in r:
                    if not row:
                        continue
                    if len(h) != len(row) or any(len(x) > 512 or "\x00" in x for x in row):
                        raise ValueError(
                            f"Line {r.line_num}: check column count or entries over 512 characters."
                        )
                    yield r.line_num, row

            yield kind[0], h, records()


def import_result(store, name, source):
    from tempfile import mkdtemp

    temp = Path(mkdtemp(dir=store, prefix=".csv-"))
    try:
        path = temp / "original"
        source.seek(0, 2)
        if source.tell() > MAX_RESULT:
            raise ValueError("Result CSV limit is 512 MiB per file.")
        source.seek(0)
        with path.open("wb") as out:
            shutil.copyfileobj(source, out, 1024**2)
        sample = []
        count = 0
        scopes = set()
        with rows(path) as (role, h, records):
            inst = h.index("instance") if role != "frames" else None
            for _, row in records:
                if count < SAMPLE:
                    sample.append(row)
                count += 1
                if inst is not None:
                    scopes.add(row[inst].strip())
                if len(scopes) > 2000 or count > 8_000_000:
                    raise ValueError("Limit per file is 2,000 instances and 8 million rows.")
        preview = dict(
            kind="table", sheets=[dict(name="Data", columns=h, rows=sample, total=count)]
        )
        meta = dict(
            name=name,
            size=path.stat().st_size,
            format=Path(name).suffix[1:].upper(),
            kind="table",
            result_role=role,
            result_rows=count,
            scopes=sorted(scopes),
            components=[c for c in h if c not in KEYS] if inst is not None else [],
        )
        for key, value in [("preview", preview), ("meta", meta)]:
            (temp / (key + ".json")).write_text(
                json.dumps(value, ensure_ascii=False), encoding="utf8"
            )
        fid = uuid.uuid4().hex
        temp.rename(store / fid)
        return dict(meta, id=fid, sample=False)
    except csv.Error as exc:
        raise ValueError("Invalid result CSV: " + str(exc)) from exc
    finally:
        shutil.rmtree(temp, ignore_errors=True)
