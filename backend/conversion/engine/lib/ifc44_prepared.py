"""Integrity checks for Prepare Export / Audit IFC 5.6.
Verify the files against one another AND against the source project envelope.
No path in an uploaded audit is followed. All inputs come from project.json.
"""
from pathlib import Path
import hashlib
import json
import math

from ifc44_psets import dumps


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


class DecimalToken(float):
    # IronPython often writes 17 significant digits where CPython emits fewer.
    # Retain the exact number lexeme in hashes without rounding any coordinate.
    def __new__(cls, text):
        value = super().__new__(cls, text)
        if not math.isfinite(value):
            raise ValueError('Nonfinite geometry value')
        value.token = text
        return value


def canonical(value):
    if isinstance(value, DecimalToken):
        return value.token
    if isinstance(value, dict):
        return '{' + ','.join(dumps(k) + ':' + canonical(value[k]) for k in sorted(value)) + '}'
    if isinstance(value, list):
        return '[' + ','.join(map(canonical, value)) + ']'
    return dumps(value)


def object_hook(items):
    result = dict(items)
    if len(items) != len(result):
        raise ValueError('Duplicate JSON field in export data')
    return result


def hashes(value):
    return {sha(canonical(value).encode()), sha(dumps(value).encode())}


def load_json(path):
    raw = Path(path).read_bytes()
    val = json.loads(raw.decode('utf-8-sig'), parse_float=DecimalToken, object_pairs_hook=object_hook)
    if not isinstance(val, dict):
        raise ValueError('Expected JSON object in '+str(path))
    return val, raw


def keyed(seq, label):
    index = {}
    for row in seq:
        key = row.get('source_key')
        if not key or key in index:
            raise ValueError(label+' missing/duplicate SourceKey '+str(key))
        index[key] = row
    return index


def packages(config, baseline, report):
    """Return the selected bytes, plus proof to compare with independently located IFC objects."""
    inputs = {}
    for name in ('geometry_json','recovery_json','audit_json'):
        path = getattr(config,name,None)
        if path is not None:
            inputs[name] = load_json(path)
    if config.geometry_sha256 and ('geometry_json' not in inputs or
            sha(inputs['geometry_json'][1]) != config.geometry_sha256):
        raise ValueError('Project geometry_sha256 differs from input supplement.')
    selected = inputs.get('geometry_json')
    if selected and 'source_ifc_sha256' in selected[0] and 'geometry_sha256' in selected[0]:
        if 'recovery_json' in inputs:
            raise ValueError('Duplicate Recovery input')
        inputs['recovery_json'] = inputs.pop('geometry_json')
    full = inputs.get('geometry_json')
    recovery = inputs.get('recovery_json')
    audit = inputs.get('audit_json')
    rows = keyed(baseline['elements'], 'Mapping')
    snaps = {k:r['geometry_snapshot'] for k,r in rows.items() if r.get('geometry_snapshot')}
    meta = baseline.get('geometry_capture',{})
    if not (snaps or meta or audit or recovery):
        return (selected[1] if selected else None), None
    if not full and not recovery and snaps:
        raise ValueError('本次映射含几何快照，请提供匹配的 geometry_json 或 recovery_json。')
    source_hash = report['input_sha256']
    expected_hash = meta.get('sha256')
    def bind(value):
        nonlocal expected_hash
        if not value or (expected_hash and value != expected_hash):
            raise ValueError('Geometry SHA256 mismatch across Prepare Export / Audit IFC files')
        expected_hash = value

    def check_objects(data):
        if (data.get('version'),data.get('length_unit'),data.get('coordinate_frame')) != (1,'mm','RevitInternal'):
            raise ValueError('Expected Prepare Export v1 geometry in RevitInternal mm')
        if meta and data.get('axis_policy') != meta.get('axis_policy'):
            raise ValueError('Axis policy differs from the prepared manifest')
        index = keyed(data['objects'], 'Geometry')
        for k,obj in index.items():
            snap = snaps.get(k)
            if (not snap or obj.get('entity') != rows[k]['target']['entity'] or
                    obj.get('kind') != snap['kind'] or snap['sha256'] not in hashes(obj)):
                raise ValueError('Geometry snapshot mismatch for SourceKey '+k)
        return set(index)

    status = dict(files={k:sha(x[1]) for k,x in inputs.items()}, snapshot_count=len(snaps))
    report['prepared_files'] = status
    if audit:
        a = audit[0]
        if (a.get('passed') is not True or a.get('errors') != [] or a.get('unmatched_element_keys') != []
                or a.get('ifc_sha256') != source_hash or not a.get('checks',{}).get('generic_envelope_verified')
                or a.get('verified_count') != len(rows) or a.get('expected_count') != len(rows)):
            raise ValueError('Audit IFC failed, incomplete, or belongs to a different IFC')
        if config.expected_json and a.get('baseline_sha256') not in hashes(load_json(config.expected_json)[0]):
            raise ValueError('Audit IFC baseline_sha256 differs from expected_json')
        if meta and a.get('geometry_summary') != meta.get('summary'):
            raise ValueError('Audit IFC geometry inventory differs from expected_json')
        bind(a['geometry_sha256'])
    if recovery:
        data = recovery[0]
        if data.get('source_ifc_sha256') != source_hash:
            raise ValueError('Recovery source_ifc_sha256 differs from input IFC')
        bind(data.get('geometry_sha256'))
        status['recovery_count'] = len(check_objects(data))
    if full:
        data = full[0]
        if expected_hash and expected_hash not in hashes(data):
            raise ValueError('Prepare Export geometry SHA256 mismatch')
        if check_objects(data) != set(snaps):
            raise ValueError('Geometry keys differ from embedded snapshots')
        if recovery and any(data.get(f) != recovery[0].get(f) for f in ('sampling','axis_policy')):
            raise ValueError('Geometry / Recovery capture settings differ')
        if audit and data.get('issues') != audit[0].get('geometry_issues'):
            raise ValueError('Audit IFC issues do not match Geometry')
        if data.get('objects') == []:
            selected = None  # Native-only project, no dummy geometry required.
    else:
        selected = recovery
    status.update(geometry_sha256=expected_hash,expected_checked=bool(config.expected_json),
                  audit_checked=bool(audit),full_checked=bool(full),recovery_checked=bool(recovery))
    proof = (audit[0] if audit else None,
             set(keyed(recovery[0]['objects'],'Recovery')) if recovery else None)
    return (selected[1] if selected else None), proof


def reconcile(proof, source, missing, report):
    if proof is None:
        return
    audit, recovery = proof
    keys = set(missing)
    if recovery is not None and recovery != keys:
        raise ValueError('Recovery keys do not equal the missing products in the source IFC')
    if audit is not None:
        if (len(audit['recovery_keys']) != len(keys) or set(audit['recovery_keys']) != keys
                or audit['recovery_count'] != len(keys)
                or audit['native_verified_count'] != len(source['matches'])
                or keyed(audit['matches'],'Audit') != keyed(source['matches'],'IFC')
                or audit['embedded_count'] != len(source.get('embedded_objects',[]))
                or keyed(audit['embedded_objects'],'Audit') != keyed(source.get('embedded_objects',[]),'IFC')):
            raise ValueError('Audit IFC membership differs from independent IFC check')
    report['prepared_files'].update(reconciled=True,native_matches=len(source['matches']),
                                    externally_recovered=len(keys))
