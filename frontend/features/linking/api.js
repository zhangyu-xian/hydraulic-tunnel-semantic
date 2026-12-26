// 文件导入仍走工作区 API。此处只发送文件 ID，不接受路径、脚本或查询字符串。
const base='/api/linksets'
async function request(path='',payload,method=payload?'POST':'GET'){
  const r=await fetch(base+path,{method,headers:payload?{'Content-Type':'application/json'}:{},
    body:payload?JSON.stringify(payload):undefined,cache:'no-store'})
  const json=await r.json().catch(()=>null)
  if(!r.ok || !json) throw Error(typeof json?.detail==='string'?json.detail:'Linking request failed ('+r.status+').')
  return json
}
export const inspect=rules_file=>request('/inspect',{rules_file})
export const generate=(rules_file,selected,rules_sha256)=>request('',{rules_file,rules_sha256,from_file:selected.from,to_file:selected.to})
export const history=()=>request()
export const result=id=>request('/'+id)
export const remove=id=>request('/'+id,null,'DELETE')
export const download=(id,name)=>base+'/'+id+'/download/'+name
