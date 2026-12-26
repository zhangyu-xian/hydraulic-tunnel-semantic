import {activeContainer} from '../containers/api.js'
import React,{useEffect,useState,useRef} from 'react'
import * as api from './api.js'
import {upload} from '../../app/api.js'
import {num} from '../../ui/components.js'
import {Icon} from '../../ui/Workspace.jsx'
import './fields.css'

const isTable=f=>['CSV','TSV'].includes(f.format)&&!f.sample
const isResult=f=>['nodal','element'].includes(f.result_role)
const fmt=f=>f.name+' · '+(f.result_rows!=null?num(f.result_rows)+(f.result_rows===1?' row · ':' rows · '):'')+f.id.slice(0,7)
const only=xs=>xs.length===1?xs[0].id:''
const suggested=xs=>{
  const tables=xs.filter(isResult)
  return new Set(tables.map(x=>x.result_role)).size===tables.length?tables.map(x=>x.id):[]
}

export function FieldLinking({files,active,work,publish,busy,open,linkedMesh}){
  const meshes=files.filter(f=>f.kind==='mesh')
  const tables=files.filter(isTable)
  const candidate=meshes.find(f=>f.id===linkedMesh?.id)
  const meshId=candidate?.id||(active?.kind==='mesh'?active.id:only(meshes))
  const [q,set]=useState(()=>({mesh:meshId,frames:only(tables.filter(t=>t.result_role==='frames')),
    container_id:activeContainer(),instance_map:{},results:suggested(tables)}))
  const [audit,inspect]=useState(),[ack,approve]=useState(false),[saved,update]=useState([])
  const [error,fail]=useState(''),[filter,search]=useState('')
  const picker=useRef()
  useEffect(()=>{
    const c=new AbortController()
    api.history(c.signal).then(update).catch(e=>{if(!c.signal.aborted)fail(e.message)})
    return ()=>c.abort()
  },[])
  const selected=files.find(f=>f.id===q.mesh)
  const scopes=[...new Set(tables.filter(t=>q.results.includes(t.id)).flatMap(t=>t.scopes||[]))]
  const available=!!selected&&tables.some(t=>t.id===q.frames)&&q.results.length>0&&q.results.every(id=>tables.some(t=>t.id===id))&&q.container_id.trim()
  function edit(next){
    inspect(null);approve(false);search('')
    set(v=>({...v,...(candidate&&candidate.id===next.mesh&&v.mesh!==next.mesh?{container_id:linkedMesh.container}:{}),...(next.mesh!==undefined||next.results?{instance_map:{}}:{}),...next}))
  }
  function add(e){
    const items=Array.from(e.target.files);e.target.value=''
    if(!items.length)return
    work('Reading source tables and mesh…',async()=>{
      inspect(null);approve(false);search('')
      const uploaded=[]
      for(const f of items){
        const row=await upload(f)
        publish([row]);uploaded.push(row)
      }
      const mesh=uploaded.filter(f=>f.kind==='mesh'),frames=uploaded.filter(f=>f.result_role==='frames')
      const found=uploaded.filter(isResult)
      const roles=new Set(found.map(f=>f.result_role))
      const keep=frames.length&&found.length?[]:q.results.filter(id=>!roles.has(tables.find(t=>t.id===id)?.result_role))
      edit({mesh:mesh.length?only(mesh):q.mesh,frames:frames.length?only(frames):q.frames,
        results:[...keep,...found.map(t=>t.id)]})
    })
  }
  function check(){
    work('Checking all rows against this mesh…',async()=>{inspect(null);approve(false);search('');inspect(await api.check(q))})
  }
  function view(run,field){
    const mesh=meshes.find(m=>m.id===run.mesh)
    if(!mesh)throw Error('The linked mesh is no longer available.')
    open({...mesh,meshJump:active?.id===run.mesh?active.meshJump:undefined,fieldRun:run.id,fieldIndex:field})
  }
  function generate(){
    work('Verifying revisions and writing field links…',async()=>{
      const result=await api.generate({...q,ticket:audit.ticket,acknowledged:ack})
      window.dispatchEvent(new Event('hy-tunnel-fields-changed'))
      update(await api.history())
      inspect(result)
    })
  }
  function showGraph(id){
    work('Opening field metadata…',async()=>open(await api.graph(id,publish)))
  }
  function remove(id){
    if(!window.confirm('Remove these links and the local numeric index? Source files and imported RDF copies will be kept.'))return
    work('Removing links…',async()=>{await api.remove(id);window.dispatchEvent(new Event('hy-tunnel-fields-changed'));update(await api.history());if(audit?.id===id)inspect(null)})
  }
  const displayed=audit?.fields.map((f,i)=>[f,i]).filter(([f])=>[f.frame,f.code,f.name,...f.columns].join(' ').toLowerCase().includes(filter.toLowerCase()))
  return <fieldset disabled={!!busy} className="ff-setup">
    <div className="ff-header">
      <div><b>Link a mesh to result fields</b><p>Choose a mesh, a frame table and one or more result tables. Values stay in the source files and a local index.</p></div>
      <input hidden type="file" accept=".inp,.csv,.tsv" multiple id="ff-upload" ref={picker} onChange={add}/>
      <button className="outline" onClick={()=>picker.current.click()}><Icon name="Upload" size={15}/>Add INP / CSV</button>
    </div>
    <div className="ff-sources">
      <label>Finite element mesh<select id="ff-mesh" value={q.mesh} onChange={e=>edit({mesh:e.target.value})}>
        <option value="">Choose an INP…</option>{meshes.map(f=><option key={f.id} value={f.id}>{fmt(f)}</option>)}</select></label>
      <label>Frame table<select id="ff-frames" value={q.frames} onChange={e=>edit({frames:e.target.value,results:q.results.filter(id=>id!==e.target.value)})}>
        <option value="">Choose frames…</option>{tables.filter(t=>!isResult(t)).map(f=><option key={f.id} value={f.id}>{fmt(f)}</option>)}</select></label>
      <label>Container ID<input id="ff-container" title="Change the active container beside the logo" value={q.container_id} readOnly/></label>
    </div>
    {candidate?.id===q.mesh&&<small className={q.container_id===linkedMesh.container?'lk-ok':'lk-warn'}>
      {q.container_id===linkedMesh.container?'Using the mesh from the current IFC linkset.':'Use container '+linkedMesh.container+' to share the existing IFC links.'}</small>}
    <div className="ff-list">
      <div className="lk-row lk-space"><b>Result tables</b><small>Match by frame, instance and node or element label</small></div>
      {!tables.some(t=>t.id!==q.frames&&t.result_role!=='frames')&&<p>Upload CSV files with frame_id, instance, node_label or element_label, and numeric columns.</p>}
      {tables.filter(t=>t.id!==q.frames&&t.result_role!=='frames').map(t=><label key={t.id}>
        <input type="checkbox" checked={q.results.includes(t.id)} onChange={e=>edit({results:e.target.checked?[...q.results,t.id]:q.results.filter(id=>id!==t.id)})}/>
        <span>{fmt(t)}</span><small>{t.components?.join(' · ')||'Check headers'}</small>
      </label>)}
    </div>
    <details className="fm-help"><summary>Instance mapping &amp; file requirements</summary>
      <p>Reuse the exact workspace mesh and container ID from IFC to INP for component lookup. Exact instance names are matched automatically. A single INP scope can be proposed for a different CSV name. Check it before generating links.</p>
      <p>For a manual mapping, enter the exact INP instance name. A flat mesh has no instance name. Each CSV instance needs its own mesh scope. Only UTF-8 delimited tables are supported.</p>
      {scopes.map(s=><label key={s} className="lk-row">{s||'(blank)'} → <input aria-label={'Map '+s} placeholder="Automatic" value={Object.hasOwn(q.instance_map,s)?q.instance_map[s]:''}
        onChange={e=>{const m={...q.instance_map,[s]:e.target.value};if(!e.target.value)delete m[s];edit({instance_map:m})}}/></label>)}
    </details>
    {audit&&<div className="ff-audit">
      <div className="lk-row lk-wrap lk-space">
        <b>{num(audit.fields.length)} available field{audit.fields.length===1?'':'s'} · {num(audit.tables.length)} document link{audit.tables.length===1?'':'s'}</b>
        <span className={audit.hash_verified?'lk-ok':'lk-warn'}>{audit.hash_verified?'INP hash matched':'Label match only'}</span>
      </div>
      <p>{Object.entries(audit.bindings).map(([s,t])=>(s||'(blank)')+' → '+(t||'Flat mesh')).join(' · ')}</p>
      {audit.warnings.length>0&&<div className="lk-note">{audit.warnings.map((w,i)=><div key={i}>{w}</div>)}</div>}
      {audit.fields.length>8&&<input type="search" placeholder="Filter fields or frames" value={filter} onChange={e=>search(e.target.value)}/>}
      <div className="lk-scroll"><table><thead><tr><th>Field / Frame</th><th>Available columns</th><th>Table coverage</th><th>Records</th></tr></thead>
        <tbody>{displayed.slice(0,100).map(([f,i])=><tr key={i}>
          <td><b>{f.name} · {f.unit||'No unit'}</b><small>{f.frame}</small></td>
          <td>{f.columns.join(', ')}<small>{f.position} · {f.basis||'Basis unknown'}</small></td>
          <td>{num(f.matched)} / {num(f.size)} <small>{f.position==='NODAL'?'nodes':'elements'} · {num(f.size-f.matched)} missing</small></td>
          <td>{num(f.records)}{audit.id&&<button className="lk-object" onClick={()=>view(audit,i)}>View field</button>}</td>
        </tr>)}</tbody></table>{displayed.length>100&&<small>Displaying the first 100 fields. Refine the filter to see more.</small>}</div>
      {!!audit.warnings.length&&!audit.id&&<label className="ff-ack"><input id="ff-ack" type="checkbox" checked={ack} onChange={e=>approve(e.target.checked)}/>I reviewed the mapping and understand the limitations of this preview.</label>}
    </div>}
    <div className="lk-row lk-wrap fm-actions">
      <button className="outline" id="ff-check" disabled={!available} onClick={check}>Check fields</button>
      <span className="stretch"/>
      {audit?.id?<><a href={api.download(audit.id)} download className="outline">Download links</a>
        <button id="ff-graph" className="outline" onClick={()=>showGraph(audit.id)}>Open field graph</button>
        <button id="ff-view" className="primary" onClick={()=>view(audit,0)}>View contours</button></>:
        <button className="primary" id="ff-generate" disabled={!available||!audit||(!!audit.warnings.length&&!ack)} onClick={generate}><Icon name="Link2" size={15}/>Generate field links</button>}
    </div>
    <div className="ff-history"><b>Saved field links</b>
      {error&&<p>{error}</p>}{!saved.length&&<small>Saved results for all meshes will appear here.</small>}
      {saved.map(r=><div className="lk-row lk-wrap" key={r.id}>
        <div className="stretch"><b>{r.name}</b><small>{r.container_id} · {r.codes.join(', ')} · {r.frames} frame(s) · {new Date(r.created).toLocaleString()} · {r.id.slice(0,7)}</small></div>
        <button className="outline" onClick={()=>view(r,0)}>Contours</button>
        <button className="outline" onClick={()=>showGraph(r.id)}>Graph</button>
        <a href={api.download(r.id)} download aria-label="Download field links" className="icon"><Icon name="Download"/></a>
        <button className="icon" aria-label="Remove field links" onClick={()=>remove(r.id)}><Icon name="Trash2" size={15}/></button>
      </div>)}
    </div>
  </fieldset>
}
