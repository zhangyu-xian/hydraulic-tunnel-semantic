import {activeContainer} from '../containers/api.js'
import React,{useMemo,useState,useRef} from 'react'
import {Icon} from '../../ui/Workspace.jsx'
import {upload} from '../../app/api.js'
import {num} from '../../ui/components.js'
import {meshRequest} from './api.js'
import './mesh.css'

const labels={existing:'Reuse',create:'Create',review:'Review',skipped:'Skipped'}
const kinds={ifc_file:['IFC','Analysis model'],inp_file:['INP','Finite element mesh'],mapping_file:['JSON','Member mapping (optional)']}
function Picker({field,value,files,edit,work,publish}){
  const [format,label]=kinds[field],pick=useRef(null)
  const list=files.filter(f=>f.format===format&&!f.sample)
  async function add(e){
    const item=e.target.files[0];e.target.value=''
    if(!item)return
    edit(field,'')
    work('Importing '+format+'…',async()=>{
      const out=await upload(item)
      if(out.format!==format)throw Error('Expected '+format+'.')
      publish([out]);edit(field,out.id)
    })
  }
  return <div className="fm-file"><label htmlFor={'fm-'+field}>{label}</label>
    <div className="lk-row">
      <select id={'fm-'+field} value={value||''} onChange={e=>edit(field,e.target.value)}>
        <option value="">{format==='JSON'?'Automatic matching':'Choose '+format+'…'}</option>
        {list.map(f=><option key={f.id} value={f.id}>{f.name} · {f.id.slice(0,7)}</option>)}
      </select>
      <input hidden ref={pick} id={'fm-upload-'+format} type="file" accept={'.'+format.toLowerCase()} onChange={add}/>
      <button className="outline" onClick={()=>pick.current.click()}><Icon name="Plus" size={14}/>Add {format}</button>
    </div></div>
}
function Review({data,change,options}){
  const [filter,setFilter]=useState('all'),[term,search]=useState(''),[page,go]=useState(0)
  const rows=useMemo(()=>data.rows.filter(r=>(filter==='all'||filter===r.status)&&
     [r.name,r.global_id,r.method,r.entity,r.object_type,r.reason,'#'+r.step].join(' ').toLowerCase().includes(term.trim().toLowerCase())),[data,filter,term])
  const start=Math.min(page,Math.max(0,Math.ceil(rows.length/7)-1))*7
  const offsets=data.rows.filter(r=>r.endpoint_error_mm>0.01)
  const classes=[...new Set(data.rows.map(x=>x.entity))]
  const override=(id,v)=>{
    const next={...options.overrides}
    if(v)next[id]=v;else delete next[id]
    change(next)
  }
  return <div className="fm-review">
    <div className="fm-counts">{Object.entries({all:'Products',...labels}).map(([k,v])=>
      <button key={k} aria-pressed={filter===k} onClick={()=>{setFilter(k);go(0)}}>
        <strong>{num(k==='all'?data.rows.length:data.counts[k])}</strong>{v}</button>)}</div>
    {offsets.length>0&&<div className="lk-note">{num(offsets.length)} axes have an endpoint offset above 0.01 mm. Maximum {num(offsets.reduce((a,b)=>Math.max(a,b.endpoint_error_mm),0))} mm. Node coordinates will stay unchanged.</div>}
    <details className="fm-help"><summary>Scope &amp; manual assignments</summary>
      <p>Limit the check to selected IFC classes. Untick a class to exclude it. Check again after edits.</p>
      <div className="lk-row lk-wrap">{classes.map(cls=>{
        const list=data.rows.filter(r=>r.entity===cls)
        return <label key={cls}><input type="checkbox" checked={list.some(r=>options.overrides[r.step]!=='!skip')}
          onChange={e=>{const n={...options.overrides};for(const r of list){if(e.target.checked){if(n[r.step]==='!skip')delete n[r.step]}else n[r.step]='!skip'}change(n)}}/>{cls} ({list.length})</label>
      })}</div>
      <p>Use @SetName, @Instance.SetName, labels such as 7,9,20-30 or Frame-1.10-15. A manual assignment explicitly confirms membership. Existing conflicting sets will never be overwritten.</p>
    </details>
    <div className="lk-row lk-space"><input aria-label="Search mesh checks" placeholder="Search IFC name, class or GlobalId" type="search" value={term} onChange={e=>{search(e.target.value);go(0)}}/>
      <small>{rows.length?start+1:0}–{Math.min(start+7,rows.length)} of {num(rows.length)}</small>
      <button className="icon" aria-label="Previous members" disabled={!start} onClick={()=>go(start/7-1)}><Icon name="ChevronLeft"/></button>
      <button className="icon" aria-label="Next members" disabled={start+7>=rows.length} onClick={()=>go(start/7+1)}><Icon name="ChevronRight"/></button>
    </div>
    <datalist id="fm-sets">{data.sets.map((s,i)=><option key={i} value={'@'+s.name}>{s.count} elements</option>)}</datalist>
    <div className="lk-scroll fm-scroll"><table><thead><tr><th>IFC member</th><th>ELSET check</th><th>Evidence</th><th>Assignment</th></tr></thead>
      <tbody>{rows.slice(start,start+7).map(r=><tr key={r.step}><td><b>{r.name||'Unnamed'}</b><small>{r.entity} · #{r.step}</small><code>{r.global_id}</code></td>
        <td><span className={r.status==='review'?'lk-warn':'lk-ok'}>{labels[r.status]}</span>
          <small>{r.count?num(r.count)+' × '+r.element_types.join(', '):''}</small></td>
        <td><b>{r.method}</b><small>{r.reason}</small>{r.source_set&&<small>Set · {r.source_set}</small>}
        {!r.source_set&&!!r.parent_sets?.length&&<small>Within · {r.parent_sets.join(', ')}</small>}
        {r.bounds_note&&<small>{r.bounds_note}</small>}
        {r.offset_mm&&<small>Δ XYZ (mm) · {r.offset_mm.join(', ')}</small>}
        <small>{r.sample.join(', ')}{r.count>6?' …':''}</small></td>
        <td><input aria-label={'Assign '+r.name} list="fm-sets" value={options.overrides[r.step]||''} placeholder="Auto" onChange={e=>override(r.step,e.target.value)}/>
          <div className="fm-quick">
            {r.suggested&&(r.source_set||r.suggestion)&&<button onClick={()=>override(r.step,r.source_set?'@'+r.source_set:r.suggestion)}>Accept</button>}
            {options.overrides[r.step]&&<button onClick={()=>override(r.step,'')}>Reset</button>}
            <button onClick={()=>override(r.step,'!skip')}>Skip</button>
          </div></td>
      </tr>)}</tbody></table>
      {!rows.length&&<p className="lk-none">No members match this filter.</p>}</div>
  </div>
}

export function MeshLinking({files,active,work,publish,done,busy}){
  const defaultID=fmt=>(active?.format===fmt&&!active.sample?active.id:files.find(f=>f.format===fmt&&!f.sample)?.id)||''
  const [q,set]=useState(()=>({ifc_file:defaultID('IFC'),inp_file:defaultID('INP'),mapping_file:null,
      container_id:activeContainer(),unit:'mm',geometry:true,tolerance_mm:75,overrides:{}}))
  const [report,show]=useState(null),[partial,permit]=useState(false),[dirty,mark]=useState(false)
  function edit(k,v){
    set(p=>({...p,[k]:k==='mapping_file'?v||null:v,...(k.endsWith('_file')?{overrides:{}}:{})}))
    permit(false)
    if(k==='overrides')mark(true)
    else {show(null);mark(false)}
  }
  const picker=field=><Picker {...{field,files,edit,work,publish}} value={q[field]}/>
  function check(){
    work('Checking sets, element membership and IFC axes…',async()=>{
      show(null);permit(false)
      const data=await meshRequest('check',q)
      show(data);mark(false)
    })
  }
  function save(){
    work('Verifying the INP copy and generating the linkset…',async()=>{
      const result=await meshRequest('generate',{...q,ticket:report.ticket,allow_partial:partial})
      if(result.created_file)publish([result.created_file])
      done(result.report)
    })
  }
  const valid=q.ifc_file&&q.inp_file&&q.container_id.trim()&&q.tolerance_mm!==''&&q.tolerance_mm>=0
  const canSave=report&&!dirty&&(report.counts.existing+report.counts.create)>0&&(!report.counts.review||partial)
  return <fieldset disabled={!!busy} className="fm-check">
    <div className="fm-choice">{picker('ifc_file')}{picker('inp_file')}</div>
    <div className="fm-params">
      <label>Container ID<input aria-label="Container ID" value={q.container_id} readOnly title="Change the active container beside the logo"/></label>
      <label>INP unit<select aria-label="INP length unit" value={q.unit} onChange={e=>edit('unit',e.target.value)}>
        {['mm','cm','m','in','ft'].map(v=><option key={v}>{v}</option>)}</select></label>
      <label>Tolerance (mm)<input aria-label="Axis tolerance" disabled={!q.geometry} type="number" min="0" step="any" value={q.tolerance_mm} onChange={e=>edit('tolerance_mm',e.target.value===''?'':+e.target.value)}/></label>
      <label className="fm-toggle"><input type="checkbox" checked={q.geometry} onChange={e=>edit('geometry',e.target.checked)}/>Geometry matching</label>
    </div>
    <details className="fm-help"><summary>Optional mapping JSON &amp; matching rules</summary>
      {picker('mapping_file')}
      <p>Choose a verified member mapping, or use IFC names, individual sets, instance names, unique ObjectType aliases and connected lines. Geometry matching assumes a shared reference frame. Check units and tolerance before applying.</p>
    </details>
    {!report&&<div className="fm-intro"><Icon name="Layers2" size={26}/><b>One element set per IFC member</b>
      <p>Check a HyperMesh or Abaqus INP against the IFC model. Inspect existing sets and proposed additions before saving a separate copy. No nodes will move.</p></div>}
    {report&&<Review data={report} options={q} change={v=>edit('overrides',v)}/>}
    <div className="fm-actions lk-row lk-wrap">
      <div className="stretch">{dirty?<b>Assignments changed. Check again.</b>:report?.counts.review?
        <label className="fm-toggle"><input type="checkbox" checked={partial} onChange={e=>permit(e.target.checked)}/>Export verified members only</label>:
        <small>{report?num(report.element_count)+' elements · '+num(report.counts.create)+' new sets':'The original INP is retained.'}</small>}</div>
      <button id="fm-check" className={report&&!dirty?'outline':'primary'} disabled={!valid} onClick={check}>{report?'Check again':'Check sets'}</button>
      {report&&<button id="fm-generate" className="primary" disabled={!canSave} onClick={save}>
        {report.counts.create?'Create sets & link':'Generate links'}</button>}
    </div>
  </fieldset>
}
