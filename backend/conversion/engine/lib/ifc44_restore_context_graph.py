# -*- coding: utf-8 -*-
"""Restore the audited interactive context graph on an already migrated IFC4X4.

Used after the converter has migrated classes and restored Revit model groups.
"""
import hashlib
import uuid
from ifc44_psets import dumps
from ifc44_context import build_baseline
from ifc44_context_graph import (PROJECT, GRAPH_KEY, collect_registry,
                                 graph_for_context, node_kind)
NAMESPACE = uuid.UUID('1e2b1c85-a461-5a9b-a6de-3acc692efdd7')

MANAGED = 'IFC44Semantic v5.2 context'


def _guid(project, cls, key):
    import ifcopenshell.guid
    return ifcopenshell.guid.compress(uuid.uuid5(NAMESPACE, project.GlobalId+'|'+cls+'|'+key).hex)


def _physical_rows(baseline):
    return [r for r in baseline['elements'] if r.get('source_kind') != 'model_group' and
            (r['context'].get(GRAPH_KEY) or r['context'].get('TunnelId') or r['context'].get('SystemId'))]


def apply_verified_context_graph(model, baseline, report, catalog):
    if model.schema_identifier.upper() != 'IFC4X4':
        raise ValueError('Expected an already migrated IFC4X4 model.')
    build_baseline(baseline['elements'], catalog, allow_groups=baseline.get('format_version') in (4,5))
    checksum = hashlib.sha256(dumps(baseline).encode('utf-8')).hexdigest()
    if not report.get('passed') or report.get('baseline_sha256') != checksum:
        raise ValueError('Successful audit for this exact baseline required.')
    matches = dict((r['source_key'], r) for r in report['matches'])
    if set(matches) != set(r['source_key'] for r in baseline['elements']):
        raise ValueError('Audit coverage differs.')
    projects = model.by_type('IfcProject')
    if len(projects) != 1: raise ValueError('Exactly one existing IfcProject required.')
    project = projects[0]
    schema = catalog.schema
    rows = _physical_rows(baseline)
    registry = collect_registry([r['context'] for r in rows], schema, project.Name or '本项目')
    products, graphs = {}, {}
    for row in rows:
        key, target = row['source_key'], row['target']
        obj = model.by_guid(matches[key]['source_global_id'])
        if obj.is_a() != target['entity'] or (target['predefined'] and obj.PredefinedType != target['predefined']):
            raise ValueError('Physical entity migration incomplete: '+key)
        if target['predefined'] == 'USERDEFINED' and obj.ObjectType != target['object_type']:
            raise ValueError('Physical ObjectType migration incomplete: '+key)
        products[key] = obj
        graphs[key] = graph_for_context(row['context'], schema, registry[PROJECT])

    def upsert(cls, key, **attrs):
        gid = _guid(project, cls, key)
        try: obj = model.by_guid(gid)
        except RuntimeError: obj = None
        if obj is not None and obj.is_a() != cls: raise ValueError('Managed GlobalId collision: '+key)
        if obj is None: obj = model.create_entity(cls, GlobalId=gid, **attrs)
        else:
            for k, v in attrs.items(): setattr(obj, k, v)
        return obj

    objects = {PROJECT: project}
    for ident in sorted(registry):
        if ident == PROJECT: continue
        n = registry[ident]
        attrs = dict(Name=n['name'])
        if schema.enum_values(n['entity']): attrs['PredefinedType'] = n['predefined']
        if n.get('object_type'): attrs['ObjectType'] = n['object_type']
        if node_kind(schema, n['entity']) == 'spatial': attrs['CompositionType'] = 'ELEMENT'
        if 'IfcFacilityPart' in schema.ancestors(n['entity']): attrs['UsageType'] = n['usage_type']
        objects[ident] = upsert(n['entity'], ident, **attrs)
    # Only an explicitly saved project definition changes the existing name.
    if registry[PROJECT]['rename']: project.Name = registry[PROJECT]['name']
    from ifc44_restore_context_properties import restore_context_properties
    property_report = restore_context_properties(model, objects, registry, catalog,
                                                  lambda cls, key: _guid(project, cls, key))
    generated = set(o for k, o in objects.items() if k != PROJECT)
    all_products = set(products.values())
    assigned = set(products[k] for k, g in graphs.items() if g.get('container_id'))
    # Remove our previous relationship set, preserving unrelated source groups.
    for cls in ('IfcRelAssignsToGroup', 'IfcRelAggregates', 'IfcRelContainedInSpatialStructure',
                'IfcRelReferencedInSpatialStructure', 'IfcRelDeclares'):
        for rel in list(model.by_type(cls)):
            if rel.Name == MANAGED: model.remove(rel)
    for rel in list(model.by_type('IfcRelContainedInSpatialStructure')):
        members = list(rel.RelatedElements)
        remain = [e for e in members if e not in assigned]
        if len(remain) != len(members):
            if remain: rel.RelatedElements = remain
            else: model.remove(rel)
    # An explicit parent edit replaces only the generated object's old parent.
    for rel in list(model.by_type('IfcRelAggregates')):
        remain = [e for e in rel.RelatedObjects if e not in generated]
        if len(remain) != len(rel.RelatedObjects):
            if remain: rel.RelatedObjects = remain
            else: model.remove(rel)
    for rel in list(model.by_type('IfcRelAssignsToGroup')):
        if rel.Name == 'IFC44Semantic managed membership':
            remain = [e for e in rel.RelatedObjects if e not in all_products]
            if len(remain) != len(rel.RelatedObjects):
                if remain: rel.RelatedObjects = remain
                else: model.remove(rel)
    for rel in list(model.by_type('IfcRelReferencedInSpatialStructure')):
        remain = [e for e in rel.RelatedElements if e not in generated]
        if len(remain) != len(rel.RelatedElements):
            if remain: rel.RelatedElements = remain
            else: model.remove(rel)
    for rel in list(model.by_type('IfcRelDeclares')):
        remain = [e for e in rel.RelatedDefinitions if e not in generated]
        if len(remain) != len(rel.RelatedDefinitions):
            if remain: rel.RelatedDefinitions = remain
            else: model.remove(rel)

    aggregates, references, system_members, contained = {}, {}, {}, {}
    for ident, n in registry.items():
        if ident == PROJECT: continue
        parent = n['parent_id']
        kind, pk = node_kind(schema, n['entity']), node_kind(schema, registry[parent]['entity'])
        if kind == 'spatial' or (kind == 'system' and pk == 'system'):
            aggregates.setdefault(parent, []).append(objects[ident])
        elif kind == 'system' and pk == 'spatial':
            references.setdefault(parent, set()).add(objects[ident])
    for key, graph in graphs.items():
        container = graph.get('container_id')
        if container: contained.setdefault(container, []).append(products[key])
        for sid in graph.get('system_ids', []):
            system_members.setdefault(sid, []).append(products[key])
            if container: references.setdefault(container, set()).add(objects[sid])
    for parent, members in aggregates.items():
        upsert('IfcRelAggregates', 'v52-context-parent:'+parent, Name=MANAGED,
               RelatingObject=objects[parent], RelatedObjects=members)
    for parent, members in contained.items():
        upsert('IfcRelContainedInSpatialStructure', 'v52-context-members:'+parent, Name=MANAGED,
               RelatingStructure=objects[parent], RelatedElements=members)
    for parent, members in system_members.items():
        upsert('IfcRelAssignsToGroup', 'v52-context-system:'+parent, Name=MANAGED,
               RelatingGroup=objects[parent], RelatedObjects=members)
    for parent, members in references.items():
        upsert('IfcRelReferencedInSpatialStructure', 'v52-context-reference:'+parent, Name=MANAGED,
               RelatingStructure=objects[parent], RelatedElements=sorted(members, key=lambda e:e.GlobalId))
    systems = [k for k, n in registry.items() if node_kind(schema, n['entity']) == 'system']
    declared = [objects[k] for k in systems if node_kind(schema, registry[registry[k]['parent_id']]['entity']) != 'system']
    if declared:
        upsert('IfcRelDeclares', 'v52-context-systems', Name=MANAGED,
               RelatingContext=project, RelatedDefinitions=declared)
    verification = verify_restored_context_graph(model, baseline, report, catalog)
    return dict(origin=GRAPH_KEY, context_objects=len(objects), context_products=len(products), properties=property_report,
                context_systems=len(systems), systems={
                    sid: dict(global_id=objects[sid].GlobalId, name=registry[sid]['name'],
                              predefined_type=registry[sid]['predefined'],
                              assigned_elements=verification['system_members'][sid])
                    for sid in systems})


def verify_restored_context_graph(model, baseline, source_audit, catalog):
    """Compare both graph definitions and their actual relationship members."""
    rows = _physical_rows(baseline)
    projects = model.by_type('IfcProject')
    if len(projects) != 1:
        raise ValueError('归属重读时未找到唯一 IfcProject。')
    project = projects[0]
    schema = catalog.schema
    registry = collect_registry([r['context'] for r in rows], schema, project.Name or '本项目')
    if registry[PROJECT]['rename'] and project.Name != registry[PROJECT]['name']:
        raise ValueError('ContextGraph 项目名称未恢复。')
    objects = {PROJECT: project}
    for key, n in registry.items():
        if key == PROJECT:
            continue
        obj = model.by_guid(_guid(project, n['entity'], key))
        if obj.is_a() != n['entity'] or obj.Name != n['name']:
            raise ValueError('ContextGraph 对象类或名称不一致：'+key)
        for attr, field in [('PredefinedType', 'predefined'), ('ObjectType', 'object_type'), ('UsageType', 'usage_type')]:
            if n.get(field) and getattr(obj, attr, None) != n[field]:
                raise ValueError('ContextGraph 对象属性不一致：'+key+' / '+attr)
        objects[key] = obj

    matches = {r['source_key']: r['source_global_id'] for r in source_audit['matches']}
    # IfcRelContainedInSpatialStructure.RelatedElements accepts IfcProduct.
    # Some products (notably structural items) expose no ContainedInStructure inverse.
    containment = {}
    for rel in model.by_type('IfcRelContainedInSpatialStructure'):
        for product in rel.RelatedElements:
            containment.setdefault(product.GlobalId, []).append(rel.RelatingStructure.GlobalId)
    members, containers = {}, {}
    parents, references, declared = {}, {}, set()
    for sid, n in registry.items():
        if sid == PROJECT:
            continue
        parent = n['parent_id']
        kind, parent_kind = node_kind(schema, n['entity']), node_kind(schema, registry[parent]['entity'])
        if kind == 'spatial' or parent_kind == 'system':
            parents.setdefault(parent, set()).add(objects[sid].GlobalId)
        if kind == 'system':
            members[sid] = set()
            if parent_kind != 'system':
                declared.add(objects[sid].GlobalId)
            if parent_kind == 'spatial':
                references.setdefault(parent, set()).add(objects[sid].GlobalId)
    for row in rows:
        graph = graph_for_context(row['context'], schema, registry[PROJECT])
        gid = matches[row['source_key']]
        container = graph.get('container_id')
        if container:
            obj = model.by_guid(gid)
            actual = containment.get(obj.GlobalId, [])
            if actual != [objects[container].GlobalId]:
                raise ValueError('构件空间包含不一致：'+row['source_key'])
            containers.setdefault(container, set()).add(gid)
        for sid in graph.get('system_ids', []):
            members[sid].add(gid)
            if container:
                references.setdefault(container, set()).add(objects[sid].GlobalId)

    def compare(relationship, parent_field, children_field, expected):
        actual = {}
        for rel in model.by_type(relationship):
            if rel.Name != MANAGED:
                continue
            parent_id = getattr(rel, parent_field).GlobalId
            if parent_id in actual:
                raise ValueError('出现重复的 ContextGraph 关系：'+relationship)
            actual[parent_id] = {obj.GlobalId for obj in getattr(rel, children_field)}
        wanted = {objects[parent].GlobalId: children for parent, children in expected.items() if children}
        if actual != wanted:
            raise ValueError('ContextGraph 关系或成员不一致：'+relationship)

    compare('IfcRelAggregates', 'RelatingObject', 'RelatedObjects', parents)
    compare('IfcRelContainedInSpatialStructure', 'RelatingStructure', 'RelatedElements', containers)
    compare('IfcRelAssignsToGroup', 'RelatingGroup', 'RelatedObjects', members)
    compare('IfcRelReferencedInSpatialStructure', 'RelatingStructure', 'RelatedElements', references)
    compare('IfcRelDeclares', 'RelatingContext', 'RelatedDefinitions', {PROJECT: declared})
    from ifc44_restore_context_properties import verify_context_properties
    property_check = verify_context_properties(model, objects, registry, catalog)
    return dict(passed=True, properties=property_check, system_members={key: len(value) for key, value in members.items()},
                spatial_members=sum(len(value) for value in containers.values()))
