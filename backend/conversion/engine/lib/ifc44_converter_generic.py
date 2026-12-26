# -*- coding: utf-8 -*-
"""Version 5 envelopes, source identity resolution and schema-driven construction.
No Revit category whitelist. Missing data is an error, not an inferred IFC fact.
"""
from pathlib import Path
import copy
import hashlib
import json
import math
import re
import uuid
import ifcopenshell
import ifcopenshell.guid
import ifcopenshell.util.placement
import ifcopenshell.util.unit
import numpy as np
from ifc44_generic_transport import PSET, unpack, envelope
from ifc44_psets import dumps


def recover_baseline(source, catalog, props, legacy):
    copies=[]
    for cls in ('IfcProject','IfcSite','IfcBuilding'):
        for obj in source.by_type(cls):
            sets=props(obj)
            if PSET in sets:copies.append(unpack(sets[PSET]))
    if not copies:return legacy(source,catalog,props)
    if any(dumps(c)!=dumps(copies[0]) for c in copies[1:]):
        raise ValueError('项目/场地/建筑上的通用映射副本不一致。')
    return dict(copies[0],format_version=5,group_reference_format=2)


def check_sidecars(baseline, config, report):
    if config.expected_json is not None:
        path=Path(config.expected_json)
        expected=json.loads(path.read_text(encoding='utf-8-sig'))
        if baseline['format_version']==5:
            if expected.get('format_version')!=5 or dumps(envelope(expected))!=dumps(envelope(baseline)):
                raise ValueError('IFC44_expected.json 与 IFC 内嵌映射不一致；请使用同一次导出准备的文件。')
        else:
            if dumps(expected['elements'])!=dumps(baseline['elements']):
                raise ValueError('配套 JSON 与 IFC 内嵌构件清单不一致。')
        baseline=expected
        report['expected_json']=dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),matched=True)
    if config.readiness_json is not None:
        path=Path(config.readiness_json)
        data=json.loads(path.read_text(encoding='utf-8-sig'))
        actual={r['source_key']:dict(entity=r['target']['entity'],requirements=r.get('construction_requirements')) for r in baseline['elements']}
        supplied={r['source_key']:dict(entity=r['entity'],requirements=r['requirements']) for r in data['objects']}
        if len(supplied)!=len(data['objects']) or actual!=supplied:
            raise ValueError('Readiness.json 与内嵌准备清单不一致。')
        report['readiness_json']=dict(path=str(path),matched=True,meaning='Input checklist, not a validation result')
    return baseline


def revit_default_guid(source_key):
    """Default Revit UniqueId-derived candidate; custom exporter GUIDs need explicit overrides."""
    if not re.fullmatch(r'[0-9a-fA-F-]{36}-[0-9a-fA-F]{8}',source_key):return None
    base,tail=source_key.rsplit('-',1)
    value=uuid.UUID(base).hex
    return ifcopenshell.guid.compress(value[:-8]+'%08x'%(int(value[-8:],16)^int(tail,16)))


def locate_objects(source, baseline, source_audit, config, report):
    matched={r['source_key']:r for r in source_audit['matches']}
    by_guid={}
    for obj in source.by_type('IfcRoot'):by_guid.setdefault(obj.GlobalId,[]).append(obj)
    used={r['ifc_id'] for r in matched.values()}
    resolution=[]
    keys={r['source_key'] for r in baseline['elements']}
    if set(config.source_global_ids or {})-keys:raise ValueError('SOURCE_GLOBAL_IDS 包含不存在的 SourceKey。')
    for row in baseline['elements']:
        key=row['source_key']
        m=row['manifest'].get('group_membership',{})
        if m.get('pending_relations') or m.get('unmapped_members'):
            raise ValueError('组 '+key+' 仍有待明确关系/未映射成员，不能静默遗漏：'+str(m))
        if key in matched:
            if key in (config.source_global_ids or {}) and config.source_global_ids[key]!=matched[key]['source_global_id']:
                raise ValueError('显式 GlobalId 与已核验 SourceKey 冲突。')
            continue
        explicit=(config.source_global_ids or {}).get(key)
        candidate=explicit or revit_default_guid(key)
        found=by_guid.get(candidate,[]) if candidate else []
        if len(found)>1:raise ValueError('源 GlobalId 重复：'+str(candidate))
        if explicit and not found:raise ValueError('SOURCE_GLOBAL_IDS 指定的对象不存在：'+key)
        if found:
            obj=found[0]
            if obj.id() in used:raise ValueError('不同映射对象命中同一源实例：'+key)
            if row.get('source_kind')=='curve' and not obj.is_a('IfcProduct'):
                raise ValueError('曲线标识命中的源对象不是 IfcProduct：'+key)
            match=dict(source_key=key,ifc_id=obj.id(),source_ifc_class=obj.is_a(),source_global_id=obj.GlobalId)
            source_audit['matches'].append(match);matched[key]=match;used.add(obj.id())
            resolution.append(dict(match,method='explicit_global_id' if explicit else 'Revit_UniqueId_derived_GUID'))
        else:
            # A model curve that was exported with a custom GUID must be identified explicitly.
            # Do not silently create a duplicate when the exact Revit ID is present in a name/tag.
            rid=str(row.get('revit_id',''))
            likely=[o.id() for o in source.by_type('IfcProduct') if rid and
                    (getattr(o,'Tag',None)==rid or (o.Name or '').rsplit(':',1)[-1]==rid)]
            if likely:raise ValueError('找到了同 Revit ID 的源对象但 GUID 不匹配；请在 SOURCE_GLOBAL_IDS 中明确 '+key+'；候选 STEP ID='+str(likely))
            resolution.append(dict(source_key=key,method='new_from_embedded_record'))
    report['additional_source_resolution']=resolution


def attrs_for(model, obj):
    decl=ifcopenshell.ifcopenshell_wrapper.schema_by_name(model.schema_identifier).declaration_by_name(obj.is_a())
    return {a.name():(i,a) for i,a in enumerate(decl.all_attributes()) if not decl.derived()[i]}


def materialize_objects(model, baseline, source_audit, config, report, gid):
    result=copy.deepcopy(source_audit)
    matched={m['source_key']:m for m in result['matches']}
    created=[]
    for row in baseline['elements']:
        key=row['source_key']
        if key in matched:continue
        obj=model.create_entity(row['target']['entity'])
        attrs=attrs_for(model,obj);choice=row['target']
        if 'GlobalId' in attrs:obj.GlobalId=gid('IFC44Generic|'+key)
        if 'PredefinedType' in attrs and choice.get('predefined'):obj.PredefinedType=choice['predefined']
        field='ObjectType' if 'ObjectType' in attrs else 'ElementType' if 'ElementType' in attrs else None
        if field and choice.get('object_type'):setattr(obj,field,choice['object_type'])
        member=row['manifest'].get('group_membership',{})
        if 'UsageType' in attrs and member.get('usage_type'):obj.UsageType=member['usage_type']
        item=dict(source_key=key,ifc_id=obj.id(),source_global_id=getattr(obj,'GlobalId',None),source_ifc_class=None,created=True)
        result['matches'].append(item);matched[key]=item;created.append(item)
    report['created_from_records']=created
    report['target_object_index']={m['source_key']:dict(ifc_id=m['ifc_id'],global_id=m['source_global_id']) for m in result['matches']}
    return result


UNIT_TYPES={'mm':'LENGTHUNIT','m':'LENGTHUNIT','m2':'AREAUNIT','m3':'VOLUMEUNIT','deg':'PLANEANGLEUNIT',
            'kN':'FORCEUNIT','MPa':'PRESSUREUNIT','kg/m':'MASSDENSITYUNIT'}
SI_FACTORS={'mm':.001,'m':1.,'m2':1.,'m3':1.,'deg':math.pi/180.,'kN':1000.,'MPa':1e6}


def convert_direct_value(model, record):
    unit=record.get('unit','');value=record['value']
    if not unit:return value
    if unit not in SI_FACTORS:raise ValueError('直接属性单位尚不能转换：'+unit)
    scale=ifcopenshell.util.unit.calculate_unit_scale(model,UNIT_TYPES[unit])
    units=model.by_type('IfcProject')[0].UnitsInContext.Units
    if not any(getattr(u,'UnitType',None)==UNIT_TYPES[unit] for u in units):
        raise ValueError('直接属性要求的项目单位不存在：'+UNIT_TYPES[unit])
    return float(value)*SI_FACTORS[unit]/scale


def apply_direct_attributes(model,baseline,audit,report):
    matches={m['source_key']:m for m in audit['matches']};written=[]
    reserved={'GlobalId','OwnerHistory','ObjectPlacement','Representation','PredefinedType','ObjectType','ElementType'}
    for row in baseline['elements']:
        obj=model.by_id(matches[row['source_key']]['ifc_id']);attrs=attrs_for(model,obj)
        for name,record in row.get('direct_attributes',{}).items():
            if name in reserved or name not in attrs:raise ValueError('不允许/不存在的直接属性：'+obj.is_a()+'.'+name)
            if isinstance(record['value'],(dict,list)):raise ValueError('直接属性需要引用/集合构造，不能猜测：'+name)
            a=attrs[name][1]
            if a.type_of_attribute().as_aggregation_type():raise ValueError('集合直接属性必须显式构建：'+name)
            t=a.type_of_attribute().as_named_type()
            if t and (t.declared_type().as_entity() or t.declared_type().as_select_type()):
                raise ValueError('引用/SELECT 直接属性须补充具体构造数据：'+name)
            value=convert_direct_value(model,record)
            setattr(obj,name,value)
            written.append(dict(source_key=row['source_key'],attribute=name,value=value,source_unit=record.get('unit','')))
    report['restored_direct_attributes']=written


def attach_properties(model,obj,key,ps,properties,gid):
    if obj.is_a('IfcObject') or obj.is_a('IfcTypeObject') or obj.is_a('IfcContext'):
        p=model.create_entity('IfcPropertySet',GlobalId=gid(key+'|'+ps),Name=ps,HasProperties=properties)
        if obj.is_a('IfcTypeObject'):obj.HasPropertySets=tuple(obj.HasPropertySets or ())+ (p,)
        else:model.create_entity('IfcRelDefinesByProperties',GlobalId=gid(key+'|'+ps+'|relation'),RelatedObjects=[obj],RelatingPropertyDefinition=p)
    elif obj.is_a('IfcMaterialDefinition'):
        model.create_entity('IfcMaterialProperties',Name=ps,Properties=properties,Material=obj)
    elif obj.is_a('IfcProfileDef'):
        model.create_entity('IfcProfileProperties',Name=ps,Properties=properties,ProfileDefinition=obj)
    else:raise ValueError('此目标的属性挂接关系尚需明确，未把 Pset 丢弃：'+obj.is_a())


def transform_matrix(config):
    if config.curve_transform_mm is None:return None
    m=np.array(config.curve_transform_mm,dtype=float)
    if m.shape!=(4,4) or not np.isfinite(m).all() or not np.allclose(m[3],[0,0,0,1]):
        raise ValueError('CURVE_TRANSFORM_MM 必须为有效 4x4 仿射矩阵。')
    if not np.allclose(m[:3,:3].T@m[:3,:3],np.eye(3),atol=1e-8) or not math.isclose(np.linalg.det(m[:3,:3]),1.,abs_tol=1e-8):
        raise ValueError('曲线坐标变换必须为刚体变换，不能缩放或镜像。')
    return m


def transform_points(points,matrix):
    a=np.array(points,dtype=float)
    if a.ndim!=2 or a.shape[1]!=3 or len(a)<2 or not np.isfinite(a).all():raise ValueError('曲线坐标无效。')
    return a if matrix is None else a@matrix[:3,:3].T+matrix[:3,3]


def points_distance(a,b):
    """Max distance from vertices in a to segments in b (bounded-memory)."""
    worst=0.
    for p in a:
        starts=b[:-1];d=b[1:]-starts;norm=np.sum(d*d,axis=1)
        valid=norm>1e-20
        if not np.any(valid):raise ValueError('曲线存在退化路径。')
        starts=starts[valid];d=d[valid];norm=norm[valid]
        t=np.clip(np.sum((p-starts)*d,axis=1)/norm,0.,1.)
        worst=max(worst,float(np.min(np.linalg.norm(starts+t[:,None]*d-p,axis=1))))
    return worst


def native_polyline(obj):
    if not getattr(obj,'Representation',None):return None
    curves=[]
    for rep in obj.Representation.Representations:
        for item in rep.Items:
            if item.is_a('IfcGeometricCurveSet'):curves.extend(item.Elements)
            elif item.is_a('IfcCurve'):curves.append(item)
            else:raise ValueError('曲线包含未处理的表示项：'+item.is_a())
    if len(curves)!=1 or not curves[0].is_a('IfcPolyline'):
        raise ValueError('原生曲线不是单条 IfcPolyline；需要明确的精确曲线表示处理，未改成错误的折线。')
    return curves[0]


def adapt_curve_representations(source,model,baseline,audit,config,report):
    matches={m['source_key']:m for m in audit['matches']}
    scale=ifcopenshell.util.unit.calculate_unit_scale(model,'LENGTHUNIT')
    matrix=transform_matrix(config);records=[];adapted=[];updates=[]
    for row in baseline['elements']:
        if row.get('source_kind')!='curve':continue
        key=row['source_key'];match=matches[key];obj=model.by_id(match['ifc_id']);geo=row.get('geometry')
        if not geo or geo.get('unit')!='mm' or geo.get('coordinate_frame')!='RevitInternal':
            raise ValueError('曲线缺少有效的 RevitInternal/mm 源几何：'+key)
        expected=transform_points(geo['points_mm'],matrix)
        if not obj.is_a('IfcProduct'):
            raise ValueError('曲线映射到 '+obj.is_a()+' 后不能自动保留其产品几何；需要该目标的显式引用/几何构造规则。')
        native=None if match.get('created') else source.by_id(match['ifc_id'])
        poly=native_polyline(native) if native else None
        if poly is not None:
            if any(len(p.Coordinates)!=3 for p in poly.Points):raise ValueError('当前轴线适配需要原生 3D 点。')
            placement=ifcopenshell.util.placement.get_local_placement(native.ObjectPlacement)
            actual=transform_points([p.Coordinates for p in poly.Points],placement)*scale*1000.
            error=max(points_distance(expected,actual),points_distance(actual,expected))
            end_error=max(float(np.linalg.norm(expected[0]-actual[0])),float(np.linalg.norm(expected[-1]-actual[-1])))
            tolerance=max(.01,float(geo.get('approximation',{}).get('sample_deviation_mm',1.)))
            if max(error,end_error)>tolerance:
                raise ValueError('原生曲线与准备记录坐标不一致（%.6f mm）。如导出坐标经过变换，请配置 CURVE_TRANSFORM_MM；否则重新导出准备。'%max(error,end_error))
            curve=model.by_id(poly.id())
            source_mode='native_polyline_reused'
            rep=native.Representation.Representations[0]
            context=model.by_id(rep.ContextOfItems.id())
            if context.is_a('IfcGeometricRepresentationSubContext'):context=context.ParentContext
        else:
            if matrix is None:raise ValueError('轴线未原生导出；必须明确 CURVE_TRANSFORM_MM，不能默认内部坐标等于 IFC 坐标。')
            # Keep sampling provenance; the plugin does not certify a global approximation bound.
            curve=model.create_entity('IfcPolyline',Points=[model.create_entity('IfcCartesianPoint',tuple(float(x)/(scale*1000.) for x in p)) for p in expected])
            obj.ObjectPlacement=model.create_entity('IfcLocalPlacement',RelativePlacement=model.create_entity('IfcAxis2Placement3D',Location=model.create_entity('IfcCartesianPoint',(0.,0.,0.))))
            contexts=[c for c in model.by_type('IfcGeometricRepresentationContext',include_subtypes=False) if c.CoordinateSpaceDimension==3]
            if len(contexts)!=1:raise ValueError('无法唯一确定轴线几何上下文。')
            context=contexts[0];source_mode='explicit_transform_sampled_polyline';error=0.;end_error=0.
        if obj.is_a('IfcAlignment') or poly is None:
            # Pinned IfcAlignmentRepresentation explicitly permits one Curve3D/IfcPolyline.
            previous=obj.Representation
            original_shapes=list(previous.Representations) if previous else []
            exclusive=(previous is not None and len(original_shapes)==1 and
                len([e for e in model.get_inverse(previous) if e.is_a('IfcProduct')])==1 and
                len(original_shapes[0].OfProductRepresentation)==1 and not original_shapes[0].RepresentationMap and
                not original_shapes[0].OfShapeAspect)
            if exclusive:
                shape=original_shapes[0];before=str(shape)
                shape.ContextOfItems=context
                shape.RepresentationIdentifier='Axis';shape.RepresentationType='Curve3D';shape.Items=[curve]
                updates.append(dict(id=shape.id(),before=before,after=str(shape),reason='Adapt exclusive annotation shape to Axis/Curve3D; reuse original product shape, curve and placement'))
            else:
                shape=model.create_entity('IfcShapeRepresentation',ContextOfItems=context,RepresentationIdentifier='Axis',RepresentationType='Curve3D',Items=[curve])
                if previous is not None and len([e for e in model.get_inverse(previous) if e.is_a('IfcProduct')])==1:
                    raise ValueError('复合曲线表示不能安全替换而遗留无主 ShapeModel；请明确各表示的目标用途。')
                obj.Representation=model.create_entity('IfcProductDefinitionShape',Representations=[shape])
            adapted.append(key)
        records.append(dict(source_key=key,target_id=obj.id(),global_id=obj.GlobalId,
            mode=source_mode,curve_id=curve.id(),source_length_mm=geo['length_mm'],
            coordinate_deviation_mm=error,endpoint_deviation_mm=end_error,
            coordinate_check='Compared native world coordinates with embedded coordinates'+(' after explicit transform' if matrix is not None else '; equality verified, no transform inferred'),
            geometry_sha256=hashlib.sha256(str(curve).encode()).hexdigest(),
            placement_id=obj.ObjectPlacement.id() if obj.ObjectPlacement else None,
            representation_id=obj.Representation.id(),
            alignment_semantics='Geometric axis only; horizontal/vertical/cant design segments are not inferred',
            approximation=geo.get('approximation')))
    report['curve_conversions']=records;report['adapted_curve_keys']=adapted;report['intentional_representation_updates']=updates


def check_required(model,baseline,audit):
    matches={m['source_key']:m for m in audit['matches']};missing=[]
    for row in baseline['elements']:
        obj=model.by_id(matches[row['source_key']]['ifc_id'])
        for name,(index,attr) in attrs_for(model,obj).items():
            if not attr.optional() and obj[index] is None:missing.append(dict(source_key=row['source_key'],entity=obj.is_a(),attribute=name))
    if missing:raise ValueError('目标仍缺少 EXPRESS 必填属性/引用，未虚构默认值：'+json.dumps(missing,ensure_ascii=False))


def verify_generic(model,baseline,audit,report):
    matches={m['source_key']:m for m in audit['matches']}
    for row in baseline['elements']:
        obj=model.by_id(matches[row['source_key']]['ifc_id'])
        for name,record in row.get('direct_attributes',{}).items():
            actual=getattr(obj,name);wanted=convert_direct_value(model,record)
            if isinstance(wanted,float):equal=math.isclose(actual,wanted,rel_tol=1e-12,abs_tol=1e-9)
            else:equal=actual==wanted
            if not equal:raise ValueError('直接属性重读值变化：'+row['source_key']+'.'+name)
    for item in report['curve_conversions']:
        obj=model.by_id(item['target_id']);curve=model.by_id(item['curve_id'])
        if hashlib.sha256(str(curve).encode()).hexdigest()!=item['geometry_sha256']:raise ValueError('轴线几何重读改变。')
        if obj.Representation.id()!=item['representation_id'] or (obj.ObjectPlacement.id() if obj.ObjectPlacement else None)!=item['placement_id']:
            raise ValueError('轴线定位/表示重读改变。')
        if not any(curve in r.Items or any(x.is_a('IfcGeometricCurveSet') and curve in x.Elements for x in r.Items) for r in obj.Representation.Representations):
            raise ValueError('轴线曲线未正确连接到表示。')
    report['roundtrip'].update(direct_attributes=len(report['restored_direct_attributes']),curves=len(report['curve_conversions']))
