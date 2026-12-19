'use strict';
function scoreDifference(row, weight) {
  if (!Number.isInteger(weight) || weight < 0 || weight > 10) throw Error('Choose 0–10 points');
  const diff = key => row.priority[key] - row.fifo[key];
  return 10 * diff('correct_on_time') + weight * diff('review_on_time');
}

function summary(trials, weight) {
  const differences = trials.map(row=>scoreDifference(row,weight));
  return {priority:differences.filter(x=>x>0).length, fifo:differences.filter(x=>x<0).length,
    ties:differences.filter(x=>x===0).length, differences};
}

function compare(network, source, dest) {
  if (![source,dest].every(k=>Number.isInteger(k)&&k>=0&&k<7) || source===dest)
    throw Error('Select two distinct actions');
  return ['cadence','fp32','int8'].map(key=>{
    const matrix = network[key].confusion;
    return {
      total:matrix[source].reduce((a,b)=>a+b,0),
      errors:matrix[source][dest],
      hits:matrix.reduce((n,r,i)=>n+r[i],0)
    };
  });
}

function storage(budget, bytes) {
  return bytes>=budget.fp32_bytes ? 'Both representations fit.' :
    bytes>=budget.int8_bytes ? 'Only the packed weight representation fits.' :
    'Neither representation fits.';
}

function start(network, traffic, claims) {
  const ui=id=>document.getElementById(id);
  const el=(tag,text='')=>{const e=document.createElement(tag); e.textContent=text; return e;};
  const put=(id,text)=>{ui(id).textContent=text;};
  const sign=n=>n>0?'+'+n:String(n);
  function table(id,rows) {
    const t=el('table');
    rows.forEach((row,i)=>{
      const tr=el('tr');
      row.forEach((v,j)=>tr.append(el(i&&j?'td':'th',v)));
      t.append(tr);
    });
    ui(id).replaceChildren(t);
  }
  function errorPair() {
    const rows=compare(network,...ui('pair').value.split(',').map(Number));
    const names=['Cadence centroid','Neural FP32','Neural INT8 weights'];
    table('modelrows',[['Model','Total correct','Selected error'],...rows.map((r,i)=>[
      names[i], r.hits+' / '+network.recordings, r.errors+' / '+r.total
    ])]);
    put('detail','Neural vs. centroid across all actions, '+sign(rows[1].hits-rows[0].hits)+' correct. For this particular error, '+sign(rows[1].errors-rows[0].errors)+' mistakes.');
  }
  ui('pair').onchange=errorPair; errorPair();
  const budget=network.budget;
  for(const [name,bytes,cls] of [['Float32',budget.fp32_bytes,''],['INT8 weights',budget.int8_bytes,'packed']]){
    const row=el('div'), meter=el('div'), bar=el('div');
    row.className='chart-label'; row.append(el('span',name),el('span',bytes+' B'));
    meter.className='meter'; bar.className=cls; bar.style.width=(100*bytes/budget.fp32_bytes)+'%';
    meter.append(bar); ui('memory').append(row,meter);
  }
  const fit=()=>{put('bytes',ui('size').value+' bytes');put('fit',storage(budget,+ui('size').value));};
  ui('size').oninput=fit; fit();
  put('flips',network.flips.count+' of '+network.recordings+' decisions changed. Math stays float32. Runtime buffers, speed and power are unmeasured.');
  let selected=0;
  const runs=()=>traffic.cases.find(c=>c.id===ui('traffic').value).trials;
  function focusOrder() {
    const row=runs()[selected], w=+ui('credits').value;
    const fields=[['Correct on time','correct_on_time'],['Review on time','review_on_time'],
      ['Wrong on time','wrong_on_time'],['Late','late'],['Missing','missing']];
    put('trial','Order '+(selected+1)+' of '+traffic.runs);
    table('outcomes',[['Outcome','FIFO','Reviews first'],...fields.map(([n,k])=>[n,row.fifo[k],row.priority[k]])]);
    const d=scoreDifference(row,w);
    put('delta','Reviews first minus FIFO gives '+sign(d)+' points. '+(d===0?'Both policies tie.':d>0?'Reviews first scores higher.':'FIFO scores higher.'));
    for(const b of ui('runs').children) b.setAttribute('aria-pressed',String(+b.textContent===selected+1));
  }
  function rerank() {
    const w=+ui('credits').value, r=summary(runs(),w);
    put('slide',w+' / 10 points');
    put('summary','Reviews first wins '+r.priority+' · FIFO wins '+r.fifo+' · Ties '+r.ties);
    ui('runs').replaceChildren();
    r.differences.forEach((d,i)=>{
      const btn=el('button',i+1);
      btn.dataset.sign=d>0?'positive':d<0?'negative':'zero';
      btn.setAttribute('aria-label','Order '+(i+1)+', '+sign(d)+' points');
      btn.onclick=()=>{selected=i;focusOrder();};
      ui('runs').append(btn);
    });
    focusOrder();
  }
  ui('traffic').onchange=rerank; ui('credits').oninput=rerank; rerank();
  const list=ui('casebox');
  for (const item of claims.cases) {
    const opt=el('option',item.title); opt.value=item.id; list.append(opt);
  }
  list.value='agreement_as_accuracy';
  const current=()=>claims.cases.find(x=>x.id===list.value);
  function pick() {
    put('input',JSON.stringify(current().input,null,2));
    put('verdict','Choose a verdict first');ui('verdict').className='badge';
    for(const id of ['reasonCode','explain','translation']) put(id,'');
    for(const id of ['allow','block']) ui(id).setAttribute('aria-pressed','false');
  }
  function judge(answer) {
    const c=current();
    for(const id of ['allow','block']) ui(id).setAttribute('aria-pressed',String((id==='allow')===answer));
    put('verdict',(answer===c.ok?'Correct':'Check again')+' · '+(c.ok?'Accepted':'Rejected'));
    ui('verdict').className=c.ok?'badge':'badge warn';
    put('reasonCode',c.reason); put('explain',c.en); put('translation',c.zh);
  }
  ui('allow').onclick=()=>judge(true); ui('block').onclick=()=>judge(false);
  ui('nextcase').onclick=()=>{list.selectedIndex=(list.selectedIndex+1)%claims.cases.length;pick();};
  list.onchange=pick; pick();
  ui('startup').hidden=true;ui('content').hidden=false;
  const anchor=location.hash.slice(1);
  if (['orders','claims','neural'].includes(anchor)) ui(anchor).scrollIntoView();
}

if(typeof module==='object' && module.exports) module.exports={scoreDifference,summary,compare,storage,start};
else Promise.all(['neural','sensitivity','claims'].map(async name=>{
  const r=await fetch(name+'.json');
  if(!r.ok) throw Error(name);
  return r.json();
})).then(v=>start(...v)).catch(()=>{
  document.getElementById('startup').hidden=false;
  document.getElementById('startup').textContent='The saved reports could not load. Reload the published review page.';
});
