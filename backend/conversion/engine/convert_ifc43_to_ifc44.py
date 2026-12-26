# -*- coding: utf-8 -*-
"""Generic IFC44Semantic converter with optional keyed geometry and relationships.
Hy_tunnel uses worker.py. For a local standalone run, provide --config project.json.
"""
from __future__ import annotations
import contextlib
import datetime
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass

ROOT = Path(__file__).resolve().parent
LIB = ROOT / 'lib'
sys.path.insert(0, str(LIB))
import ifcopenshell
import ifcopenshell.express
import ifcopenshell.guid
import ifcopenshell.util.element
import ifcopenshell.validate
from lib.ifc44_bundle import load_catalog
from lib.ifc44_embedded_source import extract_baseline as extract_embedded_baseline
from lib.ifc44_context_graph import GRAPH_KEY
from lib.ifc44_restore_context_graph import apply_verified_context_graph, verify_restored_context_graph
from lib.ifc44_transit_audit import audit
from lib.ifc44_psets import validate_record

NS = uuid.UUID('14d5d851-bcf1-5c85-b811-7b51f1bc3543')


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def gid(text): return ifcopenshell.guid.compress(uuid.uuid5(NS, text).hex)
def props(element): return ifcopenshell.util.element.get_psets(element, should_inherit=False)


@dataclass
class Config:
    input_ifc: Path
    output_ifc: Path
    express: Path = LIB / 'schema/IFC4X4.exp'
    expected_json: Path | None = None
    readiness_json: Path | None = None
    source_global_ids: dict | None = None  # Exact SourceKey -> exported GlobalId overrides.
    curve_transform_mm: list | None = None  # Explicit 4x4 RevitInternal-mm -> IFC-world-mm, only if no native geometry.
    create_context: bool = False  # Fallback only; embedded context always has priority.
    tunnel_id: str = 'TUN-001'
    tunnel_name: str = '水工隧洞'
    tunnel_predefined: str = 'UTILITIES'
    part_id: str = 'PART-001'
    part_name: str = '水工隧洞洞段'
    part_predefined: str = 'TUNNELSECTION'
    part_usage: str = 'LONGITUDINAL'
    # These values are explicit project configuration, never inferred from names.
    # Exact GlobalId -> {entity, predefined, object_type}; empty means preserve.
    extra_mappings: dict | None = None
    run_express_rules: bool = True
    fail_on_validation_errors: bool = True
    alignment_geometry_json: Path | None = None  # Explicit, SHA-256-bound recovery for omitted alignment/stations.
    excavation_host_global_ids: dict | None = None  # Excavation GlobalId -> host GlobalId.


    geometry_json: Path | None = None
    geometry_sha256: str | None = None
    relationships: list | None = None
    preserve_source_scalars: bool = True
    recovery_json: Path | None = None
    audit_json: Path | None = None
    structural_axis: dict | None = None
    source_sha256: str | None = None  # Optional project settings guard.

from lib import ifc44_supplement as supplement
from lib import ifc44_prepared as prepared
from lib import ifc44_migration_support as support


def register_schema(exp, *, register=True):
    catalog=load_catalog(str(LIB))
    if digest(exp)!=catalog.schema.metadata['exp_sha256']:
        raise ValueError('EXPRESS 与随包实体/PSD 目录不一致，不能混用版本。')
    if not register:
        return catalog
    ensure_registered(exp)
    return catalog


def ensure_registered(exp):
    try: ifcopenshell.ifcopenshell_wrapper.schema_by_name('IFC4X4')
    except RuntimeError:
        from lib.ifc_schema import instantiate
        ifcopenshell.register_schema(instantiate(Path(exp)))


def extract_baseline(source, catalog):
    from lib.ifc44_converter_generic import recover_baseline
    return recover_baseline(source, catalog, props, extract_embedded_baseline)


def migrate_graph(source, target_schema, planned, report, preserve_scalars=False):
    """Two passes preserve IDs and all forward references; derived values stay *."""
    target=ifcopenshell.file(schema=target_schema)
    schema=ifcopenshell.ifcopenshell_wrapper.schema_by_name(target_schema)
    original=list(source);mapping={};declarations={};pending=[]
    for old in original:
        cls=planned.get(old.id(),{}).get('entity',old.is_a())
        if cls not in declarations:
            decl=schema.declaration_by_name(cls)
            if decl.is_abstract():raise ValueError('不能实例化抽象实体：'+cls)
            declarations[cls]=({a.name():i for i,a in enumerate(decl.all_attributes())},decl.derived())
        mapping[old.id()]=target.create_entity(cls,id=old.id())
    def translate(value):
        if isinstance(value,ifcopenshell.entity_instance):
            if value.id():return mapping[value.id()]
            return target.create_entity(value.is_a(),translate(value.wrappedValue))
        if isinstance(value,(tuple,list)):return tuple(translate(v) for v in value)
        return value
    for old in original:
        new=mapping[old.id()];attrs,derived=declarations[new.is_a()]
        choice=planned.get(old.id())
        for index in range(len(old)):
            name=old.attribute_name(index)
            if name not in attrs:
                if old[index] is not None and preserve_scalars and support.preserve_scalar(target,old,new,index,pending):continue
                if old[index] is not None:report['dropped_attributes'].append(dict(id=old.id(),attribute=name,value=str(old[index])[:160]))
                continue
            j=attrs[name]
            if derived[j]:continue
            if choice and name=='PredefinedType':continue
            value=old[index]
            if value is not None:
                try:new[j]=translate(value)
                except Exception as error:raise ValueError('属性迁移失败 #{0} {1}.{2}: {3}'.format(old.id(),new.is_a(),name,error)) from error
        if choice:
            if 'PredefinedType' in attrs:new.PredefinedType=choice['predefined'] or None
            if choice.get('object_type'):
                if 'ObjectType' in attrs:new.ObjectType=choice['object_type']
                elif 'ElementType' in attrs:new.ElementType=choice['object_type']
            if 'CompositionType' in attrs and not new.CompositionType:new.CompositionType='ELEMENT'
            if 'UsageType' in attrs and not new.UsageType:new.UsageType='NOTDEFINED'
    # No populated non-equivalent attribute may silently disappear.
    if report['dropped_attributes']:raise ValueError('目标类缺少已填写的源属性，详见 dropped_attributes；本次未输出。')
    support.attach_scalars(target,pending,report,gid)
    target.header.file_name.author=source.header.file_name.author
    target.header.file_name.organization=source.header.file_name.organization
    target.header.file_description.description=('IFC44Semantic EXPRESS migration; no certified MVD claimed',)
    return target,mapping


def restore_types(source,target,planned,report,catalog):
    groups=defaultdict(list)
    source_types=[]
    for relation in source.by_type('IfcRelDefinesByType'):
        affected=[e for e in relation.RelatedObjects if e.id() in planned and e.is_a('IfcElement')]
        if not affected:continue
        affected_ids={e.id() for e in affected}
        copied=target.by_id(relation.id());remaining=[e for e in copied.RelatedObjects if e.id() not in affected_ids]
        if remaining:copied.RelatedObjects=remaining
        else:target.remove(copied)
        provenance_members=[]
        for e in affected:
            choice=planned[e.id()];type_choice=choice.get('target_type') or choice
            type_cls=type_choice['entity'] if type_choice['entity'].endswith('Type') else type_choice['entity']+'Type'
            if type_cls not in catalog.schema.entities:
                if (not choice.get('target_type') and target.by_id(e.id()).is_a('IfcObjectDefinition') and
                        relation.RelatingType.is_a('IfcTypeProduct')):
                    provenance_members.append(target.by_id(e.id()))
                    continue
                raise ValueError('目标构件无可恢复的对应类型类：'+choice['entity'])
            groups[(relation.RelatingType.id(),type_cls,type_choice['predefined'],type_choice.get('object_type',''))].append(target.by_id(e.id()))
        if provenance_members:
            original=target.by_id(relation.RelatingType.id())
            reference=target.create_entity('IfcRelAssignsToProduct',
                GlobalId=gid(relation.GlobalId+'|revit-source-type'), Name='Revit source type',
                RelatedObjects=provenance_members, RelatingProduct=original)
            source_types.append(dict(source_type_id=original.id(), relation_id=reference.id(),
                                     occurrences=[e.id() for e in provenance_members]))
    created=[]
    for (old_id,cls,predefined,object_type),members in groups.items():
        original=target.by_id(old_id)
        declaration=ifcopenshell.ifcopenshell_wrapper.schema_by_name('IFC4X4').declaration_by_name(cls)
        attrs={a.name() for a in declaration.all_attributes()}
        values={original.attribute_name(i):original[i] for i in range(len(original)) if original.attribute_name(i) in attrs and original[i] is not None}
        values.update(GlobalId=gid(original.GlobalId+'|'+cls+'|'+predefined+'|'+object_type),PredefinedType=predefined or 'NOTDEFINED')
        if predefined=='USERDEFINED':values['ElementType']=object_type
        new=target.create_entity(cls,**values)
        target.create_entity('IfcRelDefinesByType',GlobalId=gid(new.GlobalId+'|members'),RelatedObjects=members,RelatingType=new)
        # Material associations on the Revit type also apply to its converted type.
        for rel in list(target.get_inverse(original)):
            if rel.is_a('IfcRelAssociatesMaterial'):
                rel.RelatedObjects=tuple(rel.RelatedObjects)+(new,)
        created.append(dict(source_type_id=old_id,target_type=cls,count=len(members),global_id=new.GlobalId))
    report['restored_types']=created
    report['preserved_source_type_provenance']=source_types
    retired=[]
    for old_id in sorted({item['source_type_id'] for item in created}):
        original=target.by_id(old_id);inverses=list(target.get_inverse(original))
        if any(not rel.is_a('IfcRelAssociatesMaterial') for rel in inverses):continue
        retired.append(dict(id=old_id,global_id=original.GlobalId,name=original.Name,
            reason='No remaining occurrence or other inverse reference; corresponding target types retain type attributes and materials'))
        for rel in inverses:
            keep=[obj for obj in rel.RelatedObjects if obj!=original]
            if keep:rel.RelatedObjects=keep
            else:target.remove(rel)
        target.remove(original)
    report['retired_unreferenced_source_types']=retired


from lib.ifc44_ifc_properties import explicit_unit, make_property


def restore_properties(model,baseline,source_audit,catalog,report):
    matches={m['source_key']:m for m in source_audit['matches']};count=0
    support.reclassify_transit_psets(model,{m['ifc_id'] for m in matches.values()},report,gid)
    for row in baseline['elements']:
        obj=model.by_id(matches[row['source_key']]['ifc_id']);by_pset=defaultdict(dict)
        for key,record in row['manifest']['records'].items():
            ps,name=key.rsplit('.',1);by_pset[ps][name]=record
        for ps,records in by_pset.items():
            if ps not in catalog.applicable(row['target']['entity'],row['target']['predefined']):raise ValueError('属性集不适用：'+ps)
            existing=props(obj).get(ps)
            if existing:raise ValueError('目标标准属性集已存在，需处理冲突：'+ps)
            properties=[make_property(model,catalog,ps,name,record) for name,record in sorted(records.items())]
            from lib.ifc44_converter_generic import attach_properties
            attach_properties(model, obj, row['source_key'], ps, properties, gid)
            count+=len(properties)
    report['restored_property_values']=count


def restore_groups(model,baseline,source_audit,report):
    """Use manifest relation types, not Revit's native group relation type."""
    matches={m['source_key']:model.by_id(m['ifc_id']) for m in source_audit['matches']}
    restored=[]
    for row in baseline['elements']:
        if row.get('source_kind')!='model_group':continue
        parent=matches[row['source_key']];membership=row['manifest']['group_membership']
        for rel in list(model.by_type('IfcRelAssignsToGroup')):
            if rel.RelatingGroup==parent:model.remove(rel)
        grouped=defaultdict(list)
        for key in membership['members']:grouped[membership['relations'][key]].append(matches[key])
        if parent.is_a('IfcFacilityPart'):parent.UsageType=membership['usage_type']
        for kind,members in grouped.items():
            if kind=='IfcRelContainedInSpatialStructure':
                remove_containment(model,members)
                attrs=dict(RelatedElements=members,RelatingStructure=parent)
            elif kind=='IfcRelReferencedInSpatialStructure':attrs=dict(RelatedElements=members,RelatingStructure=parent)
            elif kind=='IfcRelAssignsToGroup':attrs=dict(RelatedObjects=members,RelatingGroup=parent)
            elif kind=='IfcRelAggregates':
                for rel in list(model.by_type(kind)):
                    keep=[m for m in rel.RelatedObjects if m not in members]
                    if keep:rel.RelatedObjects=keep
                    else:model.remove(rel)
                attrs=dict(RelatedObjects=members,RelatingObject=parent)
            else:raise ValueError('未实现组关系：'+kind)
            model.create_entity(kind,GlobalId=gid(parent.GlobalId+'|members|'+kind),**attrs)
            restored.append(dict(parent=parent.GlobalId,relation=kind,members=[m.GlobalId for m in members]))
    report['restored_group_relations']=restored


def remove_containment(model,elements):
    ids={e.id() for e in elements}
    for rel in list(model.by_type('IfcRelContainedInSpatialStructure')):
        keep=[e for e in rel.RelatedElements if e.id() not in ids]
        if keep:rel.RelatedElements=keep
        else:model.remove(rel)


def restore_excavation_hosts(model, host_ids, report):
    restored=[]
    for cut_gid,host_gid in (host_ids or {}).items():
        cut,host=model.by_guid(cut_gid),model.by_guid(host_gid)
        if (not cut.is_a('IfcFeatureElementSubtraction') or not host.is_a('IfcElement') or
                host.is_a('IfcFeatureElementSubtraction') or cut==host or any(r.RelatingBuildingElement!=host for r in cut.VoidsElements)):
            raise ValueError('开挖体与宿主配置不适用或已存在扣除关系：'+cut_gid+' / '+host_gid)
        removed=[rel.id() for rel in cut.ContainedInStructure]
        remove_containment(model,[cut])
        material_changes=[]
        for material_rel in list(cut.HasAssociations):
            if not material_rel.is_a('IfcRelAssociatesMaterial'):
                continue
            remaining=[obj for obj in material_rel.RelatedObjects if obj!=cut]
            material_changes.append(dict(relation_id=material_rel.id(), material_id=material_rel.RelatingMaterial.id(),
                                         retained_objects=[obj.GlobalId for obj in remaining]))
            if remaining:material_rel.RelatedObjects=remaining
            else:model.remove(material_rel)
        relation=next(iter(cut.VoidsElements),None) or model.create_entity('IfcRelVoidsElement', GlobalId=gid(cut_gid+'|voids|'+host_gid),
                                     RelatingBuildingElement=host, RelatedOpeningElement=cut)
        restored.append(dict(cut_global_id=cut_gid,host_global_id=host_gid,relation_id=relation.id(),
                             removed_from_direct_containment=removed, removed_material_assignments=material_changes))
    report['restored_excavation_hosts']=restored


def verify_excavation_hosts(model, report):
    for item in report['restored_excavation_hosts']:
        cut=model.by_guid(item['cut_global_id']);host=model.by_guid(item['host_global_id'])
        rel=model.by_id(item['relation_id'])
        if (not rel.is_a('IfcRelVoidsElement') or rel.RelatingBuildingElement!=host or
                rel.RelatedOpeningElement!=cut or cut.ContainedInStructure or
                any(r.is_a('IfcRelAssociatesMaterial') for r in cut.HasAssociations)):
            raise ValueError('开挖体宿主或空间归属重读不一致：'+cut.GlobalId)
    for item in report['preserved_source_type_provenance']:
        rel=model.by_id(item['relation_id'])
        if (not rel.is_a('IfcRelAssignsToProduct') or rel.RelatingProduct.id()!=item['source_type_id'] or
                {e.id() for e in rel.RelatedObjects}!=set(item['occurrences'])):
            raise ValueError('开挖体的 Revit 类型来源重读不一致。')
    report['roundtrip']['excavation_hosts']=len(report['restored_excavation_hosts'])


def attach_context(model,config,baseline,source_audit,report):
    """Restore indexed contexts; optional main() defaults fill only missing ones."""
    project=model.by_type('IfcProject')
    if len(project)!=1:raise ValueError('需要唯一 IfcProject。')
    site=model.by_type('IfcSite');parent=site[0] if len(site)==1 else project[0]
    prefix=project[0].GlobalId;tunnels={};parts={};systems={};containers=defaultdict(list)
    matches={m['source_key']:model.by_id(m['ifc_id']) for m in source_audit['matches']}
    part_meta={};system_members=defaultdict(list);system_parts=defaultdict(set)
    placement=model.create_entity('IfcLocalPlacement',RelativePlacement=model.create_entity('IfcAxis2Placement3D',Location=model.create_entity('IfcCartesianPoint',(0.,0.,0.))))
    def relation(kind,parent,children):
        model.create_entity(kind,GlobalId=gid(parent.GlobalId+'|context|'+kind+'|'+','.join(sorted(c.GlobalId for c in children))),
            **(dict(RelatingObject=parent,RelatedObjects=children) if kind=='IfcRelAggregates' else
               dict(RelatingGroup=parent,RelatedObjects=children) if kind=='IfcRelAssignsToGroup' else
               dict(RelatingStructure=parent,RelatedElements=children)))
    def ensure(c):
        tid,pid=c['TunnelId'],c['TunnelPartId']
        if tid not in tunnels:
            tunnels[tid]=model.create_entity('IfcTunnel',GlobalId=gid(prefix+'|tunnel|'+tid),Name=c['TunnelName'],
                ObjectPlacement=placement,CompositionType='ELEMENT',PredefinedType=c['TunnelPredefinedType'])
            relation('IfcRelAggregates',parent,[tunnels[tid]])
        if pid not in parts:
            parts[pid]=model.create_entity('IfcTunnelPart',GlobalId=gid(prefix+'|part|'+pid),Name=c['TunnelPartName'],
                ObjectPlacement=placement,CompositionType='ELEMENT',PredefinedType=c['TunnelPartPredefinedType'],UsageType=c['TunnelPartUsageType'])
            relation('IfcRelAggregates',tunnels[tid],[parts[pid]])
            part_meta[pid]={k:v for k,v in c.items() if k.startswith('Tunnel')}
        return parts[pid]
    for row in baseline['elements']:
        obj=matches[row['source_key']];c=row['context']
        if c.get('TunnelPartId'):
            part=ensure(c)
            if obj.is_a('IfcElement'):containers[part.id()].append(obj)
            elif obj.is_a('IfcGroup'):system_parts[obj.id()].add(part.id())
        if c.get('SystemId'):
            sid=c['SystemId']
            if sid not in systems:
                systems[sid]=model.create_entity('IfcBuiltSystem',GlobalId=gid(prefix+'|system|'+sid),Name=c['SystemName'],PredefinedType=c['SystemPredefinedType'])
            system_members[sid].append(obj)
    already={m.id() for r in model.by_type('IfcRelContainedInSpatialStructure') if r.RelatingStructure.is_a('IfcTunnelPart') for m in r.RelatedElements}
    already.update(m.id() for members in containers.values() for m in members)
    # Do not directly contain decomposed children of assemblies a second time.
    children={m.id() for r in model.by_type('IfcRelAggregates') if r.RelatingObject.is_a('IfcElement') for m in r.RelatedObjects}
    missing=[m for m in model.by_type('IfcElement') if m.id() not in already and m.id() not in children]
    if missing and config.create_context:
        c=dict(TunnelId=config.tunnel_id,TunnelName=config.tunnel_name,TunnelPredefinedType=config.tunnel_predefined,
            TunnelPartId=config.part_id,TunnelPartName=config.part_name,TunnelPartPredefinedType=config.part_predefined,TunnelPartUsageType=config.part_usage)
        # Conflicting fallback identifiers must not override a source definition.
        if c['TunnelPartId'] in part_meta and part_meta[c['TunnelPartId']]!={k:v for k,v in c.items() if k.startswith('Tunnel')}:
            raise ValueError('未指定归属构件的备用洞段编号与源定义冲突；请在 main() 中设置独立编号。')
        part=ensure(c);containers[part.id()].extend(missing)
        report['fallback_contained_elements']=[m.GlobalId for m in missing]
    for ident,members in containers.items():
        remove_containment(model,members);relation('IfcRelContainedInSpatialStructure',model.by_id(ident),members)
    for sid,members in system_members.items():relation('IfcRelAssignsToGroup',systems[sid],members)
    # A system is referenced by each part containing its physical members.
    element_parts={m.id():r.RelatingStructure.id() for r in model.by_type('IfcRelContainedInSpatialStructure') for m in r.RelatedElements}
    def descendants(obj,seen=None):
        seen=set() if seen is None else seen
        if obj.id() in seen:return set()
        seen.add(obj.id());result={element_parts[obj.id()]} if obj.id() in element_parts else set()
        for r in model.get_inverse(obj):
            if r.is_a('IfcRelAssignsToGroup') and r.RelatingGroup==obj:
                for m in r.RelatedObjects:result.update(descendants(m,seen))
            if r.is_a('IfcRelAggregates') and r.RelatingObject==obj:
                for m in r.RelatedObjects:result.update(descendants(m,seen))
        return result
    for system in model.by_type('IfcBuiltSystem'):
        for ident in descendants(system)|system_parts[system.id()]:
            part=model.by_id(ident)
            if part.is_a('IfcTunnelPart'):relation('IfcRelReferencedInSpatialStructure',part,[system])
    report['context']=dict(origin='Embedded context first; main() fallback only for missing context',
        tunnels={k:v.GlobalId for k,v in tunnels.items()},parts={k:v.GlobalId for k,v in parts.items()},
        part_definitions=part_meta,systems={k:v.GlobalId for k,v in systems.items()},
        kept_revit_buildings=len(model.by_type('IfcBuilding')),
        uncontained_physical_elements=[m.GlobalId for m in missing] if not config.create_context else [])


def _same_property_value(actual, expected):
    # A STEP writer may round a double such as 119.99999999999999 to 120.
    if isinstance(actual, float) and isinstance(expected, float):
        return math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-9)
    return type(actual) is type(expected) and actual == expected


def verify_roundtrip(model,baseline,source_audit,report):
    """Verify exact class, enum, typed property, explicit unit and group members."""
    matches={m['source_key']:m for m in source_audit['matches']};checked=0
    for row in baseline['elements']:
        obj=model.by_id(matches[row['source_key']]['ifc_id']);choice=row['target']
        if obj.is_a()!=choice['entity'] or getattr(obj,'PredefinedType',None)!=(choice['predefined'] or None):raise ValueError('重读实体/预定义类型不一致。')
        if choice.get('object_type'):
            field='ObjectType' if hasattr(obj,'ObjectType') else 'ElementType' if hasattr(obj,'ElementType') else None
            if field and getattr(obj,field)!=choice['object_type']:raise ValueError('用户定义说明重读不一致。')
        sets=props(obj)
        for key,record in row['manifest']['records'].items():
            ps,name=key.rsplit('.',1);propid=sets[ps]['id'];pset=model.by_id(propid)
            prop=next(p for p in (pset.HasProperties if pset.is_a('IfcPropertySet') else pset.Properties) if p.Name==name)
            if record['kind']=='TypePropertySingleValue':
                if prop.NominalValue.is_a()!=record['data_type'] or not _same_property_value(prop.NominalValue.wrappedValue,record['value']):raise ValueError('属性类型或值改变：'+key)
            elif record['kind'] in ('TypePropertyEnumeratedValue','TypePropertyListValue'):
                values=prop.EnumerationValues if prop.is_a('IfcPropertyEnumeratedValue') else prop.ListValues
                expected=record['value'] if isinstance(record['value'],list) else [record['value']]
                if len(values)!=len(expected) or not all(_same_property_value(v.wrappedValue,e) for v,e in zip(values,expected)):raise ValueError('列表/枚举属性值改变：'+key)
            elif record['kind']=='TypePropertyBoundedValue':
                for k,attr in dict(lower='LowerBoundValue',upper='UpperBoundValue',setpoint='SetPointValue').items():
                    actual=getattr(prop,attr)
                    if not _same_property_value(actual.wrappedValue if actual is not None else None,record['value'].get(k)):raise ValueError('范围属性值改变：'+key)
            unit=prop.EnumerationReference.Unit if prop.is_a('IfcPropertyEnumeratedValue') else prop.Unit
            expected_unit=explicit_unit(model,record['unit'])
            if (str(unit) if unit else None)!=(str(expected_unit) if expected_unit else None):raise ValueError('属性单位改变：'+key)
            checked+=1
    for group in report['restored_group_relations']:
        parent=model.by_guid(group['parent']);kind=group['relation'];actual=[]
        for rel in model.by_type(kind):
            owner=rel.RelatingGroup if kind=='IfcRelAssignsToGroup' else rel.RelatingObject if kind=='IfcRelAggregates' else rel.RelatingStructure
            if owner==parent:actual.extend((m.GlobalId for m in (rel.RelatedObjects if kind in ('IfcRelAssignsToGroup','IfcRelAggregates') else rel.RelatedElements)))
        if set(actual)!=set(group['members']):raise ValueError('组成员关系重读改变。')
    report['roundtrip']=dict(mapped_objects=len(baseline['elements']),property_values=checked,group_relations=len(report['restored_group_relations']),passed=True)


@contextlib.contextmanager
def working_directory(path):
    previous=Path.cwd()
    try:os.chdir(path);yield
    finally:os.chdir(previous)


def prepare_rule_module(config):
    # 使用随 v6 分发的规则，核对模式、工具版本与模块摘要，禁止从用户文件加载代码。
    cache = LIB / 'schema'
    module = cache / 'IFC4X4.py'
    if (ifcopenshell.version != '0.9.0.post1' or
            digest(config.express) != 'b28a4dfc2c43658a515ea895cacc462f59b584fd5cc4abfb692081eed4f10621' or
            digest(module) != '6a4623d302dd67594b75cb411df323b9fd0b4b79b2bad49029634ec479cf7097'):
        raise ValueError('Check the bundled IFC4X4 schema, rules and IfcOpenShell 0.9.0.post1.')
    spec=importlib.util.spec_from_file_location('ifcopenshell.express.rules.IFC4X4',module)
    loaded=importlib.util.module_from_spec(spec);sys.modules[spec.name]=loaded;sys.modules['IFC4X4']=loaded;spec.loader.exec_module(loaded)
    return cache


def resource_fingerprint(model,ids):
    h=hashlib.sha256()
    for ident in sorted(ids):h.update((str(model.by_id(ident))+'\n').encode('utf-8'))
    return h.hexdigest()


def verify_identity(source, model, baseline, audit_data, report):
    """Name 来自实例直接属性或原 IFC，ObjectType 由映射决定。二者独立校验。"""
    rows = {row['source_key']: row for row in baseline['elements']}
    stats = Counter()
    for match in audit_data['matches']:
        key = match['source_key']
        obj = model.by_id(match['ifc_id'])
        row = rows[key]
        old = None if match.get('created') else source.by_id(match['ifc_id'])
        explicit = row.get('direct_attributes', {}).get('Name')
        index = report['target_object_index'][key]
        index.update(entity=obj.is_a(), name=getattr(obj,'Name',None),
                     object_type=getattr(obj,'ObjectType',None), created=old is None)
        if getattr(obj, 'GlobalId', None) != index['global_id']:
            raise ValueError('GlobalId changed on reread for '+key)
        if old is not None and hasattr(old, 'GlobalId'):
            if old.GlobalId != index['global_id']:
                raise ValueError('Source GlobalId changed for '+key)
            stats['preserved_global_ids'] += 1
        if old is None and index['global_id']:
            stats['created_global_ids'] += 1
        if explicit:
            # verify_generic 已逐项校验插件直接属性的实际写入值
            stats['explicit_names'] += 1
        elif old is not None and hasattr(old,'Name') and hasattr(obj,'Name') and old.Name != obj.Name:
            raise ValueError('Source Name changed for '+key)
        if hasattr(obj,'Name') and not obj.Name:
            stats['empty_names'] += 1
        if hasattr(obj, 'ObjectType'):
            wanted = row['target'].get('object_type') or getattr(old,'ObjectType',None)
            if wanted and obj.ObjectType != wanted:
                raise ValueError('ObjectType changed for '+key)
            if wanted:
                stats['object_types_checked'] += 1
    report['identity_check'] = dict(stats, objects_checked=len(audit_data['matches']))


def _convert(config, report, check_only=False):
    config.input_ifc=Path(config.input_ifc);config.output_ifc=Path(config.output_ifc);config.express=Path(config.express).resolve()
    if config.input_ifc.resolve()==config.output_ifc.resolve():raise ValueError('输入输出路径必须不同。')
    config.output_ifc.parent.mkdir(parents=True,exist_ok=True)
    report_path=config.output_ifc.with_suffix('.conversion_report.json')
    print('Reading source and auditing embedded mapping...',flush=True)
    catalog=register_schema(config.express, register=False);source=ifcopenshell.open(str(config.input_ifc))
    if not source.schema_identifier.upper().startswith('IFC4X3'):raise ValueError('输入必须是 IFC4.3。')
    from lib.ifc44_converter_generic import (check_sidecars, locate_objects, materialize_objects,
        apply_direct_attributes, adapt_curve_representations, check_required, verify_generic)
    baseline=check_sidecars(extract_baseline(source,catalog), config, report)
    alignment_plan = None
    recovery_keys = ()
    if config.alignment_geometry_json is not None:
        from lib.ifc44_alignment_recovery import load_recovery
        alignment_plan, recovery = load_recovery(
            config.alignment_geometry_json, baseline, source, report['input_sha256'], config.source_global_ids,
        )
        report['alignment_geometry_recovery'] = recovery
        recovery_keys = recovery['native_objects_absent']
    records = {}
    raw, proof = prepared.packages(config,baseline,report)
    if raw is not None:
        if alignment_plan is not None:
            raise ValueError('Choose only one geometry input format.')
        records, recovery_keys, report['supplement'] = supplement.load(
            config.geometry_json or config.recovery_json, baseline, source, config, report['input_sha256'], raw=raw)
    source_audit = audit(str(config.input_ifc), baseline, catalog, recovery_keys)
    source_audit.update(native_matches=len(source_audit['matches']),external_recovery_count=len(recovery_keys),
        embedded_non_element_count=len(source_audit.get('embedded_objects',[])),
        verified_count_definition='Source matches plus embedded non-elements, before external geometry is materialized.')
    config.output_ifc.with_suffix('.source_audit.json').write_text(json.dumps(source_audit,ensure_ascii=False,indent=2),encoding='utf-8')
    report['source_check'] = {key: source_audit[key] for key in
        ('passed','native_matches','external_recovery_count','embedded_non_element_count','errors')}
    report['source_check']['mapped'] = len(baseline['elements'])
    if not source_audit['passed']:raise ValueError('源文件未通过重新核验：'+str(source_audit['errors'][:8]))
    if source_audit['ifc_sha256']!=report['input_sha256']:
        raise ValueError('Source file changed while reading')
    prepared.reconcile(proof,source_audit,recovery_keys,report)
    config.output_ifc.with_suffix('.recovered_baseline.json').write_text(json.dumps(baseline,ensure_ascii=False,indent=2),encoding='utf-8')
    locate_objects(source, baseline, source_audit, config, report)
    rows_by_key={r['source_key']:r for r in baseline['elements']}
    planned={m['ifc_id']:dict(rows_by_key[m['source_key']]['target']) for m in source_audit['matches']}
    report['baseline_format_version']=baseline['format_version']
    for row in baseline['elements']:
        if row['manifest'].get('target_type'):
            match=next(m for m in source_audit['matches'] if m['source_key']==row['source_key'])
            planned[match['ifc_id']]=dict(planned[match['ifc_id']],target_type=row['manifest']['target_type'])
    unmapped=[dict(id=e.id(),global_id=e.GlobalId,name=e.Name) for e in source.by_type('IfcElement') if e.id() not in planned]
    for global_id,choice in (config.extra_mappings or {}).items():
        element=source.by_guid(global_id)
        if element.id() in planned:raise ValueError('EXTRA_MAPPINGS 不得覆盖已核验映射：'+global_id)
        catalog.schema.validate_choice(choice['entity'],choice['predefined'],choice.get('object_type',''))
        planned[element.id()]=dict(choice,schema='IFC4X4')
    report['unmapped_preserved']=[row for row in unmapped if row['id'] not in planned]
    report.update(source_schema=source.schema_identifier,target_schema='IFC4X4',express_sha256=digest(config.express),psd_sha256=catalog.metadata['psd_sha256'],
       mapped_targets=dict(Counter(c['entity']+'/'+(c.get('predefined') or '') for c in planned.values())),source_entities=sum(1 for e in source))
    # 预检和转换走同一条审计路径。预检到此停止，不创建或写出目标模型。
    if check_only:
        report['check_only'] = True
        report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        return report
    print('Loading IFC4X4 schema...',flush=True)
    ensure_registered(config.express)
    print('Rebuilding the EXPRESS graph by attribute names...',flush=True)
    target,mapping=migrate_graph(source,'IFC4X4',planned,report,config.preserve_source_scalars)
    resource_ids=[e.id() for e in source if not e.is_a('IfcRoot')]

    native_matches=list(source_audit['matches'])
    target_audit=materialize_objects(target, baseline, source_audit, config, report, gid)
    report['mapped_targets_native']=report['mapped_targets']
    report['mapped_targets']=dict(Counter(c['entity']+'/'+(c.get('predefined') or '') for c in
        [r['target'] for r in baseline['elements']]+list((config.extra_mappings or {}).values())))
    print('Restoring attributes, geometry and relationships...',flush=True)
    apply_direct_attributes(target, baseline, target_audit, report)
    supplement.include_structural_curves(target,baseline,target_audit,records,config,report)
    # Keep the original embedded/native curve comparison when both sources describe a curve.
    # The supplement independently verifies the representation before using it.
    created_keys={m['source_key'] for m in target_audit['matches'] if m.get('created')}
    native_curve_baseline=dict(baseline,elements=[r for r in baseline['elements']
        if not (r['source_key'] in records and (r['source_key'] in created_keys or records[r['source_key']].get('structural')))])
    adapt_curve_representations(source, target, native_curve_baseline, target_audit, config, report)
    restore_types(source,target,planned,report,catalog)
    restore_properties(target,baseline,target_audit,catalog,report)
    if alignment_plan is not None:
        from lib.ifc44_alignment_recovery import restore_alignment
        restore_alignment(target, target_audit, alignment_plan, report, gid)
    if records:
        supplement.construct(target,target_audit,records,report,gid,config.structural_axis)
    elif config.structural_axis and any(config.structural_axis.get(n) for n in ('by_global_id','by_source_key')):
        raise ValueError('No geometry for structural_axis overrides')
    # Existing source group relations are retained and now point to IfcBuiltSystem.
    restore_groups(target,baseline,target_audit,report)
    if any(row['context'].get(GRAPH_KEY) for row in baseline['elements']):
        report['context'] = apply_verified_context_graph(target, baseline, target_audit, catalog)
        if config.create_context:
            report['warnings'].append('新版 ContextGraph 按原始归属恢复；main() 的备用洞段仅用于旧编号流程。')
    else:
        attach_context(target,config,baseline,target_audit,report)
    support.preserve_materials(target,planned,report,gid)
    restore_excavation_hosts(target, config.excavation_host_global_ids, report)
    report['explicit_relationships']=support.relations(target,config.relationships,report['target_object_index'],gid)
    changed={x['id'] for x in report.get('intentional_representation_updates',[])}
    for entry in report.get('intentional_representation_updates',[]):
        if entry['before']!=str(source.by_id(entry['id'])) or entry['after']!=str(target.by_id(entry['id'])):
            raise ValueError('轴线表示容器的受控修改发生意外变化。')
    unchanged_ids=[i for i in resource_ids if i not in changed]
    before=resource_fingerprint(source,unchanged_ids)
    after=resource_fingerprint(target,unchanged_ids)
    if before!=after:raise ValueError('原始几何/材料/定位/属性资源图发生意外变化。')
    report['original_resource_graph']=dict(entities_checked=len(unchanged_ids),before_sha256=before,after_sha256=after,identical=True,intentional_representation_container_updates=sorted(changed))
    for match in native_matches:
        old=source.by_id(match['ifc_id']);new=target.by_id(match['ifc_id'])
        if old.is_a('IfcProduct'):
            for name in ['ObjectPlacement','Representation']:
                if name=='Representation' and match['source_key'] in report.get('adapted_curve_keys',[]):continue
                if getattr(old,name,None) and (not getattr(new,name,None) or getattr(old,name).id()!=getattr(new,name).id()):
                    raise ValueError('几何/定位引用改变：'+match['source_key']+' / '+name)
    check_required(target, baseline, target_audit)
    print('Validating target schema...',flush=True)
    cache=prepare_rule_module(config)
    from lib.ifc44_rule_compat import repair_case_true
    report['rule_compiler_compatibility']=repair_case_true(cache/'IFC4X4.py')
    logger=ifcopenshell.validate.json_logger()
    try:
        with working_directory(cache):ifcopenshell.validate.validate(target,logger,express_rules=config.run_express_rules)
    except Exception as error:
        report['validation']=dict(express_rules_requested=config.run_express_rules,execution_failed=True,error=str(error),issues=logger.statements)
        report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        raise RuntimeError('规则检查执行失败，未写出本次 IFC；请检查依赖和报告：'+str(report_path)) from error
    report['validation']=dict(express_rules_requested=config.run_express_rules,issues=logger.statements,issue_count=len(logger.statements))
    report['target_counts']={cls:len(target.by_type(cls,include_subtypes=False)) for cls in sorted({r['target']['entity'] for r in baseline['elements']} | {'IfcBuiltSystem','IfcTunnel','IfcTunnelPart','IfcBuildingElementProxy'})}
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    if logger.statements and config.fail_on_validation_errors:raise ValueError('目标模式校验发现问题，未写出 IFC；查看 '+str(report_path))
    print('Writing and verifying the IFC round trip...',flush=True)
    target.header.file_name.name=config.output_ifc.name
    target.header.file_name.time_stamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
    with tempfile.TemporaryDirectory(prefix='ifc44-',dir=config.output_ifc.parent) as staging:
        temporary=Path(staging)/config.output_ifc.name
        target.write(str(temporary))
        reopened=ifcopenshell.open(str(temporary))
        if reopened.schema_identifier!='IFC4X4':raise ValueError('重读模式不匹配。')
        if resource_fingerprint(reopened,unchanged_ids)!=before:
            raise ValueError('写入后重读的原始资源与输入不一致。')
        report['original_resource_graph']['reread_identical']=True
        verify_roundtrip(reopened,baseline,target_audit,report)
        verify_generic(reopened, baseline, target_audit, report)
        verify_identity(source, reopened, baseline, target_audit, report)
        verify_excavation_hosts(reopened, report)
        support.verify_scalars(reopened,report)
        support.verify_materials(reopened,report)
        support.verify_relations(reopened,report['explicit_relationships'],report['target_object_index'],gid)
        if records:
            supplement.verify(reopened,records,report)
        if alignment_plan is not None:
            from lib.ifc44_alignment_recovery import verify_alignment
            verify_alignment(reopened, alignment_plan, report)
        if report['context'].get('origin') == GRAPH_KEY:
            report['roundtrip']['context_graph'] = verify_restored_context_graph(reopened, baseline, target_audit, catalog)
        report['output_sha256']=digest(temporary)
        temporary.replace(config.output_ifc)
        report['output_written']=True
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    print(json.dumps(report['target_counts'],ensure_ascii=False,indent=2),flush=True)
    for msg in report['warnings']:
        print('WARNING:',msg,flush=True)
    print('Wrote:',config.output_ifc,flush=True)
    return report


def convert(config, *, check_only=False):
    """Fail closed: retain any previous output; write a diagnostic report on failure."""
    config.input_ifc=Path(config.input_ifc).resolve()
    config.output_ifc=Path(config.output_ifc).resolve()
    config.express=Path(config.express).resolve()
    if config.input_ifc==config.output_ifc:raise ValueError('输入输出路径必须不同。')
    inputs={Path(v).resolve() for n,v in vars(config).items() if v and (n in ('input_ifc','express') or n.endswith('_json'))}
    destinations={config.output_ifc.with_suffix(s) for s in ('.conversion_report.json','.source_audit.json','.recovered_baseline.json')}
    if config.output_ifc.suffix.lower()!='.ifc' or inputs & (destinations|{config.output_ifc}):
        raise ValueError('输出必须为独立 .ifc 文件，且所有输出路径都不得覆盖输入。')
    config.output_ifc.parent.mkdir(parents=True,exist_ok=True)
    report=dict(converter_version='6.0.0',plugin_protocol='IFC44Generic/1',
        dropped_attributes=[],renamed_source_psets=Counter(),warnings=[],output_written=False)
    try:
        for dep in ('networkx','pytest'):
            if importlib.util.find_spec(dep) is None:
                raise RuntimeError('当前解释器 '+sys.executable+' 缺少 '+dep+'；请在 PyCharm 的当前项目解释器中安装 requirements.txt。')
        report['input_sha256']=digest(config.input_ifc)
        if config.source_sha256 and config.source_sha256!=report['input_sha256']:
            raise ValueError('Project settings source_sha256 differs from input IFC.')
        return _convert(config, report, check_only)
    except Exception as error:
        report.update(output_written=False,error_type=type(error).__name__,error=str(error))
        path=config.output_ifc.with_suffix('.conversion_report.json')
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
        raise RuntimeError('转换未完成，本次未写出/替换目标 IFC。原因：'+str(error)+'；报告：'+str(path)) from error


def main():
    import argparse
    parser=argparse.ArgumentParser(description='IFC4.3 + IFC44Semantic mapping → pinned IFC4X4')
    parser.add_argument('--config',type=Path,required=True,
                        help='All relative paths are resolved from this JSON file.')
    args=parser.parse_args()
    path=args.config.resolve()
    values=json.loads(path.read_text(encoding='utf-8-sig'))
    for name in ('input_ifc','output_ifc','express','expected_json','readiness_json','geometry_json','alignment_geometry_json','recovery_json','audit_json'):
        if values.get(name) is not None:
            values[name]=path.parent / values[name]
    values.pop("_注释",None)
    convert(Config(**values))


if __name__=='__main__':main()
