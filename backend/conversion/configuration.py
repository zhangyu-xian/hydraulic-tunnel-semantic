"""项目配置仅传递工作区 ID。配置中的路径和用户文件名都不能参与服务器上的输入寻址。"""
from pathlib import Path
import json
import math
import re

ROLES = ('expected_json', 'geometry_json', 'audit_json', 'recovery_json',
         'readiness_json', 'alignment_geometry_json')
FIELDS = {
    'curve_transform_mm': list, 'source_global_ids': dict, 'extra_mappings': dict,
    'excavation_host_global_ids': dict, 'relationships': list, 'structural_axis': dict,
    'source_sha256': str, 'geometry_sha256': str, 'create_context': bool,
    'tunnel_id': str, 'tunnel_name': str, 'tunnel_predefined': str, 'part_id': str,
    'part_name': str, 'part_predefined': str, 'part_usage': str,
    'run_express_rules': bool, 'fail_on_validation_errors': bool, 'preserve_source_scalars': bool,
}
LOCKED = ('run_express_rules', 'fail_on_validation_errors', 'preserve_source_scalars')


def classify(data):
    if not isinstance(data, dict):
        return None
    if data.get('mode') in ('rules','explicit') and 'linkset' in data:
        return 'linkset_'+data['mode']
    if 'input_ifc' in data and 'output_ifc' in data:
        return 'project'
    if 'elements' in data and ('format_version' in data or 'schema' in data):
        return 'expected_json'
    if 'ifc_sha256' in data and 'matches' in data:
        return 'audit_json'
    if 'source_ifc_sha256' in data:
        if 'axis' in data and 'stations' in data:
            return 'alignment_geometry_json'
        if 'geometry_sha256' in data:
            return 'recovery_json'
    if 'coordinate_frame' in data and ('objects' in data or 'axes' in data):
        return 'geometry_json'
    if isinstance(data.get('objects'),list) and data['objects']:
        row = data['objects'][0]
        if isinstance(row, dict) and 'requirements' in row:
            return 'readiness_json'


def schema_of(path):
    with path.open('rb') as stream:
        match = re.search(rb"FILE_SCHEMA\s*\(\s*\(\s*'([\w.]+)'",stream.read(65536),re.I)
    return match[1].decode('ascii').upper() if match else ''


def describe(folder):
    meta = json.loads((folder/'meta.json').read_text('utf8'))
    # 0.1.x 的历史文件没有 schema / role，读取原文件补足，无需重新导入。
    if meta['format'] == 'IFC' and 'schema' not in meta:
        meta['schema'] = schema_of(folder/'original')
    if meta['format'] == 'JSON' and 'role' not in meta:
        meta['role'] = classify(json.loads((folder/'original').read_bytes()))
    return meta


def output_name(name):
    if (not isinstance(name,str) or len(name)>120 or name!=name.strip()
            or not re.fullmatch(r'[^.<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]*\.ifc',name,re.I)
            or re.match(r'^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])\s*\.',name,re.I)):
        raise ValueError('Enter a valid .ifc file name without a folder (up to 120 characters).')
    return name


def validate(settings):
    if not isinstance(settings,dict):
        raise ValueError('Project settings must be an object.')
    for key,val in settings.items():
        if key not in FIELDS:
            raise ValueError('Unsupported configuration field: '+key)
        if val is None and key in ('source_sha256','geometry_sha256','structural_axis','curve_transform_mm',
                                    'extra_mappings','source_global_ids','excavation_host_global_ids','relationships'):
            continue
        if not isinstance(val,FIELDS[key]):
            raise ValueError('Invalid value for '+key)
        if key in LOCKED and val is not True:
            raise ValueError('Strict validation and source attribute preservation must stay enabled.')
        if key.endswith('_sha256') and not re.fullmatch('[0-9a-f]{64}',val):
            raise ValueError('Use a SHA-256 hex digest or null for '+key)
    axis = settings.get('structural_axis') or {}
    mode = axis.get('mode','require')
    if mode not in ('require','confirmed','reference_only') or set(axis)-{'mode','direction','by_global_id','by_source_key'}:
        raise ValueError('Invalid structural_axis policy.')
    def vector(v,n):
        return isinstance(v,list) and len(v)==n and all(type(x) in (int,float) and math.isfinite(x) for x in v)
    if mode=='require' and 'direction' in axis:
        raise ValueError('Remove the common direction when individual axes are required.')
    if mode!='require' and (not vector(axis.get('direction'),3) or not any(axis['direction'])):
        raise ValueError('Enter a non-zero direction [X, Y, Z].')
    for key in ('by_global_id','by_source_key'):
        if key in axis and (not isinstance(axis[key],dict) or
                            any(not vector(v,3) or not any(v) for v in axis[key].values())):
            raise ValueError('Invalid axis override in '+key)
    matrix = settings.get('curve_transform_mm')
    if matrix is not None and (len(matrix)!=4 or not all(vector(row,4) for row in matrix)):
        raise ValueError('Supply a 4 × 4 coordinate transform in mm or leave it unset.')
    for rel in settings.get('relationships') or []:
        if (not isinstance(rel,dict) or not str(rel.get('entity','')).startswith('IfcRel')
                or not isinstance(rel.get('attributes'),dict)):
            raise ValueError('Each relationship needs an IfcRel… entity and an attributes object.')
    return dict(settings,**{k:True for k in LOCKED})
