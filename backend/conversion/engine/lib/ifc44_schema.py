# -*- coding: utf-8 -*-
"""Small, dependency-free EXPRESS declaration reader (Python 2.7 / 3).

This reads entity inheritance and enumeration declarations for a selector.
It is NOT an EXPRESS compiler or an IFC validator.
"""
from __future__ import unicode_literals

import io
import re
import json


ALIASES = {
    'IfcAlignment': '轴线 路线 隧洞中心线 alignment',
    'IfcBorehole': '钻孔 勘探孔 borehole',
    'IfcReinforcingMesh': '钢筋网 网片 reinforcing mesh',
    'IfcProject': '项目 工程项目 project',
    'IfcSite': '场地 site',
    'IfcBuilding': '建筑 建筑物 building',
    'IfcBuildingStorey': '建筑楼层 storey',
    'IfcSpace': '空间 房间 space',
    'IfcSystem': '系统 system',
    'IfcDistributionSystem': '机电 配流 给水 通风 distribution system',
    'IfcGroundReinforcementElement': '岩体加固 锚杆 rock bolt',
    'IfcArchElement': '拱形构件 钢拱架 工字钢 喷混 喷层 衬砌 steel rib lining shotcrete',
    'IfcTunnel': '隧洞 隧道 整体 tunnel',
    'IfcTunnelPart': '隧洞分段 洞段 tunnel part',
    'IfcTunnelTypicalSection': '隧洞典型区段 typical section',
    'IfcBuiltSystem': '建造系统 支护系统 衬砌系统 built system',
    'IfcElementAssembly': '构件装配体 assembly',
    'IfcMechanicalFastener': '机械紧固件 螺栓 fastener',
    'IfcBeam': '梁 beam',
    'IfcMember': '杆件 member',
    'IfcWall': '墙 wall',
    'IfcSlab': '板 slab',
    'IfcCovering': '覆盖层 covering',
    'IfcBuildingElementProxy': '代理构件 proxy',
}

ENUM_HINTS = {
    'BOLT': '对岩体锚杆，可选 IfcGroundReinforcementElement / BOLT。',
    'STEELRIB': '弧形钢型材构成的隧洞钢拱架。',
    'LINING': '曲面衬层；二衬与喷混再用施工方法等属性区分。',
    'TUNNELSECTION': '任意长度的隧洞纵向分段。',
    'UTILITIES': '该版定义包括输水、燃气、电力等用途。',
    'TUNNEL_SUPPORT': '隧洞支护构件的功能组合。',
    'TUNNEL_LINING': '隧洞衬砌构件的功能组合。',
    'USERDEFINED': '需要填写 ObjectType 用户定义说明。',
}


def _without_comments(source):
    """Remove nested block and line comments without damaging quoted strings."""
    out = []
    i = 0
    depth = 0
    quoted = False
    while i < len(source):
        pair = source[i:i + 2]
        char = source[i]
        if depth:
            if pair == '(*':
                depth += 1
                i += 2
            elif pair == '*)':
                depth -= 1
                i += 2
            else:
                out.append('\n' if char == '\n' else ' ')
                i += 1
        elif quoted:
            out.append(char)
            if char == "'":
                if pair == "''":
                    out.append("'")
                    i += 2
                    continue
                quoted = False
            i += 1
        elif pair == '(*':
            depth = 1
            out.append(' ')
            i += 2
        elif pair == '--':
            end = source.find('\n', i)
            i = len(source) if end < 0 else end
        else:
            out.append(char)
            if char == "'":
                quoted = True
            i += 1
    if depth:
        raise ValueError('Unclosed EXPRESS block comment.')
    return ''.join(out)


class ExpressCatalog(object):
    @classmethod
    def from_catalog_file(cls, path):
        with io.open(path, 'r', encoding='utf-8') as stream:
            data = json.load(stream)
        if data.get('format_version') != 1:
            raise ValueError('Unsupported entity catalog format.')
        obj = cls.__new__(cls)
        obj.schema_name = data['metadata']['schema']
        obj.entities = data['entities']
        obj.enums = data['enums']
        obj.aliases = data['aliases']
        obj.metadata = data['metadata']
        for name, entity in obj.entities.items():
            if any(p not in obj.entities for p in entity['parents']):
                raise ValueError('Entity catalog contains missing parent: ' + name)
        return obj

    def __init__(self, source):
        source = _without_comments(source)
        match = re.search(r'\bSCHEMA\s+(\w+)\s*;', source, re.I)
        if not match:
            raise ValueError('SCHEMA declaration not found.')
        self.schema_name = match.group(1)
        self.entities = {}
        self.enums = {}
        self.aliases = {}
        for name, body in re.findall(
                r'\bTYPE\s+(\w+)\s*=\s*(.*?)\bEND_TYPE\s*;', source, re.I | re.S):
            enum = re.match(r'ENUMERATION\s+OF\s*\((.*?)\)\s*;', body, re.I | re.S)
            if enum:
                self.enums[name] = [x.strip() for x in enum.group(1).split(',') if x.strip()]
            else:
                alias = re.match(r'(\w+)\s*;', body)
                if alias:
                    self.aliases[name] = alias.group(1)
        for name, body in re.findall(
                r'\bENTITY\s+(\w+)\b(.*?)\bEND_ENTITY\s*;', source, re.I | re.S):
            subtype = re.search(r'\bSUBTYPE\s+OF\s*\(([^)]+)\)', body, re.I | re.S)
            parents = re.findall(r'\bIfc\w+\b', subtype.group(1)) if subtype else []
            predefined = re.search(r'\bPredefinedType\s*:\s*(?:OPTIONAL\s+)?(\w+)\s*;', body, re.I)
            self.entities[name] = {
                'parents': parents,
                'abstract': bool(re.search(r'^\s*(?:;\s*)?ABSTRACT\b', body, re.I)),
                'predefined_type': predefined.group(1) if predefined else None,
            }
        if not self.entities:
            raise ValueError('No ENTITY declarations found.')

    @classmethod
    def from_file(cls, path):
        with io.open(path, 'r', encoding='utf-8-sig') as stream:
            return cls(stream.read())

    def ancestors(self, name):
        result = []
        pending = [name]
        while pending:
            item = pending.pop(0)
            if item in result:
                continue
            result.append(item)
            pending.extend(self.entities.get(item, {}).get('parents', []))
        return result

    def enum_values(self, name):
        for entity in self.ancestors(name):
            typename = self.entities.get(entity, {}).get('predefined_type')
            seen = set()
            while typename in self.aliases and typename not in seen:
                seen.add(typename)
                typename = self.aliases[typename]
            if typename in self.enums:
                return list(self.enums[typename])
        return []

    def concrete_entities(self, scope='elements', query=''):
        roots = {
            'elements': ('IfcElement',),
            'spatial': ('IfcSpatialElement',),
            'systems': ('IfcSystem',),
            'all': (),
        }[scope]
        words = query.lower().split()
        result = []
        for name in sorted(self.entities):
            if self.entities[name]['abstract']:
                continue
            chain = self.ancestors(name)
            if roots and not any(root in chain for root in roots):
                continue
            haystack = (name + ' ' + ALIASES.get(name, '')).lower()
            if all(word in haystack for word in words):
                result.append(name)
        return result

    def validate_choice(self, entity, predefined, object_type):
        if entity not in self.entities or self.entities[entity]['abstract']:
            raise ValueError('请选择当前 EXPRESS 中可实例化的实体。')
        values = self.enum_values(entity)
        if values and predefined not in values:
            raise ValueError('请选择该实体允许的预定义类型。')
        if not values and predefined:
            raise ValueError('该实体没有可选的预定义类型枚举。')
        if predefined == 'USERDEFINED' and not object_type.strip():
            raise ValueError('USERDEFINED 必须填写 ObjectType 说明。')
        return True
