import {activeContainer} from '../containers/api.js'
async function request(route,payload,signal){
  const response=await fetch('/api/rdf/'+route,{signal,cache:'no-store',
    method:payload?'POST':'GET',headers:payload?{'Content-Type':'application/json'}:{},
    body:payload?JSON.stringify(payload):undefined})
  const json=await response.json().catch(()=>null)
  if(!response.ok||!json)throw Error(typeof json?.detail==='string'?json.detail:json?.detail?.[0]?.msg||'Could not open the RDF graph.')
  return json
}
export const engine=()=>request('engine')
export const convert=id=>request('convert',{file_id:id,container_id:activeContainer()})
export const linkset=run=>request('linksets/'+run,{})
export const search=(files,query,signal)=>request('search',{files,query},signal)
export const view=(files,settings,signal)=>request('view',{files,...settings},signal)
export const links=(files,query,offset,signal)=>request('links',{files,query,offset},signal)
export const original=id=>'/api/files/'+id+'/original'

// 只持久化文件 ID。再次打开时由工作区解析实际副本。
export function openGraph(group,settings={}){
  return {...group[0],graphs:group.map(f=>f.id),...settings}
}
