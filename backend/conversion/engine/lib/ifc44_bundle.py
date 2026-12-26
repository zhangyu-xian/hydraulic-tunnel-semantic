# -*- coding: utf-8 -*-
"""Pinned runtime catalogs; no EXPRESS parsing inside Revit. Python 2.7/3."""
from __future__ import unicode_literals
import hashlib
import io
import json
import os
from ifc44_schema import ExpressCatalog
from ifc44_psets import PsetCatalog
from ifc44_native_registry import SharedParameterCatalog


def file_hash(path):
    with open(path, 'rb') as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def load_schema(lib):
    path = os.path.join(lib, 'schema', 'IFC44_entities.json')
    schema = ExpressCatalog.from_catalog_file(path)
    if schema.schema_name.upper() != 'IFC4X4':
        raise ValueError('实体目录不是 IFC4X4。')
    if schema.metadata['exp_sha256'] != file_hash(os.path.join(lib, 'schema', 'IFC4X4.exp')):
        raise ValueError('EXPRESS 与实体目录不一致，请用 build_v4_catalogs.py 重新生成。')
    schema.catalog_sha256 = file_hash(path)
    return schema


def load_catalog(lib):
    schema = load_schema(lib)
    catalog = PsetCatalog.from_file(os.path.join(lib, 'schema', 'IFC44_psets.json'), schema)
    if catalog.metadata['exp_sha256'] != schema.metadata['exp_sha256']:
        raise ValueError('实体和属性集目录的 EXPRESS 版本不一致。')
    if catalog.metadata['psd_sha256'] != schema.metadata['psd_sha256']:
        raise ValueError('实体目录与属性集目录的 PSD 版本不一致。')
    archive = os.path.join(lib, 'schema', 'IFC4x4-psd.zip')
    if file_hash(archive) != catalog.metadata['psd_sha256']:
        raise ValueError('PSD 与属性集目录不一致。')
    path = os.path.join(lib, 'shared', 'IFC44_parameter_catalog.json')
    with io.open(os.path.join(lib, 'IFC44_units.json'), 'r', encoding='utf-8') as stream:
        units = json.load(stream)
    registry = SharedParameterCatalog.from_file(path, units)
    if registry.psd_sha256 != catalog.metadata['psd_sha256']:
        raise ValueError('新共享参数目录与 PSD 不是同一版本。')
    for scope, filename in [('Instance', 'IFC_Shared_Parameters_IFC44_Extended_Instance.txt'),
                            ('Type', 'IFC_Shared_Parameters_IFC44_Extended_Type.txt')]:
        expected = schema.metadata['shared_files'][scope]
        if file_hash(os.path.join(lib, 'shared', filename)) != expected:
            raise ValueError('共享参数 TXT 已变化，请重新生成目录：' + scope)
    if registry.sha256 != schema.metadata['parameter_catalog_sha256']:
        raise ValueError('共享参数目录已变化，请重新生成实体目录以固定版本。')
    catalog.parameter_registry = registry
    return catalog
