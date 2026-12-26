// 显示层校验只用于提示。服务端在生成时还会重读 IFC，复核文件摘要。
export function binding(info, selected, side){
  const alias=info.plan.linkset[side+'_document']
  const spec=info.plan.documents[alias]
  const file=info.files.find(f=>f.id===selected[side])
  const fits=f=>spec.sha256?f.sha256===spec.sha256.toLowerCase():f.name===spec.filename
  const valid=!!file&&fits(file)
  let note
  if(valid) note=spec.sha256?'SHA-256 verified':'Name only · no hash'
  else if(file) note=spec.sha256?'SHA-256 mismatch':'File name mismatch'
  else if(info.files.some(fits)) note='Select a workspace copy'
  else if(spec.sha256&&info.files.some(f=>f.name===spec.filename)) note='Same name, different SHA-256'
  else note='Add the required IFC file'
  return {alias,spec,file,valid,note}
}
export const matches=(row,term)=>{
  if(!term.trim())return true
  const ends=[row.source,row.target].flat()
  const values=[row.id,...(row.rule_ids||[row.rule_id]),row.value,row.reason,...Object.values(row.values||{}),
    ...ends.flatMap(e=>[e.name,e.global_id,e.entity,'#'+e.step])]
  return values.filter(Boolean).join(' ').toLowerCase().includes(term.trim().toLowerCase())
}
