"""所有来源共享的规则入口。应用不执行配置中的代码、查询、路径或表达式。"""
from __future__ import annotations

import json
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

ID = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r'^[^\s/\\:\x00-\x1f]+$')]
Text = Annotated[str, StringConstraints(min_length=1, max_length=1024, pattern=r'^[^\x00-\x1f]+$')]
Attribute = Literal['Name', 'GlobalId', 'ObjectType', 'PredefinedType', 'Tag', 'LongName', 'Description', 'ElementType']


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)


class Document(Strict):
    filename: Annotated[str, StringConstraints(max_length=255, pattern=r'^[^/\\:\x00-\x1f]+\.[Ii][Ff][Cc]$')]
    sha256: Annotated[str, StringConstraints(pattern=r'^[0-9A-Fa-f]{64}$')] | None = None


class Definition(Strict):
    id: ID
    link_type: Literal['DirectedBinaryLink']
    from_document: ID
    to_document: ID
    identifier_type: Literal['StringBasedIdentifier']
    identifier_field: Literal['GlobalId']


class Selector(Strict):
    entity: Annotated[str, StringConstraints(pattern=r'^[Ii][Ff][Cc][a-zA-Z0-9_]+$', max_length=128)]
    Name: Text | None = None
    GlobalId: Text | None = None
    ObjectType: Text | None = None
    PredefinedType: Text | None = None
    Tag: Text | None = None
    LongName: Text | None = None
    Description: Text | None = None
    ElementType: Text | None = None

    @model_validator(mode='after')
    def validate_values(self):
        for field in self.model_fields_set:
            val = getattr(self, field)
            if val is None or not val.strip():
                raise ValueError(f'{field} cannot be blank. Omit unused filters.')
        return self

    @property
    def conditions(self):
        return self.model_dump(exclude={'entity'}, exclude_none=True)


class Rule(Strict):
    id: ID
    from_filter: Selector
    to_filter: Selector
    match_by: Attribute


class Rules(Strict):
    schema_version: Literal['1.0']
    mode: Literal['rules']
    container_id: ID
    documents: dict[ID, Document] = Field(min_length=2)
    linkset: Definition
    rules: list[Rule] = Field(min_length=1, max_length=256)

    @model_validator(mode='after')
    def check_references(self):
        link = self.linkset
        keys = (link.from_document,link.to_document)
        if keys[0] == keys[1]:
            raise ValueError('Choose two distinct document aliases.')
        if any(k not in self.documents for k in keys):
            raise ValueError('Both document aliases must be declared in documents.')
        if len(self.rules) != len({r.id for r in self.rules}):
            raise ValueError('Rule IDs must be unique.')
        return self


def _unique(items):
    result = {}
    for k,v in items:
        if k in result:
            raise ValueError('Duplicate JSON field: '+k[:120])
        result[k] = v
    return result


def parse_rules(value: bytes | str | dict) -> Rules:
    """未来模型可返回普通字典，与文件上传复用严格校验。生成器不持有工作区或写入权限。"""
    try:
        if isinstance(value, bytes):
            value = value.decode('utf-8-sig')
        if isinstance(value, str):
            value = json.loads(value, object_pairs_hook=_unique)
        if isinstance(value,dict) and value.get('mode')!='rules':
            raise ValueError('Upload a rules JSON with mode "rules". Explicit links are an output format.')
        return Rules.model_validate(value)
    except ValidationError as e:
        errors = e.errors(include_url=False,include_input=False)
        msg = ['.'.join(map(str, err['loc']))+' — '+err['msg'] for err in errors[:4]]
        raise ValueError('Invalid rules. '+' · '.join(msg)) from e
    except (UnicodeError,json.JSONDecodeError,RecursionError) as e:
        raise ValueError('Use a valid UTF-8 JSON document.') from e

def contract_schema():
    # 对象键的格式约束用 propertyNames 表达，便于不同 JSON Schema 工具一致地读取。
    contract=Rules.model_json_schema()
    documents=contract['properties']['documents']
    pattern,spec=next(iter(documents.pop('patternProperties').items()))
    documents.setdefault('propertyNames',{})['pattern']=pattern
    # 可选筛选条件可以省略。显式 null 或空白会误导规则生成方，因此在 Schema 中也禁用。
    filters=contract['$defs']['Selector']['properties']
    for key,field in filters.items():
        if key=='entity':
            continue
        alternatives=field.pop('anyOf',[])
        field.update(next((item for item in alternatives if item.get('type')=='string'),{}))
        field.pop('default',None)
        field['allOf']=[{'pattern':r'\S'}]
    documents['additionalProperties']=spec
    contract['$schema']='https://json-schema.org/draft/2020-12/schema'
    return contract
