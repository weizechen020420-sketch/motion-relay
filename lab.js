'use strict';
const by = id => document.getElementById(id);
const element = (kind, text = '') => {
  const el = document.createElement(kind);
  el.textContent = text;
  return el;
};
const pct = ratio => (100 * ratio).toFixed(2) + '%';
const signed = n => (n > 0 ? '+' : '') + n;
const names = ['Climb stairs', 'Drink', 'Get out of bed', 'Pour water', 'Sit down', 'Stand up', 'Walk'];
const short = ['Stairs','Drink','Rise','Pour','Sit','Stand','Walk'];
const labels = ['Correct on time','Wrong on time','Review on time','Late','Missing'];
const keys = ['correct_on_time','wrong_on_time','review_on_time','late','missing'];
const colors = ['#106b55','#b74f2c','#457dc4','#eeb762','#6a535f'];
const phases = ['signal','model','network','delivery'];
const active = (node, on) => node.setAttribute('aria-pressed', String(on));
function table(id, rows) {
  const tab = element('table');
  rows.forEach((row, i) => {
    const tr = element('tr');
    row.forEach((v,j) => {
      const cell = element(i && j ? 'td' : 'th');
      if (!i || !j) cell.scope = i ? 'row' : 'col';
      cell.append(v);
      tr.append(cell);
    });
    tab.append(tr);
  });
  by(id).replaceChildren(tab);
}
function options(id, pairs, initial, select) {
  const holder = by(id);
  for (const [key, name] of pairs) {
    const btn = element('button', name);
    btn.onclick = () => {
      for (const other of holder.children) active(other, other === btn);
      select(key);
    };
    active(btn, key === initial);
    holder.append(btn);
  }
  select(initial);
}

function signal(model) {
  const canvas = by('wave'), cursor = by('cursor'), file = by('file');
  const ink = ['#a9ed92','#ffaf70','#8ed5ff'];
  let data, revision = 0;
  function draw() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!data || !w || !h) return;
    const scale = Math.min(devicePixelRatio || 1, 3);
    canvas.width = w*scale;
    canvas.height = h*scale;
    const ctx = canvas.getContext('2d');
    ctx.scale(scale, scale);
    const index = +cursor.value;
    const xp = i => 38 + (w-42)*i/(data.length-1);
    const yp = value => 13 + (h-26)*(63-value)/63;
    function line(x,y,endX,endY,color) {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.moveTo(x,y); ctx.lineTo(endX,endY); ctx.stroke();
    }
    ctx.fillStyle = '#c8e2d7'; ctx.font = '11px monospace';
    for (let g = -1.5; g <= 1.5; g += .5) {
      const y = yp(g*21+31.5);
      line(38,y,w-4,y, g === 0 ? '#678987' : '#29484c');
      ctx.fillText(g.toFixed(1), 1, y+4);
    }
    for (let q = 0; q <= 4; q++) {
      const x = xp(q*(data.length-1)/4);
      line(x,13,x,h-13,'#37595a');
    }
    ctx.lineWidth = 1.7;
    line(xp(index),9,xp(index),h-9,'#e1f1ea');
    by('axis').replaceChildren();
    ink.forEach((color,a) => {
      ctx.strokeStyle = color; ctx.beginPath();
      data.forEach((r,i) => ctx.lineTo(xp(i),yp(r[a])));
      ctx.stroke();
      ctx.fillStyle=color; ctx.beginPath(); ctx.arc(xp(index),yp(data[index][a]),4,0,Math.PI*2); ctx.fill();
      const key = element('span', 'XYZ'[a]+' '+((data[index][a]-31.5)/21).toFixed(2)+'g  ');
      key.style.color = color;
      by('axis').append(key);
    });
    by('position').textContent = 'Sample '+(index+1)+' / '+data.length+'  ·  '+(index/32).toFixed(3)+' s  ·  raw XYZ  '+data[index].join(' / ');
  }
  cursor.oninput = draw;
  canvas.onclick = e => {
    const fraction = (e.offsetX - 38)/(canvas.clientWidth - 42);
    cursor.value = Math.round(Math.max(0,Math.min(1,fraction))*(data.length-1)); draw();
  };
  new ResizeObserver(draw).observe(canvas);
  function show(rows, key) {
    const result = Motion.predict(model,rows), quality = Motion.quality(rows);
    data = rows;
    by('fileError').hidden = true;
    for (const b of by('samples').querySelectorAll('button')) active(b,b.dataset.sample === key);
    by('source').textContent = key ? 'Synthetic / '+key : 'Local trial';
    by('duration').textContent = rows.length+' samples · '+(rows.length/32).toFixed(2)+' s';
    cursor.max = rows.length-1;
    cursor.value = Math.min(+cursor.value,rows.length-1);
    const inspect = quality.bad || result.review;
    by('decision').classList.toggle('warn',inspect);
    by('decision').textContent = quality.bad ? 'Inspect signal' : result.review ? 'Review' : 'Auto label';
    by('lead').textContent = (inspect ? 'Closest · ' : '')+names[result.index];
    by('reason').textContent = quality.reason+' Margin '+result.margin.toFixed(3)+(result.review?' < ':' ≥ ')+model.threshold+'.';
    const sorted = result.distances.map((v,i)=>[v,i]).sort((a,b)=>a[0]-b[0]).slice(0,3);
    by('scores').replaceChildren();
    for (const [dist,i] of sorted) {
      const row = element('div'), track = element('div'), bar = element('div');
      row.className='score'; track.className='track';
      bar.style.width = pct(dist/(sorted[2][0] || 1));
      track.append(bar);
      row.append(element('span',names[i]),track,element('span',dist.toFixed(2)));
      by('scores').append(row);
    }
    draw();
  }
  for (const b of by('samples').querySelectorAll('button')) {
    b.onclick = () => { revision++; show(Motion.sample(b.dataset.sample), b.dataset.sample); };
  }
  file.onchange = async () => {
    const f = file.files[0];
    if (!f) return;
    const mine = ++revision;
    file.value = '';
    try {
      if (f.size > 1048576) throw new Error('File exceeds 1 MiB.');
      const text = await f.text();
      if (mine === revision) show(Motion.parse(text),null);
    } catch (error) {
      if (mine !== revision) return;
      by('fileError').hidden = false;
      by('fileError').textContent = error.message+' The previous signal remains on screen.';
    }
  };
  show(Motion.sample('swing'),'swing');
}

function audit(metrics, cadence) {
  const n = metrics.recordings;
  options('thresholds',metrics.margins.map(r=>[r.threshold,r.threshold.toFixed(2)]),metrics.selective.threshold,t=>{
    const r = metrics.margins.find(m=>m.threshold === t);
    const hit = Math.round(r.accepted*r.accuracy);
    table('coverage', [
      ['Decision','Trials'], ['Automatic labels',r.accepted+' / '+n], ['Sent to review',n-r.accepted],
      ['Correct automatic labels',hit],['Wrong automatic labels',r.accepted-hit],
      ['Coverage',pct(r.coverage)],['Automatic accuracy',pct(r.accuracy)]
    ]);
  });
  table('comparison', [['Model','Accuracy','Macro F1'],...[['One center',metrics.model],['Up to three',metrics.multi],['With cadence',cadence.augmented]].map(([s,r])=>[s,pct(r.accuracy),r.macro_f1.toFixed(3)])]);
  by('equal').textContent = 'One center scores '+pct(metrics.model.subject_accuracy)+' with equal weight per person. Individual recording counts vary.';
  const changes = cadence.changes;
  by('cadence').textContent = 'Adding seven correlations across time reduces stair/walk confusions from '+cadence.baseline.pair_errors+' to '+cadence.augmented.pair_errors+'. Across all actions it fixes '+changes.corrected+' decisions and breaks '+changes.regressed+'. This exploratory variant reuses the same people. The signal lab and network study keep the original 60 features.';
  const matrix = by('matrix'), variant = by('variant');
  let row=0, col=6;
  function render() {
    const values = (variant.value === 'cadence' ? cadence.augmented : metrics[variant.value]).confusion;
    matrix.replaceChildren(element('span','Actual ↓'),...short.map(s=>element('span',s)));
    values.forEach((counts,i)=>{
      matrix.append(element('span',short[i]));
      const sum = counts.reduce((a,b)=>a+b,0);
      counts.forEach((count,j)=>{
        const btn = element('button',count);
        const text = names[i]+' → '+names[j]+'. '+count+' of '+sum+' trials ('+pct(count/sum)+').';
        btn.setAttribute('aria-label',text);
        btn.style.background = 'rgba('+(i===j?'16,107,85':'218,107,37')+','+(count ? .1+.86*count/sum : .035)+')';
        btn.style.color = i===j && count/sum > .63 ? 'white' : '#102f32';
        btn.onclick = () => {
          row=i; col=j;
          for (const b of matrix.querySelectorAll('button')) active(b,b===btn);
          by('mistake').textContent = text;
        };
        active(btn,row===i && col===j);
        if (row===i && col===j) by('mistake').textContent = text;
        matrix.append(btn);
      });
    });
  }
  variant.onchange=render; render();
}

function network(report, receipt) {
  const policy=by('policy'), grid=by('grid');
  let id, selected=31;
  function inspect() {
    const c = report.cases.find(r=>r.id === id);
    const event = c.fifo.events[selected-1];
    by('eventTitle').textContent = 'Event '+selected+' · '+(event.review ? 'review' : names[MotionLabels.indexOf(event.label)]);
    by('event').textContent = 'Emitted at '+event.at+' s. Deadline at '+(event.at+report.deadline_s)+' s.';
    const trace = (key,title) => {
      const r=c[key].events[selected-1];
      return [title,r.delay===null?'—':r.delay+' s',r.status.replace('_',' '),r.attempts];
    };
    table('traces',[['Queue','Delay','Result','Tries'],trace('fifo','FIFO'),trace('priority','Review first')]);
    for (const b of grid.children) active(b,+b.textContent===selected);
  }
  function render() {
    const c=report.cases.find(r=>r.id===id), r=c[policy.value];
    grid.replaceChildren();
    for (const event of r.events) {
      const b = element('button',event.seq);
      b.className = (event.first === null ? 'missing' : event.status)+(event.review ? ' flag' : '');
      b.setAttribute('aria-label','Event '+event.seq+' · '+event.label.replaceAll('_',' ')+' · '+event.status.replace('_',' '));
      b.onclick = () => { selected=event.seq; inspect(); };
      grid.append(b);
    }
    by('netSummary').textContent = c.summary+' Capacity '+c.capacity+'. Expiry after '+c.ttl_s+' s.';
    table('netTable',[['Metric','FIFO','Review first'],...[
      ['On time','on_time'],['Reviews on time','review_on_time'],['Others on time','ordinary_on_time'],['Missing','missing'],['Duplicates','duplicates'],['Peak backlog','peak_queue']
    ].map(([name,k])=>[name,c.fifo[k],c.priority[k]])]);
    inspect();
  }
  options('scenarios',report.cases.map(c=>[c.id,c.title]),'outage',k=>{
    id=k; selected={clean:1,ack:7,outage:31,limited:13}[k]; render();
  });
  policy.onchange = render;
  by('receiver').textContent = 'A separate local HTTP/1.1 test drops '+receipt.lost_responses+' replies after commit. SQLite reopens '+receipt.database_reopens+' times. The '+receipt.requests+' requests leave '+receipt.unique_events+' distinct events with their original timestamps. It runs over paired local sockets.';
}

function delivery(report) {
  options('links',report.cases.map(c=>[c.id,c.title]),'outage',id=>{
    const {fifo:a,priority:b}=report.cases.find(c=>c.id===id);
    by('bars').replaceChildren();
    for (const [name,result] of [['FIFO',a],['Reviews first',b]]) {
      const stack=element('div'); stack.className='stack'; stack.setAttribute('aria-hidden','true');
      keys.forEach((k,i)=>{
        const part=element('span');
        part.style.width=pct(result[k]/report.total); part.style.background=colors[i];
        stack.append(part);
      });
      by('bars').append(element('div',name),stack);
    }
    table('totals',[['Outcome','FIFO','Review first'],...keys.map((k,i)=>{
      const label=element('span'), dot=element('i');
      dot.className='swatch'; dot.style.background=colors[i]; label.append(dot,labels[i]);
      return [label,a[k],b[k]];
    }),['All trials',report.total,report.total]]);
    by('impact').replaceChildren();
    for (const i of [2,0]) {
      const card=element('div');
      card.append(element('strong',signed(b[keys[i]]-a[keys[i]])),i ? 'timely reviews' : 'timely correct labels');
      by('impact').append(card);
    }
    by('tradeoff').textContent = {
      outage:'Review requests jump ahead of ordinary labels on reconnect. More requests reach a reviewer by the deadline, while fewer correct automatic decisions arrive in time.',
      clean:'Both policies have enough room to send every event immediately. Automatic labels can still be wrong.',
      ack:'The receiver discards '+a.duplicates+' retries. Only the first arrival counts toward the deadline.',
      limited:'Older labels can expire while reviews move ahead of them. Missing events rise by '+(b.missing-a.missing)+'. Compare this with the reduction in late events.'
    }[id];
  });
}

let MotionLabels;
async function init() {
  const [model,metrics,relay,pipeline,cadence,receipt] = await Promise.all(
    ['model','metrics','relay','pipeline','cadence','receipt'].map(async name=>{
      const response=await fetch(name+'.json');
      if (!response.ok) throw new Error('Report unavailable');
      return response.json();
    }));
  MotionLabels = model.classes;
  signal(model); audit(metrics,cadence); network(relay,receipt); delivery(pipeline);
  function route() {
    const key = phases.includes(location.hash.slice(1)) ? location.hash.slice(1) : phases[0];
    for (const id of phases) by(id).hidden = id!==key;
    for (const a of document.querySelectorAll('nav a')) {
      if (a.hash==='#'+key) a.setAttribute('aria-current','page');
      else a.removeAttribute('aria-current');
    }
    window.scrollTo(0,0);
  }
  by('loading').hidden = true;
  window.addEventListener('hashchange',route); route();
}
init().catch(()=>{
  by('loading').hidden=false;
  by('loading').textContent='The lab could not start. Reload the page or use the published GitHub Pages link. Local copies need a static HTTP server.';
});
