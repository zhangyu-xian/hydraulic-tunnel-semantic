"""Render model adapter. Each range is an offset and length in vertex triples."""
from collections import Counter
import numpy as np
from .step import parse,Ref
from .geometry import Geometry

NAMES = {"IFC"+s.upper():'Ifc'+s for s in """
BuildingElementProxy ArchElement GeoscienceFeature GeoScienceFeature FaceExcavation GroundReinforcementElement
StructuralCurveMember Alignment Referent Wall WallStandardCase Member Slab Beam Footing Column
Roof Pile Plate PipeSegment CivilElement Railing Annotation ReinforcingBar ReinforcingMesh
EquipmentElement Space Stair BuildingElementPart Site Door Window CurtainWall OpeningElement
Tunnel TunnelPart Building BuildingStorey Bridge EarthworksCut EarthworksFill CableSegment
DistributionElement StructuralPointConnection StructuralSurfaceMember MechanicalFastener
""".split()}

def category(r):
    # 图层仅用于配色及显隐，不修改 IFC 类型、名称或唯一标识。
    text=' '.join(str(v or '') for v in r.args[2:5]+r.args[7:]).lower()
    t=r.kind
    if t=='IFCGEOSCIENCEFEATURE' or 'geo_model' in text: return 'Geology'
    if t in ('IFCFACEEXCAVATION','IFCOPENINGELEMENT') or 'excavation_body' in text: return 'Excavation'
    if 'walkway' in text: return 'Walkway'
    if t=='IFCREFERENT': return 'Stations'
    if t=='IFCALIGNMENT': return 'Alignment'
    if 'shotcrete' in text or '喷混' in text: return 'Shotcrete'
    if 'lining' in text or '衬砌' in text: return 'Lining'
    if any(w in text for w in ('rock_bolt','rock bolt','rb-','.bolt.','锚杆')): return 'Rock bolts'
    if any(w in text for w in ('steelrib','steel rib','ib-','i-beam','工字钢')): return 'Steel ribs'
    return NAMES.get(t,t)

def metadata(key,r):
    a=r.args
    label=NAMES.get(r.kind,r.kind)
    return dict(id=key, guid=str(a[0] or ''), entity=label, name=str(a[2] or a[4] or f'{label} #{key}'),
                ifcName=str(a[2] or ''), objectType=str(a[4] or ''), layer=category(r))

def preview(raw, folder):
    schema,d=parse(raw)
    with np.errstate(divide='raise',over='raise',invalid='raise'):
        geom=Geometry(d)
        skipped=Counter()
        items=[]
        cursor=0
        # Float64 保留土木工程大坐标。浏览器将其平移至局部原点后再上传至 GPU。
        with (folder/'positions.bin').open('wb') as stream:
            for key,r in d.items():
                if len(r.args)<7 or not isinstance(r.args[6],Ref):
                    continue
                rep=d.get(r.args[6])
                if not rep or rep.kind not in ('IFCPRODUCTDEFINITIONSHAPE','IFCPRODUCTREPRESENTATION'):
                    continue
                try:
                    parts=geom.product(r)
                    if not all(np.isfinite(p).all() for p in parts.values()):
                        raise ValueError('Non-finite coordinates')
                    el=metadata(key,r)
                except (ValueError,TypeError,AttributeError,KeyError,IndexError,ArithmeticError,np.linalg.LinAlgError) as exc:
                    skipped[(r.kind,str(exc)[:80])]+=1
                    continue
                bounds=[]
                for kind,points in parts.items():
                    if cursor+len(points)>8_000_000:
                        raise ValueError("Geometry exceeds the eight-million-vertex preview limit.")
                    el[kind]=[cursor,len(points)]
                    points.astype('<f8',copy=False).tofile(stream)
                    cursor+=len(points)
                    bounds.append([points.min(axis=0),points.max(axis=0)])
                el['box']=[np.min(bounds,axis=(0,1)).tolist(),np.max(bounds,axis=(0,1)).tolist()]
                items.append(el)
        if not items:
            why=next(iter(skipped),('','no supported product geometry'))
            raise ValueError("No renderable IFC geometry found. Preview limitation: "+str(why[1]))
        warnings=sorted(geom.warnings)
        if any(v.kind=='IFCRELVOIDSELEMENT' for v in d.values()):
            warnings.append('Voids are shown as separate objects. No Boolean subtraction is applied.')
        if skipped:
            warnings.append(f'{sum(skipped.values())} product(s) skipped. '+', '.join(
                f'{typ} × {num} ({reason})' for (typ,reason),num in skipped.most_common(6)))
        return dict(kind='model',schema=schema,unit=geom.unit,items=items,warnings=warnings,
                    skipped=sum(skipped.values()),triangles=sum(e.get('mesh',[0,0])[1]//3 for e in items))
