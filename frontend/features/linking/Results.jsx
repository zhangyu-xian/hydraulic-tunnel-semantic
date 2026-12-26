import {history as fields} from '../fields/api.js'
import React,{useEffect,useMemo,useState} from 'react'
import {Icon} from '../../ui/Workspace.jsx'
import {download} from './api.js'
import {matches} from './model.js'

const reasons={
  ambiguous:'Duplicate match value',unmatched:'No counterpart',missing_value:'Missing match value',
  empty_filter:'No records in either model',invalid_identifier:'Invalid or repeated GlobalId',conflict:'Conflicting rules',
}
const pageSize=10

export function Results({report,files,onOpen,graph,busy}){
  const {summary,config,links,issues,rule_stats,documents}=report
  const [review,setReview]=useState(!links.length),[term,search]=useState(''),[page,go]=useState(0)
  const rows=useMemo(()=>(review?issues:links).filter(r=>matches(r,term)),[term,review,report])
  const from=config.linkset.from_document,to=config.linkset.to_document
  const docs=[documents[from],documents[to]]
  const workspace=docs.map(d=>files.find(f=>f.id===d.file_id)||files.find(f=>f.sha256===d.sha256))
  const start=page*pageSize
  const isMesh=summary.kind==='mesh'
  const [runs,list]=useState([]),[id,select]=useState('')
  useEffect(()=>{
    if(!isMesh)return
    const c=new AbortController()
    fields(c.signal).then(rows=>{
      if(!c.signal.aborted)list(rows.filter(r=>(r.mesh===docs[1].file_id||r.mesh_sha256===docs[1].sha256)&&r.container_id===summary.container_id))
    }).catch(()=>{})
    return ()=>c.abort()
  },[summary.id])
  const artifacts=links.length?['Index.rdf','Linkset.rdf','linkset.explicit.json','linkset.report.json']:['linkset.report.json']
  if(isMesh)artifacts.push('mesh.mapping.json')
  // 依据保存时的文件 ID 和 GlobalId 定位，不根据相似文件名重新绑定历史结果。
  function endpoint(r,side){
    const item=side?r.target:r.source
    const other=side?r.source:r.target
    const file=workspace[side]
    if(isMesh&&side)return <>
      <button className="lk-object" disabled={file?.kind!=='mesh'} title="Isolate element set"
        onClick={()=>onOpen({...file,fieldRun:id||undefined,meshJump:{name:item.element_set,peer:{fileId:docs[0].file_id,guid:other.global_id,set:other.element_set,name:other.name}}})}>
        {item.element_set}<Icon name="ChevronRight" size={14}/></button>
      <small>ELSET · {item.element_count.toLocaleString()} elements</small><code>{item.element_types.join(', ')}</code></>
    return <><button className="lk-object" title={file?.kind==='model'?'Locate in '+file.name:'Preview unavailable for this revision'}
      disabled={file?.kind!=='model'} onClick={()=>onOpen({...file,linkJump:{guid:item.global_id,
        peer:{fileId:docs[1-side].file_id,guid:other.global_id,set:other.element_set,name:other.name}}})}>
      {item.name||'#'+item.step}<Icon name="ChevronRight" size={14}/></button>
      <small>{item.entity} · #{item.step}</small><code>{item.global_id}</code></>
  }
  function candidates(items){
    if(!items.length)return '—'
    const names=items.map(e=><div key={e.step}>{e.name||'Unnamed'} · #{e.step}<code>{e.global_id||'Missing GlobalId'}</code></div>)
    return names.length===1?names:<details><summary>{items.length} candidates</summary>{names}</details>
  }
  return <>
    <div className="lk-row lk-space lk-wrap"><div><b>{summary.container_id} / {summary.linkset_id}</b>
      <small>{report.origin.filename} · {new Date(summary.created).toLocaleString()}</small></div>
      <div className="lk-row lk-wrap">{!!links.length&&<button className="outline" id="lk-graph" onClick={graph} disabled={busy}><Icon name="Waypoints" size={16}/>Open graph</button>}
      <a className="primary" download id="lk-zip" href={download(summary.id,'linkset.results.zip')}><Icon name="Download" size={16}/>Download ZIP</a></div>
    </div>
    <div className="lk-row lk-wrap lk-downloads">{artifacts.map(name=>
      <a key={name} download href={download(summary.id,name)}><Icon name="ArrowDownToLine" size={14}/>{name}</a>)}</div>
    {isMesh&&<div className="lk-row lk-wrap lk-space"><small>Reused {report.audit.counts.existing} · Created {report.audit.counts.create} · Pending {report.audit.counts.review} · Skipped {report.audit.counts.skipped}</small>
      <a className="outline" id="lk-inp" download href={download(summary.id,'linked.inp')}><Icon name="Download" size={15}/>{docs[1].filename}</a></div>}
    {isMesh&&runs.length>0&&<label className="lk-row">Open ELSET with
      <select id="lk-field-run" value={id} onChange={e=>select(e.target.value)}>
        <option value="">Mesh colors</option>{runs.map(r=><option key={r.id} value={r.id}>{r.codes.join(' / ')} · {new Date(r.created).toLocaleString()} · {r.id.slice(0,7)}</option>)}
      </select></label>}
    <div className="lk-stats">{rule_stats.map(s=><div key={s.rule_id}>
      <div className="lk-row lk-space"><b>{s.rule_id}</b><strong>{s.matched} linked</strong></div>
      <small>{s.source} from · {s.target} to · {s.issues} to review</small>
    </div>)}</div>
    <details className="lk-refs"><summary>Document versions · {from} → {to}</summary>
      {docs.map((d,i)=><p key={i}><b>{i?'To':'From'}</b> · {d.filename} · {d.schema}<code>{report.resources?.documents?.[i?to:from]}</code><code>{d.sha256}</code></p>)}
    </details>
    {!!issues.length&&<p className="lk-note">{links.length?'Only unique pairs are included.':'No unique pairs. Only the report is available.'} Review each flagged group before using the result.</p>}
    <div className="lk-row lk-wrap lk-space">
      <div className="lk-split">{[false,true].map(v=><button key={String(v)} aria-pressed={review===v}
        onClick={()=>{setReview(v);go(0);search('')}}>{v?'Review ('+issues.length+')':'Links ('+links.length+')'}</button>)}</div>
      <input id="lk-search" type="search" aria-label="Search results" placeholder="Name, GlobalId, STEP ID or rule" value={term}
        onChange={e=>{search(e.target.value);go(0)}}/>
    </div>
    <div className="lk-scroll"><table id="lk-results"><thead><tr>
      <th>{review?'Rule':'Link'}</th><th>From · {from}</th><th>To · {to}</th><th>{review?'Reason':'Matched on'}</th>
    </tr></thead>
    <tbody>{rows.slice(start,start+pageSize).map((r,i)=>review?
      <tr key={'i'+(start+i)}><td>{r.rule_id}</td><td>{candidates(r.source)}</td><td>{candidates(r.target)}</td>
        <td>{reasons[r.reason]||r.reason}<small>{r.value}</small></td></tr>:
      <tr key={r.id}><td>{r.id}<small>{r.rule_ids.join(', ')}</small></td><td>{endpoint(r,0)}</td><td>{endpoint(r,1)}</td>
        <td>{r.rule_ids.map(id=><div key={id}>{config.rules.find(rule=>rule.id===id).match_by}<small>{r.values[id]}</small></div>)}</td></tr>)}</tbody></table>
      {!rows.length&&<p className="lk-none">{term?'No results for this search.':'No items to review.'}</p>}
    </div>
    <div className="lk-row lk-page"><small className="stretch">{review?'Flagged groups are excluded from the linkset.':'Choose an object name to locate it in the model.'}</small>
      <span>{rows.length?start+1:0}–{Math.min(rows.length,start+pageSize)} of {rows.length}</span>
      <button className="icon" aria-label="Previous page" disabled={!page} onClick={()=>go(page-1)}><Icon name="ChevronLeft"/></button>
      <button className="icon" aria-label="Next page" disabled={start+pageSize>=rows.length} onClick={()=>go(page+1)}><Icon name="ChevronRight"/></button>
    </div>
  </>
}
