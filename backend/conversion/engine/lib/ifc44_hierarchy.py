# -*- coding: utf-8 -*-
"""V5 baseline for physical objects and mapped Revit model groups."""
from __future__ import unicode_literals
from ifc44_psets import validate_record
from ifc44_selection import validate_target, relation_for, entity_kind, occurrence_for_type


def validate_payload(row, catalog):
    target, payload = row['target'], row['manifest']
    if payload.get('format_version') not in (2, 3) or any(payload.get(k) != target[k] for k in ('schema','entity','predefined')):
        raise ValueError('属性快照与目标不一致。')
    if payload.get('psd_sha256') != catalog.metadata['psd_sha256']:
        raise ValueError('PSD 哈希不一致。')
    registry = getattr(catalog, 'parameter_registry', None)
    if registry is not None:
        if payload.get('parameter_catalog_sha256') != registry.sha256 or payload.get('unit_contract_sha256') != registry.units_sha256:
            raise ValueError('共享参数目录或单位协议已变化。')
        if payload.get('entity_catalog_sha256') != catalog.schema.catalog_sha256:
            raise ValueError('实体目录版本不一致。')
        if set(payload.get('native_keys', [])) != set(payload.get('native_sources', {})) or not set(payload.get('native_keys', [])).issubset(payload['records']):
            raise ValueError('原生参数来源清单不完整。')
    for key, record in payload['records'].items():
        pset, prop = key.rsplit('.',1)
        if pset not in catalog.applicable(target['entity'],target['predefined']): raise ValueError('不适用属性：'+key)
        if validate_record(catalog.property(pset,prop),record['value'],record['unit'],catalog.schema) != record:
            raise ValueError('属性记录未规范化：'+key)
    target_type = payload.get('target_type', {})
    if target_type:
        validate_target(catalog.schema,target_type,'type')
        if occurrence_for_type(catalog.schema,target_type['entity']) != target['entity']:
            raise ValueError('构件目标与其族类型目标不对应，请同步实例映射或类型映射。')


def build_hierarchical_baseline(rows, catalog):
    from ifc44_context import validate_context
    from ifc44_context_graph import collect_registry, graph_for_context, support_assigned, validate_member
    if not rows: raise ValueError('没有已映射的构件或模型组。')
    indexed = {}
    for row in rows:
        key = row['source_key']
        if not key or key in indexed: raise ValueError('来源键缺失或重复。')
        indexed[key] = row
        host = 'group' if row.get('source_kind') == 'model_group' else row.get('source_kind', 'element')
        validate_target(catalog.schema,row['target'],host)
        if key != row['context'].get('SourceKey'): raise ValueError('来源键与归属记录不一致。')
        validate_context(row['context'],catalog.schema,optional=True)
        validate_member(row['context'],catalog.schema,row['target']['entity'])
        validate_payload(row,catalog)
    edges, containers, supports = {}, {}, set()
    for key, row in indexed.items():
        membership = row['manifest'].get('group_membership')
        if row.get('source_kind') != 'model_group':
            if membership: raise ValueError('普通构件不能携带模型组成员清单。')
            continue
        if not membership or membership.get('format_version') not in (1, 2):
            raise ValueError('模型组成员清单缺失或为空：'+key)
        intent = membership.get('format_version') == 2
        members = membership['members']
        if not intent and not members: raise ValueError('模型组成员清单为空：'+key)
        if intent:
            unmapped = membership.get('unmapped_members', [])
            if len(unmapped) != len(set(unmapped)) or key in unmapped or any(m in indexed for m in unmapped):
                raise ValueError('未映射组成员清单不一致。')
            if set(unmapped).intersection(members): raise ValueError('组成员重复。')
            if set(membership.get('pending_relations',{})) != set(m for m in members if not membership['relations'].get(m)):
                raise ValueError('待补充关系清单不一致。')
        if len(members) != len(set(members)): raise ValueError('模型组成员重复。')
        if set(membership.get('relations',{})) != set(members): raise ValueError('组成员与关系索引不一致。')
        if key in members or any(m not in indexed for m in members): raise ValueError('模型组成员未映射、已删除或包含自身。')
        chain = catalog.schema.ancestors(row['target']['entity'])
        if not intent and 'IfcFacilityPart' in chain and membership.get('usage_type') not in catalog.schema.enums['IfcFacilityUsageEnum']:
            raise ValueError('空间分段需要有效 UsageType：'+key)
        edges[key] = members
        for m in members:
            try: relation = relation_for(catalog.schema,row['target']['entity'],indexed[m]['target']['entity'])
            except ValueError:
                if not intent: raise
                relation = ''
            if membership.get('relations',{}).get(m) != relation: raise ValueError('目标成员关系不一致。')
            if relation == 'IfcRelContainedInSpatialStructure':
                if m in containers and containers[m] != key: raise ValueError('物理构件被分配到多个直接空间容器。')
                containers[m] = key
            if row['target']['entity'] == 'IfcBuiltSystem' and row['target']['predefined'] == 'TUNNEL_SUPPORT': supports.add(m)
    def visit(key, stack):
        if key in stack: raise ValueError('组成员关系形成循环。')
        for m in edges.get(key,[]): visit(m,stack+[key])
    for key in edges: visit(key,[])
    def descendants(key):
        result=set([key])
        for child in edges.get(key,[]):result.update(descendants(child))
        return result
    supports=set(x for key in supports for x in descendants(key))
    # Legacy context IDs remain supported. Do not silently create a second spatial
    # container/system for the same meaning when the explicit group is the source.
    for key,row in indexed.items():
        c,t = row['context'],row['target']
        graph_container = graph_for_context(c, catalog.schema).get('container_id') if c.get('ContextGraph') else ''
        if key in containers and (c.get('TunnelPartId') or graph_container):
            raise ValueError('已有模型组空间容器，同时又有编号式洞段归属：'+key+'。请只保留一种空间容器来源。')
        # System membership is optional; absence is not an EXPRESS violation.
    definitions = {}
    for row in rows:
        c=row['context']
        for kind, ident, value in [('tunnel',c.get('TunnelId'),[c.get('TunnelName'),c.get('TunnelPredefinedType')]),
          ('part',c.get('TunnelPartId'),[c.get('TunnelPartName'),c.get('TunnelPartPredefinedType'),c.get('TunnelPartUsageType'),c.get('TunnelId')]),
          ('system',c.get('SystemId'),[c.get('SystemName'),c.get('SystemEntity'),c.get('SystemPredefinedType')])]:
            if ident:
                k=(kind,ident)
                if k in definitions and definitions[k]!=value: raise ValueError('相同编号的定义冲突：'+ident)
                definitions[k]=value
    if any(r['context'].get('ContextGraph') for r in rows):
        registry = collect_registry([r['context'] for r in rows], catalog.schema)
        from ifc44_context_properties import validate_registry
        validate_registry(registry, catalog)
    return dict(format_version=4,group_reference_format=2,schema=catalog.schema.schema_name,psd_sha256=catalog.metadata['psd_sha256'],elements=rows,
                scope='Mapped local physical objects and model groups; group membership and effective type targets included.')
