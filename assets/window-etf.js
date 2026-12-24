/* ETF 상세 — 이 ETF 의 정기변경 윈도우(진행 중·지난 회차) */
(function () {
  'use strict';
  var t = new URLSearchParams(location.search).get('ticker');
  if (!t) return;
  var won = (window.PE && window.PE.won) || function (v) { return Math.round((v || 0) / 1e8).toLocaleString() + '억'; };
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };
  var md = function (d) { return d ? (+d.slice(5, 7)) + '/' + (+d.slice(8, 10)) : '–'; };
  var dOff = function (o) { return o == null ? '–' : (o === 0 ? 'D0' : 'D' + (o > 0 ? '+' : '') + o); };
  var pp = function (v) { return (v > 0 ? '+' : '') + v.toFixed(2) + '%p'; };
  var STAT = { trimming: '축소 중', exited: '편출', entered: '편입', down: '비중↓', up: '비중↑' };
  var SIG = { trimming: '분할 편출 진행', early: '사전 매매 감지', waiting: '대기', done: '본 매매 완료' };

  function bars(days, now) {
    var by = {}; (days || []).forEach(function (d) { by[d.off] = d; });
    var mx = Math.max.apply(null, (days || []).map(function (d) { return d.to; }).concat([0.5]));
    var h = '', ax = '';
    for (var o = -10; o <= 3; o++) {
      var d = by[o], k = !d ? 'na' : (d.to < 0.05 ? '' : ((d.down || d.out) ? 's' : 't'));
      h += '<i class="' + k + (o === now ? ' now' : '') + '" style="height:' + (d ? Math.max(3, Math.sqrt(d.to / mx) * 100) : 8) + '%" title="' + (d ? md(d.d) + ' 턴오버 ' + d.to.toFixed(2) + '%p' : '자료 없음') + '"></i>';
      ax += '<span class="' + (o === 0 ? 'd0' : '') + '">' + (o === 0 ? 'D' : (o > 0 ? '+' : '') + o) + '</span>';
    }
    return '<div class="tl" style="height:70px">' + h + '</div><div class="tl-ax">' + ax + '</div>';
  }

  function block(w, live) {
    var tag = live ? '<span class="w-badge ' + w.signal + '" style="margin-left:8px">' + SIG[w.signal] + '</span>' : '';
    if (w.split) tag += '<span class="w-badge split" style="margin-left:6px">분할 매매</span>';
    var days = (w.days || []).filter(function (d) { return d.to >= 0.05; }).map(function (d) {
      return '<tr><td>' + md(d.d) + ' <span class="mut">' + dOff(d.off) + '</span></td><td>' + d.to.toFixed(2) + '%p</td>'
        + '<td>' + d.in + ' / ' + d.out + ' / ' + d.up + ' / ' + d.down + '</td><td>' + (d.cash == null ? '–' : d.cash.toFixed(2) + '%') + '</td>'
        + '<td class="l" style="font-size:12px">' + d.top.slice(0, 4).map(function (x) { return esc(x.n) + ' <span class="' + (x.tr < 0 ? 'down' : 'up') + '">' + pp(x.tr) + '</span>'; }).join(' · ') + '</td></tr>';
    }).join('');
    var st = (w.stocks || []).slice(0, 15).map(function (s) {
      return '<tr><td>' + esc(s.n) + '<span class="st ' + s.status + '">' + STAT[s.status] + '</span></td><td>' + s.w0.toFixed(2) + ' → ' + s.w1.toFixed(2) + '%</td>'
        + '<td class="' + (s.tr < 0 ? 'down' : 'up') + '">' + pp(s.tr) + '</td><td>' + (s.amt ? won(Math.abs(s.amt)) : '–') + '</td>'
        + '<td>' + (s.remaining ? '<b>' + won(s.remaining) + '</b>' : '–') + '</td></tr>';
    }).join('');
    return '<div class="w-card" style="margin-bottom:12px"><div class="nm">효력 ' + md(w.date) + ' · 본 매매 ' + dOff(w.main_off) + tag + '</div>'
      + '<div class="meta">윈도우 턴오버 ' + (w.turnover || 0).toFixed(1) + '%p · 최대 현금 ' + (w.cash_max == null ? '–' : w.cash_max.toFixed(2) + '%') + (live ? ' · 현재 ' + dOff(w.off_now) : '') + '</div>'
      + bars(w.days, live ? w.off_now : null)
      + (days ? '<div class="scroll-x"><table class="w-table" style="margin-top:12px"><thead><tr><th>매매일</th><th>턴오버</th><th>편입/편출/↑/↓</th><th>현금</th><th>주요 변화</th></tr></thead><tbody>' + days + '</tbody></table></div>' : '<div class="meta" style="margin-top:8px">윈도우 안 구성 변화 없음</div>')
      + (st ? '<div class="scroll-x"><table class="w-table" style="margin-top:8px"><thead><tr><th>종목 (윈도우 시작 대비)</th><th>비중</th><th>변화</th><th>추정 금액</th><th>잔여 매도 가능</th></tr></thead><tbody>' + st + '</tbody></table></div>' : '')
      + '</div>';
  }

  function render(W) {
    var live = (W.open || []).filter(function (w) { return w.ticker === t; });
    var past = (W.past || []).filter(function (w) { return w.ticker === t && !live.some(function (l) { return l.date === w.date; }); });
    var host = document.createElement('section');
    host.className = 'we'; host.id = 'window';
    host.innerHTML = '<h2>정기변경 윈도우</h2><p class="desc">효력일 D-10 ~ D+3 거래일의 일간 구성 변화. 이 ETF 가 정기변경을 하루에 몰아서 하는지, 며칠에 나눠서 하는지 확인할 수 있습니다.</p>'
      + (live.concat(past).length ? live.map(function (w) { return block(w, true); }).join('') + past.slice(0, 3).map(function (w) { return block(w, false); }).join('')
        : '<div class="empty-box">관측 기간(최근 32거래일) 안에 정기변경 윈도우가 없습니다.</div>');
    var anchor = document.getElementById('daily-changes');
    anchor.parentNode.insertBefore(host, anchor);
    if (location.hash === '#window') host.scrollIntoView();
  }

  var data = fetch('data/windows.json', { cache: 'no-store' }).then(function (r) { return r.json(); });
  var tries = 0;
  (function wait() {                       // etf.js 가 상세를 다 그린 뒤 끼워 넣는다
    if (document.getElementById('daily-changes')) { data.then(render).catch(function () {}); return; }
    if (++tries < 100) setTimeout(wait, 100);
  })();
})();
