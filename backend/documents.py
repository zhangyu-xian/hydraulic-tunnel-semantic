"""文件处理器只生成预览，输入文件始终按原始字节保留。"""
from pathlib import Path
import csv
import io
import json
import zipfile
from openpyxl import load_workbook
from .ifc.preview import preview
from .conversion.configuration import classify, schema_of

MAX_CELLS=1_000_000
MAX_ROWS=100_000
MAX_COLUMNS=512

def grid(name,rows,budget):
    out=[]
    width=0
    for row in rows:
        vals=['' if x is None else str(x) for x in row]
        budget[0]-=len(vals)
        if len(vals)>MAX_COLUMNS or budget[0]<0 or len(out)>MAX_ROWS:
            raise ValueError('Table limit: 512 columns, 100,000 data rows per sheet and 1M cells per file.')
        budget[1]-=sum(map(len,vals))
        if budget[1]<0:
            raise ValueError('Too much expanded text for a table preview.')
        if any(vals) or out:
            out.append(vals)
            width=max(width,len(vals))
    header=out.pop(0) if out else []
    columns=[header[i] if i<len(header) and header[i] else f'Column {i+1}' for i in range(width)]
    return dict(name=name,columns=columns,rows=out)

def spreadsheet(raw,folder):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if len(z.infolist())>5000 or sum(i.file_size for i in z.infolist())>150*1024**2:
            raise ValueError('Workbook expands beyond the preview limit.')
    # 禁止执行公式、宏或访问外部链接，公式以原文展示，保留前导零文本。
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=False,keep_links=False)
    budget=[MAX_CELLS,40_000_000]
    try:
        if not 1<=len(book.worksheets)<=100:
            raise ValueError('Expected 1 to 100 worksheets.')
        sheets=[]
        for ws in book.worksheets:
            if (ws.max_column or 0)>MAX_COLUMNS or (ws.max_row or 0)>MAX_ROWS+1:
                raise ValueError('Worksheet used range exceeds the preview limit.')
            sheets.append(grid(ws.title,ws.values,budget))
        return dict(kind='table',sheets=sheets)
    finally:
        book.close()

def separated(raw,folder):
    for enc in (['utf-16'] if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else ['utf-8-sig','gb18030']):
        try:
            s=raw.decode(enc)
            break
        except UnicodeError:
            continue
    else:
        raise ValueError("Please save this text file in UTF-8.")
    if '\x00' in s:
        raise ValueError("Expected a delimited text file.")
    try:
        dialect=csv.Sniffer().sniff(s[:8192],delimiters=',;\t|')
    except csv.Error:
        dialect=csv.excel
    return dict(kind='table',sheets=[grid('Data',csv.reader(io.StringIO(s,newline=''),dialect),[MAX_CELLS,40_000_000])])

def document(raw,folder):
    if len(raw)>12*1024**2:
        raise ValueError("JSON preview supports files up to 12 MiB.")
    def reject(v):
        raise ValueError('Non-finite number in JSON.')
    data=json.loads(raw,parse_constant=reject)
    return dict(kind='json',role=classify(data),text=json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2))

from .rdf import index as rdf_index
from functools import partial

# 新格式只需注册解析器，约定返回 kind 及相应公开字段。
from .mesh.deck import preview as mesh_preview
READERS={'.inp':mesh_preview,'.ifc':preview,'.csv':separated,'.tsv':separated,'.xlsx':spreadsheet,'.json':document}

READERS.update({ext:partial(rdf_index.build,ext=ext) for ext in rdf_index.FORMATS})

def import_document(name,raw,folder,conversion=None,rdf_meta=None):
    ext=Path(name).suffix.lower()
    if ext not in READERS:
        raise ValueError("Choose IFC, INP, CSV, TSV, XLSX, JSON, RDF, TTL, OWL, NT, NQ or TriG.")
    if not raw:
        raise ValueError("The file is empty.")
    (folder/'original').write_bytes(raw)
    try:
        result=READERS[ext](raw,folder)
    except Exception as exc:
        # 缺少可预览几何时保留已解析的 IFC 文件，用于语义链接或转换。
        # 已通过目标校验的 IFC 也允许仅下载，预览器支持范围独立于转换引擎。
        if not conversion and not (ext=='.ifc' and isinstance(exc,ValueError)
                and str(exc).startswith('No renderable IFC geometry')):
            raise
        (folder/'positions.bin').unlink(missing_ok=True)
        result=dict(kind='unrendered',schema=schema_of(folder/'original'))
    meta=dict(name=name,format=ext[1:].upper(),size=len(raw),kind=result['kind'])
    if result['kind']=='mesh':
        meta.update(node_count=len(result['nodes']),element_count=len(result['cells']),set_count=len(result['sets']))
    if result['kind']=='rdf':
        meta.update(result)
        meta.update(rdf_meta or {})
    if ext=='.json':
        meta['role']=result.pop('role')
    if ext=='.ifc':
        meta['schema']=result['schema']
    if conversion:
        meta['conversion']=conversion
    for k,v in [('preview',result),('meta',meta)]:
        (folder/(k+'.json')).write_text(json.dumps(v,ensure_ascii=False,allow_nan=False,
                                            separators=(',',':')),encoding='utf-8')
    return meta
