# -*- coding: utf-8 -*-
"""Registry adapter for native shared parameters; Python 2.7/3, no Revit."""
from __future__ import unicode_literals
import hashlib
import io
import json
from ifc44_psets import descriptor, validate_record, parameter_name, parameter_guid, text_type


class SharedParameterCatalog(object):
    def __init__(self, data, sha256, units):
        self.entries = dict((r['pset'] + '.' + r['property'], r) for r in data['properties'])
        self._applicable_cache = {}
        self._project_names = None
        self._project_guids = None
        self.sha256 = sha256
        self.units = units
        self.units_sha256 = hashlib.sha256(json.dumps(units, sort_keys=True, ensure_ascii=True).encode('utf-8')).hexdigest()
        self.psd_sha256 = next(x['sha256'] for x in data['report']['source_files'] if x['name'].lower().endswith('.zip'))

    @classmethod
    def from_file(cls, path, units):
        with open(path, 'rb') as stream:
            raw = stream.read()
        return cls(json.loads(raw.decode('utf-8-sig')), hashlib.sha256(raw).hexdigest(), units)

    def entry(self, key):
        return self.entries[key]

    def applicable_keys(self, catalog, target):
        cache_key = (target['entity'], target['predefined'])
        if cache_key not in self._applicable_cache:
            applicable = set(catalog.applicable(*cache_key))
            self._applicable_cache[cache_key] = sorted(k for k in self.entries if k.rsplit('.', 1)[0] in applicable)
        return self._applicable_cache[cache_key]

    def _index_project_fields(self):
        names, guids = {}, {}
        for key, entry in self.entries.items():
            pset, prop = key.rsplit('.', 1)
            for scope, definition in entry['parameters'].items():
                names[definition['name']] = key
                names[parameter_name(pset, prop, scope == 'Type')] = key
                for guid in (definition.get('guid'), parameter_guid(pset, prop, scope == 'Type')):
                    if guid:
                        guids.setdefault(guid.lower(), set()).add(key)
        self._project_names, self._project_guids = names, guids

    def project_names(self):
        if self._project_names is None:
            self._index_project_fields()
        return self._project_names

    def classify_project_field(self, name, guid):
        """Catalog membership, distinct from applicability and value validation."""
        key = self.project_names().get(name)
        if key is None:
            return None, 'unknown'
        declared = self._project_guids.get(guid.lower(), set()) if guid else set()
        if declared and key not in declared:
            return key, 'conflict'
        return key, 'guid' if key in declared else 'name'

    def unit_for(self, key, prop, schema):
        d = descriptor(prop, schema)
        configured = self.units.get('by_property', {}).get(key)
        if configured is None:
            configured = self.units.get('by_data_type', {}).get(prop.get('data_type', ''))
        if d['mode'] == 'json':
            return configured or ''
        if d['unit'] == 'custom':
            if not configured:
                raise ValueError('属性缺少 NUMBER 单位约定：' + key + '。请在 lib/IFC44_units.json 中配置。')
            return configured
        if configured is not None and configured != d['unit']:
            raise ValueError('单位约定与该属性固定输入单位冲突：' + key)
        return d['unit']

    def normalized(self, key, value, catalog):
        pset, propname = key.rsplit('.', 1)
        prop = catalog.property(pset, propname)
        spec = descriptor(prop, catalog.schema)
        unit = self.unit_for(key, prop, catalog.schema)
        if spec['mode'] == 'json' and isinstance(value, dict) and set(value) == {'value', 'unit'}:
            explicit_unit = value['unit']
            if not isinstance(explicit_unit, text_type) or not explicit_unit.strip():
                raise ValueError('JSON 中的 unit 应为非空文本。')
            explicit_unit = explicit_unit.strip()
            if unit and unit != explicit_unit:
                raise ValueError('JSON 中的单位与目录中的单位约定不一致。')
            value, unit = value['value'], explicit_unit
        if spec['mode'] == 'json' and prop['kind'] != 'TypePropertyReferenceValue' and not unit:
            raise ValueError('结构化属性需要明确单位。请使用 {"value": ..., "unit": "..."}，无量纲写 dimensionless。')
        return validate_record(prop, value, unit, catalog.schema)
