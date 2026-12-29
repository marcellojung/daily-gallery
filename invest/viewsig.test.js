// '신호' 화면 시험: node invest/viewsig.test.js
"use strict";
const assert = require("assert");
globalThis.InvestKit = { esc: (s) => String(s).replace(/</g, "&lt;"), num: (_s, v) => String(v) };
const V = require("./viewsig.js");
const one = (over) => Object.assign({ sym: "NQ=F", name: "나스닥 선물", bar: "20261224", px: 1, side: "FLAT", strong: false, score: -8, stop: 90, target: 110, views: [{ k: "box", w: 3, v: 1, fact: "<b>" }, { k: "oi", w: 2, v: -1, fact: "" }, { k: "volume", w: 1, v: null, fact: "" }] }, over);
const D = (over, brief) => ({ names: { box: ["박스 위치", "왜", "기준"], oi: ["미결제약정", "", ""] }, us: one(over), stocks: [], tested: {}, brief });
const B = (date, stance) => ({ date, us: { stance, act: "보유", views: [{ k: "box", main: true, think: "아래쪽" }] } });

assert.strictEqual(V.verdict(one()), "관망");
assert.strictEqual(V.verdict(one({ side: "LONG", score: 20 })), "약한 롱");
assert.strictEqual(V.verdict(one({ side: "SHORT", score: -50, strong: true })), "숏");
assert.strictEqual(V.count(one()), "롱 1 · 중립 0 · 숏 1");
assert.ok(V.html(null).includes("일봉을 받는 중"));
assert.ok(V.html(D()).includes('id="vs-chart"') && !/ data-sym=/.test(V.html(D())), "차트에 data-sym이 붙으면 선을 그을 때마다 종목 상세 창이 열린다");
assert.ok(V.html(D()).includes("&lt;b>") && !V.html(D()).includes("<small><b>"), "자료에 든 글은 태그로 해석하지 않는다");
assert.ok(V.html(D()).includes("아래 받침") && V.html(D({ side: "LONG", score: 30 })).includes("깨지는 가격"));
assert.ok(V.html(D({}, B("20261228", 0))).includes("계산한 판단과 같음"));
assert.ok(V.html(D({ side: "SHORT", score: -30 }, B("20261228", 1))).includes("반대"));
assert.ok(!V.html(D({ bar: "20261228" }, B("20261228", 0))).includes("비교"), "브리핑 뒤에 장이 더 열렸으면 견주지 않는다");
const T = (over) => V.html(Object.assign(D(), { tested: { us: Object.assign({ n: 157, long: .86, short: .32, any: .48, from: "2022.10", ok: false, chance: 10 }, over) } }));
assert.ok(T().includes("뚜렷하지 않음") && T().includes("우연으로도 10%"), "우연과 구분되지 않으면 나았다고 쓰지 않는다");
assert.ok(T({ long: -.1 }).includes("통하지 않음") && !T({ long: -.1 }).includes("우연으로도"));
const R = (us) => V.html(Object.assign(D(), { record: { from: "20261228", us } }));
assert.ok(R({ n: 0, said: 0, same: 0 }).includes("12/28 뒤에 나온 브리핑부터"));
assert.ok(R({ n: 3, said: 2, same: 1 }).includes("방향을 말한 2일 가운데 1일") && !R({ n: 3, said: 2, same: 1 }).includes("시초가"));
assert.ok(R({ n: 3, said: 0, same: 0, next: 2, hit: 1, gain: -.4 }).includes("2번 말해 1번 맞았고, 시초가에서 종가까지 평균 −0.40%"));
assert.ok(V.html(D({}, Object.assign(B("20261229", 0), { us: { stance: 0, next: 1, views: [] } }))).includes("오를 것으로 봄"));
console.log("통과");
