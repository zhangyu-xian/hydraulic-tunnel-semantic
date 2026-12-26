// 选定容器在当前标签页内生效，允许不同标签页独立操作不同项目。
const key='hy-tunnel-active-container'
export const activeContainer=()=>sessionStorage.getItem(key)||'default'
export const selectContainer=id=>sessionStorage.setItem(key,id)
export const query=(id=activeContainer())=>'?container_id='+encodeURIComponent(id)
export const download=(action,id)=>'/api/containers/'+action+query(id)

async function request(path,body){
  const r=await fetch('/api/containers'+path,body?{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
  }:{cache:'no-store'})
  const value=await r.json().catch(()=>null)
  if(!r.ok||!value)throw Error(typeof value?.detail==='string'?value.detail:value?.detail?.[0]?.msg||'Could not load this container.')
  return value
}
export const list=()=>request('')
export const view=id=>request('/view'+query(id))
export const create=container_id=>request('',{container_id})
export const attach=(container_id,file_id)=>request('/add',{container_id,file_id})
export const graph=container_id=>request('/graph',{container_id})

export const deliveryPlan=id=>request('/icdd/preview'+query(id))
export async function createDelivery(payload){
  const r=await fetch('/api/containers/icdd',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
  if(!r.ok){
    const e=await r.json().catch(()=>({}))
    throw Error(typeof e.detail==='string'?e.detail:e.detail?.[0]?.msg||'Could not create the ICDD file.')
  }
  const header=r.headers.get('Content-Disposition')||''
  const encoded=header.match(/filename\*=utf-8''(.+)/i)
  const name=encoded?decodeURIComponent(encoded[1]):header.match(/filename="([^"]+)"/i)?.[1]||payload.title+'.icdd'
  return {url:URL.createObjectURL(await r.blob()),name}
}
