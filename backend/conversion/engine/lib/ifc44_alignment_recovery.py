# -*- coding: utf-8 -*-
"""Reconstruct a missing straight alignment and stations from an explicit plan."""
import hashlib
import json
import math
from pathlib import Path

import ifcopenshell.util.unit
from lib.ifc44_converter_generic import attach_properties, revit_default_guid
from lib.ifc44_ifc_properties import explicit_unit


def _finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def load_recovery(path, baseline, source, source_sha256, overrides):
    path = Path(path)
    raw = path.read_bytes()
    plan = json.loads(raw.decode('utf-8-sig'))
    if plan.get('version') != 1 or plan.get('source_ifc_sha256') != source_sha256:
        raise ValueError('轴线补充文件只适用于指定哈希的中转 IFC；请核对两份输入。')
    if baseline['format_version'] != 5 or plan.get('coordinate_frame') != 'IFCModel_mm':
        raise ValueError('轴线补充要求格式 5 清单与显式的 IFC 模型毫米坐标。')
    if source.by_type('IfcCoordinateOperation'):
        raise ValueError('发现 IFC 坐标转换；请重新核对补充坐标的参考系。')

    points = plan['axis']['points_mm']
    if len(points) != 2 or any(len(p) != 3 or not all(_finite_number(x) for x in p) for p in points):
        raise ValueError('补充轴线应有两个有限的三维端点。')
    length_mm = math.dist(*points)
    if length_mm <= 0 or not math.isfinite(length_mm):
        raise ValueError('补充轴线长度须为有限正数。')
    stations = plan['stations']
    if not stations or stations[0]['distance_along_mm'] != 0:
        raise ValueError('补充桩号列表的第一项须位于轴线起点。')
    previous_distance = -1.0
    previous_station = -math.inf
    for station in stations:
        distance = station['distance_along_mm']
        if not _finite_number(distance) or not previous_distance < distance <= length_mm:
            raise ValueError('补充桩号点须沿轴线按严格递增的距离排列。')
        station_m = station['station_m']
        if not _finite_number(station_m) or station_m <= previous_station:
            raise ValueError('此补充方案要求设计桩号为严格递增的有限米值。')
        previous_distance = distance
        previous_station = station_m

    expected = [(plan['axis']['source_key'], 'IfcAlignment')]
    expected.extend((r['source_key'], 'IfcReferent') for r in stations)
    keys = {key for key, _ in expected}
    if len(keys) != len(expected) or keys.intersection(overrides or {}):
        raise ValueError('轴线补充 SourceKey 重复，或与显式源 GlobalId 对照冲突。')
    rows = {r['source_key']: r for r in baseline['elements']}
    source_guids = {obj.GlobalId for obj in source.by_type('IfcRoot')}
    for key, entity in expected:
        row = rows.get(key)
        if row is None or row.get('source_kind') != 'element' or row['target']['entity'] != entity:
            raise ValueError('补充对象与准备清单中的 SourceKey 或目标类不一致：' + key)
        if entity == 'IfcReferent':
            if row['target']['predefined'] != 'STATION':
                raise ValueError('补充参照点须映射为 IfcReferent/STATION：' + key)
            if any(p.startswith('Pset_Stationing.') for p in row['manifest']['records']):
                raise ValueError('准备清单已提供 Pset_Stationing；补充方案不得覆盖：' + key)
        candidate = revit_default_guid(key)
        if candidate is None or candidate in source_guids:
            raise ValueError('补充对象已由原生 GUID 导出，或 SourceKey 不是 Revit UniqueId：' + key)
    return plan, dict(
        path=str(path), sha256=hashlib.sha256(raw).hexdigest(),
        reference_frame=plan['coordinate_frame'], provenance=plan['provenance'],
        native_objects_absent=sorted(keys), length_mm=length_mm,
        axis_endpoints_mm=points, station_inputs=stations,
    )


def restore_alignment(model, audit, plan, report, gid):
    matches = {r['source_key']: r for r in audit['matches']}
    axis_record = plan['axis']
    axis_key = axis_record['source_key']
    axis_match = matches[axis_key]
    station_matches = [matches[s['source_key']] for s in plan['stations']]
    if not all(r.get('created') for r in [axis_match, *station_matches]):
        raise ValueError('补充方案只允许构造缺失对象。')
    axis = model.by_id(axis_match['ifc_id'])
    axis.Name = axis.ObjectType or axis.Name
    projects = model.by_type('IfcProject')
    contexts = [c for c in model.by_type('IfcGeometricRepresentationContext', include_subtypes=False)
                if c.ContextType == 'Model' and c.CoordinateSpaceDimension == 3]
    if len(projects) != 1 or len(contexts) != 1:
        raise ValueError('轴线构造需要唯一项目与三维 Model 上下文。')
    project, context = projects[0], contexts[0]
    if not any(getattr(u, 'UnitType', None) == 'LENGTHUNIT' for u in project.UnitsInContext.Units):
        raise ValueError('IFC 项目缺少长度单位。')
    mm_per_unit = ifcopenshell.util.unit.calculate_unit_scale(model) * 1000

    def point(coords_mm):
        return model.create_entity('IfcCartesianPoint', tuple(float(x) / mm_per_unit for x in coords_mm))

    start, end = axis_record['points_mm']
    axis.ObjectPlacement = model.create_entity(
        'IfcLocalPlacement',
        RelativePlacement=model.create_entity('IfcAxis2Placement3D', Location=point((0, 0, 0))),
    )
    curve = model.create_entity('IfcPolyline', Points=[point(start), point(end)])
    shape = model.create_entity(
        'IfcShapeRepresentation', ContextOfItems=context,
        RepresentationIdentifier='Axis', RepresentationType='Curve3D', Items=[curve],
    )
    axis.Representation = model.create_entity('IfcProductDefinitionShape', Representations=[shape])
    parent = model.create_entity(
        'IfcRelAggregates', GlobalId=gid(axis_key + '|geometry-recovery|project'),
        RelatingObject=project, RelatedObjects=[axis],
    )

    referents = []
    meter = explicit_unit(model, 'm')
    length = math.dist(start, end)
    for station, match in zip(plan['stations'], station_matches):
        referent = model.by_id(match['ifc_id'])
        referent.Name = referent.ObjectType or referent.Name
        distance = station['distance_along_mm']
        location = model.create_entity(
            'IfcPointByDistanceExpression',
            DistanceAlong=model.create_entity('IfcLengthMeasure', float(distance) / mm_per_unit),
            BasisCurve=curve,
        )
        coords_mm = [a + (b - a) * distance / length for a, b in zip(start, end)]
        referent.ObjectPlacement = model.create_entity(
            'IfcLinearPlacement', PlacementRelTo=axis.ObjectPlacement,
            RelativePlacement=model.create_entity('IfcAxis2PlacementLinear', Location=location),
            CartesianPosition=model.create_entity('IfcAxis2Placement3D', Location=point(coords_mm)),
        )
        value = model.create_entity(
            'IfcPropertySingleValue', Name='Station', Unit=meter,
            NominalValue=model.create_entity('IfcLengthMeasure', float(station['station_m'])),
        )
        attach_properties(model, referent, station['source_key'], 'Pset_Stationing', [value], gid)
        referents.append(referent)
    nested = model.create_entity(
        'IfcRelNests', GlobalId=gid(axis_key + '|geometry-recovery|stations'),
        RelatingObject=axis, RelatedObjects=referents,
    )
    report['alignment_geometry_recovery'].update(
        axis_ifc_id=axis.id(), basis_curve_id=curve.id(), project_relation_id=parent.id(),
        station_ifc_ids=[obj.id() for obj in referents], nesting_relation_id=nested.id(),
        ifc_model_mm_per_length_unit=mm_per_unit,
    )


def verify_alignment(model, plan, report):
    info = report['alignment_geometry_recovery']
    axis = model.by_id(info['axis_ifc_id'])
    curve = model.by_id(info['basis_curve_id'])
    relation = model.by_id(info['nesting_relation_id'])
    parent = model.by_id(info['project_relation_id'])
    if (not axis.is_a('IfcAlignment') or not relation.is_a('IfcRelNests') or
            relation.RelatingObject != axis or [r.id() for r in relation.RelatedObjects] != info['station_ifc_ids'] or
            not parent.is_a('IfcRelAggregates') or not parent.RelatingObject.is_a('IfcProject') or
            list(parent.RelatedObjects) != [axis]):
        raise ValueError('补充轴线或桩号归属重读不一致。')
    shape, = axis.Representation.Representations
    if (shape.RepresentationIdentifier, shape.RepresentationType, list(shape.Items)) != ('Axis', 'Curve3D', [curve]):
        raise ValueError('补充轴线曲线未正确挂接。')
    mm_per_unit = info['ifc_model_mm_per_length_unit']
    points = [tuple(v * mm_per_unit for v in p.Coordinates) for p in curve.Points]
    if len(points) != 2 or any(math.dist(a, b) > 1e-6 for a, b in zip(points, plan['axis']['points_mm'])):
        raise ValueError('补充轴线端点重读不一致。')
    length = math.dist(*points)
    for station, referent in zip(plan['stations'], relation.RelatedObjects):
        placement = referent.ObjectPlacement
        location = placement.RelativePlacement.Location
        along_mm = location.DistanceAlong.wrappedValue * mm_per_unit
        coordinates_mm = [v * mm_per_unit for v in placement.CartesianPosition.Location.Coordinates]
        expected = [a + (b - a) * along_mm / length for a, b in zip(*points)]
        if (not referent.is_a('IfcReferent') or referent.PredefinedType != 'STATION' or
                not placement.is_a('IfcLinearPlacement') or placement.PlacementRelTo != axis.ObjectPlacement or
                location.BasisCurve != curve or abs(along_mm - station['distance_along_mm']) > 1e-6 or
                math.dist(coordinates_mm, expected) > 1e-6):
            raise ValueError('补充桩号点定位重读不一致。')
        sets = [r.RelatingPropertyDefinition for r in referent.IsDefinedBy
                if r.is_a('IfcRelDefinesByProperties') and r.RelatingPropertyDefinition.Name == 'Pset_Stationing']
        if len(sets) != 1:
            raise ValueError('补充桩号点缺少唯一 Pset_Stationing。')
        value, = sets[0].HasProperties
        if (value.Name != 'Station' or not value.NominalValue.is_a('IfcLengthMeasure') or
                value.Unit.Name != 'METRE' or value.Unit.Prefix is not None or
                not math.isclose(value.NominalValue.wrappedValue, station['station_m'], abs_tol=1e-9)):
            raise ValueError('补充桩号值或单位重读不一致。')
    report['roundtrip']['alignment_geometry_recovery'] = dict(
        length_m=length / 1000, station_count=len(plan['stations']), passed=True,
    )
