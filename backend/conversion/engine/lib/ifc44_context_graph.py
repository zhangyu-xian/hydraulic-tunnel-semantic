# -*- coding: utf-8 -*-
"""Selectable project/spatial/system occurrences. Pure Python 2.7/3.

The inheritance tree selects a class; parent_id relates actual occurrences.
Each physical member carries only its assignments and their ancestor closure.
"""
from __future__ import unicode_literals
from ifc44_transport import encode_json, decode_json
from ifc44_psets import dumps, text_type
from ifc44_selection import tree_nodes

PROJECT = '@project'
GRAPH_KEY = 'ContextGraph'


def project_node(name='本项目', rename=False):
    return dict(id=PROJECT, entity='IfcProject', name=name or '本项目', predefined='',
                object_type='', usage_type='', parent_id='', rename=rename)


def node_kind(schema, entity):
    chain = schema.ancestors(entity)
    if entity == 'IfcProject': return 'project'
    if 'IfcSpatialStructureElement' in chain: return 'spatial'
    if 'IfcSystem' in chain: return 'system'
    return ''


def selectable(schema, entity):
    if entity not in schema.entities or schema.entities[entity]['abstract']:
        return False, '抽象实体仅用于展示继承关系，不能建立对象。'
    if entity in ('IfcZone', 'IfcStructuralAnalysisModel', 'IfcBuildingSystem'):
        return False, '本窗口面向物理构件的归属；此类需要专门成员工作流或已弃用，请使用实体映射窗口。'
    if not node_kind(schema, entity):
        return False, '请选择项目、空间结构或系统实体。'
    return True, ''


def context_tree(schema, query='', scope='all'):
    roots = {'project': ['IfcProject'], 'spatial': ['IfcSpatialStructureElement'],
             'system': ['IfcSystem'], 'all': ['IfcProject', 'IfcSpatialStructureElement', 'IfcSystem']}[scope]
    result = []
    for root in roots:
        result.extend(tree_nodes(schema, query, root))
    return result


def validate_nodes(nodes, schema):
    if not isinstance(nodes, dict) or PROJECT not in nodes:
        raise ValueError('归属图缺少本项目 IfcProject 根对象。')
    for ident, n in nodes.items():
        if not isinstance(n, dict) or n.get('id') != ident or not isinstance(ident, text_type) or not ident.strip():
            raise ValueError('归属对象编号缺失或不一致。')
        if len(ident) > 200 or not isinstance(n.get('name'), text_type) or not n['name'].strip() or len(n['name']) > 255:
            raise ValueError('请填写有效名称（最多 255 字符）和编号（最多 200 字符）：'+ident)
        if any(not isinstance(n.get(k), text_type) for k in ('entity','predefined','object_type','usage_type','parent_id')):
            raise ValueError('归属对象字段格式不正确：'+ident)
        if 'properties' in n and (not isinstance(n['properties'], dict) or n['properties'].get('format_version') != 1):
            raise ValueError('对象属性载荷格式不正确：'+ident)
        ok, reason = selectable(schema, n.get('entity', ''))
        if not ok: raise ValueError(reason)
        if (ident == PROJECT) != (n['entity'] == 'IfcProject'):
            raise ValueError('一个 IFC 文件只复用一个 @project / IfcProject。')
        if n['entity'] == 'IfcProject':
            if n.get('predefined') or n.get('object_type'): raise ValueError('IfcProject 没有 PredefinedType 或 ObjectType。')
            if not isinstance(n.get('rename'), bool): raise ValueError('项目名称写入标记无效。')
        else:
            values = schema.enum_values(n['entity'])
            if (values and n['predefined'] not in values) or (not values and n['predefined']):
                raise ValueError('请选择该实体允许的预定义类型：'+ident)
            if n['predefined'] == 'USERDEFINED' and not n['object_type'].strip():
                raise ValueError('USERDEFINED 必须填写 ObjectType 说明：'+ident)
            if len(n['object_type']) > 255: raise ValueError('ObjectType 最多 255 字符：'+ident)
        if 'IfcFacilityPart' in schema.ancestors(n['entity']):
            if n.get('usage_type') not in schema.enums['IfcFacilityUsageEnum']:
                raise ValueError('空间分段必须指定有效 UsageType：'+ident)
        elif n.get('usage_type'):
            raise ValueError('该实体没有 UsageType：'+ident)
        parent = n.get('parent_id', '')
        if ident == PROJECT:
            if parent: raise ValueError('IfcProject 不能再设置上级。')
        else:
            if parent not in nodes or parent == ident: raise ValueError('上级对象不存在或指向自身：'+ident)
            pk = node_kind(schema, nodes[parent]['entity'])
            if node_kind(schema, n['entity']) == 'spatial' and pk not in ('project', 'spatial'):
                raise ValueError('空间结构的上级必须为项目或空间结构：'+ident)
        seen, cursor = set(), ident
        while cursor:
            if cursor in seen: raise ValueError('归属对象上级关系存在循环：'+ident)
            seen.add(cursor)
            if len(seen) > 100: raise ValueError('归属层级超过 100 层。')
            if cursor not in nodes: raise ValueError('上级对象不存在：'+cursor)
            cursor = nodes[cursor].get('parent_id', '')
    return True


def validate_graph(graph, schema):
    if not isinstance(graph, dict) or graph.get('format_version') not in (1, 2):
        raise ValueError('不支持的交互归属图版本。')
    items = graph.get('nodes')
    if not isinstance(items, list): raise ValueError('归属对象目录必须为列表。')
    nodes = dict((n['id'], n) for n in items if isinstance(n, dict) and isinstance(n.get('id'), text_type))
    if len(nodes) != len(items): raise ValueError('归属对象编号重复或格式错误。')
    if graph['format_version'] == 1 and any('properties' in n for n in items):
        raise ValueError('对象属性需要 ContextGraph v2，请使用配套新版插件和转换程序。')
    validate_nodes(nodes, schema)
    container = graph.get('container_id', '')
    if not isinstance(container, text_type) or container and (container not in nodes or node_kind(schema, nodes[container]['entity']) != 'spatial'):
        raise ValueError('物理构件的直接空间容器必须为具体空间结构，不能直接放入 IfcProject。')
    systems = graph.get('system_ids', [])
    if not isinstance(systems, list) or any(not isinstance(s, text_type) for s in systems) or len(systems) != len(set(systems)):
        raise ValueError('系统归属列表重复或格式错误。')
    if any(s not in nodes or node_kind(schema, nodes[s]['entity']) != 'system' for s in systems):
        raise ValueError('系统归属必须指向系统对象。')
    return nodes


def graph_for_context(context, schema, project_name='本项目'):
    if context.get(GRAPH_KEY):
        graph = decode_json(context[GRAPH_KEY]); validate_graph(graph, schema)
        return graph
    root = dict(project_name) if isinstance(project_name, dict) else project_node(project_name)
    nodes, container, systems = {PROJECT: root}, '', []
    # Upgrade the old fixed fields without discarding their member assignments.
    parent = PROJECT
    for prefix, entity, usage in [('Tunnel', 'IfcTunnel', ''), ('TunnelPart', 'IfcTunnelPart', context.get('TunnelPartUsageType', ''))]:
        ident = context.get(prefix+'Id', '')
        if ident:
            if ident in nodes: raise ValueError('旧归属编号跨对象重复：'+ident)
            nodes[ident] = dict(id=ident, entity=entity, name=context.get(prefix+'Name', '') or ident,
                predefined=context.get(prefix+'PredefinedType', ''), object_type='', usage_type=usage, parent_id=parent)
            parent, container = ident, ident
    sid = context.get('SystemId', '')
    if sid:
        if sid in nodes: raise ValueError('旧系统与空间对象使用相同编号：'+sid)
        # A legacy system can serve multiple parts; do not invent one sole parent.
        nodes[sid] = dict(id=sid, entity=context.get('SystemEntity') or 'IfcBuiltSystem', name=context.get('SystemName') or sid,
            predefined=context.get('SystemPredefinedType', ''), object_type='', usage_type='', parent_id=PROJECT)
        systems.append(sid)
    graph = dict(format_version=1, nodes=[nodes[k] for k in sorted(nodes)], container_id=container, system_ids=systems)
    validate_graph(graph, schema)
    return graph


def collect_registry(contexts, schema, project_name='本项目'):
    registry = {}
    # An explicitly saved project name takes precedence over a UI fallback name.
    for c in contexts:
        if c.get(GRAPH_KEY):
            graph = graph_for_context(c, schema, project_name)
            root = next(n for n in graph['nodes'] if n['id'] == PROJECT)
            project_name = root; break
    for c in contexts:
        for node in graph_for_context(c, schema, project_name)['nodes']:
            old = registry.get(node['id'])
            if old is not None and old != node: raise ValueError('相同归属编号定义冲突：'+node['id'])
            registry[node['id']] = dict(node)
    if not registry: registry[PROJECT] = dict(project_name) if isinstance(project_name, dict) else project_node(project_name)
    validate_nodes(registry, schema)
    return registry


def member_graph(registry, container='', systems=None, extra=None):
    selected = set([PROJECT] + ([container] if container else []) + list(systems or []) + list(extra or []))
    for ident in list(selected):
        cursor, seen = ident, set()
        while cursor:
            if cursor in seen or cursor not in registry: raise ValueError('归属对象上级无效：'+cursor)
            seen.add(cursor)
            selected.add(cursor); cursor = registry[cursor].get('parent_id', '')
    version = 2 if any('properties' in registry[k] for k in selected) else 1
    return dict(format_version=version, nodes=[dict(registry[k]) for k in sorted(selected)],
                container_id=container, system_ids=sorted(systems or []))


def update_contexts(contexts, registry, schema, selected_keys, target_id, action='assign'):
    """Return changed contexts; node edits update all members that reference them."""
    validate_nodes(registry, schema)
    if target_id not in registry: raise ValueError('请选择已暂存的归属对象。')
    kind = node_kind(schema, registry[target_id]['entity'])
    keys = set(selected_keys)
    if not keys and action != 'update': raise ValueError('请选择写入范围；全项目范围需显式勾选。')
    if not keys.issubset(contexts): raise ValueError('选择中存在未映射对象。')
    if action not in ('assign', 'remove', 'update'): raise ValueError('未知归属操作。')
    if kind == 'project' and action == 'remove': raise ValueError('本项目根对象不能移除。')
    graphs = dict((source, graph_for_context(c, schema, registry[PROJECT])) for source,c in contexts.items())
    if action == 'update' and not any(any(n['id'] == target_id for n in g['nodes']) for g in graphs.values()):
        raise ValueError('该对象尚未写入模型，请先通过“写入归属”保存新对象。')
    if action == 'remove' and not any(graphs[k]['container_id'] == target_id or target_id in graphs[k]['system_ids'] for k in keys):
        raise ValueError('所选构件没有归属于当前对象。')
    result = {}
    for source, c in contexts.items():
        graph = graphs[source]
        container, systems = graph.get('container_id', ''), list(graph.get('system_ids', []))
        in_scope = action != 'update' and source in keys and (action == 'assign' or container == target_id or target_id in systems)
        if in_scope:
            if kind == 'spatial':
                if action == 'assign': container = target_id
                elif container == target_id: container = ''
            elif kind == 'system':
                if action == 'assign' and target_id not in systems: systems.append(target_id)
                elif action == 'remove' and target_id in systems: systems.remove(target_id)
        # Definitions can be saved before membership is assigned (staged parents).
        extra = [n['id'] for n in graph['nodes'] if not (in_scope and action == 'remove' and n['id'] == target_id)]
        if in_scope and action == 'assign': extra.append(target_id)
        updated = member_graph(registry, container, systems, extra)
        validate_graph(updated, schema)
        definition_changed = any(registry[n['id']] != n for n in graph['nodes'])
        if action == 'update' and target_id == PROJECT and not c.get(GRAPH_KEY):
            definition_changed = True
        if in_scope or definition_changed:
            new = dict(c)
            for name in list(new):
                if name.startswith(('Tunnel', 'System')): new[name] = ''
            new[GRAPH_KEY] = encode_json(updated)
            if new != c: result[source] = new
    # Validate shared IDs across changed and untouched objects before mutation.
    collect_registry([result.get(k, c) for k, c in contexts.items()], schema, registry[PROJECT])
    return result


def support_assigned(context, schema):
    if not context.get(GRAPH_KEY): return False
    graph = graph_for_context(context, schema)
    nodes = dict((n['id'], n) for n in graph['nodes'])
    for sid in graph.get('system_ids', []):
        while sid and node_kind(schema, nodes[sid]['entity']) == 'system':
            n = nodes[sid]
            if n['entity'] == 'IfcBuiltSystem' and n['predefined'] == 'TUNNEL_SUPPORT': return True
            sid = n['parent_id']
    return False


def validate_member(context, schema, entity):
    if not context.get(GRAPH_KEY): return
    graph = graph_for_context(context, schema)
    nodes = dict((n['id'], n) for n in graph['nodes'])
    chain=schema.ancestors(entity)
    # Attribute domains, not engineering-category whitelists. Semantic fitness
    # remains the author's decision and later domain validation responsibility.
    if graph['system_ids'] and 'IfcObjectDefinition' not in chain:
        raise ValueError('IfcRelAssigns.RelatedObjects 要求 IfcObjectDefinition；此实体不能使用该系统成员关系。')
    if graph.get('container_id') and not any(n in chain for n in ('IfcProduct','IfcGroup')):
        raise ValueError('此实体不满足现有空间包含/引用关系的属性类型；请清除该归属或另建符合模式的关系。')
