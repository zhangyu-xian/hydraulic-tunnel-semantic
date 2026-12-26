// 预检与提交共用同一组参数，切换输入后不复用此前的票据。
export async function meshRequest(action,options){
  const r=await fetch('/api/mesh/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(options)})
  const data=await r.json().catch(()=>({}))
  if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:data.detail?.[0]?.msg||'Unable to process the selected mesh.')
  return data
}
export const original=id=>'/api/files/'+id+'/original'
