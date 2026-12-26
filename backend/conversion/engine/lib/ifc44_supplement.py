"""Typed geometry supplement. Geometry keys identify mapped products, never IFC classes."""
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import ifcopenshell.util.placement as placement
import ifcopenshell.util.unit as units
from lib.ifc44_converter_generic import attach_properties, transform_matrix, revit_default_guid
from lib.ifc44_ifc_properties import explicit_unit
from lib import ifc44_structural as structural

TOL = .01  # millimetres
ARC_ERROR_MM = .1


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Expected a finite number, got ' + repr(value))
    return float(value)


def xyz(point):
    if not isinstance(point, (list, tuple)) or len(point) != 3:
        raise ValueError('Expected three coordinates in mm.')
    return np.array([number(v) for v in point])


def near(a, b):
    return float(np.linalg.norm(np.subtract(a, b))) <= TOL


def same_length(actual, supplied, field):
    if supplied is not None and abs(actual - number(supplied)) > max(TOL, actual * 1e-8):
        raise ValueError(field + ' disagrees with geometry.')


def segment_geometry(seg):
    a, b = xyz(seg['start_mm']), xyz(seg['end_mm'])
    chord = b - a
    distance = np.linalg.norm(chord)
    if distance <= 1e-8:
        raise ValueError('Degenerate segment or unsupported full circle.')
    if seg['type'] == 'Line':
        return [a, b], float(distance), lambda t: a + t * chord
    if seg['type'] != 'Arc':
        raise ValueError('Unsupported segment geometry: ' + str(seg['type']))
    u = xyz(seg['midpoint_mm']) - a
    normal = np.cross(u, chord)
    n2 = normal @ normal
    if n2 <= 1e-22 * (u @ u) * distance**2:
        raise ValueError('Collinear arc definition.')
    center = a + ((u @ u)*np.cross(chord, normal) + distance**2*np.cross(normal, u))/(2*n2)
    v = a - center
    radius = np.linalg.norm(v)
    same_length(radius, seg.get('radius_mm'), 'radius_mm')
    w = np.cross(normal / math.sqrt(n2), v)
    angle = math.atan2((b-center) @ w, (b-center) @ v) % math.tau
    def point(t):
        return center + math.cos(t*angle)*v + math.sin(t*angle)*w
    # Stable sagitta bound, also valid on major arcs.
    step = 4 * math.asin(math.sqrt(min(1., ARC_ERROR_MM / (2*radius))))
    count = max(2, math.ceil(angle / step))
    if count > 100000:
        raise ValueError('Arc exceeds 100000 subdivisions.')
    return [a, *(point(i/count) for i in range(1, count)), b], float(angle * radius), point


def path_geometry(segments, total=None):
    if not isinstance(segments, list) or not segments:
        raise ValueError('Curve requires at least one segment.')
    path, spans, length = [], [], 0.
    for seg in segments:
        vertices, dist, evaluate = segment_geometry(seg)
        if path and not near(path[-1], vertices[0]):
            raise ValueError('Disconnected curve segments.')
        same_length(length, seg.get('start_distance_mm'), 'start_distance_mm')
        same_length(dist, seg.get('length_mm'), 'length_mm')
        spans.append((length, dist, evaluate))
        path.extend(vertices[1:] if path else vertices)
        length += dist
    same_length(length, total, 'length_mm')
    return path, spans, length


def at_distance(spans, distance):
    for start, length, evaluate in spans:
        if start-TOL <= distance <= start+length+TOL:
            return evaluate(min(1., max(0., (distance-start)/length)))
    raise ValueError('Point distance_along_mm outside curve.')


def mesh_faces(vertices, faces, closed):
    from collections import Counter
    if not isinstance(faces,list) or not faces or (closed is not None and type(closed) is not bool):
        raise ValueError('Expected triangle list and optional boolean closed.')
    edges, seen, result = Counter(), set(), []
    for face in faces:
        if (not isinstance(face,list) or len(face)!=3 or
                any(type(k) is not int or not 1<=k<=len(vertices) for k in face) or len(set(face))!=3):
            raise ValueError('Triangle indices must be distinct, 1-based and within vertices_mm.')
        a,b,c=(vertices[k-1] for k in face)
        if np.linalg.norm(np.cross(b-a,c-a))<=1e-12 or tuple(sorted(face)) in seen:
            raise ValueError('Duplicate or degenerate triangle.')
        seen.add(tuple(sorted(face)))
        result.append(tuple(face))
        for i,j in zip(face,face[1:]+face[:1]):
            edges[i,j]+=1
    if closed and any(n!=1 or edges[j,i]!=1 for (i,j),n in edges.items()):
        raise ValueError('Closed mesh requires paired, oppositely oriented triangle edges.')
    return result


def path_difference(first, second):
    """Max separation at corresponding normalized chord lengths, including every vertex."""
    def prepare(path):
        v=np.array(path,dtype=float)
        lens=np.linalg.norm(np.diff(v,axis=0),axis=1)
        if len(lens)==0 or np.any(lens<=1e-10):
            raise ValueError('Curve has coincident vertices or too few vertices.')
        s=np.insert(np.cumsum(lens),0,0.)
        return v,s/s[-1]
    a,sa=prepare(first)
    b,sb=prepare(second)
    sample=np.union1d(sa,sb)
    delta=np.stack([np.interp(sample,sa,a[:,j])-np.interp(sample,sb,b[:,j]) for j in range(3)],axis=1)
    return float(np.linalg.norm(delta,axis=1).max())


def normalize(data):
    if data.get('version') != 1 or data.get('length_unit') != 'mm':
        raise ValueError('Geometry supplement requires version 1 and length_unit mm.')
    if ('axes' in data) == ('objects' in data):
        raise ValueError('Provide one collection: axes or objects.')
    records = {}
    def add(key, **row):
        if not isinstance(key, str) or not key.strip() or key in records:
            raise ValueError('Missing or duplicate geometry SourceKey: ' + str(key))
        records[key] = row
    for obj in data.get('objects', []):
        if obj['kind'] == 'point':
            vertices = [xyz(obj['xyz_mm'])]
        elif obj['kind'] == 'polyline':
            vertices = [xyz(p) for p in obj['points_mm']]
            if len(vertices)<2 or any(near(a,b) for a,b in zip(vertices,vertices[1:])):
                raise ValueError('Polyline contains too few or repeated vertices.')
        elif obj['kind'] == 'triangle_mesh':
            vertices = [xyz(p) for p in obj['vertices_mm']]
            faces = mesh_faces(vertices,obj['triangles'],obj.get('closed'))
            add(obj['source_key'],kind=obj['kind'],vertices=vertices,faces=faces,closed=obj.get('closed'))
            continue
        else:
            raise ValueError('Unsupported geometry kind: ' + str(obj['kind']))
        add(obj['source_key'], kind=obj['kind'], vertices=vertices)
    for axis in data.get('axes', []):
        segments = axis['segments']
        vertices, spans, length = path_geometry(segments, axis.get('length_mm'))
        axis_key = axis.get('source_key')
        curved = any(s['type']=='Arc' for s in segments)
        if axis_key:
            add(axis_key, kind='polyline', vertices=vertices, curved=curved, length_mm=length)
        for seg in segments:
            key = seg.get('source_key')
            if key and key == axis_key and len(segments)==1:
                continue  # The single model line is also the complete axis.
            if key:
                pts, dist, _ = segment_geometry(seg)
                add(key, kind='polyline', vertices=pts, curved=seg['type']=='Arc', length_mm=dist)
        for p in axis.get('points', []):
            key = p.get('source_key')
            coords = xyz(p['xyz_mm'])
            dist = p.get('distance_along_mm')
            if dist is not None:
                dist = number(dist)
                if not near(coords, at_distance(spans,dist)):
                    raise ValueError('Point location and distance_along_mm disagree: '+str(key))
            station = p.get('design_station_m')
            if station is not None:
                station = number(station)
            if key:
                add(key, kind='point', vertices=[coords], basis=axis_key,
                    distance_mm=dist, station_m=station)
            elif station is not None:
                raise ValueError('Design station requires a mapped point SourceKey.')
    if not records:
        raise ValueError('No keyed geometry in supplement.')
    return records


def load(path, baseline, source, config, digest, *, raw=None):
    if raw is None: raw = Path(path).read_bytes()
    data = json.loads(raw.decode('utf-8-sig'))
    if data.get('source_ifc_sha256', digest) != digest:
        raise ValueError('Supplement source IFC hash mismatch.')
    records = normalize(data)
    raw_objects = {o["source_key"]: o for o in data.get("objects",[])}
    frame = data['coordinate_frame']
    if frame == 'RevitInternal':
        matrix = transform_matrix(config)
        if matrix is None:
            raise ValueError('RevitInternal geometry requires explicit curve_transform_mm in project settings.')
    elif frame == 'IFCModel_mm':
        matrix = np.eye(4)
    else:
        raise ValueError('Unsupported coordinate_frame: ' + str(frame))
    rows = {r['source_key']:r for r in baseline['elements']}
    if len(rows) != len(baseline['elements']) or set(records)-rows.keys():
        raise ValueError('Unknown or ambiguous mapping SourceKey: '+str(sorted(set(records)-rows.keys())))
    # An element already exported with its SourceKey must still pass the complete native audit.
    from ifc44_context import CONTEXT
    from ifc44_group_storage import GROUP_CONTEXT
    from ifcopenshell.util.element import get_pset
    tagged = set()
    for obj in source.by_type('IfcObjectDefinition'):
        for ps in (CONTEXT, GROUP_CONTEXT):
            value = get_pset(obj, ps, 'SourceKey', should_inherit=False)
            if value: tagged.add(value)
    guids = {o.GlobalId for o in source.by_type('IfcRoot')}
    missing = []
    for key,row in records.items():
        info = raw_objects.get(key,{})
        row.update(frame=frame,transform=matrix,segments=info.get('segments'),axis=info.get('axis'))
        if 'length_mm' in info: row['length_mm'] = number(info['length_mm'])
        if rows[key].get('source_kind') not in ('curve','element'):
            raise ValueError('Supplement expects a mapped product: '+key)
        row['vertices'] = [(matrix[:3,:3] @ p + matrix[:3,3]).tolist() for p in row['vertices']]
        if rows[key].get('source_kind')=='element' and key not in tagged:
            if key in (config.source_global_ids or {}) or revit_default_guid(key) in guids:
                raise ValueError('Native element found without its required exported semantic properties: '+key)
            missing.append(key)
        embedded = rows[key].get('geometry')
        if embedded and rows[key].get('source_kind')=='curve':
            if frame!='RevitInternal' or row['kind']!='polyline' or embedded.get('coordinate_frame')!=frame or embedded.get('unit')!='mm':
                raise ValueError('Embedded and supplementary curve coordinate definitions conflict: '+key)
            original=[(matrix[:3,:3] @ xyz(p) + matrix[:3,3]).tolist() for p in embedded['points_mm']]
            tol=max(TOL,number(embedded.get('approximation',{}).get('sample_deviation_mm',1.))) + ARC_ERROR_MM
            if path_difference(original,row['vertices']) > tol:
                raise ValueError('Embedded and supplementary curve geometries disagree: '+key)
            row['native_tolerance_mm']=tol
    counts = dict(axes_without_key=0,segments_without_key=0,points_without_key=0)
    for axis in data.get('axes',[]):
        counts['axes_without_key'] += int(not axis.get('source_key'))
        counts['segments_without_key'] += sum(not seg.get('source_key') for seg in axis['segments'])
        counts['points_without_key'] += sum(not p.get('source_key') for p in axis.get('points',[]))
    return records, missing, dict(unkeyed_geometry_records=counts,sha256=hashlib.sha256(raw).hexdigest(),
        frame=frame, transform_to_model_mm=matrix.tolist(), arc_chord_error_mm=ARC_ERROR_MM)


def model_context(model):
    contexts = [c for c in model.by_type('IfcGeometricRepresentationContext',False)
                if c.ContextType=='Model' and c.CoordinateSpaceDimension==3]
    projects = model.by_type('IfcProject')
    if len(projects)!=1 or len(contexts)!=1 or contexts[0] not in projects[0].RepresentationContexts:
        raise ValueError('Expected one project and one 3D Model context.')
    ls = [u for u in projects[0].UnitsInContext.Units if getattr(u,'UnitType',None)=='LENGTHUNIT']
    if len(ls)!=1:
        raise ValueError('Ambiguous project length unit.')
    return contexts[0], units.calculate_unit_scale(model)*1000.


def points_world(obj, kind, scale):
    shape, = obj.Representation.Representations
    item, = shape.Items
    if item.is_a('IfcGeometricSet'):
        item, = item.Elements
    if kind=='point' and item.is_a('IfcCartesianPoint'):
        coords = [item.Coordinates]
    elif kind=='polyline' and item.is_a('IfcPolyline'):
        coords = [p.Coordinates for p in item.Points]
    elif kind=='triangle_mesh' and item.is_a('IfcTriangulatedFaceSet'):
        if item.PnIndex:
            raise ValueError('Native mesh uses vertex remapping; direct comparison unavailable.')
        coords=item.Coordinates.CoordList
    else:
        raise ValueError('Existing geometry cannot be verified as '+kind+' for '+str(obj.GlobalId))
    lp = obj.ObjectPlacement
    if lp and lp.is_a('IfcLinearPlacement'):
        if lp.PlacementRelTo:
            parent = placement.get_local_placement(lp.PlacementRelTo)
        else: parent = np.eye(4)
        m = parent @ placement.get_axis2placement(lp.CartesianPosition)
    elif not lp or lp.is_a('IfcLocalPlacement'):
        m = placement.get_local_placement(lp)
    else: raise ValueError('Unsupported placement for geometry verification.')
    return [(m[:3,:3] @ xyz(p) + m[:3,3])*scale for p in coords], item


def verify_shape(obj,row,scale):
    pts, item = points_world(obj,row['kind'],scale)
    if row['kind']=='polyline':
        equal=path_difference(pts,row['vertices']) <= row.get('native_tolerance_mm',TOL)
    else:
        equal=len(pts)==len(row['vertices']) and all(near(a,b) for a,b in zip(pts,row['vertices']))
    if row['kind']=='triangle_mesh':
        equal=equal and list(item.CoordIndex)==row['faces'] and item.Closed==row.get('closed')
    if not equal:
        raise ValueError('World coordinates disagree for '+obj.GlobalId)
    return item


def include_structural_curves(model,baseline,audit,records,config,report):
    """ModelCurve entries can travel inside a v5 envelope rather than Recovery."""
    matches = {m['source_key']:m for m in audit['matches']}
    for source in baseline['elements']:
        key = source['source_key']
        obj = model.by_id(matches[key]['ifc_id'])
        if not structural.is_supported(obj):
            continue
        if key not in records:
            geo = source.get('geometry')
            if geo and source.get('source_kind')=='curve' and not source.get('geometry_snapshot'):
                matrix = transform_matrix(config)
                if matrix is None or geo.get('coordinate_frame')!='RevitInternal' or geo.get('unit')!='mm':
                    raise ValueError('Embedded structural curves require RevitInternal mm and curve_transform_mm')
                points=[(matrix[:3,:3]@xyz(p)+matrix[:3,3]).tolist() for p in geo['points_mm']]
                if len(points)<2:
                    raise ValueError('Missing structural path: '+key)
                records[key]=dict(kind='polyline',vertices=points,frame='RevitInternal',transform=matrix)
                report.setdefault('supplement',dict(frame='RevitInternal',transform_to_model_mm=matrix.tolist()))
            elif obj.Representation and any(r.is_a('IfcTopologyRepresentation') for r in obj.Representation.Representations):
                continue
            else:
                raise ValueError('结构对象缺少参考几何，请提供完整的 Prepare Export _Geometry.json 或匹配的恢复文件：'+key)
        records[key]['structural']=True


def construct(model, audit, records, report, gid, policy=None):
    context, scale = model_context(model)
    matches = {m['source_key']:m for m in audit['matches']}
    objects = {k:model.by_id(matches[k]['ifc_id']) for k in records}
    def cart(p):
        return model.create_entity('IfcCartesianPoint', tuple(float(v)/scale for v in p))
    def origin(p):
        return model.create_entity('IfcAxis2Placement3D',Location=cart(p))
    def local(p):
        return model.create_entity('IfcLocalPlacement',RelativePlacement=origin(p))
    geometry = {}
    structural.topology(model,context,scale,objects,records,report,gid,policy)
    for key in sorted(records, key=lambda k: records[k]['kind']=='point'):
        row, obj = records[key], objects[key]
        if row.get('topology'):
            continue
        if not obj.is_a('IfcProduct'):
            raise ValueError('Geometry requires an IfcProduct target: '+key+' / '+obj.is_a())
        if getattr(obj,'Representation',None):
            geometry[key] = verify_shape(obj,row,scale)
            row['mode'] = 'native_verified'
            continue
        if obj.ObjectPlacement is not None:
            raise ValueError('Existing placement without representation requires reconciliation: '+key)
        coords = row['vertices']
        if row['kind']=='polyline':
            obj.ObjectPlacement = local([0,0,0])
            item = model.create_entity('IfcPolyline', Points=[cart(p) for p in coords])
            identifier = 'Axis' if obj.is_a('IfcLinearPositioningElement') else 'Body'
            kind = 'Curve3D'
        elif row['kind']=='triangle_mesh':
            obj.ObjectPlacement=local([0,0,0])
            points=model.create_entity('IfcCartesianPointList3D',CoordList=[tuple(v/scale for v in p) for p in coords])
            item=model.create_entity('IfcTriangulatedFaceSet',Coordinates=points,CoordIndex=row['faces'],Closed=row.get('closed'))
            identifier,kind='Body','Tessellation'
        else:
            basis, distance = row.get('basis'), row.get('distance_mm')
            if basis and distance is not None and not records[basis].get('curved') and records[basis].get('mode')=='constructed':
                loc = model.create_entity('IfcPointByDistanceExpression', BasisCurve=geometry[basis],
                    DistanceAlong=model.create_entity('IfcLengthMeasure',distance/scale))
                obj.ObjectPlacement = model.create_entity('IfcLinearPlacement', PlacementRelTo=objects[basis].ObjectPlacement,
                    RelativePlacement=model.create_entity('IfcAxis2PlacementLinear',Location=loc),CartesianPosition=origin(coords[0]))
            else:
                obj.ObjectPlacement = local(coords[0])
            item = cart([0,0,0])
            identifier, kind = 'Body', 'Point'
        shape = model.create_entity('IfcShapeRepresentation',ContextOfItems=context,
            RepresentationIdentifier=identifier,RepresentationType=kind,Items=[item])
        obj.Representation = model.create_entity('IfcProductDefinitionShape',Representations=[shape])
        geometry[key], row['mode'] = item,'constructed'
    # Store supplied measurements with explicit units; absence remains absence.
    for key,row in records.items():
        obj = objects[key]
        fields = [('DistanceAlong',row.get('distance_mm'),'mm'),('DesignStation',row.get('station_m'),'m')]
        values = [model.create_entity('IfcPropertySingleValue',Name=n,Unit=explicit_unit(model,u),
                    NominalValue=model.create_entity('IfcLengthMeasure',v)) for n,v,u in fields if v is not None]
        if values:
            from ifcopenshell.util.element import get_pset
            if get_pset(obj,'DynamoPathMeasures',should_inherit=False):
                raise ValueError('DynamoPathMeasures already exists: '+key)
            attach_properties(model,obj,key,'DynamoPathMeasures',values,gid)
    report['supplement']['objects'] = [dict(source_key=k,entity=objects[k].is_a(),global_id=objects[k].GlobalId,
        geometry=r['kind'],vertices=len(r['vertices']),mode=r['mode'],arc_approximated=r.get('curved',False),
        **{name:r[name] for name in ('topology','axis_source','axis_world','reference_length_mm','sampled_kinds') if name in r},
        distance_along_mm=r.get('distance_mm'),design_station_m=r.get('station_m')) for k,r in records.items()]


def verify(model,records,report):
    _,scale = model_context(model)
    from ifcopenshell.util.element import get_pset
    for info in report['supplement']['objects']:
        key=info['source_key']
        obj=model.by_guid(info['global_id'])
        row=records[key]
        if row.get('topology'):
            structural.verify(obj,row,scale)
        else:
            verify_shape(obj,row,scale)
        if obj.ObjectPlacement and obj.ObjectPlacement.is_a('IfcLinearPlacement') and row.get('mode')=='constructed':
            expr=obj.ObjectPlacement.RelativePlacement.Location
            axis=model.by_id(report['target_object_index'][row['basis']]['ifc_id'])
            _, curve=points_world(axis,'polyline',scale)
            if expr.BasisCurve!=curve or abs(expr.DistanceAlong.wrappedValue*scale-row['distance_mm'])>TOL:
                raise ValueError('Linear placement roundtrip mismatch: '+key)
        for name,field,unit in [('DistanceAlong','distance_mm','mm'),('DesignStation','station_m','m')]:
            if row.get(field) is not None:
                ps=model.by_id(get_pset(obj,'DynamoPathMeasures',should_inherit=False)['id'])
                prop,=[p for p in ps.HasProperties if p.Name==name]
                if prop.Unit!=explicit_unit(model,unit) or not math.isclose(prop.NominalValue.wrappedValue,row[field],abs_tol=1e-8):
                    raise ValueError('Path measurement roundtrip mismatch: '+key)
    report['roundtrip']['structural_topologies_verified']=sum('topology' in r for r in records.values())
    report['roundtrip']['geometry_supplement_verified']=len(records)
