import React,{useEffect,useState,useMemo} from 'react'
import {createPortal} from 'react-dom'
import {Icon} from '../../ui/Workspace.jsx'
import {$,num,toast} from '../../ui/components.js'
import {gradient,blankColor,middleColor,range,connectivity,normalized,fmt} from './contours.js'
import * as api from './api.js'
import './fields.css'

const title=r=>r.container_id+' · '+r.codes.join(' / ')+' · '+r.id.slice(0,7)
const label=([s,n])=>s?s+'.'+n:String(n)
const location=f=>({NODAL:'Nodal',ELEMENT:'Element',INTEGRATION_POINT:'Integration point'})[f.position]
const source=(r,f)=>r.documents[r.tables[f.table].alias].filename
const preferred=f=>f.derived[0]||f.columns[0]
const reducers={max:'Maximum',min:'Minimum',mean:'Mean'}
export function linkFields(){
  const link=$('#linking')
  link.dataset.fields='yes'
  link.click()
}

function Legend({field,q,stats,scale,scope,verified}){
  const {lo,hi}=scale
  const constant=lo===hi
  return <div className="ff-legend" aria-label="Contour legend">
    <div><b>{q.component} {field.unit&&'· '+field.unit}</b><span>{scope}</span></div>
    {!verified&&<small className="ff-warning">Mesh revision unverified</small>}
    {stats.count>0?<><i style={{background:constant?middleColor:gradient}}/>
      <div className="ff-ticks">{(constant?[lo]:[lo,.5*lo+.5*hi,hi]).map((x,i)=><span key={i}>{fmt(x)}</span>)}</div></>:<p>No values in this selection</p>}
    <div className="ff-caption"><span>{field.frame} · {field.position==='NODAL'?'Nodal':field.ip.length||field.sp.length?reducers[q.reduction]+' per element':'Element'}</span>
      <span><em style={{background:blankColor}}/> No data</span></div>
  </div>
}

function Probe({run,q,data,field,picked}){
  const [page,set]=useState(),[offset,go]=useState(0)
  const nodal=field.position==='NODAL'
  useEffect(()=>{
    const c=new AbortController()
    set(null)
    api.probe(run,{...q,indices:nodal?connectivity(data.cells[picked]):[picked],offset},c.signal)
      .then(res=>{if(!c.signal.aborted)set(res)})
      .catch(e=>{if(!c.signal.aborted)set({error:e.message})})
    return ()=>c.abort()
  },[q,picked,offset])
  return <div className="ff-probe">
    <b>Element {label(data.cells[picked])}</b>
    <small>Source values · {q.component} {field.unit}</small>
    {!page?<small>Reading source rows…</small>:page.error?<p className="danger">{page.error}</p>:<>
      {!page.rows.length&&<small>No matching result rows.</small>}
      {page.rows.map(([idx,ip,sp,line,...values])=><details key={line}>
        <summary><span>{nodal?'Node '+data.nodes[idx][1]:[ip?'IP '+ip:'',sp?'SP '+sp:''].filter(Boolean).join(' · ')||'Element'}</span>
          <strong>{fmt(values[page.columns.indexOf(q.component)])}</strong></summary>
        <small>CSV line {num(line)}</small>
        {page.columns.map((c,i)=><div className="fm-type" key={c}><span>{c}</span><span>{values[i]??'—'}</span></div>)}
      </details>)}
      {(page.more||offset>0)&&<div className="lk-row">
        <button disabled={!offset} onClick={()=>go(offset-100)}>Previous</button>
        <button disabled={!page.more} onClick={()=>go(offset+100)}>Next rows</button></div>}
    </>}
  </div>
}

export function FieldPanel({data,file,engine,items,visible,picked,goTo,stage,onJump,publish,scope,jump}){
  const [runs,list]=useState([]),[run,select]=useState(file.fieldRun||'')
  const [report,setReport]=useState(),[error,fail]=useState('')
  const [q,change]=useState(null),[result,show]=useState(null),[global,fix]=useState(false)
  const f=report?.fields[q?.field]
  const nodal=f?.position==='NODAL'
  const values=result?.q===q?result?.values:null
  const stats=useMemo(()=>values?range(data,visible,nodal,values):null,[data,visible,nodal,values])
  const scale=useMemo(()=>{
    if(!global||!stats?.count)return stats
    let lo=Infinity,hi=-Infinity
    for(const v of values)if(Number.isFinite(v)){lo=Math.min(lo,v);hi=Math.max(hi,v)}
    return {lo,hi}
  },[global,stats,values])
  function update(row,i,last){
    const field=row.fields[i]
    const same=last&&row.fields[last.field]?.code===field.code
    change({mesh:file.id,field:i,component:same&&field.columns.includes(last.component)?last.component:preferred(field),
      reduction:same?last.reduction:'max',ip:same&&field.ip.includes(last.ip)?last.ip:null,sp:same&&field.sp.includes(last.sp)?last.sp:null})
  }
  useEffect(()=>{
    const ctrl=new AbortController()
    const refresh=()=>api.history(ctrl.signal).then(rows=>{
      if(ctrl.signal.aborted)return
      const options=rows.filter(r=>r.mesh===file.id||(file.sha256&&r.mesh_sha256===file.sha256))
      list(options)
      select(id=>id&&!options.some(t=>t.id===id)?'':id)
    }).catch(e=>{if(!ctrl.signal.aborted)fail(e.message)})
    refresh()
    window.addEventListener('hy-tunnel-fields-changed',refresh)
    return ()=>{ctrl.abort();window.removeEventListener('hy-tunnel-fields-changed',refresh)}
  },[file])
  useEffect(()=>{
    setReport(null);change(null);show(null);fail('')
    if(!run)return
    const ctrl=new AbortController()
    api.report(run,ctrl.signal).then(r=>{
      if(ctrl.signal.aborted)return
      if(r.mesh!==file.id&&r.documents.solver_model.sha256!==file.sha256)throw Error('This field belongs to another mesh.')
      setReport(r)
      const i=run===file.fieldRun?(file.fieldIndex??0):0
      update(r,r.fields[i]?i:0)
    }).catch(e=>{if(!ctrl.signal.aborted)fail(e.message)})
    return ()=>ctrl.abort()
  },[run])
  useEffect(()=>{
    if(!q||!report||report.id!==run)return
    const ctrl=new AbortController()
    fail('')
    api.values(run,q,ctrl.signal).then(v=>{
      if(ctrl.signal.aborted)return
      if(v.length!==(nodal?data.nodes:data.cells).length)throw Error('Mesh and result arrays differ in size.')
      show({q,values:v})
    }).catch(e=>{if(!ctrl.signal.aborted)fail(e.message)})
    return ()=>ctrl.abort()
  },[q,run,report])
  // 切换场与分量只刷新 GPU 标量，不重建网格或重置相机。
  useEffect(()=>{
    const paint=values?new Map(items.map(item=>[item,normalized(item,nodal,values,scale)])):null
    engine.current?.paint(paint)
  },[items,values,nodal,scale])
  const fields=report?.fields||[]
  const frames=useMemo(()=>{
    if(!report)return []
    const seen=new Set(report.fields.map(x=>x.frame))
    return report.frames.filter(x=>seen.has(x.frame_id))
  },[report])
  function frame(fid){
    let i=fields.findIndex(x=>x.frame===fid&&x.code===f.code&&x.table===f.table)
    if(i<0)i=fields.findIndex(x=>x.frame===fid&&x.code===f.code)
    if(i<0)i=fields.findIndex(x=>x.frame===fid)
    update(report,i,q)
  }
  const point=(k,label)=>f[k].length>0&&!(k==='sp'&&f.sp.length===1&&f.sp[0]===0)&&<label>{label}
    <select id={'ff-'+k} value={q[k]??''} onChange={e=>change({...q,[k]:e.target.value===''?null:+e.target.value})}>
      <option value="">All</option>{f[k].map(x=><option key={x} value={x}>{x||'None'}</option>)}</select></label>
  async function graph(){
    try{onJump(await api.graph(run,publish,{...file,meshJump:jump,fieldRun:run,fieldIndex:q.field}))}
    catch(e){toast(e.message,true)}
  }
  const pos=nodal?data.nodes:data.cells
  return <div className="block ff-panel">
    <div className="ff-heading"><b>Result fields</b><button aria-label="Link result files" title="Link result files" className="icon" onClick={linkFields}><Icon name="Plus" size={16}/></button></div>
    {runs.length>0?<select id="ff-run" aria-label="Linked result set" value={run} onChange={e=>select(e.target.value)}>
      <option value="">Mesh colors</option>{runs.map(r=><option key={r.id} value={r.id}>{title(r)}</option>)}</select>:
      !run&&<button className="outline full" onClick={linkFields}>Link result files</button>}
    {error&&<small className="danger">{error}</small>}
    {run&&(!report||!values)&&!error&&<small role="status">Reading field data…</small>}
    {f&&<>
      <label>Analysis frame<select value={f.frame} id="ff-frame" onChange={e=>frame(e.target.value)}>
        {frames.map(x=><option key={x.frame_id} value={x.frame_id}>{[x.step_name,x.frame_id].filter(Boolean).join(' · ')}</option>)}</select></label>
      <div className="ff-grid">
        <label>Field<select id="ff-field" value={q.field} onChange={e=>update(report,+e.target.value,q)}>
          {fields.map((g,i)=>g.frame===f.frame&&<option key={i} value={i}>{g.name}{fields.some(x=>x!==g&&x.frame===f.frame&&x.code===g.code)?' · '+source(report,g):''}</option>)}</select></label>
        <label>Component<select id="ff-component" value={q.component} onChange={e=>change({...q,component:e.target.value})}>
          {f.columns.map(c=><option key={c}>{c}</option>)}</select></label>
      </div>
      {(!!f.ip.length||!!f.sp.length)&&<>
        <label>Per element<select id="ff-reduce" value={q.reduction} onChange={e=>change({...q,reduction:e.target.value})}>
          {Object.entries(reducers).map(([k,v])=><option key={k} value={k}>{v} of available values</option>)}</select></label>
        <div className="ff-grid">{point('ip','Integration pt.')}{point('sp','Section pt.')}</div>
      </>}
      <small>{location(f)} · {f.basis||'Basis unspecified'} · {f.unit||'Unit unspecified'}</small>
      {f.basis==='MIXED'&&!f.derived.includes(q.component)&&<p className="lk-note">Mixed axes. Component directions can differ by element.</p>}
      {stats&&<>
        <div className="ff-scope"><strong>{scope}</strong><span id="ff-coverage">{num(stats.count)} / {num(stats.total)} {nodal?'nodes':'elements'}</span></div>
        {stats.count?<div className="ff-range">{['low','high'].map((k,i)=>
          <button key={k} onClick={()=>goTo(stats[k+'Cell'],nodal?stats[k]:null)} title="Inspect the element at this extreme">
            <span>{i?'Max':'Min'} · {label(pos[stats[k]])}</span><b id={'ff-'+k}>{fmt(i?stats.hi:stats.lo)}</b></button>)}</div>:
          <div className="lk-note">No values for this selection. Check the field, points or set.</div>}
        <label className="ff-fixed"><input type="checkbox" checked={global} onChange={e=>fix(e.target.checked)}/>Use whole-mesh color range</label>
        {picked!=null?<Probe key={JSON.stringify([run,q,picked])} {...{data,run,q,field:f,picked}}/>:<small>Pick an element or a range extreme to inspect source rows.</small>}
        {items.length>0&&createPortal(<Legend {...{field:f,q,stats,scale,scope}} verified={report.hash_verified}/>,stage)}
      </>}
      <details className="ff-more"><summary className={report.warnings.length?'ff-warning':''}>{report.warnings.length?'Review notes ('+report.warnings.length+')':'Source & coverage'}</summary>
        <small>{source(report,f)} · {num(f.counts[q.component])} / {num(f.records)} non-empty rows</small>
        {report.warnings.map(w=><p key={w}>{w}</p>)}
        <small>Surface preview on the original mesh. Nodal scalars interpolate on corner triangles and line segments. Element values are constant. Gray marks missing data.</small>
      </details>
      <div className="ff-grid"><button className="outline" id="ff-open" onClick={graph}>Field graph</button>
        <a className="outline" download href={api.download(run)}>Links ZIP</a></div>
    </>}
  </div>
}
