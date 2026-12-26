"""维护工具。只读取随包的固定 EXPRESS，使用原 IfcOpenShell 编译器导出声明数据。"""
from pathlib import Path
import hashlib
import json
import ifcopenshell.express
import express_parser
import schema_class

ROOT = Path(__file__).resolve().parents[1]/'backend'/'conversion'/'engine'
EXP = ROOT/'lib'/'schema'/'IFC4X4.exp'


class SchemaData:
    """记录编译器生成的有序声明及属性，便于启动时复用，无需分发 pickle 缓存。"""
    def __init__(self,name):
        self.data = {'name':str(name), 'names':[], 'declarations':[], 'attributes':[],
                     'inverse':[], 'subtypes':[]}

    def declare(self,kind,name):
        self.data['names'].append([kind,str(name)])

    def begin_schema(self):
        pass

    def simple_type(self,name):
        return ['simple',str(name)]

    def named_type(self,name):
        return ['named',str(name)]

    def aggregation_type(self,kind,lower,upper,nested):
        return ['aggregation',str(kind),lower,upper,nested]

    def typedef(self,name,typ):
        self.data['declarations'].append(['typedef',str(name),typ])

    def entity(self,name,typ):
        self.data['declarations'].append(['entity',str(name),bool(typ.abstract),list(map(str,typ.supertypes))])

    def enumeration(self,name,typ):
        self.data['declarations'].append(['enumeration',str(name),list(map(str,typ.values))])

    def select(self,name,typ):
        self.data['declarations'].append(['select',str(name),list(map(str,typ.values))])

    def entity_attributes(self,name,attrs,derived):
        self.data['attributes'].append([str(name),[[str(n),v,bool(opt)] for n,v,opt in attrs],derived])

    def inverse_attributes(self,name,attrs):
        self.data['inverse'].append([str(name),attrs])

    def entity_subtypes(self,name,types):
        self.data['subtypes'].append([str(name),list(map(str,types))])

    def finalize(self,types):
        self.data['express_sha256']=hashlib.sha256(EXP.read_bytes()).hexdigest()
        self.data['toolkit']=ifcopenshell.version


if __name__=='__main__':
    catalog = json.loads((EXP.parent/'IFC44_entities.json').read_bytes())
    assert hashlib.sha256(EXP.read_bytes()).hexdigest()==catalog['metadata']['exp_sha256']
    data = schema_class.SchemaClass(express_parser.parse(str(EXP)),SchemaData).code.data
    path=EXP.parent/'IFC4X4.declarations.json'
    path.write_bytes(json.dumps(data,default=str,separators=(',',':')).encode())
    print('Declarations',len(data['declarations']),'SHA256',hashlib.sha256(path.read_bytes()).hexdigest())
