// 表单、可移植项目配置、服务端任务使用不同的数据结构，避免把浏览器路径交给后端。
export const roles = {
  expected_json: 'Expected manifest', geometry_json: 'Geometry',
  audit_json: 'Audit IFC', recovery_json: 'Recovery',
  readiness_json: 'Readiness', alignment_geometry_json: 'Legacy alignment recovery',
}
export const isSource = file => file.format === 'IFC' && /^IFC4X3(?:_|$)/i.test(file.schema)
const basename = value => String(value).split(/[\\/]/).pop()
const pretty = value => JSON.stringify(value,null,2)
export const identity = [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
const equal = (a,b) => JSON.stringify(a) === JSON.stringify(b)
const standard = ['structural_axis','curve_transform_mm','relationships','excavation_host_global_ids']
const fixed = ['run_express_rules','fail_on_validation_errors','preserve_source_scalars']
const keys = ['input_ifc',...Object.keys(roles)]

export function fresh(file) {
  return {
    refs:file ? {input_ifc:file.id} : {}, missing:{}, project:'', output: file ? suggested(file) : '',
    axis:'require', direction:'', transform:'none', matrix:'', overrides:'{}', hosts:'{}',
    relations:'[]', extra:'{}', note:undefined,
  }
}
export const suggested = f => f.name.replace(/\.ifc$/i,'')+'_ifc44.ifc'

// 只按文件名唯一精确匹配，不猜测其他批次的 JSON 或文件名相近的 IFC。
export function resolve(draft,files) {
  const refs = {...draft.refs}, missing = {...draft.missing}
  for (const [key,name] of Object.entries(missing)) {
    const matches = files.filter(f => f.name===name && eligible(f,key))
    if (matches.length===1) {
      refs[key] = matches[0].id
      delete missing[key]
    }
  }
  return {...draft,refs,missing}
}
export function eligible(f,k) {
  return k==='input_ifc' ? isSource(f) : f.format==='JSON' && (!f.role || f.role===k)
}
export function loadProject(raw,files,name) {
  if (!raw || typeof raw.input_ifc!=='string' || typeof raw.output_ifc!=='string')
    throw Error('Select a project JSON with input_ifc and output_ifc.')
  const {mode='require',direction,...overrides} = raw.structural_axis || {}
  if (!['require','confirmed','reference_only'].includes(mode)) throw Error('Unknown structural axis mode.')
  if (direction != null && (!Array.isArray(direction) || mode==='require'))
    throw Error('Check the direction in structural_axis.')
  const extra = {...raw}
  for (const key of [...keys,...standard,'output_ifc','express','_注释',...fixed]) delete extra[key]
  if (fixed.some(k => k in raw && raw[k]!==true))
    throw Error('Load a project with validation and attribute preservation enabled.')
  const matrix = raw.curve_transform_mm
  const d = {...fresh(),project:name,output:basename(raw.output_ifc),axis:mode,
    direction:direction?.join(', ') || '',overrides:pretty(overrides),note:raw._注释,
    hosts:pretty(raw.excavation_host_global_ids ?? {}),relations:pretty(raw.relationships ?? []),
    transform:matrix==null?'none':equal(matrix,identity)?'identity':'custom',
    matrix:matrix==null?'':JSON.stringify(matrix),extra:pretty(extra)}
  for (const k of keys) if (raw[k]!=null) {
    if (typeof raw[k]!=='string'||!basename(raw[k])) throw Error('Invalid file name in '+k)
    d.missing[k]=basename(raw[k])
  }
  return resolve(d,files)
}
function parse(value,label,list=false) {
  let v
  try {v = JSON.parse(value)}
  catch {throw Error('Invalid JSON in '+label+'.')}
  if (!v || typeof v!=='object' || Array.isArray(v)!==list)
    throw Error('Use a JSON '+(list?'list':'object')+' in '+label+'.')
  return v
}
export function payload(d,files) {
  const settings = parse(d.extra,'other settings')
  for (const key of [...keys,...standard,'output_ifc','express','_注释',...fixed]) {
    if (key in settings) throw Error('Remove '+key+' from other settings. Use the dedicated field.')
  }
  const axis = parse(d.overrides,'axis overrides')
  if ('mode' in axis || 'direction' in axis) throw Error('Set the axis mode and direction in the dedicated fields.')
  axis.mode=d.axis
  if (d.axis!=='require') {
    const parts = d.direction.trim().split(/[,\s]+/)
    const vector = parts.map(Number)
    if (parts.length!==3 || parts.includes('') || !vector.every(Number.isFinite) || !vector.some(Boolean))
      throw Error('Enter three numbers for a non-zero common axis.')
    axis.direction=vector
  }
  const inputs = {...d.refs}
  if (Object.keys(d.missing).length) throw Error('Resolve the missing files or clear the unused inputs.')
  if (!inputs.input_ifc) throw Error('Choose a source model exported as IFC4.3.')
  for (const [key,id] of Object.entries(inputs)) {
    if (!files.some(f=>f.id===id && eligible(f,key))) throw Error('Choose an available file for '+(roles[key]||'Source model')+'.')
  }
  const output = d.output.trim()
  if (!/^[^<>:"/\\|?*]+\.ifc$/i.test(output)) throw Error('Enter an output file name ending in .ifc, without a folder.')
  if (output.toLowerCase()===files.find(f=>f.id===inputs.input_ifc).name.toLowerCase())
    throw Error('The output name must differ from the source.')
  return {inputs,output_ifc:output,settings:{...settings,
    structural_axis:axis,curve_transform_mm:d.transform==='none'?null:d.transform==='identity'?identity:parse(d.matrix,'transform',true),
    excavation_host_global_ids:parse(d.hosts,'excavation hosts'),relationships:parse(d.relations,'relationships',true)}}
}
export function portable(d,files) {
  const {inputs,output_ifc,settings} = payload(d,files)
  const names = {}
  for (const key of keys) {
    names[key]=inputs[key] ? files.find(f=>f.id===inputs[key]).name : null
  }
  return {input_ifc:names.input_ifc,output_ifc,...names,...settings,_注释:d.note}
}
export function downloadProject(d,files) {
  const json = pretty(portable(d,files))
  const url=URL.createObjectURL(new Blob([json+'\n'],{type:'application/json'}))
  const a=document.createElement('a')
  a.href=url
  a.download='project.json'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),3000)
}
