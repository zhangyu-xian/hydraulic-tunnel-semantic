"""Schema-directed scalar provenance and explicit, identity-based IFC relationships."""
import json
import math
from ifcopenshell import ifcopenshell_wrapper as wrapper
from ifcopenshell.util.element import get_pset
from lib.ifc44_converter_generic import attach_properties

PSET = 'RevitSourceAttributes'


def preserve_scalar(model, old, new, index, pending):
    if not (new.is_a('IfcObject') or new.is_a('IfcTypeObject') or new.is_a('IfcContext')):
        return False
    val = old[index]
    if type(val) not in (bool, int, float, str):
        return False
    schema = wrapper.schema_by_name(old.file.schema_identifier)
    attr = schema.declaration_by_name(old.is_a()).all_attributes()[index]
    named = attr.type_of_attribute().as_named_type()
    if not named:
        return False
    dtype = named.declared_type().name()
    if named.declared_type().as_enumeration_type():
        wrapped_type = 'IfcLabel'
    elif named.declared_type().as_type_declaration():
        wrapped_type = dtype
    else:
        return False
    value = model.create_entity(wrapped_type, val)
    prop = model.create_entity('IfcPropertySingleValue', Name=attr.name(),Specification=old.is_a()+'.'+attr.name()+' ('+dtype+')',NominalValue=value)
    pending.append((new,prop))
    return True


def attach_scalars(model,pending,report,gid):
    groups = {}
    for obj,prop in pending:
        groups.setdefault(obj,[]).append(prop)
    details=[]
    for obj,props in groups.items():
        if get_pset(obj,PSET,should_inherit=False):
            raise ValueError('Source provenance property set already exists: '+obj.GlobalId)
        attach_properties(model,obj,obj.GlobalId,PSET,props,gid)
        for prop in props:
            details.append(dict(global_id=obj.GlobalId, target=obj.is_a(), source=prop.Specification,
                name=prop.Name, type=prop.NominalValue.is_a(), value=prop.NominalValue.wrappedValue))
    report['preserved_source_attributes']=details


def verify_scalars(model,report):
    for item in report['preserved_source_attributes']:
        ps=get_pset(model.by_guid(item['global_id']),PSET,should_inherit=False)
        prop,=[p for p in model.by_id(ps['id']).HasProperties if p.Name==item['name']]
        actual=prop.NominalValue.wrappedValue
        equal=math.isclose(actual,item['value'],rel_tol=1e-12,abs_tol=1e-9) if type(actual) is float else actual==item['value']
        if not equal or prop.Specification!=item['source'] or prop.NominalValue.is_a()!=item['type']:
            raise ValueError('Source attribute roundtrip mismatch: '+item['source'])
    report['roundtrip']['source_attributes_verified']=len(report['preserved_source_attributes'])


def relations(model,specs,index,gid,verify_only=False):
    def resolve(ref):
        if isinstance(ref,list):
            found = [resolve(r) for r in ref]
            if not found or len(set(found))!=len(found):
                raise ValueError('Empty or duplicate relationship members.')
            return found
        if isinstance(ref,dict) and len(ref)==1:
            if 'source_key' in ref: return model.by_id(index[ref['source_key']]['ifc_id'])
            if 'global_id' in ref: return model.by_guid(ref['global_id'])
        raise ValueError('Relation endpoint requires source_key or global_id.')
    result=[]
    schema=wrapper.schema_by_name(model.schema_identifier)
    for spec in specs or []:
        cls=spec['entity']
        decl=schema.declaration_by_name(cls)
        parents=decl
        while parents and parents.name()!='IfcRelationship':
            parents=parents.supertype()
        if not parents or decl.is_abstract():
            raise ValueError('Expected a concrete IfcRelationship: '+cls)
        attrs={a.name():a for a in decl.all_attributes()}
        fields=spec['attributes']
        if not fields or any(k not in attrs or k in ('OwnerHistory','GlobalId') for k in fields):
            raise ValueError('Invalid relationship attributes: '+cls)
        vals={k:resolve(v) for k,v in fields.items()}
        def equivalent(obj,k,v):
            actual=getattr(obj,k)
            if isinstance(v,list):
                typ=attrs[k].type_of_attribute().as_aggregation_type()
                if typ is None: return False
                if typ.type_of_aggregation_string()=='set': return set(actual or ())==set(v)
                return tuple(actual or ())==tuple(v)
            return actual==v
        found=[r for r in model.by_type(cls,False) if all(equivalent(r,k,v) for k,v in vals.items())]
        if len(found)>1: raise ValueError('Ambiguous existing relationship: '+cls)
        if verify_only and not found:
            raise ValueError('Explicit relationship missing on reread: '+cls)
        # 中文说明仅用于阅读。保留原有关系标识的计算方式，避免编辑注释改变 GlobalId。
        identity_spec = {k: v for k, v in spec.items() if k != '_注释'}
        ident=gid('explicit relationship|'+json.dumps(identity_spec,sort_keys=True,ensure_ascii=False))
        rel=found[0] if found else model.create_entity(cls,GlobalId=ident,**vals)
        result.append(dict(id=rel.id(),entity=cls,spec=spec,created=not bool(found)))
    return result


def verify_relations(model,items,index,gid):
    for item in items:
        check,=relations(model,[item['spec']],index,gid,verify_only=True)
        if check['created'] or item['id']!=check['id']:
            raise ValueError('Explicit relationship roundtrip mismatch: '+item['entity'])


def preserve_materials(model, planned, report, gid):
    """Keep an exact material reference if the pinned schema forbids a direct assignment."""
    allowed=('IfcElement','IfcElementType','IfcStructuralMember','IfcPort','IfcGeoscienceObservation')
    forbidden=('IfcFeatureElementSubtraction','IfcVirtualElement')
    converted={}
    for rel in list(model.by_type('IfcRelAssociatesMaterial')):
        keep=[]
        for obj in rel.RelatedObjects:
            if obj.id() not in planned or (any(obj.is_a(cls) for cls in allowed) and
                                           not any(obj.is_a(cls) for cls in forbidden)):
                keep.append(obj)
                continue
            mat=rel.RelatingMaterial
            if not mat.is_a('IfcMaterialDefinition') or not obj.is_a('IfcObject'):
                raise ValueError('Cannot represent material assignment as source provenance: '+rel.GlobalId)
            prop=model.create_entity('IfcPropertyReferenceValue',Name='Material_'+rel.GlobalId,
                Specification='Source IfcRelAssociatesMaterial '+rel.GlobalId,PropertyReference=mat)
            converted.setdefault(obj,[]).append(prop)
        if len(keep)!=len(rel.RelatedObjects):
            if keep: rel.RelatedObjects=keep
            else: model.remove(rel)
    details=[]
    for obj,props in converted.items():
        if get_pset(obj,'RevitSourceMaterials',should_inherit=False):
            raise ValueError('Source material provenance already present: '+obj.GlobalId)
        attach_properties(model,obj,obj.GlobalId,'RevitSourceMaterials',props,gid)
        details.extend(dict(global_id=obj.GlobalId,name=p.Name,material_id=p.PropertyReference.id()) for p in props)
    report['preserved_material_references']=details


def verify_materials(model,report):
    for info in report['preserved_material_references']:
        pset=get_pset(model.by_guid(info['global_id']),'RevitSourceMaterials',should_inherit=False)
        prop,=[p for p in model.by_id(pset['id']).HasProperties if p.Name==info['name']]
        if prop.PropertyReference.id()!=info['material_id']:
            raise ValueError('Material provenance changed: '+info['global_id'])


def reclassify_transit_psets(model, targets, report, gid):
    """Split a shared source set only when some members still use its original class."""
    classes={'Pset_BuildingElementProxyCommon':'IfcBuildingElementProxy','Pset_BuildingSystemCommon':'IfcBuildingSystem'}
    for ps in list(model.by_type('IfcPropertySet')):
        if ps.Name not in classes: continue
        relations=[r for r in model.get_inverse(ps) if r.is_a('IfcRelDefinesByProperties') and r.RelatingPropertyDefinition==ps]
        def changed(obj):
            return obj.id() in targets and not obj.is_a(classes[ps.Name])
        if not any(changed(o) for r in relations for o in r.RelatedObjects): continue
        name=ps.Name
        rename='RevitSource_'+name[5:]
        report['renamed_source_psets'][name]+=1
        if len(relations)==len(model.get_inverse(ps)) and all(changed(o) for r in relations for o in r.RelatedObjects):
            ps.Name=rename
            continue
        clone=model.create_entity('IfcPropertySet',GlobalId=gid(ps.GlobalId+'|transit provenance'),
                                  Name=rename,Description=ps.Description,HasProperties=ps.HasProperties)
        for r in relations:
            moved=[o for o in r.RelatedObjects if changed(o)]
            keep=[o for o in r.RelatedObjects if not changed(o)]
            if not moved: continue
            if not keep: r.RelatingPropertyDefinition=clone
            else:
                r.RelatedObjects=keep
                model.create_entity('IfcRelDefinesByProperties',GlobalId=gid(r.GlobalId+'|transit provenance'),
                                    RelatedObjects=moved,RelatingPropertyDefinition=clone)
