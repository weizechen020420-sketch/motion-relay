'use strict';
const frames={identity:[1,2,3],x90:[1,-3,2],x180:[1,-2,-3],y90:[3,2,-1],y180:[-1,2,-3],z90:[-2,1,3],z180:[-1,-2,3]};
const rate=(n,total)=>(100*n/total).toFixed(2)+'%';
const rotate=(row,k)=>frames[k].map(i=>i>0?row[i-1]:63-row[-i-1]);
function counts(point, n, m) {
  const runs=[point.margin,point.guarded];
  for(const {known:k,unknown:u} of runs) {
    const counts=[k.correct,k.wrong,k.review,u.false_accept,u.review];
    if(!counts.every(c=>Number.isInteger(c)&&c>=0)||k.correct+k.wrong+k.review!==n||u.false_accept+u.review!==m)
      throw Error('Inconsistent decision totals');
  }
  const delta=(g,k)=>runs[0][g][k]-runs[1][g][k];
  return {avoided:delta('unknown','false_accept'),lost:delta('known','correct'),
          extra:(runs[1].unknown.review+runs[1].known.review)-(runs[0].unknown.review+runs[0].known.review)};
}

function startShift(probe, rotations) {
  const get=id=>document.getElementById(id);
  const el=(tag,text)=>{const node=document.createElement(tag);node.textContent=text??'';return node;};
  const put=(key,v)=>{get(key).textContent=v;};
  function table(key,data){
    const t=el('table');
    data.forEach((row,i)=>{
      const tr=el('tr');
      row.forEach((v,j)=>tr.append(el(i&&j?'td':'th',v)));
      t.append(tr);
    });
    get(key).replaceChildren(t);
  }
  function choice(id,items,initial,render){
    const box=get(id);
    for(const [value,name] of items){
      const b=el('button',name);
      b.setAttribute('aria-pressed',String(value===initial));
      b.onclick=()=>{
        for(const c of box.children)c.setAttribute('aria-pressed',String(c===b));
        render(value);
      };
      box.append(b);
    }
    render(initial);
  }
  if(probe.source_sha256!==rotations.source.sha256||rotations.recordings!==probe.known)
    throw Error('Mixed data sources');
  const margins=probe.points.map(r=>[r.threshold,r.threshold.toFixed(2)]);
  choice('margins',margins,probe.default_threshold,t=>{
    const point=probe.points.find(p=>p.threshold===t);
    const {avoided,lost,extra}=counts(point,probe.known,probe.unknown);
    const runs=[point.margin,point.guarded];
    table('decisions',[['Outcome','Margin','With guard'],
      ['Known · correct',...runs.map(r=>r.known.correct)],
      ['Known · wrong',...runs.map(r=>r.known.wrong)],
      ['Known · review',...runs.map(r=>r.known.review)],
      ['Unfamiliar · accepted',...runs.map(r=>r.unknown.false_accept)],
      ['Unfamiliar · review',...runs.map(r=>r.unknown.review)]
    ]);
    put('cost','With the guard, '+avoided+' fewer unfamiliar actions pass and '+lost+' correct labels move to review. Additional reviews across both groups, '+extra+'.');
    put('errorRate',runs.map(r=>rate(r.unknown.false_accept,probe.unknown)).join(' → '));
    put('wrongAuto','At margin '+t.toFixed(2)+', automatic labels on unfamiliar actions fall from '+runs[0].unknown.false_accept+' to '+runs[1].unknown.false_accept+'. Each is an incorrect match to a known action.');
    if(!avoided)put('wrongAuto','At margin '+t.toFixed(2)+', both rules accept '+runs[0].unknown.false_accept+' unfamiliar actions. Each is an incorrect match to a known action.');
  });
  const activities={brush_teeth:'Brush teeth',comb_hair:'Comb hair',descend_stairs:'Descend stairs',
    eat_meat:'Eat meat',eat_soup:'Eat soup',liedown_bed:'Lie down',use_telephone:'Use a telephone'};
  table('activities',[['Activity','Total','False accepts','With guard'],...probe.activities.map(a=>
    [activities[a.activity],a.count,a.false_accept,a.guarded_false_accept])]);
  choice('poses',Object.keys(frames).map(k=>[k,k==='identity'?'Original':k[0].toUpperCase()+' '+k.slice(1)+'°']),'y180',k=>{
    const {full:a,norm:b}=rotations.scenarios[k], n=rotations.recordings;
    table('scoresByAxis',[['Model','Correct','Accuracy','Changes'],
      ['All features',a.correct,rate(a.correct,n),a.flips],['Magnitude',b.correct,rate(b.correct,n),b.flips]]);
    put('impactMsg',k==='identity'?'Using only magnitude costs '+(a.correct-b.correct)+' correct labels in the original orientation.':
        'For all features, '+a.regressed+' predictions turn wrong, '+a.corrected+' turn right and '+a.different_error+' change to another wrong action.');
    const row=rotate([36,19,48],k);
    put('equation','New axes = '+frames[k].map(i=>(i<0?'−':'')+'XYZ'[Math.abs(i)-1]).join(' / '));
    get('sample').replaceChildren(...row.map((v,i)=>el('span','XYZ'[i]+' '+v)));
    put('magnitude','Vector length · '+Math.hypot(...row.map(v=>(v-31.5)/21)).toFixed(4)+' g');
  });
  get('startup').hidden=true;
  get('experiment').hidden=false;
  if(location.hash==='#orientation')get('orientation').scrollIntoView();
}

if(typeof module==='object'&&module.exports) module.exports={frames,rotate,counts,startShift};
else Promise.all(['open_set','rotation'].map(async name=>{
  const r=await fetch(name+'.json');
  if(!r.ok)throw Error(name);
  return r.json();
})).then(data=>startShift(...data)).catch(()=>{
  document.getElementById('startup').textContent='Results unavailable. Reload the published page.';
});
