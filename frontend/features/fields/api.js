import {openGraph} from '../rdf/api.js'

const base='/api/fields'
async function request(path,body,signal,binary=false,method=body?'POST':'GET'){
  const res=await fetch(base+path,{signal,method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined})
  if(!res.ok){
    const {detail}=await res.json().catch(()=>({}))
    throw Error(typeof detail==='string'?detail:detail?.[0]?.msg||'Could not load the selected results.')
  }
  if(binary)return new Float64Array(await res.arrayBuffer())
  return res.json()
}
export const history=signal=>request('',null,signal)
export const report=(id,signal)=>request('/'+id,null,signal)
export const remove=id=>request('/'+id,null,null,false,'DELETE')
export const check=q=>request('/check',q)
export const generate=q=>request('/generate',q)
export const values=(id,q,signal)=>request('/'+id+'/values',q,signal,true)
export const probe=(id,q,signal)=>request('/'+id+'/probe',q,signal)
export const download=id=>base+'/'+id+'/download'
export async function graph(id,publish,back){
  const group=await request('/'+id+'/graph',{})
  publish(group)
  return openGraph(group,{graphMode:'raw',graphFocus:group[0].field_focus,returnTo:back})
}
