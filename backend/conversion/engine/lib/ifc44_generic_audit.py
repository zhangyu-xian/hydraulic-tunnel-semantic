# -*- coding: utf-8 -*-
from __future__ import unicode_literals
import hashlib
from ifc44_psets import dumps
from ifc44_generic_transport import from_step_objects,envelope

def audit_generic(path,baseline,catalog,alignment_recovery_keys=()):
    from ifc44_transit_audit import audit,read_step,extract_psets
    from ifc44_hierarchy import build_hierarchical_baseline
    if baseline.get('psd_sha256')!=catalog.metadata['psd_sha256'] or baseline.get('entity_catalog_sha256')!=catalog.schema.catalog_sha256:
        raise ValueError('通用清单与当前模式目录不一致。')
    build_hierarchical_baseline(baseline['elements'],catalog)
    recover=set(alignment_recovery_keys)
    ordinary=[r for r in baseline['elements'] if r.get('source_kind')=='element' and r['source_key'] not in recover]
    legacy=dict(baseline,format_version=4,elements=ordinary,group_reference_format=1,_generic_physical_subset=True)
    if ordinary:result=audit(path,legacy,catalog)
    else:
        result=dict(passed=True,errors=[],matches=[],checks=dict(located_objects=0,target_fields_verified=0,manifests_verified=0,contexts_verified=0,property_values_verified=0))
    schema,data,types,gids=read_step(path)
    if not schema.upper().startswith('IFC4X3'):result['errors'].append('需要 IFC4.3 中转文件。')
    result['checks']['generic_envelope_verified']=False
    try:
        # Only accept envelopes attached to the intended project-level objects.
        objs=extract_psets(data)
        if recover:
            from ifc44_context import CONTEXT
            from ifc44_group_storage import GROUP_CONTEXT
            for groups in objs.values():
                for name in (CONTEXT, GROUP_CONTEXT):
                    key=groups.get(name,{}).get('SourceKey',(None,None))[0]
                    if key in recover:raise ValueError('几何补充对象已在中转 IFC 中带 SourceKey 导出：'+key)
        obj=from_step_objects(dict((k,v) for k,v in objs.items() if types[k] in ('IFCPROJECT','IFCBUILDING','IFCSITE')))
        if dumps(obj)!=dumps(envelope(baseline)):raise ValueError('导出的对象、几何、属性、直接属性或关系与准备清单不一致。')
        result['checks']['generic_envelope_verified']=True
    except Exception as exc:result['errors'].append(str(exc))
    result.update(passed=not result['errors'],expected_count=len(baseline['elements']),
        verified_count=len(result['matches'])+(len(baseline['elements'])-len(ordinary)-len(recover) if result['checks']['generic_envelope_verified'] else 0),
        ifc_schema=schema,baseline_sha256=hashlib.sha256(dumps(baseline).encode('utf8')).hexdigest(),
        scope='Embedded semantics/curve payload integrity and physical property preservation; not target EXPRESS or geometric-equivalence validation.')
    with open(path,'rb') as f:result['ifc_sha256']=hashlib.sha256(f.read()).hexdigest()
    if recover:
        result['external_geometry_recovery_keys']=sorted(recover)
        result['explicit_alignment_recovery_keys']=sorted(recover)  # Historical report alias.
    result['embedded_objects']=[dict(source_key=r['source_key'],source_kind=r['source_kind'],entity=r['target']['entity'])
                               for r in baseline['elements'] if r.get('source_kind')!='element']
    result['target_express_validation_performed']=False
    from ifc44_context_graph import collect_registry
    from ifc44_context_properties import validate_registry
    registry = collect_registry([r['context'] for r in baseline['elements']], catalog.schema)
    result['checks']['expected_context_property_values'] = validate_registry(registry, catalog)
    result['checks']['context_property_payload_verified'] = result['passed'] and result['checks']['generic_envelope_verified']
    result['construction_requirements']=[dict(source_key=r['source_key'],entity=r['target']['entity'],
        requirements=r['construction_requirements']) for r in baseline['elements'] if 'construction_requirements' in r]
    return result
