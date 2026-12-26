# -*- coding: utf-8 -*-
"""Distribute group metadata and direct membership edges over descendants.
Hidden Revit group parameters are RVT storage, never the sole IFC carrier.
"""
from __future__ import unicode_literals
import copy
import hashlib
import uuid
from ifc44_psets import NAMESPACE, dumps

REFERENCE_PSET='HydraulicTunnel_IFC44GroupReferences'
REFERENCE_NAME='IFC44_GroupRecords'
REFERENCE_GUID=str(uuid.uuid5(NAMESPACE,REFERENCE_NAME))


def records_by_member(baseline):
    rows=dict((r['source_key'],r) for r in baseline['elements'])
    result=dict((key,[]) for key,r in rows.items() if r.get('source_kind')!='model_group')
    def leaves(key):
        r=rows[key]
        if r.get('source_kind')!='model_group':return set([key])
        found=set()
        for member in r['manifest']['group_membership']['members']:found.update(leaves(member))
        return found
    version=baseline.get('group_reference_format',1)
    if version not in (1,2):raise ValueError('不支持的组引用格式。')
    edges=dict((k,set()) for k in result)
    for key,row in sorted(rows.items()):
        if row.get('source_kind')!='model_group':continue
        membership=row['manifest']['group_membership']
        header=row
        if version==2:
            header=copy.deepcopy(row)
            header['manifest']['group_membership']=dict(format_version=2,
                group_name=membership['group_name'],usage_type=membership['usage_type'],
                member_count=len(membership['members']),membership_sha256=membership_hash(membership))
        for leaf in leaves(key):result[leaf].append(header)
        if version==2:
            for child in membership['members']:
                for leaf in leaves(child):edges[leaf].add((key,child,membership['relations'][child]))
    output=dict((k,dict(format_version=version,groups=v)) for k,v in result.items())
    if version==2:
        for k in output:output[k]['edges']=[list(e) for e in sorted(edges[k])]
    return output


def membership_hash(membership):
    return hashlib.sha256(dumps(membership).encode('utf-8')).hexdigest()


def empty_reference(version):
    result=dict(format_version=version,groups=[])
    if version==2:result['edges']=[]
    return result


def recover_group_rows(carriers):
    """Reassemble complete v2 group rows from {physical SourceKey: decoded record}.

    The digest and counts cover the complete original direct-membership record.
    The caller still checks actual IFC relationship identities, as audit() does.
    """
    headers={};edges=set()
    for leaf,record in carriers.items():
        if record.get('format_version')!=2:raise ValueError('需要 v2 分布式组记录。')
        for row in record['groups']:
            key=row['source_key']
            if row.get('source_kind')!='model_group':raise ValueError('组头类型不合法。')
            if key in headers and dumps(headers[key])!=dumps(row):raise ValueError('组头副本不一致：'+key)
            headers[key]=row
        for edge in record['edges']:
            if len(edge)!=3:raise ValueError('成员关系记录不完整。')
            edges.add(tuple(edge))
    grouped=dict((k,{}) for k in headers)
    for parent,child,relation in edges:
        if parent not in grouped or child not in headers and child not in carriers:raise ValueError('组关系缺少对象。')
        if child in grouped[parent] and grouped[parent][child]!=relation:raise ValueError('成员关系冲突。')
        grouped[parent][child]=relation
    restored=[]
    for key,header in sorted(headers.items()):
        row=copy.deepcopy(header);summary=row['manifest']['group_membership'];relations=grouped[key]
        full=dict(format_version=1,group_name=summary['group_name'],usage_type=summary['usage_type'],
                  members=sorted(relations),relations=relations)
        if (summary.get('format_version')!=2 or summary['member_count']!=len(relations)
                or summary['membership_sha256']!=membership_hash(full)):
            raise ValueError('组成员缺失或摘要不一致：'+key)
        row['manifest']['group_membership']=full;restored.append(row)
    # Validate each distributed path and detect cycles before traversing it.
    visited=set()
    def visit(key,stack):
        if key in stack:raise ValueError('组成员关系循环。')
        if key in visited:return
        for child in grouped.get(key,{}):visit(child,stack|set([key]))
        visited.add(key)
    for key in grouped:visit(key,set())
    physical=[dict(source_key=k,source_kind='element') for k in carriers]
    expected=records_by_member(dict(elements=physical+restored,group_reference_format=2))
    if dumps(expected)!=dumps(carriers):raise ValueError('成员路径或组头不完整。')
    return restored


def write_references(doc,app,elements,baseline,lib):
    import os
    from System import Guid
    from pyrevit import DB
    from ifc44_revit import is_model_group
    from ifc44_properties_revit import _ensure_binding,_write
    from ifc44_transport import encode_json
    records=records_by_member(baseline)
    objects=[e for e in elements if not is_model_group(e)]
    guid=Guid(REFERENCE_GUID)
    objects=[e for e in objects if records[e.UniqueId]['groups'] or e.get_Parameter(guid) is not None]
    if not objects:return
    values=dict((e.UniqueId,encode_json(records[e.UniqueId]) if records[e.UniqueId]['groups'] else '') for e in objects)
    if any(len(v)>30000 for v in values.values()):raise ValueError('单个成员的组头/路径记录超过 30000 字符；请检查组属性体量或嵌套深度（已不复制整组清单）。')
    old=app.SharedParametersFilename
    try:
        app.SharedParametersFilename=os.path.join(lib,'IFC44_GroupReferences.txt')
        source=app.OpenSharedParameterFile()
        definition=source.Groups.get_Item('IFC44_GroupReferences').Definitions.get_Item(REFERENCE_NAME)
        if definition.GUID!=Guid(REFERENCE_GUID) or not definition.Visible:raise ValueError('组引用中转参数定义不匹配。')
    finally:app.SharedParametersFilename=old
    tx=DB.Transaction(doc,'IFC4.4 可导出组记录');tx.Start()
    try:
        assigned=[e for e in objects if values[e.UniqueId]]
        if assigned:
            _ensure_binding(doc,app,assigned,REFERENCE_NAME,guid,definition,DB.SpecTypeId.String.Text)
        doc.Regenerate()
        for e in objects:_write(e.get_Parameter(guid),values[e.UniqueId])
        if tx.Commit()!=DB.TransactionStatus.Committed:raise ValueError('组引用记录未提交。')
    except Exception:
        if tx.GetStatus()==DB.TransactionStatus.Started:tx.RollBack()
        raise
