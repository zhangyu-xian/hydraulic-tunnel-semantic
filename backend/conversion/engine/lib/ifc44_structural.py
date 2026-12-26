"""Build and reread IFC structural reference geometry. Never classify by Revit names.
All geometry is in the explicitly transformed IFC world frame (millimetres) until
written in the product placement. Profiles, releases and connectivity are not inferred.
"""
from collections import Counter
import math
import numpy as np
from ifcopenshell.util.placement import get_local_placement


def unit(v):
    a = np.asarray(v, dtype=float)
    size = np.linalg.norm(a)
    if a.shape != (3,) or not np.isfinite(size) or size < 1.e-12:
        raise ValueError('Axis must be a finite, nonzero 3D vector')
    return a/size


def axis_vector(v):
    if not isinstance(v,(list,tuple)) or any(type(i) not in (int,float) for i in v):
        raise ValueError('Axis direction requires three numbers [X,Y,Z]')
    return unit(v)


def arc_frame(p, mid, end):
    u,v = mid-p,end-p
    normal = np.cross(u,v)
    n2 = normal @ normal
    if n2 < 1.e-20 * (u@u) * (v@v) or n2 == 0:
        raise ValueError('Degenerate three-point arc')
    ctr = p + ((u@u)*np.cross(v,normal)+(v@v)*np.cross(normal,u))/(2*n2)
    x = unit(p-ctr)
    y = np.cross(unit(normal),x)
    def angle(q):
        return math.atan2((q-ctr)@y,(q-ctr)@x) % math.tau
    sweep = angle(end)
    if not 0 < angle(mid) < sweep:
        raise ValueError('Arc midpoint outside sweep')
    return ctr,x,y,sweep


def path(row):
    """Exact arcs for v5.6 Line/Arc chains. Keep sampled segments for other curve types."""
    pts = np.array(row['vertices'],dtype=float)
    parts = row.get('segments') or []
    if not parts:
        return pts, [], float(np.linalg.norm(np.diff(pts,axis=0),axis=1).sum()), []
    from lib.ifc44_supplement import same_length, near, xyz
    matrix = row['transform']
    def world(p):
        return matrix[:3,:3] @ xyz(p) + matrix[:3,3]
    out, indices, last, length, sampled = [pts[0]], [], 0, 0., []
    for seg in parts:
        i,j = seg['first_index'],seg['last_index']
        if (type(i) is not int or type(j) is not int or i!=last or not i<j<len(pts)
                or not near(pts[i],world(seg['start_mm'])) or not near(pts[j],world(seg['end_mm']))):
            raise ValueError('Segment indices/endpoints disagree with the prepared path')
        last = j
        kind = seg['type']
        start = len(out)
        if kind == 'Arc' and not near(pts[i],pts[j]):
            mid = world(seg['midpoint_mm'])
            ctr,x,y,angle = arc_frame(pts[i],mid,pts[j])
            radius = float(np.linalg.norm(pts[i]-ctr))
            same_length(radius,seg.get('radius_mm'),'radius_mm')
            if 'center_mm' in seg and not near(world(seg['center_mm']),ctr):
                raise ValueError('Arc center inconsistent with path')
            q = pts[i:j+1]-ctr
            angles = np.unwrap(np.arctan2(q@y,q@x))
            if (np.max(np.abs(np.linalg.norm(q,axis=1)-radius))>0.01
                    or np.max(np.abs(q@np.cross(x,y)))>0.01 or np.any(np.diff(angles)<-1e-8)
                    or abs(angles[-1]-angle)*radius>0.01):
                raise ValueError('Arc samples disagree with declared arc or direction')
            out.extend([mid,pts[j]])
            indices.append(('IfcArcIndex',(start,start+1,start+2)))
            dist = angle*radius
            same_length(dist,seg.get('length_mm'),'arc length')
        else:
            if kind=='Line' and j!=i+1:
                raise ValueError('Line segment must have two endpoints')
            out.extend(pts[i+1:j+1])
            indices.append(('IfcLineIndex',tuple(range(start,len(out)+1))))
            dist = float(np.linalg.norm(np.diff(pts[i:j+1],axis=0),axis=1).sum())
            if kind=='Line':
                same_length(dist,seg.get('length_mm'),'line length')
            else:
                sampled.append(kind)
        length += dist
    if last!=len(pts)-1:
        raise ValueError('Incomplete curve segment coverage')
    if not sampled:
        same_length(length,row.get('length_mm'),'path length')
    return np.asarray(out),indices if any(t=='IfcArcIndex' for t,_ in indices) else [],length,sampled


def check_axis(a, pts, segments):
    """Detect parallelism even inside an exact arc between the captured samples."""
    for name,idx in segments or [('IfcLineIndex',range(1,len(pts)+1))]:
        p = pts[np.array(idx)-1]
        if name=='IfcLineIndex':
            d = np.diff(p,axis=0)
            lengths = np.linalg.norm(d,axis=1)
            if np.any(lengths < 1.e-9) or np.any(np.abs(d@a/lengths) >= 1.-1e-9):
                raise ValueError('Axis parallel to a line or sampled tangent')
        else:
            _,x,y,sweep = arc_frame(*p)
            # The unit tangent is y*cos(t)-x*sin(t). Check both extrema and endpoints.
            theta = math.atan2(-a@x,a@y) % math.pi
            if ((theta<=sweep and math.hypot(a@x,a@y)>=1.-1e-9) or
                    max(abs(a@y),abs(a@(y*math.cos(sweep)-x*math.sin(sweep)))) >= 1.-1e-9):
                raise ValueError('Axis parallel to a tangent on an arc')


def resolve_axis(key,obj,row,policy,used):
    explicit = []
    for field,ident in (('by_global_id',obj.GlobalId),('by_source_key',key)):
        if ident in policy.get(field,{}):
            used.add((field,ident))
            explicit.append(axis_vector(policy[field][ident]))
    if len(explicit)>1:
        raise ValueError('Provide only one direction per object')
    data = row.get('axis')
    if data is not None:
        if (not isinstance(data,dict) or data.get('frame',row['frame'])!=row['frame']
                or data.get('role','local_z_reference')!='local_z_reference'):
            raise ValueError('Axis frame or role incompatible with geometry')
        vec = axis_vector(data['direction_ratios'])
        if explicit and not np.allclose(explicit[0],vec,rtol=0.,atol=1.e-8):
            raise ValueError('Project direction conflicts with prepared Axis')
        origin = 'prepared:'+str(data.get('source','axis'))
    elif explicit:
        vec,origin = explicit[0],'project_object'
    elif policy.get('mode') in ('reference_only','confirmed'):
        vec,origin = axis_vector(policy.get('direction')),policy['mode']
    else:
        raise ValueError('尚缺 Axis。请在 Prepare Export 提供方向，或在 structural_axis 中明确指定参考方向')
    return unit(row['transform'][:3,:3]@vec),origin


def is_supported(obj):
    return any(obj.is_a(t) for t in ('IfcStructuralCurveMember','IfcStructuralCurveConnection','IfcStructuralPointConnection'))


def topology(model,context,scale,objects,records,report,gid,policy):
    """Create Reference topology on structural items only. Other products stay on the native/shape routes."""
    if policy is None:
        policy = {}
    if (not isinstance(policy,dict) or set(policy)-{'mode','direction','by_global_id','by_source_key'}
            or policy.get('mode','require') not in ('require','reference_only','confirmed')):
        raise ValueError('Invalid structural_axis policy')
    if any(not isinstance(policy.get(k,{}),dict) for k in ('by_global_id','by_source_key')):
        raise ValueError('Axis override maps must be JSON objects')
    if policy.get('mode','require')=='require' and 'direction' in policy:
        raise ValueError('Use confirmed or reference_only for a common direction')
    used, unconfirmed, origins = set(), [], Counter()
    requested = {(field,k) for field in ('by_global_id','by_source_key') for k in policy.get(field,{})}
    shared = None
    def cart(p):
        return model.create_entity('IfcCartesianPoint',tuple(map(float,p/scale)))
    def vertex(p):
        return model.create_entity('IfcVertexPoint',VertexGeometry=cart(p))
    for key,obj in objects.items():
        if not obj.is_a('IfcStructuralItem'):
            continue
        if not is_supported(obj):
            raise ValueError('Structural surface topology needs explicit face geometry: '+key)
        row = records[key]
        point = obj.is_a('IfcStructuralPointConnection')
        if row['kind'] != ('point' if point else 'polyline'):
            raise ValueError('Unexpected structural geometry kind for '+key)
        if obj.ObjectPlacement is None:
            if shared is None:
                origin = model.create_entity('IfcAxis2Placement3D',Location=cart(np.zeros(3)))
                shared = model.create_entity('IfcLocalPlacement',RelativePlacement=origin)
            obj.ObjectPlacement = shared
        if not obj.ObjectPlacement.is_a('IfcLocalPlacement'):
            raise ValueError('Structural topology requires a local placement: '+key)
        place = get_local_placement(obj.ObjectPlacement)
        if not np.allclose(place[:3,:3].T@place[:3,:3],np.eye(3),atol=1.e-8):
            raise ValueError('Nonrigid product placement: '+key)
        def local(pts):
            return (np.asarray(pts)-place[:3,3]*scale)@place[:3,:3]
        kind = 'Vertex' if point else 'Edge'
        if point:
            topo_item = vertex(local(row['vertices'][0]))
            row['control'] = np.asarray(row['vertices'])
        else:
            try:
                pts,indices,length,sampled = path(row)
                a,source = resolve_axis(key,obj,row,policy,used)
                check_axis(a,pts,indices)
            except (ValueError,KeyError) as exc:
                raise ValueError(key+' / '+obj.is_a()+' / '+str(exc)) from exc
            field = 'Axis' if obj.is_a('IfcStructuralCurveMember') else 'AxisDirection'
            vec = place[:3,:3].T@a
            existing = getattr(obj,field)
            if existing is not None and not np.allclose(unit(existing.DirectionRatios),vec,atol=1.e-9,rtol=0):
                raise ValueError('Conflict with native Axis: '+key)
            if existing is None:
                setattr(obj,field,model.create_entity('IfcDirection',tuple(map(float,vec))))
            origins[source]+=1
            if source=='reference_only':
                unconfirmed.append(obj)
            p = local(pts)
            if indices:
                coords = model.create_entity('IfcCartesianPointList3D',CoordList=(p/scale).tolist())
                curve = model.create_entity('IfcIndexedPolyCurve',Points=coords,
                    Segments=[model.create_entity(t,idx) for t,idx in indices])
            else:
                curve = model.create_entity('IfcPolyline',Points=[cart(pt) for pt in p])
            first = vertex(p[0])
            last = first if np.linalg.norm(p[0]-p[-1])<1.e-8 else vertex(p[-1])
            topo_item = model.create_entity('IfcEdgeCurve',EdgeStart=first,EdgeEnd=last,EdgeGeometry=curve,SameSense=True)
            row.update(control=pts,indices=indices,axis_world=a.tolist(),axis_source=source,
                       axis_field=field,reference_length_mm=length,sampled_kinds=sampled)
        topo = model.create_entity('IfcTopologyRepresentation',ContextOfItems=context,
            RepresentationIdentifier='Reference',RepresentationType=kind,Items=[topo_item])
        previous = obj.Representation
        if previous:
            if (not previous.is_a('IfcProductDefinitionShape') or len(previous.ShapeOfProduct)!=1
                    or any(rep.is_a('IfcTopologyRepresentation') for rep in previous.Representations)):
                raise ValueError('Shared or already topological native representation needs reconciliation: '+key)
            before = str(previous)
            row['original_shapes'] = [r.id() for r in previous.Representations]
            previous.Representations = tuple(previous.Representations)+(topo,)
            report.setdefault('intentional_representation_updates',[]).append(dict(id=previous.id(),before=before,after=str(previous),
                reason='Append structural reference to an exclusive product shape. Retain every native representation.'))
        else:
            reps=[topo]
            if not point:
                # Both representations reference the very same IFC curve. No duplicate product.
                reps.append(model.create_entity('IfcShapeRepresentation',ContextOfItems=context,
                    RepresentationIdentifier='Axis',RepresentationType='Curve3D',Items=[curve]))
            obj.Representation=model.create_entity('IfcProductDefinitionShape',Representations=reps)
        row.update(mode='structural_reference',topology=kind,placement_id=obj.ObjectPlacement.id())
    if requested-used:
        raise ValueError('Unused structural_axis overrides: '+str(sorted(requested-used)[:4]))
    if unconfirmed:
        note='Reference only. Cross-section rotation has not been confirmed for analysis.'
        attr=model.create_entity('IfcPropertySingleValue',Name='AxisStatus',NominalValue=model.create_entity('IfcText',note))
        ps=model.create_entity('IfcPropertySet',GlobalId=gid('axis-status|'+model.by_type('IfcProject')[0].GlobalId),
            Name='ConversionAxisProvenance',HasProperties=[attr])
        model.create_entity('IfcRelDefinesByProperties',GlobalId=gid('axis-status-relation|'+ps.GlobalId),
                            RelatedObjects=unconfirmed,RelatingPropertyDefinition=ps)
        report['warnings'].append(str(len(unconfirmed))+' 个构件使用项目指定的几何参考轴，截面转角未经确认，不可据此确定计算强弱轴。')
    report['structural_geometry']=dict(orientation_sources=dict(origins),provisional_axes=len(unconfirmed),
        topology_counts=dict(Counter(r['topology'] for r in records.values() if 'topology' in r)),
        exact_arcs=sum(t=='IfcArcIndex' for r in records.values() for t,_ in r.get('indices',[])),
        sampled_segments=dict(Counter(k for r in records.values() for k in r.get('sampled_kinds',[]))))


def verify(obj,row,scale):
    reps = obj.Representation.Representations
    topo, = [r for r in reps if r.is_a('IfcTopologyRepresentation') and r.RepresentationIdentifier=='Reference']
    if topo.RepresentationType!=row['topology'] or obj.ObjectPlacement.id()!=row['placement_id']:
        raise ValueError('Structural placement or topology changed: '+obj.GlobalId)
    it, = topo.Items
    m = get_local_placement(obj.ObjectPlacement)
    def world(p):
        return (m[:3,:3]@np.asarray(p)+m[:3,3])*scale
    def vertex(v):
        return world(v.VertexGeometry.Coordinates)
    if row.get('original_shapes') and [r.id() for r in reps if r!=topo]!=row['original_shapes']:
        raise ValueError('Original product shapes changed')
    if row.get('axis_source')=='reference_only':
        from ifcopenshell.util.element import get_pset
        status=get_pset(obj,'ConversionAxisProvenance','AxisStatus',should_inherit=False)
        if not status or not status.startswith('Reference only.'):
            raise ValueError('Lost provisional axis provenance')
    if row['topology']=='Vertex':
        coords=[vertex(it)]
    else:
        a = unit(m[:3,:3]@unit(getattr(obj,row['axis_field']).DirectionRatios))
        if not np.allclose(a,row['axis_world'],atol=1.e-9,rtol=0):
            raise ValueError('Axis changed: '+obj.GlobalId)
        if not it.is_a('IfcEdgeCurve') or not it.SameSense:
            raise ValueError('Edge geometry missing or reversed')
        curve = it.EdgeGeometry
        if not row.get('original_shapes') and not any(r.RepresentationIdentifier=='Axis' and curve in r.Items for r in reps):
            raise ValueError('Display axis differs from reference')
        if row['indices']:
            if not curve.is_a('IfcIndexedPolyCurve') or [(s.is_a(),tuple(s.wrappedValue)) for s in curve.Segments]!=row['indices']:
                raise ValueError('Line or arc segment indices changed')
            coords=[world(p) for p in curve.Points.CoordList]
        else:
            coords=[world(p.Coordinates) for p in curve.Points]
        if not np.allclose([vertex(it.EdgeStart),vertex(it.EdgeEnd)],[coords[0],coords[-1]],rtol=0,atol=1.e-5):
            raise ValueError('Reference vertices no longer match the edge')
        check_axis(a,np.asarray(coords),row['indices'])
    if len(coords)!=len(row['control']) or not np.allclose(coords,row['control'],rtol=0,atol=1.e-5):
        raise ValueError('Reference geometry changed: '+obj.GlobalId)
