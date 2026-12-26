# -*- coding: utf-8 -*-
"""EXPRESS-driven selection, independent of source category. Python 2.7/3."""
from __future__ import unicode_literals
from ifc44_schema import ALIASES

COMMON_ROOTS = ('IfcProduct', 'IfcTypeProduct', 'IfcGroup')


def entity_kind(schema, entity):
    chain = schema.ancestors(entity)
    if 'IfcTypeProduct' in chain: return 'type'
    if 'IfcGroup' in chain: return 'group'
    if 'IfcSpatialElement' in chain: return 'spatial'
    if 'IfcElementAssembly' in chain: return 'assembly'
    if 'IfcElement' in chain: return 'element'
    if 'IfcPositioningElement' in chain: return 'positioning'
    if 'IfcProduct' in chain: return 'product'
    return 'other'


def occurrence_for_type(schema, entity):
    name = entity[:-4] if entity.endswith('Type') else ''
    if name in schema.entities and not schema.entities[name]['abstract'] and 'IfcElement' in schema.ancestors(name):
        return name
    return ''


def compatible(schema, entity, host):
    # Source geometry/category is NOT an IFC entity selection permission.
    if entity not in schema.entities:
        return False, '实体不在当前 EXPRESS 目录中。'
    if schema.entities[entity]['abstract']:
        return False, '抽象实体仅作为层级节点，不能实例化。'
    if host == 'browse': return True, '当前为浏览模式。'
    return True, '仅写入实际选中的对象。映射可保存；目标对象的必填属性、引用和几何需在转换阶段补齐并校验。'


def validate_target(schema, choice, host):
    entity = choice['entity']
    ok, reason = compatible(schema, entity, host)
    if not ok: raise ValueError(reason)
    if entity_kind(schema, entity) == 'type':
        values = schema.enum_values(entity)
        if choice['predefined'] not in values and (values or choice['predefined']):
            raise ValueError('目标类型的预定义枚举不合法。')
        if choice['predefined'] == 'USERDEFINED' and not choice['object_type'].strip():
            raise ValueError('USERDEFINED 需要用户定义说明。')
    else:
        schema.validate_choice(entity, choice['predefined'], choice['object_type'])
    if choice['schema'] != schema.schema_name: raise ValueError('目标模式不一致。')


def tree_nodes(schema, query='', root_filter='all'):
    """Actual inheritance, including abstract branch nodes; keep search ancestors."""
    words = query.lower().split()
    if root_filter == 'all':
        roots = sorted(n for n, info in schema.entities.items() if not info['parents'])
    elif root_filter == 'common':
        roots = COMMON_ROOTS
    else:
        roots = (root_filter,)
    if any(r not in schema.entities for r in roots): raise ValueError('目录中不存在该筛选根实体。')
    descendants = dict((n, []) for n in schema.entities)
    for name, info in schema.entities.items():
        for parent in info['parents']:
            descendants[parent].append(name)
    def node(name, inherited_match=False):
        match = not words or all(w in (name+' '+ALIASES.get(name, '')).lower() for w in words)
        matched = inherited_match or match
        children = [node(x, matched) for x in sorted(descendants[name])]
        children = [x for x in children if x is not None]
        if not matched and not children: return None
        return dict(name=name, abstract=schema.entities[name]['abstract'], children=children)
    return [n for n in (node(r) for r in roots) if n is not None]


def relation_for(schema, parent_entity, child_entity):
    pk, ck = entity_kind(schema, parent_entity), entity_kind(schema, child_entity)
    child_chain = schema.ancestors(child_entity)
    if pk == 'group' and 'IfcObjectDefinition' in child_chain: return 'IfcRelAssignsToGroup'
    if pk == 'spatial':
        if 'IfcSpatialZone' in schema.ancestors(parent_entity):
            if not any(x in child_chain for x in ('IfcProduct', 'IfcGroup')):
                raise ValueError('此对象不能作为空间引用关系的 RelatedElements。')
            if 'IfcSpatialStructureElement' in child_chain and 'IfcSpace' not in child_chain:
                raise ValueError('空间区不能通过引用关系包含此空间结构对象。')
            return 'IfcRelReferencedInSpatialStructure'
        if ck == 'spatial': return 'IfcRelAggregates'
        if ck == 'group': return 'IfcRelReferencedInSpatialStructure'
        if ck in ('element', 'assembly', 'positioning', 'product'): return 'IfcRelContainedInSpatialStructure'
    if pk == 'assembly' and ck in ('element', 'assembly'): return 'IfcRelAggregates'
    raise ValueError('不支持的组成员目标关系：'+parent_entity+' -> '+child_entity)
