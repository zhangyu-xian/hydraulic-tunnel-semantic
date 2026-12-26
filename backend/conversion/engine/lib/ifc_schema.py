"""按随包 IFC4X4 声明注册模式，保留 IfcOpenShell 自身的类型和属性构造过程。"""
import hashlib
import json
from types import SimpleNamespace
import ifcopenshell.express
import schema_class

DECLARATIONS_SHA256 = 'aa762d1634abaf874c39a0a3cd8f2e993739f1e27006bb00e736d1770c4f051b'


def instantiate(exp):
    # 声明由 tools/build_schema.py 在发布前导出，仅允许加载绑定当前 EXPRESS 的本地数据。
    raw = exp.with_suffix('.declarations.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != DECLARATIONS_SHA256:
        raise ValueError('IFC4X4 declarations differ from the bundled release.')
    data = json.loads(raw)
    if (data['express_sha256'] != hashlib.sha256(exp.read_bytes()).hexdigest() or
            data['toolkit'] != ifcopenshell.version or data['name'] != 'IFC4X4'):
        raise ValueError('This schema requires the bundled IFC4X4 version and IfcOpenShell 0.9.0.post1.')
    model = schema_class.LateBoundSchemaInstantiator(data['name'])

    def reference(spec):
        kind, *args = spec
        if kind == 'simple':
            return model.simple_type(args[0])
        if kind == 'named':
            return model.named_type(args[0])
        if kind == 'aggregation':
            return model.aggregation_type(*args[:3],reference(args[3]))
        raise ValueError('Unknown EXPRESS reference.')

    for kind,name in data['names']:
        model.declare(kind,name)
    model.begin_schema()
    for kind,name,arg,*rest in data['declarations']:
        if kind == 'typedef':
            model.typedef(name,reference(arg))
        elif kind == 'entity':
            model.entity(name,SimpleNamespace(abstract=arg,supertypes=rest[0]))
        elif kind == 'select':
            model.select(name,SimpleNamespace(values=arg))
        elif kind == 'enumeration':
            model.enumeration(name,SimpleNamespace(values=arg))
        else:
            raise ValueError('Unknown declaration type.')
    for name,attrs,derived in data['attributes']:
        model.entity_attributes(name,[(n,reference(ref),opt) for n,ref,opt in attrs],derived)
    for name,items in data['inverse']:
        model.inverse_attributes(name,items)
    for parent,children in data['subtypes']:
        model.entity_subtypes(parent,children)
    model.finalize({name for kind,name in data['names'] if kind!='select_type'})
    return model
