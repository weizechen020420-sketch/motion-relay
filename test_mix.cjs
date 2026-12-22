// Execute the shipped script with local controls. No browser layout or network.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const html = require("node:fs").readFileSync(require("node:path").join(__dirname, "mix.html"), "utf8");

function app(){
  const control = () => ({
    addEventListener(name, handler){ this[name] = handler; },
    setAttribute(name, value){ this[name] = String(value); }
  });
  const elements = Object.fromEntries([...html.matchAll(/ id="(\w+)"/g)].map(m=>[m[1],control()]));
  const buttons = [...html.matchAll(/<button data-w="(\w+)"/g)].map(m=>({...control(),dataset:{w:m[1]}}));
  const document = {
    getElementById(id){ return elements[id]; },
    querySelectorAll(name){ assert.equal(name, "[data-w]"); return buttons; }
  };
  vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], {document}, {timeout:1000});
  return { ...elements, pick(w){buttons.find(b=>b.dataset.w===String(w)).click();}, buttons };
}

test("observations remain separate from rounded slider projections",()=>{
  const ui=app();
  assert.equal(ui.diff.textContent,"-1.44");
  ui.pick("raw");
  assert.deepEqual([ui.share,ui.base,ui.net,ui.diff].map(x=>x.textContent),["14.18%","78.30%","81.99%","+3.69"]);
  assert.match(ui.verdict.textContent,/Observed/);
  ui.walk.value="14";
  ui.walk.input();
  assert.equal(ui.share.textContent,"14%");
  assert.match(ui.verdict.textContent,/Projected/);
  assert.ok(ui.buttons.every(b=>b["aria-pressed"]==="false"));
});

test("presets straddle the tie and move the plot marker",()=>{
  const ui=app();
  ui.pick(61);
  assert.equal(ui.diff.textContent,"+0.04");
  assert.ok(Number(ui.dot.cy)<128);
  ui.pick(62);
  assert.equal(ui.diff.textContent,"-0.04");
  assert.ok(Number(ui.dot.cy)>128);
  assert.equal(ui.buttons.filter(b=>b["aria-pressed"]==="true").length,1);
});

test("all displayed scenarios match pooled counts",()=>{
  const ui=app();
  for(let p=0;p<=100;p++){
    ui.walk.value=String(p);
    ui.walk.input();
    assert.equal(ui.dot.cx,String(48+5*p));
    assert.equal(ui.base.textContent,((100-p)*473/605+p*79/100).toFixed(2)+"%");
    assert.equal(ui.net.textContent,((100-p)*502/605+p*76/100).toFixed(2)+"%");
  }
});
