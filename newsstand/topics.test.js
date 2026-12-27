const test = require("node:test"), assert = require("node:assert/strict");
const collect = require("./topics");
test("주제 검색은 최신 호부터, 여러 면과 호에 겹친 링크는 한 번만", () => {
  const a = {title:"반도체 수출", url:"https://a", related:[{title:"수출 전망",url:"https://b"}]};
  const old = {date:"2026-01-01",front:[a,{title:"수출 통계",url:"https://c"}]};
  const today = {date:"2026-01-02",front:[a],sections:[{name:"경제",items:[a]}]};
  assert.deepEqual(collect([old,today],"수출").map(g=>g.items.map(a=>a.url)),[["https://a","https://b"],["https://c"]]);
  assert.equal(collect([today],"경제  반도체")[0].items.length,1);
});
test("화제·원문·매체명 검색과 빈 결과", () => {
  const editions=[{date:"2026-02-01",trends:[{term:"기술", news:[{title:"신제품", title_orig:"New AI",source:"신문",url:"https://a"},{title:"AI",url:"javascript:bad"}]}]}];
  assert.equal(collect(editions,"기술 ai 신문")[0].items.length,1);
  for(const q of ["  ","경제"]) assert.deepEqual(collect(editions,q),[]);
});
