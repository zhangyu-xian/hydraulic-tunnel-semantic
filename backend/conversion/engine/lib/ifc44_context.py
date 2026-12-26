# -*- coding: utf-8 -*-
"""Context contract and export baseline. Pure Python 2.7/3."""
from __future__ import unicode_literals
import hashlib
import uuid
from ifc44_psets import NAMESPACE, dumps, validate_record

FIELD_KEYS = [
    ('IFC44_SourceKey', 'SourceKey'),
    ('IFC44_ContextGraph', 'ContextGraph'),
    ('IFC44_SystemId', 'SystemId'), ('IFC44_SystemName', 'SystemName'),
    ('IFC44_SystemEntity', 'SystemEntity'), ('IFC44_SystemPredefinedType', 'SystemPredefinedType'),
    ('IFC44_TunnelPartId', 'TunnelPartId'), ('IFC44_TunnelPartName', 'TunnelPartName'),
    ('IFC44_TunnelPartEntity', 'TunnelPartEntity'), ('IFC44_TunnelPartPredefinedType', 'TunnelPartPredefinedType'),
    ('IFC44_TunnelPartUsageType', 'TunnelPartUsageType'),
    ('IFC44_TunnelId', 'TunnelId'), ('IFC44_TunnelName', 'TunnelName'),
    ('IFC44_TunnelEntity', 'TunnelEntity'), ('IFC44_TunnelPredefinedType', 'TunnelPredefinedType'),
]
FIELDS = [(name, str(uuid.uuid5(NAMESPACE, name)), key) for name, key in FIELD_KEYS]
STORAGE = 'HydraulicTunnel_IFC44Storage'
CONTEXT = 'HydraulicTunnel_IFC44Context'


def validate_context(context, schema, optional=False):
    if context.get('ContextGraph'):
        from ifc44_context_graph import graph_for_context
        if not context.get('SourceKey'): raise ValueError('缺少来源键。')
        if any(context.get(k) for k in context if k.startswith(('Tunnel', 'System'))):
            raise ValueError('交互归属图与旧编号字段不能同时生效，请在归属窗口重新写入。')
        graph_for_context(context, schema)
        return True
    if optional and not any(context.get(k) for k in context if k.startswith('Tunnel')):
        if not context.get('SourceKey'): raise ValueError('缺少来源键。')
        if context.get('SystemId'):
            if not context.get('SystemName') or context.get('SystemEntity') != 'IfcBuiltSystem': raise ValueError('系统归属信息不完整。')
            schema.validate_choice('IfcBuiltSystem',context.get('SystemPredefinedType',''),'')
        elif any(context.get(k) for k in ('SystemName','SystemEntity','SystemPredefinedType')):
            raise ValueError('系统信息不完整。')
        return True
    def need(key):
        if not context.get(key, '').strip():
            raise ValueError('缺少归属字段：' + key)
    for key in ('SourceKey', 'TunnelPartId', 'TunnelPartName', 'TunnelId', 'TunnelName'):
        need(key)
    if context.get('TunnelPartEntity') != 'IfcTunnelPart' or context.get('TunnelEntity') != 'IfcTunnel':
        raise ValueError('洞段和父隧洞的实体标记不正确。')
    for entity, key in [('IfcTunnelPart', 'TunnelPartPredefinedType'), ('IfcTunnel', 'TunnelPredefinedType')]:
        schema.validate_choice(entity, context.get(key, ''), '')
    if context.get('TunnelPartUsageType') not in schema.enums.get('IfcFacilityUsageEnum', []):
        raise ValueError('请选择有效的 IfcFacilityUsageEnum。')
    if context.get('SystemId'):
        need('SystemName')
        if context.get('SystemEntity') != 'IfcBuiltSystem':
            raise ValueError('系统实体必须是 IfcBuiltSystem。')
        schema.validate_choice('IfcBuiltSystem', context.get('SystemPredefinedType', ''), '')
    elif any(context.get(k) for k in ('SystemName', 'SystemEntity', 'SystemPredefinedType')):
        raise ValueError('系统信息不完整：有系统信息但没有编号。')
    return True


def build_baseline(rows, catalog, allow_groups=False):
    if allow_groups:
        from ifc44_hierarchy import build_hierarchical_baseline
        return build_hierarchical_baseline(rows,catalog)
    if not rows:
        raise ValueError('没有已映射的实体构件。')
    seen, parts, tunnels, systems = set(), {}, {}, {}
    for row in rows:
        t, c = row['target'], row['context']
        catalog.schema.validate_choice(t['entity'], t['predefined'], t['object_type'])
        if 'IfcElement' not in catalog.schema.ancestors(t['entity']):
            raise ValueError('归属成员必须是实体构件：' + t['entity'])
        if t['schema'] != catalog.schema.schema_name:
            raise ValueError('目标模式不一致。')
        validate_context(c, catalog.schema)
        if row['source_key'] != c['SourceKey']:
            raise ValueError('源构件键不一致。')
        if c['SourceKey'] in seen:
            raise ValueError('重复的源构件键：' + c['SourceKey'])
        seen.add(c['SourceKey'])
        if t['entity'] == 'IfcGroundReinforcementElement' and t['predefined'] == 'BOLT' and not c.get('SystemId'):
            raise ValueError('锚杆尚未指定支护系统：' + c['SourceKey'])
        def consistent(index, ident, definition):
            if ident in index and index[ident] != definition:
                raise ValueError('相同编号的归属定义冲突：' + ident)
            index[ident] = definition
        consistent(tunnels, c['TunnelId'], [c['TunnelName'], c['TunnelPredefinedType']])
        consistent(parts, c['TunnelPartId'], [c['TunnelPartName'], c['TunnelPartPredefinedType'], c['TunnelPartUsageType'], c['TunnelId']])
        if c.get('SystemId'):
            # A system can serve multiple parts; its own definition must stay consistent.
            consistent(systems, c['SystemId'], [c['SystemName'], c['SystemPredefinedType']])
        payload = row['manifest']
        if payload.get('format_version') not in (2, 3) or any(payload.get(k) != t[k] for k in ('schema', 'entity', 'predefined')):
            raise ValueError('属性清单与当前目标实体不一致，请重新导出准备。')
        if payload.get('psd_sha256') != catalog.metadata['psd_sha256']:
            raise ValueError('属性目录哈希不一致。')
        registry = getattr(catalog, 'parameter_registry', None)
        if registry is not None:
            if payload.get('parameter_catalog_sha256') != registry.sha256 or payload.get('unit_contract_sha256') != registry.units_sha256:
                raise ValueError('共享参数目录或单位约定已变化，请重新准备。')
            if payload.get('entity_catalog_sha256') != catalog.schema.catalog_sha256:
                raise ValueError('实体目录版本不一致，请重新准备。')
            if set(payload.get('native_keys', [])) != set(payload.get('native_sources', {})):
                raise ValueError('原生参数来源清单不完整。')
            if not set(payload.get('native_keys', [])).issubset(payload['records']):
                raise ValueError('原生参数未完整记录在属性快照中。')
        for key, record in payload['records'].items():
            pset, prop = key.rsplit('.', 1)
            if pset not in catalog.applicable(t['entity'], t['predefined']):
                raise ValueError('存在不适用的属性：' + key)
            if validate_record(catalog.property(pset, prop), record['value'], record['unit'], catalog.schema) != record:
                raise ValueError('属性记录未规范化：' + key)
    return {'format_version': 3, 'schema': catalog.schema.schema_name,
            'psd_sha256': catalog.metadata['psd_sha256'], 'elements': rows,
            'scope': 'All mapped local IfcElement occurrences; unmapped model objects are not included.'}


def export_definition(baseline, catalog):
    from ifc44_psets import BOLT_DIAMETER_KEY, BOLT_DIAMETER_TRANSIT_NAME, descriptor, parameter_name
    from ifc44_property_transit import identity, VERSION as TRANSIT_VERSION
    lines = ['# IFC44Semantic v5; element/type effective values and invisible model-group carriers.']
    scopes = [('element', STORAGE, CONTEXT, 'IfcElement', lambda name: name, 'HT44_')]
    for kind, storage, context, classes, paramname, prefix in scopes:
        lines.append('PropertySet:\t'+storage+'\tI\t'+classes)
        for prop, name in [('Manifest','IFC44_PsetManifest'), ('TargetEntity','IFC44_TargetEntity'),
                           ('TargetPredefinedType','IFC44_PredefinedType'), ('TargetObjectType','IFC44_ObjectType'),
                           ('SchemaIdentifier','IFC44_SchemaIdentifier')]:
            lines.append(prop+'\tText\t'+paramname(name))
        lines.append('PropertySet:\t'+context+'\tI\t'+classes)
        for name, guid, key in FIELDS: lines.append(key+'\tText\t'+paramname(name))
        used, mappings = {}, {}
        for row in baseline['elements']:
            if (row.get('source_kind')=='model_group') != (kind=='model_group'): continue
            payload = row['manifest']
            for key in payload['records']:
                pset, prop = key.rsplit('.', 1)
                used.setdefault(pset, set()).add(prop)
                if payload.get('property_transit_version') == TRANSIT_VERSION:
                    name = identity(key)[0]
                elif key == BOLT_DIAMETER_KEY and payload.get('bolt_diameter_transit'):
                    name = BOLT_DIAMETER_TRANSIT_NAME  # Existing v5.2.3 baseline.
                else:
                    name = parameter_name(pset, prop)
                if key in mappings and name != mappings[key]:
                    raise ValueError('清单混用了不同版本的属性导出字段，请重新执行导出准备：' + key)
                mappings[key] = name
        for pset in sorted(used):
            lines.append('PropertySet:\t'+prefix+pset[5:]+'\tI\t'+classes)
            for prop in sorted(used[pset]):
                native = descriptor(catalog.property(pset, prop), catalog.schema)['native']
                datatype = {'LENGTH':'Length', 'AREA':'Area', 'VOLUME':'Volume', 'ANGLE':'PlaneAngle',
                            'YESNO':'Boolean', 'INTEGER':'Integer', 'NUMBER':'Real'}.get(native, 'Text')
                lines.append(prop+'\t'+datatype+'\t'+paramname(mappings[pset + '.' + prop]))
    if any(r.get('source_kind')=='model_group' for r in baseline['elements']):
        from ifc44_group_records import REFERENCE_PSET,REFERENCE_NAME
        lines.extend(['PropertySet:\t'+REFERENCE_PSET+'\tI\tIfcElement','Records\tText\t'+REFERENCE_NAME])
    if baseline.get('format_version') == 5:
        from ifc44_generic_transport import export_lines
        lines.extend(export_lines(baseline))
    return '\n'.join(lines)+'\n'
