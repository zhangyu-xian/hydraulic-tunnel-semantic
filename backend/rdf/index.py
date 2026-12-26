"""将 RDF 流式解析为文件内的 SQLite 索引。浏览器只接收选中的局部图。"""
from contextlib import closing
import hashlib
import re
import sqlite3
import uuid
from pyoxigraph import parse,RdfFormat,NamedNode,BlankNode,Literal,DefaultGraph
from .convert import IFC
from ..linking.export import LS,CT,RDF,OWL

FORMATS={'.ttl':RdfFormat.TURTLE,'.nt':RdfFormat.N_TRIPLES,'.rdf':RdfFormat.RDF_XML,
         '.owl':RdfFormat.RDF_XML,'.trig':RdfFormat.TRIG,'.nq':RdfFormat.N_QUADS}
RDFS='http://www.w3.org/2000/01/rdf-schema#'
EXP='https://w3id.org/express#'
NS={'urn:hy-tunnel:container:v1#':'hy','http://www.w3.org/ns/prov#':'prov','urn:hy-tunnel:fea:v1#':'fea',IFC:'ifc',EXP:'express','https://w3id.org/list#':'list',LS:'ls',CT:'ct',RDF:'rdf',
    RDFS:'rdfs',OWL:'owl','http://www.w3.org/2001/XMLSchema#':'xsd',
    'https://standards.iso.org/iso/21597/-2/ed-1/en/ExtendedLinkset#':'els'}
STEP=re.compile(r'^urn:ifc:sha256:([a-f0-9]{64}):(Ifc\w+)_(\d+)$')


def short(value):
    for base,prefix in NS.items():
        if value.startswith(base):
            return prefix+':'+value[len(base):]
    return re.split('[#/:]',value.rstrip('#/:'))[-1] or value


def token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def iri_key(iri):
    return token(str(NamedNode(iri)))


def build(raw,folder,ext):
    fmt=FORMATS[ext]
    # .owl 和 .rdf 可采用 Turtle 或 RDF/XML。解析器只读本次上传的字节，不加载外部引用。
    content=raw.removeprefix(b'\xef\xbb\xbf').lstrip()
    if ext in ('.owl','.rdf'):
        if re.search(rb'<!DOCTYPE\b|<!ENTITY\b',content,re.I):
            raise ValueError('RDF/XML DTDs and external entities are not supported.')
        if not content.startswith(b'<') or re.match(rb'<[^>\s]+>\s+(?:<|a\s|[A-Za-z_]+:)',content):
            fmt=RdfFormat.TURTLE
    if not content:
        raise ValueError('This graph is empty.')
    scope=uuid.uuid4().hex
    base='https://hy-tunnel.invalid/'+hashlib.sha256(raw).hexdigest()+'/'
    with closing(sqlite3.connect(folder/'graph.sqlite')) as db:
        db.executescript("""
        PRAGMA journal_mode=OFF;
        PRAGMA synchronous=OFF;
        PRAGMA temp_store=MEMORY;
        CREATE TABLE node(id INTEGER PRIMARY KEY, key TEXT, kind TEXT, value TEXT, short TEXT,
          datatype TEXT, lang TEXT, step INTEGER, label TEXT DEFAULT '', cls TEXT DEFAULT '',
          guid TEXT DEFAULT '', degree INTEGER DEFAULT 0);
        CREATE TABLE edge(s INTEGER,p INTEGER,o INTEGER,g TEXT,PRIMARY KEY(s,p,o,g)) WITHOUT ROWID;
        """)
        indices={}
        nodes=[]
        edges=[]
        def number(term):
            found=indices.get(term)
            if found is not None:
                return found
            n=len(indices)+1
            if n>1500000:
                raise ValueError('More than 1,500,000 terms. Split this graph before import.')
            indices[term]=n
            if not isinstance(term,(NamedNode,BlankNode,Literal)):
                raise ValueError('Quoted RDF triples are not supported.')
            v=term.value
            dt=lang=''
            step=None
            if len(v)>128000:
                raise ValueError('An RDF term exceeds 128,000 characters.')
            if isinstance(term,Literal):
                kind='literal'
                display=v
                dt,lang=term.datatype.value,term.language or ''
            elif isinstance(term,BlankNode):
                kind='blank'
                display='_:'+v
            else:
                kind='iri'
                display=short(v)
                m=STEP.match(v)
                if m and len(m[3])<19:
                    kind='instance'
                    step=int(m[3])
            # 空白节点在每份文档内独立。词法值相同、数据类型或语言不同的字面量也要区分。
            key=token((scope if kind=='blank' else '')+str(term))
            nodes.append((n,key,kind,v,display[:256],dt,lang,step))
            return n

        def flush():
            db.executemany('INSERT INTO node(id,key,kind,value,short,datatype,lang,step) VALUES(?,?,?,?,?,?,?,?)',nodes)
            db.executemany('INSERT OR IGNORE INTO edge VALUES(?,?,?,?)',edges)
            nodes.clear()
            edges.clear()
        try:
            for i,q in enumerate(parse(input=raw,format=fmt,base_iri=base),1):
                if i>2000000:
                    raise ValueError('More than 2,000,000 statements. Split this graph before import.')
                graph='' if isinstance(q.graph_name,DefaultGraph) else str(q.graph_name)
                edges.append((number(q.subject),number(q.predicate),number(q.object),graph))
                if len(edges)>=10000:
                    flush()
        except (SyntaxError,UnicodeError,OSError) as e:
            raise ValueError('Invalid '+fmt.name+' document. '+str(e)[:300]) from e
        flush()
        if not indices:
            raise ValueError('No RDF statements were found.')
        def pid(uri):
            return indices.get(NamedNode(uri),-1)
        db.executescript("""
        CREATE UNIQUE INDEX bykey ON node(key);
        CREATE INDEX incoming ON edge(o,p,s);
        CREATE INDEX predicate ON edge(p,s,o);
        UPDATE node SET degree=(SELECT count(*) FROM edge WHERE s=node.id)+(SELECT count(*) FROM edge WHERE o=node.id);
        """)
        # 预览标签由图中的实际属性得到。原始边、值包装节点、集合以及引用均保留。
        def annotate(col,query,args):
            db.execute('WITH attrs(id,v) AS ('+query+') UPDATE node SET '+col+
                       '=substr(attrs.v,1,512) FROM attrs WHERE node.id=attrs.id',args)
        for field,prop in [('cls',RDF+'type'),('label',CT+'filename'),('label',CT+'name'),
                           ('label',RDFS+'label'),('label','http://www.w3.org/2004/02/skos/core#prefLabel')]:
            if pid(prop)>0:
                annotate(field,'SELECT e.s,n.'+('short' if field=='cls' else 'value')+
                         ' FROM edge e JOIN node n ON n.id=e.o WHERE e.p=?',(pid(prop),))
        for field,prop in [('label',IFC+'name_IfcRoot'),('guid',IFC+'globalId_IfcRoot')]:
            if pid(prop)>0:
                annotate(field,'SELECT a.s,n.value FROM edge a JOIN edge b ON a.o=b.s JOIN node n ON b.o=n.id WHERE a.p=? AND b.p=?',
                         (pid(prop),pid(EXP+'hasString')))
        # 只为图形界面补充 EXPRESS 值节点的可读标签，不折叠它们与字面量之间的边。
        if pid(EXP+'hasString')>0:
            db.execute('''UPDATE node SET label=substr(v.value,1,512)
              FROM edge e JOIN node v ON v.id=e.o WHERE e.s=node.id AND e.p=? AND node.kind='blank' ''',
              (pid(EXP+'hasString'),))
        if pid(LS+'identifier')>0:
            annotate('label','SELECT a.s,n.value FROM edge a JOIN edge b ON a.o=b.s JOIN node n ON b.o=n.id WHERE a.p=? AND b.p=?',
                     (pid(LS+'hasIdentifier'),pid(LS+'identifier')))
        db.executescript("""
        CREATE INDEX by_guid ON node(guid) WHERE guid!='';
        CREATE INDEX by_step ON node(step) WHERE step IS NOT NULL;
        CREATE INDEX by_name ON node(label COLLATE NOCASE) WHERE label!='';
        """)
        triples=db.execute('SELECT COUNT(*) FROM edge').fetchone()[0]
        total=db.execute('SELECT COUNT(*) FROM node WHERE degree>0').fetchone()[0]
        count=db.execute('SELECT COUNT(DISTINCT s) FROM edge WHERE p=?',(pid(LS+'hasFromLinkElement'),)).fetchone()[0]
        # 首次打开优先定位有名称的 IFC 构件或一条真实链接，避免把公共类型的大量入边铺满屏幕。
        default=db.execute("""SELECT key FROM node WHERE degree>0 ORDER BY
          CASE WHEN cls='ls:DirectedBinaryLink' THEN 0
               WHEN guid!='' AND label!='' AND cls NOT LIKE 'ifc:IfcRel%' AND cls NOT LIKE 'ifc:IfcProperty%' THEN 1
               WHEN kind='iri' AND label!='' THEN 2 WHEN kind='iri' AND degree BETWEEN 2 AND 20 THEN 3
               WHEN kind='iri' THEN 4 ELSE 5 END, id LIMIT 1""").fetchone()[0]
        db.commit()
    return dict(kind='rdf',syntax=fmt.name,triples=triples,nodes=total,links=count,focus=default)
