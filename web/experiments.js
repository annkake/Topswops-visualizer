import { API } from './shared-config.js?v=ts1024';

const $ = id => document.getElementById('ex'+id);
const fmt = x => x.toLocaleString('ja-JP');
const stamp = t => new Date(t*1000).toLocaleString('ja-JP',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
let active=false, syncing=false, run='', events=[], beats=[], visible=[];
const get = async path => {
  const r = await fetch(API+path,{cache:'no-store',redirect:'error',signal:AbortSignal.timeout(15000)});
  if (!r.ok) throw Error(String(r.status));
  return r.json();
};
function element(tag,txt){
  const el=document.createElement(tag);el.textContent=txt;return el;
}
function graphic(parent,h,w=900){
  const el=document.createElementNS('http://www.w3.org/2000/svg','svg');
  el.setAttribute('viewBox','0 0 '+w+' '+h);
  el.setAttribute('aria-label',parent.parentElement.querySelector('h3').textContent);
  parent.replaceChildren(el);
  function add(type,attrs,txt){
    const x=document.createElementNS(el.namespaceURI,type);
    for(const [k,v] of Object.entries(attrs))x.setAttribute(k,v);
    if(txt!==undefined)x.textContent=txt;
    el.append(x);return x;
  }
  function text(x,y,t,anchor='start'){
    return add('text',{x,y,fill:'#455e56','font-size':14,'text-anchor':anchor},t);
  }
  return {el,add,text};
}
function chart(id,labels,values,bars){
  const {el,add,text}=graphic($(id),245);
  const max=Math.max(1,...values),x=i=>100+778*(bars?(i+.5)/values.length:i/Math.max(1,values.length-1)),y=v=>204-v/max*178;
  const ticks=Math.min(4,max);
  for(let k=0;k<=ticks;k++){
    const v=Math.round(k*max/ticks);
    add('path',{d:'M96 '+y(v)+' H886',stroke:'#d6dcd2'});
    text(89,y(v)+5,fmt(v),'end');
  }
  const points=values.map((v,i)=>[x(i),y(v)]);
  if(!bars)add('polyline',{points:points.join(' '),fill:'none',stroke:'#14715d','stroke-width':2,'stroke-linejoin':'round'});
  values.forEach((v,i)=>{
    const w=590/values.length;
    if(bars)add('rect',{x:x(i)-w/2,y:y(v),width:w,height:204-y(v),fill:'#206551'});
    else if(values.length<30)add('circle',{cx:x(i),cy:y(v),r:4,fill:'#14715d'});
    if(i%Math.ceil(values.length/(bars?8:13))===0 || (!bars&&i===values.length-1&&values.length>30))
      text(x(i),230,labels[i],'middle');
  });
  const dot=add('circle',{r:5,fill:'#eb793c',visibility:'hidden'});
  const tip=add('text',{x:886,y:16,'font-size':14,'text-anchor':'end',fill:'#173f36'});
  el.onpointermove=el.onpointerdown=e=>{
    const bounds=el.getBoundingClientRect(),frac=((e.clientX-bounds.left)*900/bounds.width-100)/778;
    const i=Math.max(0,Math.min(values.length-1,Math.round(bars?frac*values.length-.5:frac*(values.length-1))));
    dot.setAttribute('cx',x(i));dot.setAttribute('cy',y(values[i]));dot.setAttribute('visibility','visible');
    tip.textContent=(bars?'':'N=')+labels[i]+'   +'+fmt(values[i])+' 手';
    if(!bars)$('Point').textContent=tip.textContent;
  };
}
function timeline(lo,hi){
  const names=[...new Set(['lab-common','lab','home',...beats.map(x=>x.pc)])];
  const {text,add}=graphic($('Timeline'),names.length*42+42);
  const x=t=>135+(t-lo)*745/Math.max(1,hi-lo);
  names.forEach((pc,i)=>{
    const y=i*42+12;const list=beats.filter(b=>b.pc===pc&&b.ts<hi);
    text(4,y+16,pc);
    add('rect',{x:135,y,width:745,height:18,rx:4,fill:'#edf1e9'});
    let last=0;
    list.forEach((a,j)=>{
      const start=Math.max(a.ts,lo),end=Math.min(hi,a.ts+150,list[j+1]?.ts??hi);
      if(end<=start||a.state!=='running')return;
      add('rect',{x:x(start),y,width:Math.max(.7,x(end)-x(start)),height:18,fill:['#155743','#287383','#c97437'][i%3]});
      if(end===hi)last=a.workers;
    });
    text(4,y+33,last?last+' worker':'応答なし・停止');
  });
  for(let j=0;j<=5;j++)text(135+149*j,names.length*42+30,stamp(lo+(hi-lo)*j/5),j===5?'end':'middle');
}
// Prime searches report their latest progress even when no record changes.
function showPrime(data){
  let panel=$('Prime');
  if(!panel){
    panel=document.createElement('article');panel.id='exPrime';$('Summary').after(panel);
  }
  panel.hidden=false;
  const sizes=new Map(),records=new Map(data.records.map(x=>[x.n,x.score]));
  for(const d of data.progress){
    for(const r of d.sizes){
      const x=sizes.get(r.n)||{trials:0,best:-1};
      x.trials+=r.trials;x.best=Math.max(x.best,r.best);sizes.set(r.n,x);
    }
  }
  const now=Math.floor(Date.now()/1000);
  const live=data.progress.filter(x=>x.state==='running'&&now-x.ts<=150);
  const attempts=data.progress.reduce((a,x)=>a+x.trials,0),nodes=data.progress.reduce((a,x)=>a+x.nodes,0);
  const workers=live.reduce((a,x)=>a+x.active,0);
  const heading=element('h3','素数専用探索（最新累積統計）');
  const info=element('p',fmt(attempts)+' 試行 / '+fmt(nodes)+' 逆手評価 / '+fmt(workers)+' worker 稼働');
  const status=element('p',data.progress.map(x=>x.pc+' '+(x.state==='running'&&now-x.ts>150?0:x.active)+'/'+x.workers+' worker ・ '+(x.state==='running'&&now-x.ts>150?'応答なし':x.state)+' ・ '+stamp(x.ts)).join(' / ')||'まだ専用探索の応答がありません。');
  const note=element('p','公開記録は2026-12-22時点のAZsPCs。候補は本実験で返った値、共有記録は現在のD1。時間範囲の選択には連動しません。');
  note.className='hint';
  const scroll=document.createElement('div');scroll.className='ex-scroll';
  const table=document.createElement('table'),head=document.createElement('thead'),tr=document.createElement('tr');
  for(const label of ['N','公開記録','共有記録','探索候補','公開との差（候補）','試行回数'])tr.append(element('th',label));
  head.append(tr);table.append(head);
  const body=document.createElement('tbody');
  for(const [n,score] of Object.entries(data.public_scores).map(([n,s])=>[Number(n),s]).sort((a,b)=>a[0]-b[0])){
    const x=sizes.get(n)||{trials:0,best:-1},delta=x.best-score;
    const row=document.createElement('tr');
    [n,fmt(score),records.has(n)?fmt(records.get(n)):'—',x.best<0?'—':fmt(x.best),
      x.best<0?'—':(delta>0?'+':'')+fmt(delta),fmt(x.trials)].forEach(t=>row.append(element('td',String(t))));
    body.append(row);
  }
  table.append(body);scroll.append(table);
  panel.replaceChildren(heading,info,status,note,scroll);
}
function render(){
  const now=Math.floor(Date.now()/1000)+1;
  const lo=$('From').value?Date.parse($('From').value)/1000:Math.min(events[0]?.ts??now-1,beats[0]?.ts??now-1);
  const hi=$('To').value?Math.min(Date.parse($('To').value)/1000,now):now;
  $('Save').disabled=true;
  if(!(hi>lo)||hi-lo>366*86400){
    $('State').textContent='開始と終了を確認してください（最大366日）。';
    for(const id of ['Summary','Methods','Timeline','Hours','N'])$(id).replaceChildren();
    return;
  }
  visible=events.filter(e=>e.ts>=lo&&e.ts<hi);
  const ns=Array(1025).fill(0),methods=new Map(),h0=Math.floor(lo/3600),hours=Array(Math.ceil(hi/3600)-h0).fill(0);
  let sum=0;
  function method(m){
    if(!methods.has(m))methods.set(m,[0,0,0,0]);
    return methods.get(m);
  }
  for(const e of visible){
    const g=e.score-e.before;
    sum+=g;ns[e.n]+=g;hours[Math.floor(e.ts/3600)-h0]+=g;
    method(e.method)[0]++;method(e.method)[1]+=g;method(e.root)[2]+=g;
    if(e.depth)method(e.root)[3]+=g;
  }
  $('Summary').replaceChildren();
  for(const [a,b] of [['合計改善量','+'+fmt(sum)+' 手'],['改善したN',ns.filter(Boolean).length+(run.endsWith('-prime')?' / 17':'')],['記録更新',fmt(visible.length)+' 回']]){
    const div=element('div',a);div.append(element('strong',b));$('Summary').append(div);
  }
  timeline(lo,hi);
  chart('Hours',hours.map((_,i)=>stamp((h0+i)*3600)),hours,true);
  const mode=$('Range').value;
  const list=ns.map((_,i)=>i).filter(n=>n>=22&&(mode==='prime'?n<=100&&Array.from({length:Math.floor(Math.sqrt(n))-1},(_,i)=>i+2).every(i=>n%i):mode==='high'?n>512:mode==='low'?n<=512:true));
  chart('N',list,list.map(n=>ns[n]),false);
  $('Point').textContent='グラフの点を選択して改善量を確認できます。';
  $('Methods').replaceChildren();
  for(const [m,values] of [...methods].sort((a,b)=>b[1][1]-a[1][1])){
    const tr=document.createElement('tr');tr.append(element('td',m));
    values.forEach(v=>tr.append(element('td',fmt(v))));$('Methods').append(tr);
  }
  $('Save').disabled=!visible.length;
}
async function sync(){
  if(syncing||!active||document.hidden)return;
  syncing=true;
  try{
    const list=(await get('/sessions')).runs;
    if(!list.length){$('State').textContent='まだ実験がありません。';return;}
    const choice=$('Run').value||list[0].run;
    $('Run').replaceChildren(...list.map(x=>new Option(x.run,x.run)));
    if(list.some(x=>x.run===choice))$('Run').value=choice;
    if(run!==$('Run').value){
      run=$('Run').value;events=[];beats=[];if($('Prime'))$('Prime').hidden=true;
      $('Range').value=run.endsWith('-prime')?'prime':'all';
      $('From').value=$('To').value='';$('Save').disabled=true;
      for(const id of ['Summary','Methods','Timeline','Hours','N'])$(id).replaceChildren();
    }
    let more=true;
    while(more&&active&&run===$('Run').value){
      const data=await get('/stats?run='+encodeURIComponent(run)+'&since='+(events.at(-1)?.id||0)+'&beat='+(beats.at(-1)?.id||0));
      events.push(...data.events);beats.push(...data.beats);
      more=data.events.length===500||data.beats.length===500;
      if(more)$('State').textContent=fmt(events.length)+' 件を取得中…';
    }
    if(active&&run===$('Run').value){
      $('State').textContent='最終取得 '+new Date().toLocaleTimeString('ja-JP')+' ・ 30秒ごとに再取得';
      render();
      if(run.endsWith('-prime')){
        try{
          const data=await get('/prime-progress?run='+encodeURIComponent(run));
          if(active&&run===$('Run').value)showPrime(data);
        }catch{ $('State').textContent+=' ・ 素数進捗の取得に失敗'; }
      }
    }
  }catch{$('State').textContent='統計の取得に失敗しました。自動で再試行します。';}
  finally{syncing=false;if(active&&run&&run!==$('Run').value)void sync();}
}
$('Now').onclick=$('Run').onchange=sync;
$('From').onchange=$('To').onchange=$('Range').onchange=render;
$('All').onclick=()=>{$('From').value=$('To').value='';render();};
$('Save').onclick=()=>{
  const keys=['ts','pc','n','before','score','method','root','depth'];
  const raw=[keys.join(',')+',gain',...visible.map(e=>[...keys.map(k=>e[k]),e.score-e.before].join(','))].join('\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([raw],{type:'text/csv'}));a.download=run+'-events.csv';a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
setInterval(sync,30000);
export function experiments(on){active=on;if(on)void sync();}
