/* 화면의 차트(SVG)와 고른 이미지 파일을 아이디어에 붙일 그림(PNG·JPG 데이터 주소)으로 만든다. 저장은 scripts/db.py
 * ChartShot.svg(차트, {title, sub, keys: [[이름, 색]…]}) → Promise(데이터 주소). 위에 종목·시각·선 이름을 적어 그림만 봐도 알 수 있게 한다
 * ChartShot.file(파일) → Promise(데이터 주소). 긴 쪽 2000px까지 줄인다 */
(function () {
  "use strict";
  var LOOK = ["fill", "fill-opacity", "stroke", "stroke-width", "stroke-opacity", "stroke-dasharray", "stroke-linecap", "stroke-linejoin", "opacity", "paint-order", "font-family", "font-size", "font-weight", "text-anchor", "visibility", "display"];
  var FONT = '"Inter Tight", "Noto Sans KR", -apple-system, "Malgun Gothic", sans-serif', SCALE = 2, LONG = 2000, BIG = 5e6;

  function image(src) {
    return new Promise(function (ok, no) {
      var i = new Image(); i.onload = function () { ok(i); }; i.onerror = function () { no(new Error("이미지를 읽지 못했어요")); }; i.src = src;
    });
  }
  /** 데이터 주소로. PNG가 너무 크면(사진 같은 것) JPG로 */
  function out(c, png) {
    var u = png ? c.toDataURL("image/png") : "";
    return u && u.length < BIG ? u : c.toDataURL("image/jpeg", .9);
  }
  function canvas(w, h, back) {
    var c = document.createElement("canvas"); c.width = Math.round(w); c.height = Math.round(h);
    var g = c.getContext("2d"); g.fillStyle = back; g.fillRect(0, 0, c.width, c.height);
    return [c, g];
  }
  /** 화면의 색은 스타일시트에 있어서, 그림으로 떼어 내기 전에 계산된 모양을 하나하나 적어 넣는다 */
  function freeze(svg, w, h) {
    var copy = svg.cloneNode(true), a = [svg].concat([].slice.call(svg.querySelectorAll("*"))), b = [copy].concat([].slice.call(copy.querySelectorAll("*")));
    a.forEach(function (e, i) {
      var s = getComputedStyle(e), t = "";
      LOOK.forEach(function (k) { var v = s.getPropertyValue(k); if (v) t += k + ":" + v + ";"; });
      b[i].setAttribute("style", t);
    });
    [].forEach.call(copy.querySelectorAll(".vc-cx,.vc-hit,.vc-knob,title"), function (e) { e.remove(); });  // 마우스 자리, 잡는 자리
    copy.setAttribute("xmlns", "http://www.w3.org/2000/svg"); copy.setAttribute("width", w * SCALE); copy.setAttribute("height", h * SCALE);
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(copy));
  }
  function svg(el, head) {
    var v = el.viewBox.baseVal, w = v.width, h = v.height, css = getComputedStyle(document.documentElement), tone = function (k) { return css.getPropertyValue(k).trim(); };
    var keys = (head && head.keys) || [], top = keys.length ? 78 : 56, pad = 14;
    return image(freeze(el, w, h)).then(function (img) {
      var r = canvas((w + pad * 2) * SCALE, (h + top + pad) * SCALE, tone("--v-p")), g = r[1], x = pad + 2;
      g.scale(SCALE, SCALE);
      g.textBaseline = "alphabetic";
      g.fillStyle = tone("--v-ink"); g.font = "700 15px " + FONT; g.fillText(head.title, x, 25, w);
      g.fillStyle = tone("--v-soft"); g.font = "500 12px " + FONT; g.fillText(head.sub || "", x, 44, w);
      keys.forEach(function (k) {
        g.fillStyle = k[1]; g.fillRect(x, 60, 14, 3); x += 19;
        g.fillStyle = tone("--v-soft"); g.fillText(k[0], x, 65); x += g.measureText(k[0]).width + 14;
      });
      g.drawImage(img, pad, top, w, h);
      return out(r[0], true);
    });
  }
  function file(f) {
    return new Promise(function (ok, no) {
      var r = new FileReader(); r.onload = function () { ok(r.result); }; r.onerror = function () { no(new Error("이미지를 읽지 못했어요")); }; r.readAsDataURL(f);
    }).then(image).then(function (i) {
      var w = i.naturalWidth, h = i.naturalHeight, k = Math.min(1, LONG / Math.max(w, h));
      if (!w || !h) throw new Error("이미지를 읽지 못했어요");
      var r = canvas(w * k, h * k, "#fff"); r[1].imageSmoothingQuality = "high"; r[1].drawImage(i, 0, 0, r[0].width, r[0].height);
      return out(r[0], !/jpe?g|hei[cf]/i.test(f.type));
    });
  }
  window.ChartShot = { svg: svg, file: file };
})();
