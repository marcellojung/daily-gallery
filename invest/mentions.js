/* 투자 탭 종목 상세 '이 종목을 다룬 영상·글' — 유튜브·블로그 요약(window.GALLERY.videos)에서 그 종목이 나온 것을 찾아 보여 준다.
 * 찾는 규칙: 태그의 낱말이 종목 이름과 똑같거나, 제목·한줄 요약·투자 아이디어에 이름이 온전한 낱말로 나올 때.
 *   '유니마이크론'은 마이크론이 아니고, '삼성전자우'는 삼성전자가 아니다. 본문에만 스치듯 나온 것은 빼고 센다.
 * invest.js의 openDetail이 MentionView.detail(종목)을 넣는다. 시험은 node invest/mentions.test.js */
(function (root) {
  "use strict";
  // 이름 말고도 자주 쓰는 말. 여기에 없는 종목은 화면에 보이는 이름으로만 찾는다.
  // 이름이 티커 그대로인 종목은 네 글자부터 (AI·ON·IT처럼 짧은 티커는 흔한 말과 겹쳐서).
  var ALIAS = {
    "005930.KS": ["삼전"], "000660.KS": ["하이닉스"], "005380.KS": ["현대자동차"], "032500": ["KMW"], "005490.KS": ["포스코홀딩스", "포스코", "POSCO"],
    "035420.KS": ["네이버"], "373220.KS": ["LG엔솔"], "207940.KS": ["삼바"], "012450.KS": ["한화에어로"], "015760.KS": ["한전"], "009540.KS": ["한국조선해양"],
    NVDA: ["NVIDIA", "NVDA"], AAPL: ["애플", "Apple"], MSFT: ["Microsoft", "MSFT"], AVGO: ["Broadcom", "AVGO"], ORCL: ["Oracle"], PLTR: ["Palantir", "PLTR"],
    MU: ["Micron"], AMD: ["AMD"], GOOGL: ["구글", "Google", "Alphabet"], GOOG: ["구글", "Google", "Alphabet"], META: ["Meta"], NFLX: ["Netflix"], AMZN: ["Amazon"], TSLA: ["Tesla", "TSLA"],
    LLY: ["Eli Lilly", "릴리"], "BRK-B": ["버크셔"], JPM: ["JP모간", "JPMorgan"], TSM: ["TSMC"], TLT: ["TLT"], SOXL: ["SOXL"],
    "KRW-BTC": ["BTC", "Bitcoin"], "KRW-ETH": ["ETH", "Ethereum"], "KRW-XRP": ["리플", "XRP"], "KRW-SOL": ["Solana"], "KRW-DOGE": ["DOGE"],
    "GC=F": ["금값", "금 가격", "금 시세", "금 선물"], "SI=F": ["은값", "은 가격", "은 시세"], "CL=F": ["WTI", "원유", "유가", "국제유가"], "BZ=F": ["브렌트", "유가", "국제유가"],
    "KRW=X": ["원달러환율", "원/달러 환율"], "DX-Y.NYB": ["달러 인덱스"], "^GSPC": ["S&P500"], "^IXIC": ["나스닥 지수"], "^SOX": ["필라델피아 반도체지수"], "^VIX": ["VIX", "공포지수"]
  };
  var CH = "0-9a-z가-힣一-龥", SPLIT = new RegExp("[^" + CH + "]+"), DROP = new RegExp("[^" + CH + "]+", "g");
  var JOSA = "은|는|이|가|을|를|의|에|와|과|도|로|만|에서|에게|부터|까지|보다|이나|나|랑|하고|주가|주";
  function norm(s) { return String(s || "").toLowerCase().replace(DROP, ""); }

  /** 종목 → {tags: 태그와 견줄 말들, text: 문장에서 찾을 규칙 또는 null} */
  function keys(sym, name) {
    var base = String(name || "").replace(/\([^)]*\)/g, " ").trim(), extra = ALIAS[sym] || ALIAS[String(sym).slice(0, 6)] || [];
    var all = (base && (base !== sym || base.length > 3) ? [base] : []).concat(extra), tags = {}, text = [];
    all.forEach(function (w) {
      var k = norm(w); if (!k) return;
      tags[k] = 1;
      // 두 글자 이름(기아·메타·비자)은 문장에서는 다른 뜻일 수 있어 태그로만 찾는다. 따로 적어 둔 말은 그대로 믿는다.
      if (k.length > 2 || w !== base) text.push(w.trim().split(/\s+/).map(function (p) { return p.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }).join("\\s*"));
    });
    return { tags: tags, text: text.length ? new RegExp("(^|[^" + CH + "])(" + text.join("|") + ")(?=$|[^" + CH + "]|(" + JOSA + ")($|[^" + CH + "]))") : null };
  }
  function tagHit(tag, k) {  // 낱말 하나 또는 이어진 낱말을 붙인 것이 이름과 같은지 ('버크셔 해서웨이' = '버크셔해서웨이')
    var w = String(tag || "").toLowerCase().split(SPLIT).filter(Boolean);
    for (var i = 0; i < w.length; i++) for (var j = i, s = ""; j < w.length; j++) { s += w[j]; if (k.tags[s] === 1) return true; }
    return false;
  }
  function textHit(s, k) { return !!k.text && k.text.test(String(s || "").toLowerCase()); }

  /** 그 종목이 나온 요약 [{v, ideas: 이름이 든 투자 아이디어}] — 새것부터 (videos가 이미 그 순서) */
  function find(videos, sym, name) {
    var k = keys(sym, name), out = [];
    (videos || []).forEach(function (v) {
      if (v.status === "pending") return;
      var ideas = (v.ideas || []).filter(function (t) { return textHit(t, k); });
      if (ideas.length || (v.tags || []).some(function (t) { return tagHit(t, k); }) || textHit(v.title, k) || textHit(v.one_liner, k)) out.push({ v: v, ideas: ideas });
    });
    return out;
  }
  /** 오늘(YYYY-MM-DD)까지 최근 days일에 든 것의 수 */
  function recent(list, today, days) {
    var from = new Date(new Date(today + "T00:00:00Z").getTime() - (days - 1) * 86400000).toISOString().slice(0, 10);
    return list.filter(function (x) { return x.v.date >= from; }).length;
  }

  var API = { keys: keys, tagHit: tagHit, textHit: textHit, find: find, recent: recent };
  if (typeof module !== "undefined" && module.exports) { module.exports = API; return; }

  // ---------------------------------------------------------------- 화면
  var KIT = root.InvestKit, esc = KIT.esc, FIRST = 4;
  function row(x) {
    var v = x.v, say = x.ideas[0] || v.one_liner || "";
    return '<a href="#yt/' + esc(v.id) + '"><time>' + esc(String(v.date).slice(5).replace("-", ".")) + "</time><span><b>" + esc(v.title) + "</b>" +
      (say ? "<i>" + (x.ideas.length ? "<u>아이디어</u> " : "") + esc(say) + "</i>" : "") + "</span><small>" + (v.kind === "blog" ? "블로그 · " : "") + esc(v.channel) + "</small></a>";
  }
  function detail(sym) {
    var list = find((root.GALLERY || {}).videos, sym, KIT.nm(sym)); if (!list.length) return "";
    var week = recent(list, new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Seoul" }), 7);
    return '<div class="sgd"><h4>이 종목을 다룬 영상·글 <small>' + list.length + "건" + (week ? " · 최근 7일 " + week + "건" : "") + ' · 누르면 요약으로</small></h4><div class="mt-l">' + list.slice(0, FIRST).map(row).join("") +
      (list.length > FIRST ? '<div class="mt-r" hidden>' + list.slice(FIRST).map(row).join("") + '</div><button type="button" data-mt-more>' + (list.length - FIRST) + "건 더 보기</button>" : "") + "</div></div>";
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("#iv-dt [data-mt-more]"); if (!b) return;
    b.previousElementSibling.hidden = false; b.remove();
  });
  root.MentionView = API; API.detail = detail;
})(typeof window !== "undefined" ? window : globalThis);
