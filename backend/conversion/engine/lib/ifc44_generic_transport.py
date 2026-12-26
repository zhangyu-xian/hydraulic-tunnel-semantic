# -*- coding: utf-8 -*-
"""Versioned, chunked project envelope. No Revit/IfcOpenShell dependency."""
from __future__ import unicode_literals
import base64, hashlib, zlib
from ifc44_psets import dumps
PSET='HT44_GenericMapping'
PREFIX='IFC44_Generic_'
CHUNK_SIZE=24000
MAX_CHUNKS=1024
MAX_BYTES=32*1024*1024

def envelope(baseline):
    return dict(protocol='IFC44Generic/1',schema=baseline['schema'],psd_sha256=baseline['psd_sha256'],
                elements=baseline['elements'],coordinates=baseline['coordinates'],
                entity_catalog_sha256=baseline['entity_catalog_sha256'])

def pack(baseline):
    raw=dumps(envelope(baseline)).encode('utf8')
    if len(raw)>MAX_BYTES: raise ValueError('通用映射记录超过本工具容量，未截断。')
    encoded='IFC44Z1:'+base64.b64encode(zlib.compress(raw,9)).decode('ascii')
    parts=[encoded[i:i+CHUNK_SIZE] for i in range(0,len(encoded),CHUNK_SIZE)]
    if len(parts)>MAX_CHUNKS: raise ValueError('通用映射分块超过上限。')
    result=dict(Version='1',Count=str(len(parts)),SHA256=hashlib.sha256(raw).hexdigest())
    result.update(('Chunk%04d'%i,p) for i,p in enumerate(parts))
    return result

def unpack(properties):
    if str(properties.get('Version'))!='1': raise ValueError('通用映射协议版本不支持。')
    count=int(properties['Count'])
    if count<1 or count>MAX_CHUNKS: raise ValueError('通用映射分块数量不合法。')
    value=''.join(properties['Chunk%04d'%i] for i in range(count))
    if not value.startswith('IFC44Z1:'): raise ValueError('通用映射标记缺失。')
    encoded=value[8:]
    compressed=base64.b64decode(encoded.encode('ascii'))
    if base64.b64encode(compressed).decode('ascii')!=encoded: raise ValueError('通用映射编码损坏。')
    dec=zlib.decompressobj();raw=dec.decompress(compressed,MAX_BYTES+1)
    if len(raw)>MAX_BYTES or dec.unconsumed_tail or dec.unused_data or not getattr(dec, "eof", True): raise ValueError('通用映射压缩数据损坏或超过容量。')
    if zlib.decompress(compressed) != raw: raise ValueError('不完整的压缩数据。')
    if hashlib.sha256(raw).hexdigest()!=properties['SHA256']: raise ValueError('通用映射内容哈希不一致。')
    import json
    result=json.loads(raw.decode('utf8'))
    if result.get('protocol')!='IFC44Generic/1': raise ValueError('通用映射内容协议不支持。')
    return result

def export_lines(baseline):
    result=['PropertySet:\t'+PSET+'\tI\tIfcProject,IfcBuilding,IfcSite']
    for name in sorted(pack(baseline)):result.append(name+'\tText\t'+PREFIX+name)
    return result

def from_step_objects(objects):
    found=[]
    for groups in objects.values():
        if PSET in groups: found.append(unpack(dict((k,v[0]) for k,v in groups[PSET].items())))
    if not found: raise ValueError('IFC 中缺少通用映射数据。请使用本次 Psets.txt，检查项目/场地/建筑属性是否导出。')
    if any(dumps(x)!=dumps(found[0]) for x in found[1:]): raise ValueError('IFC 中的通用映射副本冲突。')
    return found[0]
