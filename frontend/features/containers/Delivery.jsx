import React,{useEffect,useRef,useState} from 'react'
import {Icon} from '../../ui/Workspace.jsx'
import {bytes} from '../../ui/components.js'
import {createDelivery} from './api.js'
import './delivery.css'

const compare='__compare__'
const docs='Payload documents', links='Payload triples', ont='Ontology resources'
const initial=plan=>Object.fromEntries(plan.rows.map(r=>[r.key,r.stem]))
const norm=s=>s.normalize('NFC')
function problem(s,ext){
  if(!s)return 'A name is required.'
  if(/^[. ]|[. ]$/.test(s)||s!==s.trim())return 'Remove leading or trailing spaces and periods.'
  if(/[<>:"/\\|?*\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/.test(s))return 'Use a file name without path separators or reserved characters.'
  if(/^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]|conin\$|conout\$) *(\.|$)/i.test(s))return 'This name is reserved on Windows.'
  if(norm(s).length>100||new TextEncoder().encode(norm(s)).length>200)return 'Shorten this name.'
  if(s.toLowerCase().endsWith(ext.toLowerCase()))return 'The extension is already included.'
  return ''
}
function check(rows,names){
  const seen=new Map(),errors={}
  for(const r of rows){
    const val=names[r.key],name=norm(r.folder+'/'+val+r.ext).toLowerCase()
    const reason=problem(val,r.ext)
    if(reason)errors[r.key]=reason
    if(seen.has(name))errors[seen.get(name)]=errors[r.key]='Duplicate name in this folder.'
    seen.set(name,r.key)
  }
  return errors
}
function FileRow({r,value,change,issue}){
  const style=r.ext.slice(1).toLowerCase()
  return <div className={'ic-file'+(issue?' invalid':'')}>
    <span className={'ic-type ic-'+style}>{style.toUpperCase()}</span>
    <div className="ic-from"><strong title={r.source}>{r.source}</strong>
      <small title={r.label}>{r.label}{r.size!=null?' · '+bytes(r.size):''}</small></div>
    <div className="ic-edit">
      <div className="ic-box">
        <input aria-label={'Delivery name for '+r.source} aria-invalid={!!issue} value={value}
          onChange={e=>change(e.target.value)} spellCheck={false} title={value+r.ext}/>
        <span>{r.ext}</span>
      </div>
      {issue&&<small className="ic-bad">{issue}</small>}
    </div>
    <button type="button" className="icon" title="Restore suggested name" aria-label={'Reset '+r.source}
      disabled={value===r.stem} onClick={()=>change(r.stem)}><Icon name="RotateCcw" size={15}/></button>
  </div>
}
function trigger(file){
  const a=document.createElement('a')
  a.href=file.url;a.download=file.name
  document.body.append(a);a.click();a.remove()
}

export function Delivery({plan,cancel,setBusy,reload}){
  const [names,setNames]=useState(()=>initial(plan))
  const [folder,select]=useState(''),[title,name]=useState(plan.title)
  const [party,type]=useState('Organisation'),[publisher,setPublisher]=useState('')
  const [reports,include]=useState(true),[review,next]=useState(false)
  const [building,setBuilding]=useState(false),[error,fail]=useState(''),[file,done]=useState(null)
  const list=useRef(null)
  const rows=plan.rows.filter(r=>reports||!r.optional)
  const paths=[...new Set(rows.map(r=>r.folder))].sort()
  const groups=paths.filter(d=>d.startsWith(docs+'/'))
  const visible=folder?paths.filter(d=>d===folder||d.startsWith(folder+'/')):paths
  const issues=check(rows,names),errCount=Object.keys(issues).length
  const linkCount=rows.filter(r=>r.role==='linkset').length
  const archive=title.replace(/\.icdd$/i,'')
  const invalid=problem(archive,'.icdd')
  const blocked=!!(building||invalid||errCount||!publisher.trim())
  const count=rows.length+1
  function go(dir){
    select(dir);if(list.current)list.current.scrollTop=0
  }
  function edit(){next(false);go('');fail('');done(null)}
  function nav(dir,label,icon,num,child=false){
    const warn=rows.some(r=>(!dir||r.folder===dir||r.folder.startsWith(dir+'/'))&&issues[r.key])
    return <button type="button" key={dir} aria-pressed={folder===dir} className={child?'ic-child':''} onClick={()=>go(dir)}>
      <Icon name={icon} size={child?14:17}/><span>{label}</span>
      {warn?<i className="ic-bad">!</i>:<small>{num}</small>}
    </button>
  }
  async function create(){
    if(blocked||!review)return
    fail('');setBusy('Creating ICDD…');setBuilding(true)
    try{
      const result=await createDelivery({container_id:plan.container_id,ticket:plan.ticket,
        names:Object.fromEntries(rows.map(r=>[r.key,names[r.key]])),title:archive,
        publisher:publisher.trim(),party,reports,confirmed:true})
      done(result);trigger(result)
    }catch(e){fail(e.message)}
    finally{setBusy('');setBuilding(false)}
  }
  useEffect(()=>()=>{if(file)setTimeout(()=>URL.revokeObjectURL(file.url),30000)},[file])
  return <>
    <div className="ic-head">
      <div className="hc-row"><span className="hc-logo"><Icon name={file?'CircleCheck':'FileBox'} size={22}/></span>
        <div><h2 id="hc-title">{file?'ICDD file created':'Create ICDD'}</h2>
          <small>{plan.container_id} · ISO 21597-1:2020</small></div>
        <span className="stretch"/>
        {!file&&<div className="ic-steps"><b className={!review?'on':''}>1 &nbsp; Files</b>
          <Icon name="ChevronRight" size={15}/><b className={review?'on':''}>2 &nbsp; Confirm</b></div>}
        <button className="icon" aria-label="Back to containers" disabled={building} onClick={cancel}><Icon name="X"/></button>
      </div>
      {!file&&<fieldset disabled={building} className="ic-settings">
        <label>Container name<div className="ic-box">
          <input id="ic-title" value={title} onChange={e=>name(e.target.value.replace(/\.icdd$/i,''))} aria-label="Container name" aria-invalid={!!invalid}/>
          <span>.icdd</span></div>{invalid&&<small className="ic-bad">{invalid}</small>}
        </label>
        <label>Publisher type<select aria-label="Publisher type" value={party} onChange={e=>type(e.target.value)}>
          <option>Organisation</option><option>Person</option></select></label>
        <label>Published by<input value={publisher} id="ic-who" aria-label="Published by" maxLength={240} onChange={e=>setPublisher(e.target.value)}
          placeholder={party==='Organisation'?'Organisation name':'Full name'} required/></label>
      </fieldset>}
    </div>
    {error&&<div className="hc-alert" role="alert">{error} <button className="ic-reload" onClick={async()=>{
      try{await reload();fail('')}catch(e){fail(e.message)}}}>Reload preview</button></div>}
    {file?<div className="ic-complete">
      <Icon name="CircleCheck" size={40}/><h3>{file.name}</h3>
      <p>{count} files · {linkCount} linksets · {plan.links.toLocaleString()} links</p>
      <p>Archive, document references and link endpoints checked. The download has started.</p>
      <button className="outline" onClick={()=>trigger(file)}><Icon name="Download" size={16}/>Download again</button>
    </div>:!review?<div className="ic-main">
      <div className="ic-nav">
        {nav(compare,'Compare layouts','Files',plan.rows.length+1)}
        <div className="ic-caption">DELIVERY STRUCTURE</div>
        {nav('','All files','FileBox',count)}
        {nav('Index.rdf','Index.rdf','FileCode2',1)}
        {nav(ont,ont,'Folder',0)}
        {nav(docs,docs,'FolderOpen',rows.length-linkCount)}
        {groups.map(d=>nav(d,d.slice(docs.length+1),'Folder',rows.filter(r=>r.folder===d).length,true))}
        {nav(links,links,'Folder',linkCount)}
      </div>
      {folder===compare?<div className="ic-table ic-compare">
        <div className="ic-pair ic-comparehead"><b>Current ZIP structure</b><b>{archive}.icdd</b></div>
        <div className="ic-scroll">
          <div className="ic-pair"><span>Index.rdf</span><span>Index.rdf <small>· Rebuilt</small></span></div>
          <div className="ic-pair"><small>New folder</small><span>Ontology resources/</span></div>
          {[...plan.rows].sort((a,b)=>a.original.localeCompare(b.original)).map(r=>
            <div className="ic-pair" key={r.key}>
              <span>{r.original.slice(0,-r.source.length)}<b>{r.source}</b></span>
              <span>{r.optional&&!reports?<small>Excluded from this delivery</small>:
                <>{r.folder}/<b>{names[r.key]}{r.ext}</b></>}</span>
            </div>)}
        </div>
      </div>:<div className="ic-table">
        <div className="ic-col"><span>Workspace file</span><span>Delivery file name</span></div>
        <div className="ic-scroll" ref={list}>
          {(!folder||folder==='Index.rdf')&&<div className="ic-fixed"><Icon name="FileCode2" size={17}/>
            <strong>Index.rdf</strong><small>Generated at the root · fixed name</small></div>}
          {(!folder||folder===ont)&&<div className="ic-fixed"><Icon name="Folder" size={17}/>
            <strong>Ontology resources</strong><small>Empty · ISO ontologies referenced by IRI</small></div>}
          {visible.map(path=><React.Fragment key={path}>
            <div className="ic-section"><Icon name="FolderOpen" size={15}/>{path}</div>
            {rows.filter(r=>r.folder===path).map(r=><FileRow key={r.key} r={r} value={names[r.key]}
              issue={issues[r.key]} change={v=>setNames({...names,[r.key]:v})}/>)}
          </React.Fragment>)}
        </div>
      </div>}
    </div>:<div className="ic-review">
      <div className="ic-reviewtop"><b>{count} files · {linkCount} linksets · {plan.links.toLocaleString()} links</b>
        <span>Original documents remain unchanged.</span></div>
      <p>Source files and historical reports retain their original contents. File names inside them may refer to the workspace. The new index uses the delivery names.</p>
      {!!plan.notices.length&&<details className="ic-warnings"><summary>Review notes from the result files ({plan.notices.length})</summary>
        {plan.notices.map(t=><p key={t}>{t}</p>)}</details>}
      <div className="ic-path"><Icon name="FileCode2"/>Index.rdf</div>
      <div className="ic-path"><Icon name="Folder"/>Ontology resources/ <small>External ontology references</small></div>
      {paths.map(path=><React.Fragment key={path}>
        <div className="ic-section"><Icon name="FolderOpen" size={16}/>{path}</div>
        {rows.filter(r=>r.folder===path).map(r=><div className="ic-path" key={r.key}>
          <Icon name="FileText" size={15}/>{norm(names[r.key])+r.ext}</div>)}
      </React.Fragment>)}
    </div>}
    <div className="hc-actions hc-row ic-foot">
      {file?<><button className="outline" onClick={edit}>Edit and create another</button>
        <span className="stretch"/><button className="primary" onClick={cancel}>Done</button></>:<>
        {!review&&<label><input type="checkbox" checked={reports} onChange={e=>{include(e.target.checked);go('')}}/>Include reports and name map</label>}
        <span className="stretch"/>
        {building?<span role="status">Writing and checking files…</span>:errCount?
          <button className="ic-bad" onClick={()=>{go('');requestAnimationFrame(()=>list.current?.querySelector('[aria-invalid=true]')?.focus())}}>{errCount} names to fix</button>:
          !publisher.trim()?<small>Enter a publisher to continue.</small>:!review?<small>Changes apply to this export only.</small>:null}
        <button className="outline" disabled={building} onClick={review?edit:cancel}>{review?'Back to files':'Cancel'}</button>
        {review?<button className="primary" id="ic-confirm" disabled={blocked} onClick={create}>
          <Icon name="Download" size={16}/>Confirm &amp; create</button>:
          <button className="primary" id="ic-review" disabled={blocked} onClick={()=>{next(true);fail('')}}>
            Review delivery<Icon name="ChevronRight" size={15}/></button>}
      </>}
    </div>
  </>
}
