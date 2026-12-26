import {icons} from '../assets/icons.js'
export const $=(s,root=document)=>root.querySelector(s)
export const esc=s=>String(s??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]))
export const icon=(name,size=18)=>'<svg width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[name]+'</svg>'
export const btn=(id,name,title,cls='')=>'<button class="icon '+cls+'" data-action="'+id+'" aria-label="'+esc(title)+'" title="'+esc(title)+'">'+icon(name)+'</button>'
export const fileIcon=f=>'<span class="fileIcon '+f.kind+'">'+icon(f.kind==='rdf'?'Waypoints':({IFC:'Box',INP:'Layers',XLSX:'FileSpreadsheet',JSON:'FileJson'})[f.format]||'Sheet',19)+'</span>'
export const bytes=n=>n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KB':(n/1048576).toFixed(2)+' MB'
export const num=n=>n.toLocaleString('en-US')
export function rows(pairs){
  return '<dl>'+pairs.map(([key,val])=>'<div><dt>'+esc(key)+'</dt><dd>'+esc(val)+'</dd></div>').join('')+'</dl>'
}
export function toast(msg,error=false){
  const t=document.createElement('div')
  t.className='toast'+(error?' danger':'')
  t.innerHTML=icon(error?'CircleAlert':'CircleCheck')+'<span>'+esc(msg)+'</span>'+icon('X',15)
  t.onclick=()=>t.remove()
  $('#toasts').append(t)
  setTimeout(()=>t.remove(),error?11000:3300)
}
export function modal(title,body){
  const d=$('#dialog')
  $('#content').innerHTML='<div class="sectTitle"><strong>'+esc(title)+'</strong>'+btn('close','X','Close')+'</div>'+body
  d.querySelector('[data-action=close]').onclick=()=>d.close()
  d.showModal()
  return d
}
export function inspector(label,body){
  const panel=$('#panel')
  panel.innerHTML='<div class="sectTitle"><strong>'+esc(label)+'</strong>'+btn('collapse','PanelRightClose','Hide details')+'</div><div id="details">'+body+'</div>'
  panel.querySelector('button').onclick=()=>$('#layout').classList.add('no-right')
}
