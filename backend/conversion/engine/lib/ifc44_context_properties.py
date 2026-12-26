# -*- coding: utf-8 -*-
"""Object-owned Psets for context occurrences. Python 2.7/3, no Revit API.

Values never become properties of their physical members. The complete payload
is carried by ContextGraph v2, guarded by the pinned PSD digest.
"""
from __future__ import unicode_literals
import copy
import json
import re
from ifc44_psets import descriptor, validate_record, text_type

KINDS = ('TypePropertySingleValue', 'TypePropertyEnumeratedValue',
         'TypePropertyListValue', 'TypePropertyBoundedValue')
CUSTOM_TYPES = ('IfcLabel', 'IfcText', 'IfcIdentifier', 'IfcBoolean', 'IfcLogical',
                'IfcInteger', 'IfcReal', 'IfcCountMeasure', 'IfcLengthMeasure',
                'IfcPositiveLengthMeasure', 'IfcAreaMeasure', 'IfcVolumeMeasure',
                'IfcPlaneAngleMeasure', 'IfcRatioMeasure', 'IfcPositiveRatioMeasure',
                'IfcPressureMeasure', 'IfcForceMeasure', 'IfcMassPerLengthMeasure')
EXTRA_UNITS = {'IfcMassPerLengthMeasure': 'kg/m', 'IfcMassMeasure': 'kg',
               'IfcTimeMeasure': 's', 'IfcPowerMeasure': 'W',
               'IfcThermodynamicTemperatureMeasure': 'K',
               'IfcVolumetricFlowRateMeasure': 'm3/s', 'IfcLinearVelocityMeasure': 'm/s',
               'IfcElectricVoltageMeasure': 'V', 'IfcElectricResistanceMeasure': 'ohm',
               'IfcEnergyMeasure': 'J', 'IfcFrequencyMeasure': 'Hz',
               'IfcIlluminanceMeasure': 'lx', 'IfcHeatFluxDensityMeasure': 'W/m2',
               'IfcPlanarForceMeasure': 'N/m2'}


def empty_payload(catalog):
    return dict(format_version=1, psd_sha256=catalog.metadata['psd_sha256'], records={}, definitions={})


def payload_for(node, catalog):
    return copy.deepcopy(node.get('properties') or empty_payload(catalog))


def custom_definition(pset, name, dtype):
    if not re.match(r'^[A-Za-z][A-Za-z0-9_]{0,199}$', pset or '') or pset.lower().startswith(('pset_', 'qto_')):
        raise ValueError('自定义属性集用英文字母、数字和下划线命名，不能使用保留前缀 Pset_ 或 Qto_。')
    if not name or len(name) > 200 or any(c in name for c in '.\r\n\t'):
        raise ValueError('属性名不能为空，不能含点号或换行，最多 200 字符。')
    if dtype not in CUSTOM_TYPES: raise ValueError('请选择支持的 IFC 数据类型。')
    return dict(name=name, kind='TypePropertySingleValue', data_type=dtype, supported=True)


def definition_for(catalog, key, payload):
    pset, name = key.rsplit('.', 1)
    if key in payload.get('definitions', {}):
        definition = payload['definitions'][key]
        expected = custom_definition(pset, name, definition.get('data_type'))
        if definition != expected or pset in catalog.psets:
            raise ValueError('自定义属性定义不一致或与标准目录冲突：'+key)
        return definition
    return catalog.property(pset, name)


def editor_spec(prop, schema):
    if not prop.get('supported', True) or not prop.get('data_type') and prop['kind'] != 'TypePropertyEnumeratedValue':
        return dict(supported=False, reason='源 PSD 缺少数据类型，不能推测赋值。')
    if prop['kind'] not in KINDS:
        return dict(supported=False, reason='此属性需要引用对象或复合结构，当前编辑器尚不支持；不会转换为文本。')
    scalar = descriptor(dict(kind='TypePropertySingleValue', data_type=prop.get('data_type') or 'IfcLabel'), schema)
    unit = scalar['unit']
    if unit == 'custom':
        unit = EXTRA_UNITS.get(prop.get('data_type'))
        if unit is None: return dict(supported=False, reason='此数据类型尚未配置可核验的 IFC 单位。')
    if prop['kind'] in ('TypePropertyListValue', 'TypePropertyBoundedValue') and not unit:
        unit = 'dimensionless'
    return dict(supported=True, unit=unit, mode=scalar['mode'], kind=prop['kind'])


def parse_value(prop, text, schema):
    text = text.strip()
    if not text: raise ValueError('请填写值；删除属性请用“移除选中属性”，空值不会自动删除。')
    if prop['kind'] in ('TypePropertyListValue', 'TypePropertyBoundedValue') or prop['kind'] == 'TypePropertyEnumeratedValue' and text.startswith('['):
        try: return json.loads(text)
        except Exception: raise ValueError('请输入有效 JSON 数组或范围对象。')
    return text


def put_record(payload, catalog, entity, predefined, key, value, custom=None):
    result = copy.deepcopy(payload)
    if custom is not None: result.setdefault('definitions', {})[key] = custom
    prop = definition_for(catalog, key, result)
    spec = editor_spec(prop, catalog.schema)
    if not spec['supported']: raise ValueError(spec['reason'])
    result['records'][key] = validate_record(prop, value, spec['unit'], catalog.schema)
    validate_payload(result, catalog, entity, predefined)
    return result


def validate_payload(payload, catalog, entity, predefined):
    if not isinstance(payload, dict) or payload.get('format_version') != 1 or payload.get('psd_sha256') != catalog.metadata['psd_sha256']:
        raise ValueError('对象属性目录版本或 PSD 哈希不一致。')
    records, definitions = payload.get('records'), payload.get('definitions', {})
    if not isinstance(records, dict) or not isinstance(definitions, dict) or set(definitions) - set(records):
        raise ValueError('对象属性记录或自定义定义不完整。')
    applicable = set(catalog.applicable(entity, predefined))
    for key, record in records.items():
        if not isinstance(key, text_type) or '.' not in key or not isinstance(record, dict):
            raise ValueError('对象属性键或值格式无效。')
        pset, name = key.rsplit('.', 1)
        if key not in definitions and pset not in applicable:
            raise ValueError('属性集不适用于当前实体及预定义类型：'+key)
        try: prop = definition_for(catalog, key, payload)
        except KeyError: raise ValueError('PSD 中不存在该属性：'+key)
        spec = editor_spec(prop, catalog.schema)
        if not spec['supported']: raise ValueError(key+'：'+spec['reason'])
        if record.get('unit') != spec['unit'] or validate_record(prop, record.get('value'), record.get('unit', ''), catalog.schema) != record:
            raise ValueError('对象属性的值、数据类型或单位不一致：'+key)
    return True


def validate_registry(registry, catalog):
    count = 0
    for node in registry.values():
        if 'properties' in node:
            validate_payload(node['properties'], catalog, node['entity'], node['predefined'])
            count += len(node['properties']['records'])
    return count
