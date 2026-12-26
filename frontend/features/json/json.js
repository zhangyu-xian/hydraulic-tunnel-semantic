import {$,esc,icon,inspector,num,rows,bytes,btn} from '../../ui/components.js'
export function jsonView({file,data,stage}){
  const lines=data.text.split('\n')
  let ids,page
  $('#tag').textContent='JSON'
  $('#tools').innerHTML='<div class="block"><div class="miniTitle">Document</div><p class="help">Formatted JSON preview. Filtering shows only matching lines and preserves their display numbers.</p></div>'
  inspector('Inspector','<div class="block">'+rows([['Format','JSON'],['Size',bytes(file.size)],['Lines',num(lines.length)]])+'</div>')
  stage.innerHTML='<div class="dataView"><div class="dataBar"><label class="search">'+icon('Search')+'<input type="search" aria-label="Search JSON" placeholder="Filter lines"></label></div><div class="scroll jsonLines"></div><div class="dataBar pager"><span id="page"></span><span class="stretch"></span>'+btn('prev','ChevronLeft','Previous page')+btn('next','ChevronRight','Next page')+'</div></div>'
  const step=500
  function draw(){
    const pages=Math.max(1,Math.ceil(ids.length/step))
    $('.jsonLines').innerHTML=ids.slice(page*step,(page+1)*step).map(i=>'<div><span>'+(i+1)+'</span><code>'+esc(lines[i])+'</code></div>').join('')||'No matching lines'
    $('.jsonLines').scrollTop=0
    $('#page').textContent='Page '+(page+1)+' of '+pages
    $('[data-action=prev]').disabled=page===0
    $('[data-action=next]').disabled=page+1>=pages
    $('#status').innerHTML='<i></i>'+num(ids.length)+' lines'
  }
  $('[data-action=prev]').onclick=()=>{page--;draw()}
  $('[data-action=next]').onclick=()=>{page++;draw()}
  function update(){
    page=0
    const query=$('.dataBar input').value.toLowerCase()
    ids=lines.map((_,i)=>i).filter(i=>!query||lines[i].toLowerCase().includes(query));draw()
  }
  $('.dataBar input').oninput=update;update()
}
