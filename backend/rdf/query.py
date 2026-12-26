"""只读邻域、节点检索和 Linkset 端点投影。始终保留文件来源与原始三元组。"""
from .index import LS, iri_key


def node(row,doc):
    data=dict(row)
    data.pop('id',None)
    data['file']=doc['id']
    if doc.get('owl') and data['kind']=='instance' and data['guid']:
        data['ifc']=doc['owl']['source_id']
    return data


def search(sources,term,limit=35):
    text=term.strip()
    out={}
    q="""SELECT * FROM node WHERE degree>0 AND (instr(lower(label),lower(?))>0
           OR instr(lower(short),lower(?))>0 OR instr(lower(value),lower(?))>0
           OR instr(lower(guid),lower(?))>0 OR step=?)
       ORDER BY CASE WHEN label=? COLLATE NOCASE OR guid=? OR step=? THEN 0
                     WHEN short=? COLLATE NOCASE THEN 1 WHEN label!='' THEN 2
                     WHEN kind='instance' THEN 3 WHEN kind='iri' THEN 4 ELSE 5 END,id LIMIT ?"""
    step=int(text[1:]) if text.startswith('#') and text[1:].isascii() and text[1:].isdigit() and len(text)<19 else -1
    for db,doc in sources:
        rows=db.execute(q,(text,text,text,text,step,text,text,step,text,limit)) if text else db.execute(
            """SELECT * FROM node WHERE degree>0 AND (kind='instance' OR kind='iri')
            ORDER BY CASE WHEN guid!='' AND label!='' THEN 0 WHEN label!='' THEN 1 ELSE 2 END,id LIMIT ?""",(limit,))
        for row in rows:
            out.setdefault(row['key'],node(row,doc))
    def score(n):
        if (text and text.casefold() in [n[k].casefold() for k in ('label','guid','short','value')]) or n['step']==step:
            return 0 if n["guid"] else 1 if n["kind"] in ("instance","iri") else 2
        return 3 if n["label"] else 4
    return sorted(out.values(),key=score)[:limit]


def view(sources,key,direction,predicate,offset,limit):
    nodes={}
    edges=[]
    total=0
    for db,doc in sources:
        root=db.execute('SELECT * FROM node WHERE key=?',(key,)).fetchone()
        if root is None:
            continue
        if key not in nodes or (not nodes[key]['label'] and root['label']):
            nodes[key]=node(root,doc)
        for side in ('out','in'):
            if direction not in ('both',side):
                continue
            cond='e.s=?' if side=='out' else 'e.o=?'
            args=[root['id']]
            if side=='in' and direction=='both':
                cond+=' AND e.o!=e.s'
            if predicate:
                cond+=' AND (instr(lower(p.short),lower(?))>0 OR instr(lower(p.value),lower(?))>0)'
                args.extend([predicate,predicate])
            base=' FROM edge e JOIN node p ON p.id=e.p WHERE '+cond
            count=db.execute('SELECT COUNT(*)'+base,args).fetchone()[0]
            skip=max(0,offset-total)
            total+=count
            if skip>=count or len(edges)>=limit:
                continue
            rows=db.execute('SELECT e.*,p.short,p.value'+base+' ORDER BY e.p,e.s,e.o,e.g LIMIT ? OFFSET ?',
                            [*args,limit-len(edges),skip])
            for edge in rows:
                ends=[]
                for col in ('s','o'):
                    item=root if edge[col]==root['id'] else db.execute('SELECT * FROM node WHERE id=?',(edge[col],)).fetchone()
                    nodes.setdefault(item['key'],node(item,doc))
                    ends.append(item['key'])
                edges.append(dict(source=ends[0],target=ends[1],predicate=edge['value'],label=edge['short'],
                                  graph=edge['g'],file=doc['id']))
    if key not in nodes:
        raise ValueError('This node was not found in the selected graph files.')
    return dict(nodes=list(nodes.values()),edges=edges,focus=key,total=total,offset=offset)


def links(sources,reports,query,offset,limit):
    # 仅从 RDF 的实际有向二元关系提取两端。报告只提供经过核对的显示标签与原 IFC 指针。
    names={}
    for db,doc in sources:
        for row in db.execute("SELECT key,label,short FROM node WHERE cls IN ('ct:InternalDocument','ct:ExternalDocument','ct:Document')"):
            names[row['key']]=row['label'] or row['short']
    results=[]
    total=0
    for db,doc in sources:
        if not doc['links']:
            continue
        info=reports.get(doc.get('run') or doc.get('container_snapshot'),{})
        def prop(name):
            value=db.execute('SELECT id FROM node WHERE key=?',(iri_key(LS+name),)).fetchone()
            return value[0] if value else -1
        f,t,hasDoc,hasId,ident,field=map(prop,['hasFromLinkElement','hasToLinkElement','hasDocument','hasIdentifier','identifier','identifierField'])
        def objects(s,p):
            return db.execute('SELECT n.* FROM edge e JOIN node n ON n.id=e.o WHERE e.s=? AND e.p=? LIMIT 2',(s,p)).fetchall()
        def one(s,p):
            group=objects(s,p)
            return group[0] if len(group)==1 else None
        def endpoint(end,candidate):
            ref=one(end['id'],hasDoc)
            ident_node=one(end['id'],hasId)
            val=one(ident_node['id'],ident) if ident_node else None
            key=one(ident_node['id'],field) if ident_node else None
            value=val['value'] if val else ''
            result=dict(key=end['key'],value=end['value'],label=end['label'] or end['short'],
                        document=names.get(ref['key'],ref['short']) if ref else '',
                        identifier=value,field=key['value'] if key else '')
            if ref and not ident_node and ref['key'] in names:
                result['label']=names[ref['key']]
            if candidate and value and key and key['value']=='GlobalId' and candidate.get('global_id')==value:
                result.update(candidate)
                result['label']=candidate['name'] or value
            elif candidate and value and key and key['value']=='ELSET' and candidate.get('element_set')==value:
                result.update(candidate,mesh_id=candidate['ifc'],label=value)
                result.pop('ifc',None)
            return result
        # 不将一对多分拆成若干未经声明的二元链接。
        for row in db.execute('SELECT n.* FROM node n JOIN edge e ON e.s=n.id WHERE e.p=? GROUP BY n.id HAVING COUNT(*)=1 ORDER BY n.id',(f,)):
            left,right=one(row['id'],f),one(row['id'],t)
            if not left or not right:
                continue
            extra=info.get(row['value'],{})
            a,b=endpoint(left,extra.get('source')),endpoint(right,extra.get('target'))
            r=dict(key=row['key'],iri=row['value'],type=row['cls'] or 'ls:DirectedLink',
                   source=a,target=b,file=doc['id'],name=extra.get('id') or row['short'])
            if query and query.casefold() not in str(r).casefold():
                continue
            if offset<=total<offset+limit:
                results.append(r)
            total+=1
    return dict(links=results,total=total,offset=offset)
