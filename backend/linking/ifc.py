"""从源 STEP 记录而非可视化缓存中读取有 GlobalId 的对象。"""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re

from ..ifc.step import parse

GUID = re.compile(r'[0-3][a-zA-Z0-9_$]{21}')
DECL = Path(__file__).resolve().parents[1]/'conversion'/'engine'/'lib'/'schema'/'IFC4X4.declarations.json'


@lru_cache(maxsize=3)
def attributes(schema):
    """按实际模式构建继承属性顺序，避免为具体的锚杆、拱架或实体类型猜测属性位置。"""
    if schema == 'IFC4X4':
        raw = DECL.read_bytes()
        if hashlib.sha256(raw).hexdigest()!='aa762d1634abaf874c39a0a3cd8f2e993739f1e27006bb00e736d1770c4f051b':
            raise ValueError('The bundled IFC4X4 declarations have changed.')
        catalog = json.loads(raw)
        direct = {n:[r[0] for r in attrs] for n,attrs,_ in catalog['attributes']}
        parents = {row[1]:row[3] for row in catalog['declarations'] if row[0]=='entity'}

        @lru_cache(None)
        def fields(name):
            return [k for p in parents[name] for k in fields(p)] + direct.get(name,[])
        types = [(n,fields(n)) for n in parents]
    elif schema in ('IFC4X3','IFC4X3_ADD2','IFC4','IFC2X3'):
        import ifcopenshell
        name = 'IFC4X3_ADD2' if schema=='IFC4X3' else schema
        base = ifcopenshell.ifcopenshell_wrapper.schema_by_name(name)
        types = [(e.name(),[a.name() for a in e.all_attributes()]) for e in base.declarations() if e.as_entity()]
    else:
        raise ValueError(f'Unsupported linking schema {schema}. Use IFC4X4, IFC4X3_ADD2, IFC4 or IFC2X3.')
    return {n.upper():(n,{k:i for i,k in enumerate(attrs)}) for n,attrs in types if attrs[:1]==['GlobalId']}


@dataclass(frozen=True)
class Item:
    step: int
    entity: str
    fields: dict

    def get(self, field):
        return self.fields.get(field)

    @property
    def guid(self):
        return self.get('GlobalId')

    def brief(self):
        return {'step':self.step,'entity':self.entity,'global_id':self.guid,'name':self.get('Name')}


class Model:
    def __init__(self,raw,requests,alias):
        self.schema, records = parse(raw)
        self.alias = alias
        self.ids = Counter()
        self.rows = {}
        names = attributes(self.schema)
        selected = {}
        for rule_id,selector,match_by in requests:
            kind = selector.entity.upper()
            if kind not in names:
                raise ValueError(f'{rule_id} · {alias} — {selector.entity} is not an identifiable entity in {self.schema}.')
            fields = set(selector.conditions)|{'GlobalId','Name',match_by}
            missing = fields-names[kind][1].keys()
            if missing:
                raise ValueError(f'{rule_id} · {alias} — {selector.entity} has no '+', '.join(sorted(missing))+' attribute.')
            selected.setdefault(kind,set()).update(fields)
            self.rows[kind] = []
        for step,row in records.items():
            if row.kind not in names:
                continue
            name, indexes = names[row.kind]
            def value(field):
                i = indexes[field]
                v = row.args[i] if i<len(row.args) else None
                if not isinstance(v,str) or not v.strip():
                    return None
                # IFC 枚举外的点号属于 STEP 语法，字符串字段严格保留原文与大小写。
                return v.strip('.') if field=='PredefinedType' else v
            guid = value('GlobalId')
            if guid:
                self.ids[guid] += 1
            if row.kind in selected:
                self.rows[row.kind].append(Item(step,name,{k:value(k) for k in selected[row.kind]}))

    def select(self,selector):
        checks = selector.conditions
        return [item for item in self.rows[selector.entity.upper()]
                if all(item.get(k)==v for k,v in checks.items())]

    def valid(self,item):
        return bool(GUID.fullmatch(item.guid or '') and self.ids[item.guid]==1)
