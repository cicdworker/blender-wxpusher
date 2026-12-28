// Run with node --test test_frames.cjs. No browser or real file selection.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(__dirname + "/frames.html", "utf8");
const script = html.split("<script>")[1].split("</script>")[0];
function setup() {
  const dom = {};
  for (const [,id] of html.matchAll(/id="([a-z]+)"/g)) {
    dom[id] = {children:[], replaceChildren(){ this.children=[]; }, append(el){ this.children.push(el); }};
  }
  const context = vm.createContext({
    document: {getElementById: id => dom[id], createElement: () => ({})}
  });
  vm.runInContext(script, context, {timeout:1000});
  return {dom, ...context};
}
test("demo, repair, multiple gaps and clear", () => {
  const {dom} = setup();
  assert.match(dom.total.textContent, /选中 24 张，符合条件 23\/24/);
  assert.equal(dom.grid.children[12].textContent, "?13");
  dom.repair.onclick();
  assert.match(dom.total.textContent, /25 张，符合条件 24\/24/);
  assert.match(dom.detail.textContent, /另有 1 张/);
  dom.several.onclick();
  assert.match(dom.detail.textContent,/2–4、13、19–20/);
  dom.clear.onclick();
  assert.equal(dom.grid.children.length,0);
  assert.equal(dom.files.value,"");
});
test("all subsets of a 12-frame range, extra and zero byte files", () => {
  const {examine} = setup();
  for (let mask=0; mask<4096; mask++) {
    const files = [{name:"0013.png",size:1},{name:"0001.PNG",size:3}];
    const gaps = [];
    for (let n=1; n<=12; n++) {
      const valid = (mask >> (n-1)) & 1;
      if (!valid) gaps.push(n);
      if (valid || n%2) files.push({name:String(n).padStart(4,"0")+".png",size:valid});
    }
    const result = examine(files,1,12,"");
    assert.deepEqual([...result.gaps],gaps);
    assert.equal(result.extra,2);
  }
});
test("selection, duplicate, alternate naming and clearing stale output", () => {
  const {dom} = setup();
  const make = n => ({name:"000"+n+".png",size:15});
  dom.files.files=[make(1),make(2),make(2)];
  dom.files.onchange();
  dom.end.value="2"; dom.end.oninput();
  assert.match(dom.total.textContent,/0\/2/);
  dom.mode.value=""; dom.mode.oninput();
  assert.match(dom.total.textContent,/1\/2/);
  assert.equal(dom.grid.children[1].textContent,"?2");
  dom.start.value="3"; dom.start.oninput();
  assert.equal(dom.detail.textContent,"");
  assert.equal(dom.grid.children.length,0);
});
test("bounds, long sequences and truncated nonconsecutive gaps", () => {
  const {examine,dom,ranges} = setup();
  for (const [a,b] of [[0,1],[3,2],[1,10001],[1.2,2],[1,NaN],[1048574,1048575]]) {
    assert.equal(examine([],a,b,""),null);
  }
  assert.equal(examine([{name:"1048574.png",size:1}],1048574,1048574,"").gaps.length,0);
  assert.match(ranges(Array.from({length:25},(_,i)=>i*2)),/仅前 24 段/);
  dom.end.value="10000";
  dom.end.oninput();
  assert.equal(dom.grid.children.length,96);
  assert.match(dom.total.textContent,/24\/10000/);
});
test("no network, file reads, HTML insertion or browser storage APIs", () => {
  assert.match(html,/default-src 'none'/);
  assert.doesNotMatch(html, /https?:|src=|href=|fetch\(|FileReader|WebSocket|localStorage|innerHTML|\.arrayBuffer\(|XMLHttpRequest/);
});
