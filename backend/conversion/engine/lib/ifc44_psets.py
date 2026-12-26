# -*- coding: utf-8 -*-
"""PSD catalog and value validation. Pure Python 2.7/3; no Revit dependency."""
from __future__ import unicode_literals
import io
import json
import math
import re
import uuid

try:
    text_type = unicode
except NameError:
    text_type = str

NAMESPACE = uuid.UUID('8bb9068a-b595-5f52-b9fb-8cd8974675ab')
MANIFEST_NAME = 'IFC44_PsetManifest'
MANIFEST_GUID = '34db4351-3ef1-52dc-b465-23931204bb62'

# Isolate the exported value from all project input definitions for this property.
BOLT_DIAMETER_PSET = 'Pset_GroundReinforcmentElementTypeBolt'
BOLT_DIAMETER_KEY = BOLT_DIAMETER_PSET + '.BoltDiameter'
BOLT_DIAMETER_TRANSIT_NAME = 'IFC44_XFER_GroundBoltDiameter'
BOLT_DIAMETER_TRANSIT_GUID = str(uuid.uuid5(NAMESPACE, BOLT_DIAMETER_TRANSIT_NAME))

# Revit shared parameter file type, Revit SpecTypeId member, display unit,
# Revit UnitTypeId member. Unknown measures use Number + an explicit unit.
UNITS = {
    'IfcLengthMeasure': ('LENGTH', 'Length', 'mm', 'Millimeters'),
    'IfcPositiveLengthMeasure': ('LENGTH', 'Length', 'mm', 'Millimeters'),
    'IfcNonNegativeLengthMeasure': ('LENGTH', 'Length', 'mm', 'Millimeters'),
    'IfcAreaMeasure': ('AREA', 'Area', 'm2', 'SquareMeters'),
    'IfcVolumeMeasure': ('VOLUME', 'Volume', 'm3', 'CubicMeters'),
    'IfcPlaneAngleMeasure': ('ANGLE', 'Angle', 'deg', 'Degrees'),
    'IfcPositivePlaneAngleMeasure': ('ANGLE', 'Angle', 'deg', 'Degrees'),
    'IfcPressureMeasure': ('NUMBER', None, 'MPa', None),
    'IfcModulusOfElasticityMeasure': ('NUMBER', None, 'MPa', None),
    'IfcForceMeasure': ('NUMBER', None, 'kN', None),
}


def parameter_name(pset, prop, type_parameter=False):
    return 'IFC44.' + pset + '.' + prop + ('[Type]' if type_parameter else '')


def parameter_guid(pset, prop, type_parameter=False):
    return text_type(uuid.uuid5(NAMESPACE, parameter_name(pset, prop, type_parameter)))


def _key(pset, prop):
    return pset + '.' + prop


def split_applicability(value):
    """Normalize IfcClass/(.ENUM.) and IfcClass/.ENUM. in this draft."""
    result = []
    for part in value.split(','):
        part = part.strip()
        if not part:
            continue
        bits = part.split('/', 1)
        result.append((bits[0].strip(), re.sub(r'[().\s]', '', bits[1]) if len(bits) > 1 else ''))
    return result


def descriptor(prop, schema):
    kind = prop['kind']
    dtype = prop.get('data_type', '')
    if not prop.get('supported', True):
        return {'native': 'TEXT', 'spec': None, 'unit': '', 'unit_id': None, 'mode': 'unsupported'}
    if kind == 'TypePropertyEnumeratedValue':
        return {'native': 'TEXT', 'spec': None, 'unit': '', 'unit_id': None, 'mode': 'enum'}
    if kind != 'TypePropertySingleValue':
        return {'native': 'TEXT', 'spec': None, 'unit': '', 'unit_id': None, 'mode': 'json'}
    if dtype in UNITS:
        native, spec, unit, unit_id = UNITS[dtype]
        return dict(native=native, spec=spec, unit=unit, unit_id=unit_id, mode='number')
    if dtype == 'IfcBoolean':
        return dict(native='YESNO', spec=None, unit='', unit_id=None, mode='boolean')
    if dtype == 'IfcLogical':
        return dict(native='TEXT', spec=None, unit='', unit_id=None, mode='logical')
    base = dtype
    seen = set()
    while base in schema.aliases and base not in seen:
        seen.add(base)
        base = schema.aliases[base]
    if base.upper() == 'INTEGER':
        return dict(native='INTEGER', spec=None, unit='', unit_id=None, mode='integer')
    if base.upper() in ('REAL', 'NUMBER'):
        dimensionless = dtype in ('IfcReal', 'IfcNumericMeasure', 'IfcRatioMeasure', 'IfcPositiveRatioMeasure',
                                 'IfcNormalisedRatioMeasure', 'IfcCountMeasure', 'IfcParameterValue')
        return dict(native='NUMBER', spec=None, unit='' if dimensionless else 'custom', unit_id=None, mode='number')
    return dict(native='TEXT', spec=None, unit='', unit_id=None, mode='text')


def _finite_number(value, integer=False):
    if isinstance(value, bool):
        raise ValueError('布尔值不能作为数值。')
    number = float(value)
    if math.isnan(number) or math.isinf(number):
        raise ValueError('数值必须是有限值。')
    if integer:
        if int(number) != number:
            raise ValueError('此属性需要整数。')
        return int(number)
    return number


def scalar_value(dtype, value, schema):
    if dtype == 'IfcBoolean':
        if value is True or isinstance(value, text_type) and value in ('TRUE', 'true', '是'):
            return True
        if value is False or isinstance(value, text_type) and value in ('FALSE', 'false', '否'):
            return False
        raise ValueError('请选择 TRUE 或 FALSE。')
    if dtype == 'IfcLogical':
        value = text_type(value).upper()
        if value not in ('TRUE', 'FALSE', 'UNKNOWN'):
            raise ValueError('逻辑值应为 TRUE、FALSE 或 UNKNOWN。')
        return value
    d = descriptor({'kind': 'TypePropertySingleValue', 'data_type': dtype}, schema)
    if d['mode'] in ('number', 'integer'):
        value = _finite_number(value, d['mode'] == 'integer')
        if ('Positive' in dtype and 'NonNegative' not in dtype) and value <= 0:
            raise ValueError('该 IFC 数据类型要求数值大于零。')
        if ('NonNegative' in dtype or dtype == 'IfcCountMeasure') and value < 0:
            raise ValueError('该 IFC 数据类型要求数值不小于零。')
        if dtype == 'IfcNormalisedRatioMeasure' and not 0 <= value <= 1:
            raise ValueError('归一化比例应在 0 到 1 之间。')
        return value
    return text_type(value)


def normalize_value(prop, value, schema):
    if not prop.get('supported', True):
        raise ValueError('源 PSD 缺少必要类型信息，请先核对文档：' + prop['name'])
    kind = prop['kind']
    if kind == 'TypePropertySingleValue':
        return scalar_value(prop['data_type'], value, schema)
    if kind == 'TypePropertyEnumeratedValue':
        values = value if isinstance(value, list) else [value]
        if not values or any(item not in prop['enum'] for item in values):
            raise ValueError('枚举值必须来自当前 PSD 的枚举列表。')
        if len(set(values)) != len(values):
            raise ValueError('枚举值不能重复。')
        return values[0] if len(values) == 1 else values
    if kind == 'TypePropertyListValue':
        if not isinstance(value, list) or not value:
            raise ValueError('列表属性需要非空 JSON 数组。')
        return [scalar_value(prop['data_type'], item, schema) for item in value]
    if kind == 'TypePropertyBoundedValue':
        if not isinstance(value, dict) or not value or set(value) - set(['lower', 'upper', 'setpoint']):
            raise ValueError('范围属性使用对象，例如 {"lower": 10, "upper": 20}。')
        result = dict((k, scalar_value(prop['data_type'], v, schema)) for k, v in value.items())
        if 'lower' in result and 'upper' in result and result['lower'] > result['upper']:
            raise ValueError('下限不能大于上限。')
        if 'setpoint' in result:
            if 'lower' in result and result['setpoint'] < result['lower']:
                raise ValueError('设定值小于下限。')
            if 'upper' in result and result['setpoint'] > result['upper']:
                raise ValueError('设定值大于上限。')
        return result
    if kind == 'TypePropertyTableValue':
        if not isinstance(value, dict) or set(value) != set(['defining_values', 'defined_values']):
            raise ValueError('表属性需要 defining_values 和 defined_values 两个数组。')
        left, right = value['defining_values'], value['defined_values']
        if not isinstance(left, list) or not isinstance(right, list) or not left or len(left) != len(right):
            raise ValueError('表属性的两个数组必须非空且等长。')
        return {'defining_values': [scalar_value(prop['data_types'][0], x, schema) for x in left],
                'defined_values': [scalar_value(prop['data_types'][1], x, schema) for x in right]}
    if kind == 'TypePropertyReferenceValue':
        if not isinstance(value, dict) or not value.get('uri'):
            raise ValueError('引用属性使用描述对象，例如 {"uri": "https://...", "identification": "..."}。')
        if set(value) - set(['uri', 'identification', 'name']):
            raise ValueError('引用描述只允许 uri、identification、name。')
        if any(not isinstance(x, text_type) for x in value.values()):
            raise ValueError('引用描述中的值必须为文本。')
        return value
    if kind == 'TypeComplexProperty':
        if not isinstance(value, dict) or not value:
            raise ValueError('复合属性需要非空 JSON 对象。')
        children = dict((x['name'], x) for x in prop['children'])
        if set(value) - set(children):
            raise ValueError('复合属性包含 PSD 未定义的子属性。')
        return dict((key, normalize_value(children[key], val, schema)) for key, val in value.items())
    raise ValueError('未识别的 PSD 属性结构：' + kind)


def validate_record(prop, value, unit, schema):
    value = normalize_value(prop, value, schema)
    d = descriptor(prop, schema)
    if d['unit'] == 'custom' and not unit.strip():
        raise ValueError('此量纲未预设单位，请明确填写单位（或 dimensionless）。')
    if d['mode'] == 'json' and prop['kind'] != 'TypePropertyReferenceValue' and not unit.strip():
        raise ValueError('结构化数值请填写单位说明；无量纲填写 dimensionless。')
    if d['unit'] not in ('', 'custom') and unit != d['unit']:
        raise ValueError('此属性使用固定输入单位：' + d['unit'])
    return {'value': value, 'unit': unit, 'data_type': prop.get('data_type', ''),
            'kind': prop['kind'], 'reference_type': prop.get('reference_type', '')}


class PsetCatalog(object):
    def __init__(self, data, schema):
        self.schema = schema
        self.metadata = data.get('metadata', {})
        self.psets = dict((item['name'], item) for item in data['psets'])
        self._applicable_cache = {}

    @classmethod
    def from_file(cls, path, schema):
        with io.open(path, 'r', encoding='utf-8') as stream:
            return cls(json.load(stream), schema)

    def applicable(self, entity, predefined='', query=''):
        cache_key = (entity, predefined, query)
        if cache_key in self._applicable_cache:
            return list(self._applicable_cache[cache_key])
        chain = self.schema.ancestors(entity)
        result = []
        for name, pset in self.psets.items():
            if pset['template_type'] in ('PSET_MATERIALDRIVEN', 'PSET_PROFILEDRIVEN', 'PSET_TYPEDRIVENONLY'):
                continue
            if query.lower() not in (name + ' ' + pset.get('definition', '')).lower():
                continue
            if any(cls in chain and (not enum or enum == predefined)
                   for cls, enum in pset['applicability']):
                result.append(name)
        result = sorted(result, key=lambda name: (not any(c == entity for c, e in self.psets[name]['applicability']), name))
        self._applicable_cache[cache_key] = result
        return list(result)

    def property(self, pset, prop):
        for item in self.psets[pset]['properties']:
            if item['name'] == prop:
                return item
        raise KeyError(_key(pset, prop))

    def active_records(self, records, entity, predefined):
        applicable = set(self.applicable(entity, predefined))
        return dict((key, value) for key, value in records.items()
                    if key.rsplit('.', 1)[0] in applicable)


def dumps(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)
