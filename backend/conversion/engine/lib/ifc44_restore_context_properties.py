# -*- coding: utf-8 -*-
"""Create and independently verify occurrence-owned context properties."""
import math
from collections import defaultdict
from ifc44_context_properties import validate_registry, payload_for, definition_for
from ifc44_ifc_properties import make_property, explicit_unit

MARKER = 'IFC44Semantic managed context properties v1'


def attached_sets(obj):
    return [r.RelatingPropertyDefinition for r in (getattr(obj, 'IsDefinedBy', None) or ())
            if r.is_a('IfcRelDefinesByProperties') and r.RelatingPropertyDefinition.is_a('IfcPropertySet')]


def restore_context_properties(model, objects, registry, catalog, guid):
    validate_registry(registry, catalog)
    count, sets = 0, 0
    for ident, obj in objects.items():
        payload = payload_for(registry[ident], catalog)
        groups = defaultdict(dict)
        for key, record in payload['records'].items():
            ps, name = key.rsplit('.', 1); groups[ps][name] = record
        attached = attached_sets(obj)
        # Never overwrite externally authored Psets with the same name.
        for p in attached:
            if p.Name in groups and getattr(p, 'Description', None) != MARKER:
                raise ValueError('对象上已存在同名外部属性集，请明确处理冲突：'+ident+' / '+p.Name)
        for p in attached:
            if getattr(p, 'Description', None) != MARKER: continue
            for rel in list(getattr(obj, 'IsDefinedBy', ())):
                if rel.is_a('IfcRelDefinesByProperties') and rel.RelatingPropertyDefinition == p:
                    if set(rel.RelatedObjects) != {obj}: raise ValueError('受管理属性集被多个对象共享，拒绝覆盖：'+ident)
                    model.remove(rel)
            if model.get_inverse(p): raise ValueError('受管理属性集存在意外引用：'+ident)
            # Deep removal keeps units or other resources with external users.
            import ifcopenshell.util.element
            ifcopenshell.util.element.remove_deep2(model, p)
        for ps, records in sorted(groups.items()):
            properties = [make_property(model, catalog, ps, name, record,
                          definition_for(catalog, ps+'.'+name, payload)) for name, record in sorted(records.items())]
            pset = model.create_entity('IfcPropertySet', GlobalId=guid('IfcPropertySet', 'context-properties:'+ident+'|'+ps),
                                       Name=ps, Description=MARKER, HasProperties=properties)
            # Pinned EXPRESS: RelatedObjects is IfcObjectDefinition, including
            # IfcProject. IfcContext exposes IsDefinedBy, not HasPropertySets.
            model.create_entity('IfcRelDefinesByProperties', GlobalId=guid('IfcRelDefinesByProperties', 'context-properties:'+ident+'|'+ps),
                                Name=MARKER, RelatedObjects=[obj], RelatingPropertyDefinition=pset)
            sets += 1; count += len(properties)
    return dict(objects_with_properties=sum(bool(n.get('properties', {}).get('records')) for n in registry.values()),
                property_sets=sets, property_values=count)


def same_value(actual, expected, dtype):
    if dtype == 'IfcLogical':
        actual = 'TRUE' if actual is True else 'FALSE' if actual is False else str(actual).upper()
    if isinstance(actual, float) and isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-9)
    return type(actual) is type(expected) and actual == expected


def verify_property(model, prop, record, definition, key):
    kind = record['kind']; dtype = record['data_type'] or 'IfcLabel'
    expected_class = {'TypePropertySingleValue':'IfcPropertySingleValue', 'TypePropertyListValue':'IfcPropertyListValue',
                      'TypePropertyBoundedValue':'IfcPropertyBoundedValue', 'TypePropertyEnumeratedValue':'IfcPropertyEnumeratedValue'}[kind]
    if not prop.is_a(expected_class): raise ValueError('对象属性结构改变：'+key)
    def check(value, expected):
        if expected is None:
            if value is not None: raise ValueError('对象属性范围多出值：'+key)
        elif value is None or value.is_a() != dtype or not same_value(value.wrappedValue, expected, dtype):
            raise ValueError('对象属性的数据类型或值改变：'+key)
    if kind == 'TypePropertySingleValue': check(prop.NominalValue, record['value'])
    elif kind == 'TypePropertyBoundedValue':
        for k, attr in [('lower', 'LowerBoundValue'), ('upper', 'UpperBoundValue'), ('setpoint', 'SetPointValue')]:
            check(getattr(prop, attr), record['value'].get(k))
    else:
        values = prop.EnumerationValues if kind == 'TypePropertyEnumeratedValue' else prop.ListValues
        expected = record['value'] if isinstance(record['value'], list) else [record['value']]
        if not values or len(values) != len(expected): raise ValueError('对象属性列表数量改变：'+key)
        for value, wanted in zip(values, expected): check(value, wanted)
        if kind == 'TypePropertyEnumeratedValue':
            allowed = prop.EnumerationReference.EnumerationValues if prop.EnumerationReference else []
            if len(allowed) != len(definition['enum']): raise ValueError('对象属性枚举定义改变：'+key)
            for value, wanted in zip(allowed, definition['enum']): check(value, wanted)
    unit = prop.EnumerationReference.Unit if kind == 'TypePropertyEnumeratedValue' else prop.Unit
    expected_unit = explicit_unit(model, record['unit'])
    # Semantic fingerprints allow harmless STEP renumbering and equivalent units.
    def unit_key(u):
        if u is None: return None
        if u.is_a('IfcSIUnit'): return (u.is_a(), u.UnitType, u.Name, u.Prefix)
        if u.is_a('IfcDerivedUnit'): return (u.is_a(), u.UnitType, tuple(sorted((unit_key(e.Unit),e.Exponent) for e in u.Elements)))
        if u.is_a('IfcConversionBasedUnit'): return (u.is_a(), u.UnitType, u.Name.lower(), u.ConversionFactor.ValueComponent.wrappedValue, unit_key(u.ConversionFactor.UnitComponent))
        return str(u)
    if unit_key(unit) != unit_key(expected_unit): raise ValueError('对象属性单位改变：'+key)


def verify_context_properties(model, objects, registry, catalog):
    validate_registry(registry, catalog)
    checked, psets = 0, 0
    for ident, obj in objects.items():
        payload = payload_for(registry[ident], catalog)
        wanted_names = set(k.rsplit('.', 1)[0] for k in payload['records'])
        attached = attached_sets(obj)
        managed = [p for p in attached if getattr(p, 'Description', None) == MARKER]
        if len(managed) != len(wanted_names) or {p.Name for p in managed} != wanted_names:
            raise ValueError('对象属性集缺失、重复或多余：'+ident)
        for ps in wanted_names:
            found = [p for p in attached if p.Name == ps]
            if len(found) != 1: raise ValueError('对象同名属性集不唯一：'+ident+' / '+ps)
            pset = found[0]
            related = [r for r in model.get_inverse(pset) if r.is_a('IfcRelDefinesByProperties')]
            owners = [o for o in model.get_inverse(pset) if o.is_a('IfcContext') or o.is_a('IfcTypeObject')]
            if owners or len(related) != 1 or list(related[0].RelatedObjects) != [obj]:
                raise ValueError('对象属性挂接对象错误或被成员共享：'+ident)
            expected = {k.rsplit('.',1)[1]: r for k,r in payload['records'].items() if k.rsplit('.',1)[0] == ps}
            if len(pset.HasProperties) != len(expected) or {p.Name for p in pset.HasProperties} != set(expected):
                raise ValueError('对象属性缺失、重复或多余：'+ident+' / '+ps)
            for prop in pset.HasProperties:
                key = ps+'.'+prop.Name
                verify_property(model, prop, expected[prop.Name], definition_for(catalog, key, payload), ident+' / '+key)
                checked += 1
            psets += 1
    return dict(passed=True, property_sets=psets, property_values=checked)
