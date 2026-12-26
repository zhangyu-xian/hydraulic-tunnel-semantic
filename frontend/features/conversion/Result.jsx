import React,{useState} from 'react'
import * as api from './api.js'
import {Icon} from '../../ui/Workspace.jsx'

function Details({id}) {
  const [lines,setLines]=useState(null)
  const [filter,setFilter]=useState('')
  const [page,setPage]=useState(0)
  const [error,setError]=useState('')
  async function show() {
    if (lines) {setLines(null);return}
    try {
      setLines(JSON.stringify(await api.report(id),null,2).split('\n'))
      setPage(0)
    } catch (e) {setError(e.message)}
  }
  const matches=lines?.filter(s=>s.toLowerCase().includes(filter.toLowerCase())) || []
  return <div className="cv-report">
    <div className="cv-sect">
      <button className="cv-link" onClick={show}><Icon name="FileJson" size={16}/>{lines?'Hide report':'Inspect report'}</button>
      <a className="cv-link" href={api.reportUrl(id)} download><Icon name="Download" size={15}/>Download report</a>
    </div>
    {error && <p role="alert">{error}</p>}
    {lines && <>
      <div className="cv-sect"><input placeholder="Filter report lines" value={filter} onChange={e=>{setFilter(e.target.value);setPage(0)}}/>
        <small>{matches.length} lines</small>
        <button aria-label="Previous lines" disabled={!page} onClick={()=>setPage(page-1)}>‹</button>
        <button aria-label="Next lines" disabled={matches.length<=(page+1)*100} onClick={()=>setPage(page+1)}>›</button></div>
      <pre key={page+filter}>{matches.slice(page*100,(page+1)*100).join('\n')||'No matching lines'}</pre>
    </>}
  </div>
}

export function Result({job,working,view,available}) {
  const checking=job.action==='check'
  const ok=job.status==='succeeded'
  const {source_check:source,identity_check:identity,target_counts:counts,issues,warnings,provisional_axes:provisional}=job.summary||{}
  const label=working?job.stage:ok?(checking?'Source check passed':'Conversion complete'):(checking?'Source check failed':'Conversion failed')
  return <div className="cv-result">
    <div className={'cv-state '+(working?'':ok?'success':'failure')} role="status">
      {working?<i className="spin"/>:<Icon name={ok?'CircleCheck':'CircleAlert'} size={24}/>}
      <div><strong>{label}</strong><p>{ok && !checking ? job.output : job.source}</p></div>
    </div>
    {working ? <p className="cv-help">You can close this window and continue working. Keep the local server running.</p> : <>
      {job.error && <p className="cv-note warn">{job.error}</p>}
      {!ok && <p className="cv-help">No new model was added. Check the report, edit the settings and try again.</p>}
      {ok && checking && <p className="cv-help">Source mapping and selected files checked. Target relationships, member orientation and EXPRESS rules are checked during conversion.</p>}
      {source && <div className="cv-stats">
        {[[source.mapped,'Mapped objects'],[source.native_matches,'Native matches'],[source.external_recovery_count,'External recovery'],[issues??'—','Validation issues']].map(([n,s])=><div key={s}><b>{n}</b><small>{s}</small></div>)}
      </div>}
      {identity && <p className="cv-help">Verified {identity.objects_checked} mapped objects on reread · {identity.preserved_global_ids||0} original GlobalIds · {identity.created_global_ids||0} new GlobalIds · {identity.explicit_names||0} explicit names</p>}
      {identity?.empty_names>0 && <p className="cv-help">{identity.empty_names} mapped objects have no IFC Name. Check target_object_index before matching models by name.</p>}
      {provisional>0 && <p className="cv-note warn">{provisional} members use a temporary reference axis. Verify cross-section orientation before structural analysis.</p>}
      {warnings>0 && !provisional && <p className="cv-note warn">{warnings} converter warning{warnings!==1?'s':''}. Review the warnings in the report before using the result.</p>}
      {job.file && (available ? <div className="cv-download">
        {job.file.kind==='model'?<button className="primary" onClick={view}><Icon name="Box" size={16}/>View model</button>:<small>No supported preview geometry</small>}
        <a className="outline" download href={api.originalUrl(job.file.id)}><Icon name="Download" size={16}/>Download IFC</a>
      </div> : <p>The result is no longer in this workspace.</p>)}
      {counts && <details className="cv-counts" open><summary>Target entity counts</summary>
        <div>{Object.entries(counts).filter(([,n])=>n>0).map(([name,n])=><span key={name}>{name}<b>{n}</b></span>)}</div>
      </details>}
      <Details id={job.id}/>
    </>}
  </div>
}
