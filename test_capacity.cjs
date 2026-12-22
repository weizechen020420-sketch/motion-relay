// Run the shipped inline script with DOM stand-ins and a separate count oracle.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const html=require("node:fs").readFileSync(require("node:path").join(__dirname,"capacity.html"),"utf8");

function app(){
  const element=()=>({
    dataset:{}, children:[],
    addEventListener(k,f){this[k]=f;},
    replaceChildren(){this.children=[];},
    append(child){this.children.push(child);}
  });
  const ids=Object.fromEntries([...html.matchAll(/ id="(\w+)"/g)].map(m=>[m[1],element()]));
  for(const [,key,max,value] of html.matchAll(/<input id="(\w+)"[^>]+max="(\d+)"[^>]+value="(\d+)"/g))
    Object.assign(ids[key],{max,value});
  const buttons=[...html.matchAll(/<button data-set="([^"]+)"/g)].map(m=>({...element(),dataset:{set:m[1]}}));
  const document={createElement:element,getElementById:id=>ids[id],querySelectorAll:q=>{
    assert.equal(q,"[data-set]");return buttons;
  }};
  vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1],{document},{timeout:1000});
  return {...ids,buttons,winners:()=>ids.results.children.flatMap((row,i)=>row.dataset.fit==="yes"?[i]:[])};
}
test("presets show one missing slot, a fit, a tradeoff and infeasibility",()=>{
  const a=app();
  assert.equal(a.results.children.length,12);
  assert.match(a.title.textContent,/Short by 1$/);
  assert.match(a.results.children[6].children[6].textContent,/F\+3/);
  a.buttons[1].click();
  assert.deepEqual(a.winners(),[7]);
  assert.match(a.note.textContent,/330 correct, 425 reviews/);
  a.buttons[2].click();
  assert.deepEqual(a.winners(),[6]);
  assert.match(a.note.textContent,/339 correct, 413 reviews/);
  a.buttons[3].click();
  assert.deepEqual(a.winners(),[]);
  assert.match(a.title.textContent,/No eligible/);
});
test("invalid values clear the previous recommendation",()=>{
  const a=app();
  for(const x of ["","-1","12.1","840","NaN"]){
    a.buttons[1].click();
    a.slots.value=x;
    a.slots.input();
    assert.equal(a.results.children.length,0);
    assert.equal(a.note.textContent,"");
    assert.match(a.title.textContent,/Check input/);
  }
});
test("all 840 budgets at the example limits",()=>{
  const a=app();
  for(let n=0;n<=839;n++){
    a.slots.value=String(n);
    a.slots.input();
    assert.deepEqual(a.winners(),n<425?[]:[7]);
    if(n<425) assert.ok(a.title.textContent.endsWith("Short by "+(425-n)));
  }
});
test("every displayed row accounts for the full batch and ties prefer margin",()=>{
  const a=app();
  a.slots.value="729"; a.wrong.value="11"; a.false.value="4"; a.false.input();
  assert.deepEqual(a.winners(),[10]);
  for(const row of a.results.children){
    assert.equal(row.children.slice(2,6).reduce((sum,c)=>sum+Number(c.textContent),0),839);
  }
});
