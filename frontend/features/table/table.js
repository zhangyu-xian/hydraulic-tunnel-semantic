import {$,esc,btn,icon,inspector,num,rows,bytes} from '../../ui/components.js'

// 只渲染当前页；筛选、排序使用行索引，保留原始行次序及字符串编号。
export function table({data,file,stage}){
  const step=100
  const cmp=new Intl.Collator('en',{numeric:true,sensitivity:'base'})
  let current,ids,page,sort,dir,selected
  $('#tag').textContent=file.format
  $('#tools').innerHTML='<div class="sectTitle"><strong>Sheets</strong><span class="count">'+data.sheets.length+'</span></div><div class="sheets">'+data.sheets.map((s,i)=>'<button data-sheet="'+i+'">'+icon('Table2',16)+'<span class="clip">'+esc(s.name)+'</span><small>'+num(s.rows.length)+'</small></button>').join('')+'</div>'
  stage.innerHTML='<div class="dataView"><div class="dataBar"><strong class="clip" id="sheet"></strong><span class="stretch"></span><label class="search">'+icon('Search',16)+'<input aria-label="Filter rows" type="search" placeholder="Filter rows"></label></div><div class="scroll"><table></table></div><div class="dataBar pager"><span id="range"></span><span class="stretch"></span>'+btn('prev','ChevronLeft','Previous page')+'<span id="page"></span>'+btn('next','ChevronRight','Next page')+'</div></div>'
  const filter=$('.dataBar input')
  function details(){
    if(selected!=null){
      inspector('Row details','<div class="block"><div class="miniTitle">Record '+(selected+1)+'</div>'+rows(current.columns.map((v,i)=>[v,current.rows[selected][i]||'—']))+'</div>')
    }else{
      inspector('Inspector','<div class="block"><div class="miniTitle">Worksheet</div><div class="headline">'+esc(current.name)+'</div><div class="subline">'+esc(file.name)+'</div></div><div class="block">'+rows([['File size',bytes(file.size)],['Records',num(current.total??current.rows.length)],['Columns',current.columns.length],['Sheets',data.sheets.length]])+'</div><div class="block"><p class="help">Select a row to inspect all fields. Click a column heading to sort. The first non-empty row is used for column names.</p></div>')
    }
  }
  function draw(){
    const first=page*step,last=Math.min(ids.length,first+step)
    const count=Math.max(1,Math.ceil(ids.length/step))
    $('table').innerHTML='<thead><tr><th>#</th>'+current.columns.map((c,i)=>'<th><button data-sort="'+i+'">'+esc(c)+icon(sort===i?(dir===1?'ArrowUp':'ArrowDown'):'ArrowUpDown',13)+'</button></th>').join('')+'</tr></thead><tbody>'+
      ids.slice(first,last).map(n=>'<tr data-record="'+n+'" class="'+(n===selected?'chosen':'')+'"><td>'+(n+1)+'</td>'+current.columns.map((_,i)=>'<td title="'+esc(current.rows[n][i])+'">'+esc(current.rows[n][i])+'</td>').join('')+'</tr>').join('')+
      (ids.length?'':'<tr><td colspan="'+(current.columns.length+1)+'">No records found</td></tr>')+'</tbody>'
    $('#range').textContent=(ids.length?num(first+1)+' – '+num(last):'0')+' of '+num(ids.length)+' records'
    $('#page').textContent=(page+1)+' / '+count
    $('[data-action=prev]').disabled=!page
    $('[data-action=next]').disabled=page+1>=count
    $('.scroll').scrollTop=0
    $('#status').innerHTML='<i></i>'+num(ids.length)+' records · '+current.columns.length+' columns'
  }
  function update(){
    page=0;selected=null
    const text=filter.value.toLowerCase().trim()
    ids=current.rows.map((_,i)=>i).filter(i=>!text||current.rows[i].some(x=>x.toLowerCase().includes(text)))
    if(sort!==null){
      const numeric=ids.every(i=>Number.isFinite(Number(current.rows[i][sort])))
      ids.sort((i,j)=>{
        const a=current.rows[i][sort]||'',b=current.rows[j][sort]||''
        return dir*(numeric?Number(a)-Number(b):cmp.compare(a,b))
      })
    }
    draw();details()
  }
  function sheet(n){
    current=data.sheets[n]
    sort=null;dir=1;filter.value=''
    $('#sheet').textContent=current.total>current.rows.length?'Sample · '+num(current.rows.length)+' of '+num(current.total):current.name
    document.querySelectorAll('[data-sheet]').forEach((b,i)=>b.classList.toggle('active',i===n))
    $('.scroll').scrollLeft=0
    update()
  }
  $('.sheets').onclick=e=>{const b=e.target.closest('button');if(b)sheet(+b.dataset.sheet)}
  $('[data-action=prev]').onclick=()=>{page--;draw()}
  $('[data-action=next]').onclick=()=>{page++;draw()}
  $('table').onclick=e=>{
    const b=e.target.closest('[data-sort]'),r=e.target.closest('[data-record]')
    if(b){
      dir=sort===+b.dataset.sort?-dir:1
      sort=+b.dataset.sort;update()
    }
    if(r){
      document.querySelector('.chosen')?.classList.remove('chosen')
      selected=+r.dataset.record
      r.classList.add('chosen');details();$('#layout').classList.remove('no-right')
    }
  }
  filter.oninput=update
  sheet(0)
  $('#hints').textContent=current.total>current.rows.length?'Filter and sort cover this sample only':'Read-only preview'
}
