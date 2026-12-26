"""本机任务队列。复制原始字节后再执行校验，临时输入和输出与工作区文件完全隔离。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from ..linking.rules import ID
from ..containers import DEFAULT
from tempfile import TemporaryDirectory
from threading import Lock
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
import uuid
from fastapi import HTTPException
from fastapi.responses import FileResponse
from .configuration import ROLES, describe, output_name, schema_of, validate

WORKER = Path(__file__).with_name('worker.py').resolve()
STAGES = {
    'Reading source': 'Checking embedded mapping and export files',
    'Loading IFC4X4': 'Loading the IFC4X4 schema',
    'Rebuilding the EXPRESS': 'Rebuilding the IFC4X4 graph',
    'Restoring attributes': 'Restoring properties, geometry and relationships',
    'Validating target': 'Validating IFC4X4 and EXPRESS rules',
    'Writing and verifying': 'Verifying the saved IFC and original resources',
}
ACTIVE = ('queued','running')


def write_json(path, value):
    temp = path.with_suffix('.writing')
    temp.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2,default=str),encoding='utf8')
    temp.replace(path)


def read(path):
    return json.loads(path.read_text('utf8'))


def message(raw):
    # 英文界面提供操作建议，原始转换器诊断在完整报告中保留。
    for pattern, explanation in [
        ('没有 IFC44Semantic', 'No embedded IFC44Semantic mapping. Map the objects in Revit and export the mapped property sets.'),
        ('SourceKey 未导出','Mapped objects are missing. Check the export view, Geometry and Recovery files.'),
        ('内嵌映射不一致','The expected manifest differs from the embedded mapping. Select files from the same export.'),
        ('几何快照','Select the matching Geometry or Recovery JSON for the captured lines and points.'),
        ('目标模式校验','IFC4X4 validation failed. Inspect the issues in the report.'),
        ('No module named','A converter dependency is missing. Install requirements.txt with the same Python interpreter.'),
        ('source_sha256 differs','The source IFC differs from the SHA-256 in the project settings. Check the file revision.'),
    ]:
        if pattern in raw:
            return explanation
    return ('The conversion engine stopped. Open the report for the original diagnostic.'
            if re.search('[\u3400-\u9fff]',raw) else raw[:500])


def register(app, store, locate, save):
    jobs = store/'.conversions'
    jobs.mkdir(exist_ok=True)
    pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix='hy-tunnel-ifc')
    lock = Lock()
    # 重启时仅标记未完成的任务，不把临时输出当作成功结果。
    for state in jobs.glob('*/status.json'):
        status = read(state)
        if status['status'] in ACTIVE:
            status.update(status='failed', error='The local server stopped. Run the task again.',stage='Interrupted')
            write_json(state.parent/'report.json',dict(error=status['error'],output_written=False))
            write_json(state,status)

    def lookup(key):
        if not re.fullmatch(r'[a-f0-9]{32}',key) or not (jobs/key/'status.json').is_file():
            raise HTTPException(404,'Conversion not found.')
        return jobs/key

    def process(job, status, staging, config, labels):
        folder = Path(staging.name)
        out = folder/config['output_ifc']
        diagnostic = out.with_suffix('.conversion_report.json')
        report = {}
        def update(**values):
            status.update(**values)
            with lock:
                write_json(job/'status.json',status)
        try:
            update(status='running',stage='Opening the IFC engine')
            write_json(folder/'task.json',config)
            # 子进程的工作目录、脚本和输入文件名由服务指定。按实际阶段回报进展。
            tail = []
            with subprocess.Popen([sys.executable,'-I','-X','utf8','-u',str(WORKER),status['action']],
                                  cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                  encoding='utf-8',errors='replace') as proc:
                for line in proc.stdout:
                    tail = (tail+[line.strip()])[-8:]
                    for prefix,stage in STAGES.items():
                        if line.startswith(prefix):
                            update(stage=stage)
                code = proc.wait()
            if diagnostic.exists():
                report = read(diagnostic)
            if code or not report:
                raise ValueError(report.get('error') or ' '.join(tail)[-1600:] or 'The IFC engine exited unexpectedly.')
            if status['action']=='convert':
                if (not report.get('output_written') or report.get('validation',{}).get('issue_count')!=0
                        or not report.get('original_resource_graph',{}).get('reread_identical')):
                    raise ValueError('The engine did not confirm a valid IFC4X4 output.')
                update(stage='Building the model preview')
                content = out.read_bytes()
                if hashlib.sha256(content).hexdigest()!=report['output_sha256']:
                    raise ValueError('The output checksum changed before import.')
                file = save(uuid.uuid4().hex,out.name,content,conversion=job.name)
                app.state.registry.add(status["container_id"],file["id"],source=status["source_id"])
                status['file'] = file
            elif not report.get('check_only'):
                raise ValueError('The source check did not finish.')
            final = 'succeeded'
        except Exception as exc:
            final = 'failed'
            report.setdefault('error',str(exc))
            report.setdefault('output_written',False)
            status['error'] = message(str(exc))
        finally:
            staging.cleanup()
        report['hy_tunnel'] = dict(version='0.2.0',action=status['action'],files=labels,output_name=out.name,status=final)
        write_json(job/'report.json',report)
        summary = {k:report.get(k) for k in ('source_schema','source_check','target_counts','identity_check','prepared_files')}
        if summary.get('source_check'):
            summary['source_check'] = {k:v for k,v in summary['source_check'].items() if k!='errors'}
        summary['provisional_axes'] = (report.get('structural_geometry') or {}).get('provisional_axes',0)
        summary['issues'] = report.get('validation',{}).get('issue_count')
        summary['warnings'] = len(report.get('warnings',[]))
        update(status=final,summary=summary,stage='Finished' if final=='succeeded' else 'Stopped')

    @app.post('/api/conversions',status_code=202)
    def start(payload:dict,container_id: ID=DEFAULT):
        if set(payload)-{'action','inputs','output_ifc','settings'}:
            raise HTTPException(422,'Unknown request field.')
        action = payload.get('action')
        inputs = payload.get('inputs')
        if (action not in ('check','convert') or not isinstance(inputs,dict) or not inputs.get('input_ifc')
                or set(inputs)-{'input_ifc',*ROLES}):
            raise HTTPException(422,'Choose an IFC4.3 source and recognized input roles.')
        staging = TemporaryDirectory(prefix='hy-tunnel-')
        folder = Path(staging.name)
        try:
            config = validate(payload.get('settings',{}))
            output = output_name(payload.get('output_ifc'))
            (folder/'output').mkdir()
            config['output_ifc'] = 'output/'+output
            labels = {}
            used = set()
            for role,key in inputs.items():
                if not isinstance(key,str) or key in used:
                    raise ValueError('Each file needs a separate workspace ID.')
                used.add(key)
                loc = locate(key)
                meta = describe(loc)
                if role=='input_ifc':
                    if meta['format']!='IFC' or not schema_of(loc/'original').startswith('IFC4X3'):
                        raise ValueError('Select an IFC4.3 source model.')
                    if meta['name'].casefold()==output.casefold():
                        raise ValueError('Choose a different output file name.')
                    config[role] = 'source.ifc'
                else:
                    if meta['format']!='JSON' or meta.get('role') not in (None,role):
                        raise ValueError('Incorrect JSON file for '+role+'.')
                    config[role] = role+'.json'
                labels[role] = meta['name']
                shutil.copyfile(loc/'original',folder/config[role])
            if 'alignment_geometry_json' in inputs and ('geometry_json' in inputs or 'recovery_json' in inputs):
                raise ValueError('Choose either legacy alignment recovery or the general Geometry / Recovery inputs.')
            job = jobs/uuid.uuid4().hex
            job.mkdir()
            status = dict(id=job.name,action=action,status='queued',stage='Waiting for the IFC engine',
                          source=labels['input_ifc'],source_id=inputs['input_ifc'],container_id=container_id,output=output,created=datetime.datetime.now(datetime.timezone.utc).isoformat())
            write_json(job/'status.json',status)
            response = status.copy()
            pool.submit(process,job,status,staging,config,labels)
            return response
        except Exception as exc:
            staging.cleanup()
            if isinstance(exc,(ValueError,OverflowError)):
                raise HTTPException(422,str(exc)) from exc
            raise

    @app.get('/api/conversions/{key}')
    def status(key:str):
        with lock:
            return read(lookup(key)/'status.json')

    @app.get('/api/conversions/{key}/report')
    def report(key:str):
        loc = lookup(key)
        if not (loc/'report.json').is_file():
            raise HTTPException(409,'The report is not ready yet.')
        info = read(loc/'status.json')
        suffix = '.source_check.json' if info['action']=='check' else '.conversion_report.json'
        return FileResponse(loc/'report.json',media_type='application/json',filename=Path(info['output']).stem+suffix)
