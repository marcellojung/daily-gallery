/* 발행일별로 묶되, 여러 면·여러 호에 반복된 같은 링크는 최신 호에 한 번만 보여 준다. */
(function () {
  "use strict";
  function collect(editions, query) {
    var words = query.trim().toLowerCase().normalize().split(/\s+/).filter(Boolean);
    var seen = new Set(), groups = [];
    if (!words.length) return [];
    editions.slice().sort(function (a, b) { return b.date.localeCompare(a.date); }).forEach(function (ed) {
      var items = [];
      function add(x, topic) {
        if (!x || !x.title || !/^https?:\/\//i.test(x.url) || seen.has(x.url)) return;
        var hay = [x.title, x.title_orig, x.source, topic].join(" ").toLowerCase().normalize();
        if (!words.every(function (w) { return hay.includes(w); })) return;
        seen.add(x.url);
        items.push(x);
      }
      function article(x, topic) {
        add(x, topic);
        (x.related || []).forEach(function (a) { add(a, topic); });
      }
      (ed.sections || []).forEach(function (s) { (s.items || []).forEach(function (a) { article(a, s.name); }); });
      (ed.front || []).forEach(function (a) { article(a, a.sec); });
      (ed.trends || []).forEach(function (t) {
        (t.news || []).forEach(function (a) { article(a, [t.term, t.term_orig].join(" ")); });
      });
      if (items.length) groups.push({ date: ed.date, items: items });
    });
    return groups;
  }
  if (typeof module !== "undefined") module.exports = collect;
  else window.newsByTopic = collect;
})();
