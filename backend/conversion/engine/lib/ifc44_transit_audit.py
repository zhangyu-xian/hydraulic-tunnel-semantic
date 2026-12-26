# -*- coding: utf-8 -*-
"""Strict STEP transit audit, Python 2.7/3. Not a general IFC schema validator."""
from __future__ import unicode_literals
import io
import hashlib
import json
import math
import re
from ifc44_context import STORAGE, CONTEXT, FIELDS
from ifc44_group_storage import GROUP_STORAGE, GROUP_CONTEXT
from ifc44_psets import descriptor, dumps
from ifc44_transport import decode_json, PREFIX

try:
    text_type = unicode
    char_type = unichr
except NameError:
    text_type = str
    char_type = chr


class Ref(object):
    def __init__(self, value): self.id = int(value)


class Typed(object):
    def __init__(self, name, args): self.name, self.args = name, args


def decode_string(value):
    def extended(m):
        data = bytearray.fromhex(m.group(2))
        return data.decode('utf-16-be' if m.group(1) == '2' else 'utf-32-be')
    value = re.sub(r'\\X([24])\\([0-9A-Fa-f]+)\\X0\\', extended, value)
    value = re.sub(r'\\X\\([0-9A-Fa-f]{2})', lambda m: char_type(int(m.group(1), 16)), value)
    value = value.replace('\\\\', '\\')
    if re.search(r'\\(?:S|P[A-I]|X[24]?)\\', value):
        raise ValueError('不支持或损坏的 STEP 字符转义。')
    return value


class Parser(object):
    def __init__(self, text): self.s, self.i = text, 0
    def ws(self):
        while self.i < len(self.s) and self.s[self.i].isspace(): self.i += 1
    def value(self):
        self.ws()
        if self.i >= len(self.s): raise ValueError('STEP 属性截断。')
        c = self.s[self.i]
        if c == '(':
            self.i += 1; result = []; self.ws()
            if self.s[self.i] == ')': self.i += 1; return result
            while True:
                result.append(self.value()); self.ws()
                if self.s[self.i] == ')': self.i += 1; return result
                if self.s[self.i] != ',': raise ValueError('STEP 列表分隔符错误。')
                self.i += 1
        if c == "'":
            self.i += 1; out = []
            while self.i < len(self.s):
                c = self.s[self.i]; self.i += 1
                if c == "'":
                    if self.i < len(self.s) and self.s[self.i] == "'": out.append("'"); self.i += 1
                    else: return decode_string(''.join(out))
                else: out.append(c)
            raise ValueError('STEP 文本未闭合。')
        m = re.match(r'#[0-9]+|\.[A-Z_][A-Z0-9_]*\.|[+-]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?|[A-Z_][A-Z0-9_]*|[$*]', self.s[self.i:], re.I)
        if not m: raise ValueError('无法解析 STEP 属性：' + self.s[self.i:self.i + 40])
        token = m.group(); self.i += len(token)
        if token[0] == '#': return Ref(token[1:])
        if token in ('$', '*'): return None
        if token.startswith('.') and token.endswith('.'):
            return {'T': True, 'F': False}.get(token[1:-1], token[1:-1])
        if re.match(r'^[+-]?[\d.]', token): return float(token) if any(x in token.upper() for x in '.E') else int(token)
        self.ws()
        if self.i < len(self.s) and self.s[self.i] == '(': return Typed(token.upper(), self.value())
        raise ValueError('STEP 标识符缺少参数。')


def statements(text):
    start, quote, comment, i = 0, False, False, 0
    out = []
    while i < len(text):
        pair, c = text[i:i+2], text[i]
        if comment:
            if pair == '*/': comment = False; i += 2
            else: i += 1
            continue
        if not quote and pair == '/*': comment = True; i += 2; continue
        out.append(c)
        if c == "'":
            if quote and pair == "''": out.append("'"); i += 2; continue
            quote = not quote
        if c == ';' and not quote:
            yield ''.join(out); out = []
        i += 1
    if quote or comment: raise ValueError('IFC 文件字符串或注释未闭合。')
    if ''.join(out).strip(): raise ValueError('IFC 文件缺少结束分号。')


def unbox(value):
    if isinstance(value, Typed) and len(value.args) == 1: return value.args[0]
    return value


def read_step(path):
    with io.open(path, 'r', encoding='utf-8-sig') as f: text = f.read()
    data, types, schema, global_ids = {}, {}, '', {}
    keep = set(['IFCPROPERTYSINGLEVALUE', 'IFCPROPERTYSET', 'IFCRELDEFINESBYPROPERTIES',
                'IFCUNITASSIGNMENT', 'IFCSIUNIT', 'IFCCONVERSIONBASEDUNIT', 'IFCMEASUREWITHUNIT',
                'IFCRELASSIGNSTOGROUP', 'IFCRELAGGREGATES'])
    for statement in statements(text):
        s = statement.strip()
        if s.upper().startswith('FILE_SCHEMA'):
            names = Parser(s[s.index('('):]).value()
            schema = names[0][0]
        m = re.match(r'#(\d+)\s*=\s*([A-Z0-9_]+)\s*(\(.*)\s*;\s*$', s, re.I | re.S)
        if not m: continue
        ident, name = int(m.group(1)), m.group(2).upper()
        if ident in types: raise ValueError('重复的 STEP 实例编号。')
        types[ident] = name
        first = re.match(r"\(\s*'((?:[^']|'')*)'", m.group(3))
        if first:
            global_ids[ident] = decode_string(first.group(1).replace("''", "'"))
        if name in keep: data[ident] = (name, Parser(m.group(3)).value())
    if not schema or not types: raise ValueError('不是可识别的 IFC STEP 文件。')
    return schema, data, types, global_ids


def extract_psets(data):
    psets = {}
    for ident, (kind, a) in data.items():
        if kind != 'IFCPROPERTYSET': continue
        props = {}
        for ref in a[4]:
            item = data.get(ref.id)
            if not item or item[0] != 'IFCPROPERTYSINGLEVALUE': continue
            pa = item[1]
            if pa[0] in props: raise ValueError('同一中转属性集包含重复属性：' + pa[0])
            props[pa[0]] = (unbox(pa[2]), pa[3])
        psets[ident] = (a[2], props)
    objects = {}
    for kind, a in data.values():
        if kind != 'IFCRELDEFINESBYPROPERTIES': continue
        if not isinstance(a[5], Ref) or a[5].id not in psets: continue
        name, props = psets[a[5].id]
        for ref in a[4]:
            groups = objects.setdefault(ref.id, {})
            if name in groups and groups[name] != props:
                raise ValueError('对象有同名但内容不同的中转属性集：' + name)
            groups[name] = props
    return objects


def unit_factor(data, ref):
    kind, a = data[ref.id]
    if kind == 'IFCSIUNIT':
        prefixes = {None: 1, 'MILLI': .001, 'CENTI': .01, 'DECI': .1, 'KILO': 1000, 'MICRO': .000001}
        if a[2] not in prefixes: raise ValueError('未支持的 SI 前缀。')
        factor = prefixes[a[2]]
        if a[1] == 'AREAUNIT': factor **= 2
        if a[1] == 'VOLUMEUNIT': factor **= 3
        return factor
    if kind == 'IFCCONVERSIONBASEDUNIT':
        _, measure = data[a[3].id]
        return float(unbox(measure[0])) * unit_factor(data, measure[1])
    raise ValueError('不支持的单位对象：' + kind)


def measure_factor(data, native, explicit):
    if explicit is not None: return unit_factor(data, explicit)
    required = {'LENGTH':'LENGTHUNIT', 'AREA':'AREAUNIT', 'VOLUME':'VOLUMEUNIT', 'ANGLE':'PLANEANGLEUNIT'}[native]
    factors = []
    for kind, a in data.values():
        if kind == 'IFCUNITASSIGNMENT':
            for ref in a[0]:
                item = data.get(ref.id)
                if item and item[0] in ('IFCSIUNIT', 'IFCCONVERSIONBASEDUNIT') and item[1][1] == required:
                    factors.append(unit_factor(data, ref))
    if len(set(factors)) != 1: raise ValueError('项目单位缺失或不唯一：' + required)
    return factors[0]


def audit(path, baseline, catalog, alignment_recovery_keys=()):
    if baseline.get('format_version') == 5:
        from ifc44_generic_audit import audit_generic
        return audit_generic(path, baseline, catalog, alignment_recovery_keys)
    if alignment_recovery_keys:
        raise ValueError("外部几何补充需要格式 5 的内嵌映射清单。")
    schema, data, types, global_ids = read_step(path)
    errors, matches = [], []
    checks = dict(located_objects=0, target_fields_verified=0, manifests_verified=0, contexts_verified=0,
                  property_values_verified=0, expected_property_values=sum(len(r['manifest']['records']) for r in baseline.get('elements', [])))
    if not schema.upper().startswith('IFC4X3'):
        errors.append('预期 IFC4.3 中转文件，实际为 ' + schema)
    if baseline.get('format_version') not in (3,4) or baseline.get('psd_sha256') != catalog.metadata['psd_sha256']:
        raise ValueError('预期清单版本或 PSD 哈希不匹配。')
    from ifc44_context import build_baseline
    build_baseline(baseline['elements'], catalog,allow_groups=baseline.get('format_version')==4)
    objects = extract_psets(data)
    indexed = {}
    for ident, groups in objects.items():
        props = groups.get(GROUP_CONTEXT, {}) or groups.get(CONTEXT, {})
        source = props.get('SourceKey', (None, None))[0]
        if source:
            if source in indexed: errors.append('一个源构件对应多个 IFC 对象，需人工处理：' + source)
            indexed[source] = (ident, groups)
    native_members={}
    for kind,args in data.values():
        if kind=='IFCRELASSIGNSTOGROUP':
            native_members.setdefault(args[6].id,set()).update(x.id for x in args[4])
        elif kind=='IFCRELAGGREGATES':
            native_members.setdefault(args[4].id,set()).update(x.id for x in args[5])
    from ifc44_group_records import records_by_member,REFERENCE_PSET,empty_reference,recover_group_rows
    group_records=records_by_member(baseline) if baseline.get('format_version')==4 else {}
    proven_groups=set()
    actual_carriers={}
    checks['group_record_carriers_verified']=0
    for key,expected_record in group_records.items():
        if key not in indexed:continue
        actual=indexed[key][1].get(REFERENCE_PSET,{}).get('Records',('',None))[0]
        try:
            record=decode_json(actual) if actual else empty_reference(baseline.get('group_reference_format',1))
            actual_carriers[key]=record
            if record!=expected_record:raise ValueError('Records differ')
            if expected_record['groups']:
                checks['group_record_carriers_verified']+=1
                proven_groups.update(r['source_key'] for r in record['groups'])
        except Exception:errors.append(key+': 可导出组记录缺失或与清单不一致。')
    checks['distributed_group_records_reconstructed']=0
    if baseline.get('group_reference_format')==2:
        try:
            recovered=recover_group_rows(actual_carriers)
            wanted=sorted((r for r in baseline['elements'] if r.get('source_kind')=='model_group'),key=lambda r:r['source_key'])
            if dumps(recovered)!=dumps(wanted):raise ValueError('Reconstructed group rows differ')
            checks['distributed_group_records_reconstructed']=len(recovered)
        except Exception as error:errors.append('分布式组记录无法完整恢复：'+text_type(error))
    # Hidden group fields are not assumed exportable. Resolve native groups from
    # exact direct-member identities, bottom-up for nested Revit model groups.
    pending=[r for r in baseline['elements'] if r.get('source_kind')=='model_group' and r['source_key'] not in indexed]
    claimed=set(value[0] for value in indexed.values())
    while pending:
        progressed=False
        for row in list(pending):
            members=row['manifest']['group_membership']['members']
            if not all(k in indexed for k in members):continue
            expected_ids=set(indexed[k][0] for k in members)
            candidates=[]
            for ident,ids in native_members.items():
                name=next((n for n in catalog.schema.entities if n.upper()==types.get(ident)),None)
                chain=catalog.schema.ancestors(name) if name else []
                if ident not in claimed and ids==expected_ids and any(c in chain for c in ('IfcGroup','IfcElementAssembly')):
                    candidates.append(ident)
            if len(candidates)==1:
                indexed[row['source_key']]=(candidates[0],objects.get(candidates[0],{}));claimed.add(candidates[0])
                pending.remove(row);progressed=True
            elif len(candidates)>1:
                errors.append(row['source_key']+': 多个源 IFC 组具有相同成员，无法唯一定位。')
                pending.remove(row);progressed=True
        if not progressed:break
    expected_keys = set(x['source_key'] for x in baseline['elements'])
    if baseline.get('_generic_physical_subset'):
        indexed = dict((k, v) for k, v in indexed.items() if k in expected_keys)
    for extra in set(indexed) - expected_keys:
        errors.append('IFC 包含不在本清单内的已标记构件；清单可能过期：' + extra)
    for row in baseline['elements']:
        source = row['source_key']
        if source not in indexed:
            errors.append('缺少构件或 SourceKey 未导出：' + source); continue
        ident, groups = indexed[source]
        checks['located_objects'] += 1
        start = len(errors)
        source_name = next((n for n in catalog.schema.entities if n.upper() == types.get(ident)), None)
        source_chain=catalog.schema.ancestors(source_name) if source_name else []
        if row.get('source_kind')=='model_group':
            if not any(x in source_chain for x in ('IfcGroup','IfcElementAssembly')):
                errors.append(source+': 模型组的源 IFC 对象不是组/系统或装配体。')
        elif 'IfcElement' not in source_chain:
            errors.append(source + ': 源 IFC 对象不是可识别的实体构件')
        if row.get('source_kind')=='model_group':
            if source not in proven_groups:
                errors.append(source+': 未从物理成员取得完整、匹配的组记录。')
            else:
                checks['target_fields_verified']+=1;checks['manifests_verified']+=1;checks['contexts_verified']+=1
                checks['property_values_verified']+=len(row['manifest']['records'])
            if len(errors)==start and global_ids.get(ident):
                matches.append(dict(source_key=source,ifc_id=ident,source_ifc_class=types[ident],source_global_id=global_ids[ident]))
            elif not global_ids.get(ident):errors.append(source+': 源 IFC GlobalId 缺失')
            continue
        storage = groups.get(GROUP_STORAGE, {}) if row.get('source_kind')=='model_group' else groups.get(STORAGE, {})
        target_start = len(errors)
        want = {'TargetEntity':row['target']['entity'], 'TargetPredefinedType':row['target']['predefined'],
                'TargetObjectType':row['target']['object_type'], 'SchemaIdentifier':row['target']['schema']}
        for key, value in want.items():
            # Empty optional text may legitimately be omitted by the exporter.
            actual = storage.get(key, ('', None))[0]
            if actual is None: actual = ''
            if actual != value: errors.append(source + ': 目标字段不一致 ' + key)
        if len(errors) == target_start: checks['target_fields_verified'] += 1
        try:
            payload = decode_json(storage['Manifest'][0])
            if payload != row['manifest']: errors.append(source + ': Manifest 与导出前不一致')
            else: checks['manifests_verified'] += 1
        except Exception:
            actual_manifest = storage.get('Manifest', ('', None))[0]
            hint = ('；实际导出值为 entity，疑似 JSON 被 IFC 参数表达式解析，请更新插件并重新导出准备' if actual_manifest == 'entity' else '')
            errors.append(source + ': Manifest 缺失或不是有效 JSON' + hint)
        context_start = len(errors)
        context = groups.get(GROUP_CONTEXT, {}) if row.get('source_kind')=='model_group' else groups.get(CONTEXT, {})
        for key, value in row['context'].items():
            actual = context.get(key, ('', None))[0]
            if actual is None: actual = ''
            if actual != value: errors.append(source + ': 归属字段不一致 ' + key)
        if len(errors) == context_start: checks['contexts_verified'] += 1
        for key, record in row['manifest']['records'].items():
            pset, propname = key.rsplit('.', 1)
            props = groups.get(('GHT44_' if row.get('source_kind')=='model_group' else 'HT44_') + pset[5:], {})
            if propname not in props:
                errors.append(source + ': 缺少中转属性 ' + key); continue
            actual, explicit = props[propname]
            prop = catalog.property(pset, propname); d = descriptor(prop, catalog.schema)
            expected = record['value']
            try:
                if d['mode'] == 'json' or d['mode'] == 'enum' and isinstance(expected, list):
                    equal = decode_json(actual) == expected
                elif d['native'] in ('LENGTH', 'AREA', 'VOLUME', 'ANGLE'):
                    expected_factor = {'LENGTH':.001, 'AREA':1, 'VOLUME':1, 'ANGLE':math.pi / 180}[d['native']]
                    a = float(actual) * measure_factor(data, d['native'], explicit)
                    b = expected * expected_factor
                    equal = abs(a - b) <= max(1e-8, abs(b) * 1e-7)
                elif d['mode'] in ('number', 'integer'):
                    equal = abs(float(actual) - expected) <= max(1e-8, abs(expected) * 1e-7)
                else:
                    if actual != expected and isinstance(actual, text_type) and actual.startswith(PREFIX):
                        actual = decode_json(actual)
                    equal = actual == expected
                if not equal: errors.append(source + ': 属性值不一致 ' + key)
                else: checks['property_values_verified'] += 1
            except Exception as error:
                errors.append(source + ': 属性值无法核验 ' + key + ': ' + text_type(error))
        if len(errors) == start:
            if not global_ids.get(ident):
                errors.append(source + ': 源 IFC GlobalId 缺失')
            else:
                matches.append({'source_key':source, 'ifc_id':ident, 'source_ifc_class':types[ident],
                                'source_global_id':global_ids[ident]})
    checks['expected_group_memberships']=sum(r.get('source_kind')=='model_group' for r in baseline['elements'])
    checks['group_memberships_verified']=0
    for row in baseline['elements']:
        if row.get('source_kind')!='model_group' or row['source_key'] not in indexed:continue
        group_id=indexed[row['source_key']][0]
        members=row['manifest']['group_membership']['members']
        expected_ids=set(indexed[k][0] for k in members if k in indexed)
        if len(expected_ids)!=len(members) or native_members.get(group_id,set())!=expected_ids:
            errors.append(row['source_key']+': 源 IFC 模型组成员关系缺失或与 Revit 清单不一致。')
            matches=[m for m in matches if m['source_key']!=row['source_key']]
        else:checks['group_memberships_verified']+=1
    with open(path, 'rb') as stream:
        ifc_hash = hashlib.sha256(stream.read()).hexdigest()
    from ifc44_context_graph import collect_registry
    from ifc44_context_properties import validate_registry
    registry = collect_registry([r['context'] for r in baseline['elements']], catalog.schema)
    checks['expected_context_property_values'] = validate_registry(registry, catalog)
    checks['context_property_payload_verified'] = not errors
    return {'passed':not errors, 'ifc_schema':schema, 'ifc_sha256':ifc_hash,
            'baseline_sha256':hashlib.sha256(dumps(baseline).encode('utf-8')).hexdigest(), 'expected_count':len(expected_keys),
            'verified_count':len(matches), 'errors':errors, 'matches':matches, 'checks':checks,
            'scope':'Transit preservation only; not geometry equivalence or EXPRESS validation.'}
