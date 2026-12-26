import React from 'react'
import {eligible,roles,suggested} from './project.js'

function Choice({role,files,draft,change}) {
  const options=files.filter(f=>eligible(f,role))
  const source=role==='input_ifc'
  const lost=draft.missing[role]
  const selected=draft.refs[role]
  const invalid=lost || (selected&&!options.find(f=>f.id===selected))
  function pick(id) {
    const refs={...draft.refs}, missing={...draft.missing}
    delete missing[role]
    if (id) refs[role]=id
    else delete refs[role]
    const updates={refs,missing}
    if (source && id && (!draft.project || !draft.output)) updates.output=suggested(options.find(f=>f.id===id))
    change(updates)
  }
  return <label className={'cv-field'+(invalid?' invalid':'')}>
    <span>{roles[role] || 'Source model'}{source && <em>IFC 4.3</em>}</span>
    <select title={lost || options.find(f=>f.id===selected)?.name} id={'cv-'+role} value={invalid?'?':selected||''} onChange={e=>pick(e.target.value)}>
      {invalid && <option value="?" disabled>Resolve · {lost||'File removed'}</option>}
      <option value="">{source?'Choose an IFC4.3 file':'Not supplied'}</option>
      {options.map(f=><option value={f.id} key={f.id}>{f.name}{options.filter(o=>o.name===f.name).length>1?' · '+f.id.slice(0,6):''}</option>)}
    </select>
  </label>
}

function Editor({label,value,set,rows=3,hint}) {
  return <label className="cv-field"><span>{label}</span>{hint && <small>{hint}</small>}
    <textarea rows={rows} spellCheck={false} value={value} onChange={e=>set(e.target.value)}/>
  </label>
}
export function Settings({files,draft:d,change,reset,add}) {
  const choice=role=><Choice key={role} role={role} files={files} draft={d} change={change}/>
  const source=files.find(f=>f.id===d.refs.input_ifc)
  const hasGeometry=d.refs.geometry_json || d.refs.recovery_json
  const unmatched=Object.keys(d.missing)
  const legacy=['readiness_json','alignment_geometry_json']
  const legacyOn=legacy.some(k=>d.refs[k]||d.missing[k])
  return <div className="cv-form">
    <div className="cv-sect"><h3>Model files</h3><button className="cv-link" onClick={add}>+ Add files</button></div>
    <div className="cv-grid">
      {choice('input_ifc')}
      <label className="cv-field"><span>Output file <em>IFC 4.4</em></span>
        <input id="cv-output" value={d.output} maxLength={120} placeholder="model_ifc44.ifc" onChange={e=>change({output:e.target.value})}/>
      </label>
    </div>
    {source?.sample ? <p className="cv-note warn">The sample is for viewing only. Import a Revit IFC with an embedded IFC44Semantic mapping.</p>
      : <p className="cv-help">Use an IFC44Semantic export. The converted model is saved as a separate workspace file.</p>}
    {d.project && <div className="cv-note cv-sect"><span>Loaded <b>{d.project}</b> · Review project IDs, coordinates and axes.</span><button className="cv-link" onClick={reset}>Reset</button></div>}
    {unmatched.length>0 && <p className="cv-note warn">Add or select the referenced files. Clear unused optional fields by choosing “Not supplied”.</p>}
    <div className="cv-group">
      <div className="cv-sect"><h3>Supporting files</h3><small>JSON · As required by your export</small></div>
      <div className="cv-grid">{Object.keys(roles).slice(0,4).map(choice)}</div>
      <p className="cv-help">For missing lines or points, use Geometry or Recovery from the same export. Native solids come from the IFC.</p>
      <details className="cv-legacy" key={String(legacyOn)} open={legacyOn||undefined}>
        <summary>Additional inputs</summary><div className="cv-grid">{legacy.map(choice)}</div>
      </details>
    </div>
    <details className="cv-advanced">
      <summary><strong>Coordinates, axes &amp; relationships</strong><small>{d.transform==='identity'?'Identity transform':d.transform==='custom'?'Custom transform':'Transform unset'} · {d.axis==='require'?'Individual axes':d.axis==='confirmed'?'Common axis':'Reference only'}</small></summary>
      <div className="cv-grid">
        <label className="cv-field"><span>Revit internal → IFC world</span>
          <select id="cv-transform" value={d.transform} onChange={e=>change({transform:e.target.value})}>
            <option value="none">Not specified</option><option value="identity">Same origin and axes (identity)</option>
            <option value="custom">Custom 4 × 4 matrix</option></select>
          <small>Use identity only for matching origins and axes.</small>
        </label>
        <label className="cv-field"><span>Structural member axis</span>
          <select id="cv-axis" value={d.axis} onChange={e=>change({axis:e.target.value})}>
            <option value="require">Require individual directions</option><option value="confirmed">Confirmed common direction</option>
            <option value="reference_only">Temporary reference only</option></select>
          <small>Local Z reference for members without a supplied axis.</small>
        </label>
      </div>
      {d.transform==='custom' && <Editor label="Transform matrix · translation in mm" value={d.matrix} set={matrix=>change({matrix})}/>}
      {d.axis!=='require' && <label className="cv-field"><span>Common direction · X, Y, Z</span>
        <input id="cv-direction" value={d.direction} placeholder="X, Y, Z" onChange={e=>change({direction:e.target.value})}/>
        <small>Use the input geometry frame. The direction must not be parallel to the member tangent.</small></label>}
      <Editor label="Axis overrides" value={d.overrides} rows={2} hint="Use by_global_id or by_source_key, with one [X, Y, Z] vector per member." set={overrides=>change({overrides})}/>
      <Editor label="Excavation hosts" value={d.hosts} hint="Map each excavation GlobalId to the host GlobalId for IfcRelVoidsElement." set={hosts=>change({hosts})}/>
      <Editor label="Relationships" rows={6} value={d.relations} hint="Enter a JSON array. Each item needs an IFC relationship entity and its attributes, with endpoint IDs." set={relations=>change({relations})}/>
      <Editor label="Other project settings" value={d.extra} hint="Optional SHA-256 locks, source_global_ids, extra_mappings and legacy context settings." set={extra=>change({extra})}/>
    </details>
    {hasGeometry && d.transform==='none' && <p className="cv-note warn">For Revit internal coordinates, specify the transform above before checking the source.</p>}
    {d.axis==='reference_only' && <p className="cv-note warn">Temporary axis active. Verify section orientation before using this model for analysis.</p>}
  </div>
}
