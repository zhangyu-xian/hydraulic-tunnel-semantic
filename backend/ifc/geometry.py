"""Geometry in the local engineering frame. Output is converted to metres once."""
import math
import numpy as np
from .step import Value, Ref

def unit(p):
    n=np.linalg.norm(p)
    if n<1e-12:
        raise ValueError('Degenerate axis')
    return p/n

def xyz(p):
    return np.array([*p,0] if len(p)==2 else p,dtype=float)

def apply(mat,p):
    return np.asarray(p)@mat[:3,:3].T+mat[:3,3]

def arc(a,b,c):
    # 三点确定的弧应穿过中点；直接连接三个控制点会把钢拱架画成折线。
    u,v=b-a,c-a
    w=np.cross(u,v)
    if np.linalg.norm(w)<1e-10:
        return np.array([a,b,c])
    o=a+(np.dot(u,u)*np.cross(v,w)+np.dot(v,v)*np.cross(w,u))/(2*np.dot(w,w))
    x=a-o
    y=np.cross(unit(w),x)
    sweep=math.atan2(np.dot(c-o,y),np.dot(c-o,x))%(2*math.pi)
    t=np.linspace(0,sweep,max(3,math.ceil(sweep*24)+1))[:,None]
    return o+np.cos(t)*x+np.sin(t)*y

def segments(p):
    return np.stack([p[:-1],p[1:]],axis=1).reshape(-1,3)

def clean(p):
    p=np.asarray(p)
    if len(p)<2:
        raise ValueError('Empty path')
    return p[np.r_[True,np.linalg.norm(np.diff(p,axis=0),axis=1)>1e-8]]

def closed(p):
    p=clean(p)
    return p[:-1] if np.linalg.norm(p[-1]-p[0])<1e-7 else p

def fill(loops):
    """偶奇规则逐条带填充平面，保留内孔；避免在衬砌端面封住洞口。"""
    edges=[]
    heights=set()
    for loop in loops:
        for a,b in zip(loop,np.roll(loop,-1,axis=0)):
            x,y=a[:2]
            u,v=b[:2]
            if abs(v-y)>1e-9:
                edges.append((min(y,v),max(y,v),x,y,(u-x)/(v-y)))
            heights.add(round(float(y),9))
    levels=sorted(heights)
    if len(levels)*len(edges)>10000000:
        raise ValueError('Complex planar contour')
    result=[]
    for lo,hi in zip(levels,levels[1:]):
        if hi-lo<1e-8:
            continue
        mid=(lo+hi)/2
        xs=sorted((x+(mid-y)*m,x+(lo-y)*m,x+(hi-y)*m)
                  for a,b,x,y,m in edges if a<mid<b)
        if len(xs)%2:
            raise ValueError("Open contour")
        for (_,a,b),(_,c,d) in zip(xs[::2],xs[1::2]):
            if abs(a-c)>1e-9:
                result.extend([[a,lo,0],[c,lo,0],[d,hi,0]])
            if abs(b-d)>1e-9:
                result.extend([[a,lo,0],[d,hi,0],[b,hi,0]])
    return np.array(result,dtype=float).reshape(-1,3)

def polygon(loops):
    p=loops[0]
    if len(loops)==1 and len(p)==3:
        return p
    n=unit(np.cross(p-p[0],np.roll(p,-1,axis=0)-p[0]).sum(axis=0))
    x=unit(p[1]-p[0])
    axes=np.stack([x,np.cross(n,x),n])
    xy=[(q-p[0])@axes.T for q in loops]
    if len(p)==4 and len(loops)==1:
        v=np.roll(p,-1,axis=0)-p
        if np.all(np.cross(v,np.roll(v,-1,axis=0))@n>=-1e-9):
            return p[[0,1,2,0,2,3]]
    return fill(xy)@axes+p[0]

class Geometry:
    def __init__(self,data):
        self.d=data
        self.cache={}
        self.angle=1.0
        self.scale=1.0
        self.unit='m'
        self.placement={}
        self.warnings=set()
        # 应用项目实际选中的单位；文件中可能同时定义度和弧度。
        project=next((v.args for v in data.values() if v.kind=='IFCPROJECT'),None)
        units=data.get(project[-1]) if project and isinstance(project[-1],Ref) else None
        choices=([data[k] for k in units.args[0] if k in data] if units else
                 [r for r in data.values() if r.kind in ('IFCSIUNIT','IFCCONVERSIONBASEDUNIT')])
        for r in choices:
            a=r.args
            if a[1]=='.LENGTHUNIT.':
                if a[3]=='.METRE.':
                    self.scale,self.unit={'.MILLI.':(.001,'mm'),'.CENTI.':(.01,'cm'),
                        '.DECI.':(.1,'dm'),'.KILO.':(1000,'km'),None:(1,'m')}[a[2]]
                elif r.kind=='IFCCONVERSIONBASEDUNIT':
                    self.scale=float(data[a[3]].args[0].args[0])
                    self.unit=str(a[2])
                else:
                    raise ValueError('Unsupported length unit')
            if a[1]=='.PLANEANGLEUNIT.' and r.kind=='IFCCONVERSIONBASEDUNIT':
                self.angle=float(data[a[3]].args[0].args[0])

    def vec(self,k):
        return xyz(self.d[k].args[0])

    def basis(self,k):
        mat=np.eye(4)
        if k is None:
            return mat
        t,a=self.d[k].kind,self.d[k].args
        if t not in ('IFCAXIS2PLACEMENT2D','IFCAXIS2PLACEMENT3D'):
            raise ValueError(t)
        mat[:3,3]=self.vec(a[0])
        z=unit(self.vec(a[1])) if len(a)>2 and a[1] else np.array([0.,0.,1.])
        x=self.vec(a[-1]) if a[-1] else np.array([1.,0.,0.])
        y=unit(np.cross(z,x))
        mat[:3,:3]=np.column_stack([np.cross(y,z),y,z])
        return mat

    def place(self,k,depth=0):
        if k is None:
            return np.eye(4)
        if depth>80:
            raise ValueError('Placement recursion')
        if k not in self.placement:
            r=self.d[k]
            if r.kind=='IFCLOCALPLACEMENT':
                mat=self.place(r.args[0],depth+1)@self.basis(r.args[1])
            elif r.kind=='IFCLINEARPLACEMENT' and r.args[2]:
                mat=self.basis(r.args[2])
            else:
                raise ValueError(r.kind)
            self.placement[k]=mat
        return self.placement[k]

    def mapping(self,k,origin):
        r=self.d[k]
        if r.kind not in ('IFCCARTESIANTRANSFORMATIONOPERATOR3D','IFCCARTESIANTRANSFORMATIONOPERATOR3DNONUNIFORM'):
            raise ValueError(r.kind)
        a=r.args
        x=unit(self.vec(a[0])) if a[0] else np.array([1.,0.,0.])
        z=unit(self.vec(a[4])) if a[4] else np.array([0.,0.,1.])
        y=unit(self.vec(a[1])) if a[1] else unit(np.cross(z,x))
        s=a[3] or 1
        sc=[s,(a[5] or s),(a[6] or s)] if len(a)>5 else [s]*3
        m=np.eye(4)
        m[:3,:3]=np.column_stack([x,y,z])*sc
        m[:3,3]=self.vec(a[2])
        return m@np.linalg.inv(self.basis(origin))

    def curve(self,k,depth=0):
        if depth>25:
            raise ValueError('Curve recursion')
        t,a=self.d[k].kind,self.d[k].args
        if t in ('IFCPOLYLINE','IFCPOLYLOOP'):
            return np.array([self.vec(x) for x in a[0]])
        if t=='IFCINDEXEDPOLYCURVE':
            pts=np.array([xyz(p) for p in self.d[a[0]].args[0]])
            if not a[1]:
                return pts
            chunks=[]
            for part in a[1]:
                p=pts[np.array(part.args[0],dtype=int)-1]
                chunks.append(arc(*p) if part.kind=='IFCARCINDEX' else p)
            return clean(np.concatenate(chunks))
        if t=='IFCCOMPOSITECURVE':
            parts=[]
            for ix in a[0]:
                _,same,key=self.d[ix].args
                piece=self.curve(key,depth+1)
                parts.append(piece[::-1] if same=='.F.' else piece)
            return clean(np.concatenate(parts))
        if t in ('IFCCIRCLE','IFCELLIPSE','IFCTRIMMEDCURVE'):
            start,sweep=0,2*math.pi
            if t=='IFCTRIMMEDCURVE':
                src,left,right,forward,_=a
                t,a=self.d[src].kind,self.d[src].args
                if t not in ('IFCCIRCLE','IFCELLIPSE'):
                    raise ValueError('Trimmed '+t)
                def theta(trim):
                    for x in trim:
                        if isinstance(x,Value):
                            return x.args[0]*self.angle
                    p=apply(np.linalg.inv(self.basis(a[0])),self.vec(trim[0]))
                    return math.atan2(p[1]/a[-1],p[0]/a[1])
                start=theta(left)
                sign=1 if forward=='.T.' else -1
                sweep=sign*((sign*(theta(right)-start))%(2*math.pi))
            ts=np.linspace(start,start+sweep,max(4,math.ceil(abs(sweep)*24)+1))
            return apply(self.basis(a[0]),np.column_stack([a[1]*np.cos(ts),a[-1]*np.sin(ts),ts*0]))
        if t=='IFCEDGECURVE':
            return self.curve(a[2],depth+1)
        if t=='IFCEDGE':
            return np.array([self.vec(self.d[q].args[0]) for q in a])
        raise ValueError(t)

    def profile(self,k):
        t,a=self.d[k].kind,self.d[k].args
        if t.startswith('IFCARBITRARY'):
            loops=[closed(self.curve(a[2]))]
            if t.endswith('WITHVOIDS'):
                loops.extend(closed(self.curve(i)) for i in a[3])
            return loops
        m=self.basis(a[2])
        if t=='IFCRECTANGLEPROFILEDEF':
            return [apply(m,np.array([[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0]])*[a[3]/2,a[4]/2,1])]
        if t in ('IFCCIRCLEPROFILEDEF','IFCCIRCLEHOLLOWPROFILEDEF'):
            n=24 if a[3]*self.scale<.1 else 96
            phi=np.arange(n)*math.tau/n
            ring=np.column_stack([np.cos(phi),np.sin(phi),phi*0])
            radii=[a[3],a[3]-a[4]] if len(a)>4 else [a[3]]
            return [apply(m,r*ring) for r in radii]
        raise ValueError(t)

    def extrude(self,a):
        loops=self.profile(a[0])
        m=self.basis(a[1])
        delta=unit(self.vec(a[2]))*a[3]
        cap=fill(loops)
        triangles=[cap,cap+delta]
        for u in loops:
            v=np.roll(u,-1,axis=0)
            triangles.append(np.stack([u,v,v+delta,u,v+delta,u+delta],axis=1).reshape(-1,3))
        return apply(m,np.concatenate(triangles))

    def pieces(self,k,depth=0):
        if depth>32:
            raise ValueError('Representation recursion')
        if k in self.cache:
            return self.cache[k]
        t,a=self.d[k].kind,self.d[k].args
        chunks=[]
        if t=='IFCMAPPEDITEM':
            origin,rep=self.d[a[0]].args
            mat=self.mapping(a[1],origin)
            chunks=[(typ,apply(mat,p)) for typ,p in self.pieces(rep,depth+1)]
        elif t in ('IFCSHAPEREPRESENTATION','IFCTOPOLOGYREPRESENTATION','IFCGEOMETRICSET','IFCGEOMETRICCURVESET'):
            for child in a[-1]:
                chunks.extend(self.pieces(child,depth+1))
        elif t=='IFCEXTRUDEDAREASOLID':
            chunks=[('mesh',self.extrude(a))]
        elif t=='IFCFACETEDBREP':
            faces=[]
            for face in self.d[a[0]].args[0]:
                loops=[closed(self.curve(self.d[b].args[0])) for b in self.d[face].args[0]]
                faces.append(polygon(loops))
            chunks=[('mesh',np.concatenate(faces))]
        elif t=='IFCTRIANGULATEDFACESET':
            p=np.array(self.d[a[0]].args[0])
            if len(a)>4 and a[4]:
                p=p[np.asarray(a[4],dtype=int)-1]
            chunks=[('mesh',p[np.asarray(a[3],dtype=int)-1].reshape(-1,3))]
        elif t=='IFCPOLYGONALFACESET':
            p=np.array(self.d[a[0]].args[0])
            if len(a)>3 and a[3]:
                p=p[np.asarray(a[3],dtype=int)-1]
            faces=[]
            for f in a[2]:
                dims=self.d[f].args
                indexes=[dims[0]]+(dims[1] if len(dims)>1 else [])
                faces.append(polygon([p[np.array(ix,dtype=int)-1] for ix in indexes]))
            chunks=[('mesh',np.concatenate(faces))]
        elif t in ('IFCCARTESIANPOINT','IFCVERTEXPOINT'):
            chunks=[('points',np.array([self.vec(k if t=='IFCCARTESIANPOINT' else a[0])]))]
        else:
            chunks=[('lines',segments(self.curve(k)))]
        if t not in ('IFCMAPPEDITEM','IFCSHAPEREPRESENTATION'):
            self.cache[k]=chunks
        return chunks

    def product(self,obj):
        a=obj.args
        m=self.place(a[5])
        reps=self.d[a[6]].args[2]
        # 同一线构件可能兼有 Axis 和 Reference/Edge，只采用一个有效表达。
        rank={'BODY':0,'AXIS':1,'REFERENCE':2,'FOOTPRINT':3}
        failures=[]
        for rep in sorted(reps,key=lambda r:rank.get(str(self.d[r].args[1]).upper(),8)):
            try:
                chunks=self.pieces(rep)
                out={}
                for typ,pts in chunks:
                    if len(pts):
                        out.setdefault(typ,[]).append(pts)
                if out:
                    if failures:
                        self.warnings.add('A secondary representation was used for some elements.')
                    return {typ:apply(m,np.concatenate(parts))*self.scale for typ,parts in out.items()}
            except (ValueError,KeyError,IndexError,TypeError,AttributeError,np.linalg.LinAlgError) as exc:
                failures.append(str(exc))
        raise ValueError(failures[0] if failures else 'Unsupported representation')
