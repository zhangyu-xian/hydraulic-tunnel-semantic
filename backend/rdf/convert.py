"""IFC4X4 专用转换。复用 IFCtoRDF 的 ifcOWL 映射和编译器，不依赖 IFC 预览几何。"""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
import io

from ..ifc.step import parse

ENGINE=Path(__file__).resolve().parent/'engine'
JAR=ENGINE/'IFCtoRDF-0.4-IFC4X4.jar'
BUILD_MANIFEST=ENGINE/'IFCtoRDF-0.4-IFC4X4.build.json'
SCHEMA=ENGINE/'schema'
FILES={
    'IFC4X4.owl':'2aa3cc030ded25a3e7b87882dbc19b499a23e30f87afaa0331c8c8b8119ab6b7',
    'express.ttl':'338d7ff34f4f35cb6317f55a3fc6ca96832ae8c3f9b33c71998a7d4b800236ab',
    'list.ttl':'8e46ea0dec9378637aaf97b52966e46fd3e159e67026d950078b796405c7b389',
    'IFC4X4.exp':'b28a4dfc2c43658a515ea895cacc462f59b584fd5cc4abfb692081eed4f10621',
    'ifc44.tsv':'4693f9cdc5c31d26fba46ac77a8b6d2f3453e24c03980afa6952b5ecbbc5d6d1',
}
UPSTREAM_JAR_SHA='f8baefba6cbd258ce4315db3f574e39bbff93c13438c3881af71ae66a19bed87'
IFC='https://example.org/ifcowl/IFC4X4#'
JAVA_HELP='Install a 64-bit Java 17 or 21 runtime and set JAVA_HOME or PATH. Then restart Hy_tunnel.'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify():
    # 同时检查转换器、ifcOWL 模式资源和本地构建清单，避免使用不匹配的版本。
    used=ENGINE.parents[1]/'conversion'/'engine'/'lib'/'schema'/'IFC4X4.exp'
    if digest(used.read_bytes())!=FILES['IFC4X4.exp']:
        raise ValueError('IFC4X4 EXPRESS schema checksum mismatch.')
    for name,sha in FILES.items():
        path=SCHEMA/name
        if not path.is_file() or digest(path.read_bytes())!=sha:
            raise ValueError('Unexpected or missing ifcOWL resource: '+name)
    if not JAR.is_file() or not BUILD_MANIFEST.is_file():
        raise ValueError('The IFC-to-RDF engine is not built. Run build_catalog.py and build_jar.py in backend/rdf/engine.')
    try:
        manifest=json.loads(BUILD_MANIFEST.read_text('utf8'))
    except (OSError,ValueError) as exc:
        raise ValueError('The IFC-to-RDF build manifest is missing or invalid. Rebuild the engine.') from exc
    if manifest.get('upstream_sha256')!=UPSTREAM_JAR_SHA or manifest.get('jar_sha256')!=digest(JAR.read_bytes()):
        raise ValueError('The IFC-to-RDF JAR does not match its local build manifest. Rebuild the engine.')
    for rel,sha in manifest.get('source_sha256',{}).items():
        source=ENGINE/rel
        if not source.is_file() or digest(source.read_bytes())!=sha:
            raise ValueError('The IFC-to-RDF Java source changed after the JAR was built. Rebuild the engine.')


def runtime():
    home=os.environ.get('JAVA_HOME','').strip('"')
    java=Path(home)/'bin'/('java.exe' if os.name=='nt' else 'java')
    binary=str(java.resolve()) if home and java.is_file() else shutil.which('java')
    if not binary:
        raise ValueError(JAVA_HELP)
    return binary


def schema_bundle():
    verify()
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name in FILES:
            z.write(SCHEMA/name,name)
    return data.getvalue()


def convert(raw):
    if not re.search(rb"FILE_SCHEMA\s*\(\s*\(\s*'IFC4X4'\s*\)\s*\)",raw[:65536],re.I):
        raise ValueError('Only IFC4X4 is accepted. Convert IFC4.3 with IFC Conversion first.')
    verify()
    java=runtime()
    sha=digest(raw)
    # 逐实例检查类型和 STEP 编号，空白节点与独立 STEP 记录分开统计。
    schema,records=parse(raw)
    if schema!='IFC4X4':
        raise ValueError('Input must declare IFC4X4.')
    expected={i:v.kind for i,v in records.items()}
    del records
    with tempfile.TemporaryDirectory(prefix='hy-tunnel-rdf-') as work:
        path=Path(work)
        (path/'model.ifc').write_bytes(raw)
        try:
            proc=subprocess.run([java,'-Xmx2g','-Dfile.encoding=UTF-8','-jar',str(JAR),'model.ifc','model.ttl'],
                                cwd=work,capture_output=True,timeout=300,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except subprocess.TimeoutExpired as e:
            raise ValueError('ifcOWL conversion timed out. Try a smaller IFC file.') from e
        except OSError as e:
            raise ValueError(JAVA_HELP) from e
        output=path/'model.ttl'
        log=(proc.stdout+b'\n'+proc.stderr).decode('utf8','replace')
        if proc.returncode or not output.exists():
            lines=[line.strip() for line in log.splitlines() if 'Exception' in line or 'Error' in line or '#' in line]
            raise ValueError('IFC4X4 conversion failed. '+(' '.join(lines)[:600] or JAVA_HELP))
        if output.stat().st_size>256*1024**2:
            raise ValueError('The generated Turtle exceeds the 256 MiB graph limit.')
        ttl=output.read_bytes()
    base='urn:ifc:sha256:'+sha+':'
    if not ttl.startswith(('@prefix ifc: <'+IFC+'> .').encode()) or ('@prefix inst: <'+base+'> .').encode() not in ttl[:512]:
        raise ValueError('Unexpected instance namespace or IFC ontology.')
    seen=0
    for row in re.finditer(rb'^inst:(\w+)_(\d+) a ifc:(\w+) \.$',ttl,re.M):
        number=int(row[2])
        if row[1]!=row[3] or expected.pop(number,None)!=row[3].decode().upper():
            raise ValueError('IFC instance verification failed at #'+str(number))
        seen+=1
    if expected or not seen:
        raise ValueError('The Turtle output does not contain every STEP instance.')
    return ttl,dict(sha256=sha,base=base,ontology=IFC[:-1],schema=schema,instances=seen,
                    engine=JAR.name,express_sha256=FILES['IFC4X4.exp'],owl_sha256=FILES['IFC4X4.owl'])
