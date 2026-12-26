# -*- coding: utf-8 -*-
"""Recover IFC44Semantic manifests and context before geometry conversion."""
from ifc44_context import FIELDS, STORAGE, CONTEXT, build_baseline
from ifc44_group_records import REFERENCE_PSET, recover_group_rows
from ifc44_psets import dumps
from ifc44_transport import decode_json


def extract_baseline(source, catalog, psets_for):
    rows=[];carriers={};versions=set()
    for element in source.by_type('IfcElement'):
        sets=psets_for(element)
        if STORAGE not in sets:continue
        storage=sets[STORAGE];payload=decode_json(storage['Manifest'])
        context={key:sets.get(CONTEXT,{}).get(key) or '' for _,_,key in FIELDS}
        if not context['SourceKey']:raise ValueError('缺少 SourceKey：'+str(element.id()))
        target=dict(entity=storage.get('TargetEntity',''),predefined=storage.get('TargetPredefinedType',''),
                    object_type=storage.get('TargetObjectType',''),schema=storage.get('SchemaIdentifier',''))
        key=context['SourceKey']
        try:revit_id=str(int(key.rsplit('-',1)[1],16))
        except (ValueError,IndexError):revit_id=str(element.id())
        rows.append(dict(source_key=key,revit_id=revit_id,source_kind='element',target=target,context=context,manifest=payload))
        if REFERENCE_PSET in sets:
            record=decode_json(sets[REFERENCE_PSET]['Records']);carriers[key]=record;versions.add(record['format_version'])
    if not rows:raise ValueError('文件没有 IFC44Semantic 映射数据，不能按名称猜测转换。')
    if len(versions)>1:raise ValueError('组引用版本混杂，请重新导出准备。')
    version=next(iter(versions),2)
    if version==2:group_rows=recover_group_rows(carriers) if carriers else []
    elif version==1:
        grouped={}
        for carrier in carriers.values():
            for row in carrier['groups']:
                key=row['source_key']
                if key in grouped and dumps(grouped[key])!=dumps(row):raise ValueError('组记录不一致。')
                grouped[key]=row
        group_rows=list(grouped.values())
    else:raise ValueError('不支持的组引用版本。')
    baseline=build_baseline(rows+group_rows,catalog,allow_groups=True)
    baseline['group_reference_format']=version
    return baseline
