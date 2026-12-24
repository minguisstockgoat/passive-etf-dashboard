/* 리밸런싱 윈도우 (홈) — data/windows.json 렌더링 */
(function () {
  'use strict';
  var U = window.PE || {};
  var won = U.won || function (v) { return Math.round((v || 0) / 1e8).toLocaleString() + '억'; };
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };
  var md = function (d) { return d ? (+d.slice(5, 7)) + '/' + (+d.slice(8, 10)) : '–'; };
  var dOff = function (o) { return o == null ? '–' : (o === 0 ? 'D0' : 'D' + (o > 0 ? '+' : '') + o); };
  var pp = function (v) { return (v > 0 ? '+' : '') + v.toFixed(2) + '%p'; };
  var SIG = { trimming: '분할 편출 진행', early: '사전 매매 감지', waiting: '대기', done: '본 매매 완료' };
  var STAT = { trimming: '축소 중', exited: '편출', entered: '편입', down: '비중↓', up: '비중↑' };
  var PRE = 10, POST = 3;
  var D = null, PASTF = 'split';

  /* D-10~D+3 막대. 매도(축소·편출)가 낀 날은 주황, 매수만 있던 날은 청록 */
  function bars(days, now, cls) {
    var by = {}; (days || []).forEach(function (d) { by[d.off] = d; });
    var mx = Math.max.apply(null, (days || []).map(function (d) { return d.to; }).concat([0.5]));
    var h = '';
    for (var o = -PRE; o <= POST; o++) {
      var d = by[o];
      var k = !d ? 'na' : (d.to < 0.05 ? '' : ((d.down || d.out) ? 's' : 't'));
      var ht = d ? Math.max(cls ? 2 : 3, Math.sqrt(d.to / mx) * 100) : 0;
      var tip = d ? (md(d.d) + ' ' + dOff(o) + ' · 턴오버 ' + d.to.toFixed(2) + '%p · 편입 ' + d.in + ' 편출 ' + d.out + ' ↑' + d.up + ' ↓' + d.down + (d.cash != null ? ' · 현금 ' + d.cash.toFixed(2) + '%' : '')) : dOff(o) + ' 자료 없음';
      h += '<i class="' + k + (o === now ? ' now' : '') + (cls && o === 0 ? ' d0' : '') + '" style="height:' + (d ? ht : (cls ? 2 : 8)) + (cls ? 'px' : '%') + '" title="' + esc(tip) + '"></i>';
    }
    return h;
  }
  function axis() {
    var h = '';
    for (var o = -PRE; o <= POST; o++) h += '<span class="' + (o === 0 ? 'd0' : '') + '">' + (o === 0 ? 'D' : (o % 2 === 0 || o === POST ? (o > 0 ? '+' : '') + o : '')) + '</span>';
    return h;
  }

  function card(w) {
    var badges = '<span class="w-badge ' + w.signal + '">' + SIG[w.signal] + '</span>';
    if (w.far && w.far.length) badges += '<span class="w-badge far" title="효력일보다 훨씬 이른 큰 매매 — 실제 정기변경일이 일정과 다를 수 있음">일정 외 매매 ' + w.far.map(function (f) { return dOff(f.off); }).join('·') + '</span>';
    var mv = (w.stocks || []).filter(function (s) { return s.status !== 'up' || s.tr > 0.3; }).slice(0, 6).map(function (s) {
      return '<tr><td>' + esc(s.n) + '<span class="st ' + s.status + '">' + STAT[s.status] + '</span></td>'
        + '<td class="r mut">' + s.w0.toFixed(2) + '→' + s.w1.toFixed(2) + '%</td>'
        + '<td class="r ' + (s.tr < 0 ? 'down' : 'up') + '">' + pp(s.tr) + '</td>'
        + '<td class="r">' + (s.remaining ? '<b>잔여 ' + won(s.remaining) + '</b>' : (s.amt ? won(Math.abs(s.amt)) : '')) + '</td></tr>';
    }).join('');
    return '<article class="w-card">'
      + '<div class="hd"><div><div class="nm"><a href="etf.html?ticker=' + w.ticker + '#window">' + esc(w.name) + '</a></div>'
      + '<div class="meta">효력 ' + md(w.date) + (w.estimated ? '(추정)' : '') + ' · 현재 ' + dOff(w.off_now) + ' · 시총 ' + won(w.aum) + ' · 평소 무매매 ' + Math.round((w.quiet || 0) * 100) + '%</div></div>'
      + '<div style="display:flex;flex-direction:column;gap:4px;align-items:flex-end">' + badges + '</div></div>'
      + '<div class="tl">' + bars(w.days, w.off_now) + '</div><div class="tl-ax">' + axis() + '</div>'
      + (mv ? '<table class="mv">' + mv + '</table>' : '<div class="meta" style="margin-top:10px">윈도우 시작 이후 구성 변화 없음</div>')
      + '</article>';
  }

  function renderOpen() {
    var L = D.open || [];
    var order = { trimming: 0, early: 1, done: 2, waiting: 3 };
    L = L.slice().sort(function (a, b) { return (order[a.signal] - order[b.signal]) || a.date.localeCompare(b.date) || (b.aum - a.aum); });
    $('open-grid').innerHTML = L.length ? L.map(card).join('')
      : '<div class="empty-box">지금 열려 있는 정기변경 윈도우가 없습니다. 아래 ‘다가오는 효력일’을 확인하세요.</div>';
  }

  function renderStocks() {
    var L = D.stocks || [];
    if (!L.length) { $('stock-tbl').innerHTML = '<div class="empty-box">열린 윈도우에서 감지된 종목 변화가 없습니다.</div>'; return; }
    $('stock-tbl').innerHTML = '<div class="card scroll-x"><table class="w-table"><thead><tr><th>종목</th><th>관련 ETF</th><th>누적 매도</th><th>누적 매수</th><th>잔여 매도 가능</th><th>5일 평균 거래대금</th><th>거래대금 대비</th></tr></thead><tbody>'
      + L.slice(0, 40).map(function (a) {
        var e = a.etfs.map(function (x) { return esc(x.name) + ' <span class="mut">' + STAT[x.status] + '</span>'; });
        return '<tr><td><b>' + esc(a.n) + '</b><small>' + a.c + '</small></td>'
          + '<td class="l" style="white-space:normal;max-width:320px;font-size:12px">' + e.slice(0, 3).join(' · ') + (e.length > 3 ? ' 외 ' + (e.length - 3) : '') + '</td>'
          + '<td class="down">' + (a.sell ? won(a.sell) : '–') + '</td>'
          + '<td class="up">' + (a.buy ? won(a.buy) : '–') + '</td>'
          + '<td>' + (a.remaining ? '<b>' + won(a.remaining) + '</b>' : '–') + '</td>'
          + '<td>' + (a.adtv5 ? won(a.adtv5) : '–') + '</td>'
          + '<td>' + (a.adv_days == null ? '–' : (a.adv_days >= 1 ? '<b class="down">' : '') + a.adv_days.toFixed(2) + '일' + (a.adv_days >= 1 ? '</b>' : '')) + '</td></tr>';
      }).join('') + '</tbody></table></div>';
  }

  function renderUpcoming() {
    var L = D.upcoming || [];
    $('up-list').innerHTML = L.length ? L.map(function (u) {
      var names = u.etfs.slice(0, 8).map(function (e) { return '<a href="etf.html?ticker=' + e.ticker + '">' + esc(e.name) + '</a>' + (e.estimated ? '<span class="mut">~</span>' : ''); }).join(' · ');
      return '<div class="up-row"><div class="dt">' + md(u.date) + '<small>' + (u.off ? 'D-' + u.off + ' 거래일' : '오늘') + ' · ' + u.etfs.length + '개</small></div>'
        + '<div class="names">' + names + (u.etfs.length > 8 ? ' <span class="mut">외 ' + (u.etfs.length - 8) + '개</span>' : '') + '</div>'
        + '<div class="aum">' + won(u.total_aum) + '<small>합산 시총</small></div></div>';
    }).join('') : '<div class="empty-box">앞으로 40거래일 안에 예정된 정기변경이 없습니다.</div>';
  }

  function renderPast() {
    var L = (D.past || []).filter(function (p) { return PASTF === 'all' || (PASTF === 'split' ? p.split : (p.pre_days > 0)); });
    L = L.slice().sort(function (a, b) { return b.date.localeCompare(a.date) || ((b.split ? 1 : 0) - (a.split ? 1 : 0)) || (b.turnover - a.turnover); });
    $('past-count').textContent = L.length + '건';
    $('past-tbl').innerHTML = L.length ? '<div class="card scroll-x"><table class="w-table"><thead><tr><th>ETF</th><th>효력일</th><th>D-10 … D … D+3</th><th>본 매매</th><th>매매일 수</th><th>총 턴오버</th><th>최대 현금</th><th>평소 무매매</th></tr></thead><tbody>'
      + L.slice(0, 120).map(function (p) {
        var nd = (p.days || []).filter(function (d) { return d.to >= 0.1; }).length;
        return '<tr><td><a href="etf.html?ticker=' + p.ticker + '#window">' + esc(p.name) + '</a>'
          + (p.split ? '<span class="st entered" style="background:#efeafd;color:#5a3fb8">분할</span>' : '')
          + (p.pre_days ? '<span class="st trimming">선매매 ' + p.pre_days + '일</span>' : '') + '<small>' + esc(p.manager) + ' · 시총 ' + won(p.aum) + '</small></td>'
          + '<td>' + md(p.date) + '</td><td><span class="minitl">' + bars(p.days, null, true) + '</span></td>'
          + '<td>' + dOff(p.main_off) + '</td><td>' + nd + '일</td><td>' + p.turnover.toFixed(1) + '%p</td>'
          + '<td>' + (p.cash_max == null ? '–' : p.cash_max.toFixed(2) + '%') + '</td><td>' + (p.quiet == null ? '–' : Math.round(p.quiet * 100) + '%') + '</td></tr>';
      }).join('') + '</tbody></table></div>' : '<div class="empty-box">해당하는 지난 윈도우가 없습니다.</div>';
  }

  function renderOff() {
    var L = D.offschedule || [];
    $('off-sec').hidden = !L.length;
    if (!L.length) return;
    $('off-tbl').innerHTML = '<div class="card scroll-x"><table class="w-table"><thead><tr><th>ETF</th><th>매매일</th><th>턴오버</th><th>등록된 일정</th><th>가장 가까운 예정일</th><th>주요 변화</th></tr></thead><tbody>'
      + L.map(function (x) {
        return '<tr><td><a href="etf.html?ticker=' + x.ticker + '">' + esc(x.name) + '</a><small>평소 무매매 ' + Math.round((x.quiet || 0) * 100) + '%</small></td>'
          + '<td>' + md(x.d) + '</td><td>' + x.to.toFixed(2) + '%p</td><td class="l">' + esc(x.schedule || '–') + '</td>'
          + '<td>' + (x.nearest ? md(x.nearest) + ' <span class="mut">(' + dOff(x.nearest_off) + ')</span>' : '–') + '</td>'
          + '<td class="l" style="font-size:12px">' + x.top.slice(0, 3).map(function (t) { return esc(t.n) + ' <span class="' + (t.tr < 0 ? 'down' : 'up') + '">' + pp(t.tr) + '</span>'; }).join(' · ') + '</td></tr>';
      }).join('') + '</tbody></table></div>';
  }

  function renderKpis() {
    var o = D.open || [];
    var hot = o.filter(function (w) { return w.signal === 'trimming' || w.signal === 'early'; });
    var rem = (D.stocks || []).reduce(function (s, a) { return s + (a.remaining || 0); }, 0);
    var nx = (D.upcoming || []).filter(function (u) { return u.off > 0; })[0];
    var splitN = (D.past || []).filter(function (p) { return p.split; }).length;
    $('kpis').innerHTML =
      '<div class="w-kpi"><div class="k">열린 윈도우</div><div class="v">' + o.length + '<small>개</small></div><div class="s">신호 ' + hot.length + ' · ' + (hot.slice(0, 2).map(function (w) { return esc(w.name); }).join(', ') || '없음') + '</div></div>'
      + '<div class="w-kpi"><div class="k">잔여 매도 가능 (전량 편출 가정)</div><div class="v">' + (rem ? won(rem) : '0') + '</div><div class="s">축소 중 종목 ' + (D.stocks || []).filter(function (a) { return a.remaining; }).length + '개</div></div>'
      + '<div class="w-kpi"><div class="k">다음 효력일</div><div class="v">' + (nx ? md(nx.date) : '–') + '</div><div class="s">' + (nx ? 'D-' + nx.off + ' · ' + nx.etfs.length + '개 ETF · ' + won(nx.total_aum) : '') + '</div></div>'
      + '<div class="w-kpi"><div class="k">지난 윈도우 중 분할 매매</div><div class="v">' + splitN + '<small>/ ' + (D.past || []).length + '</small></div><div class="s">하루에 몰지 않고 나눠 판 ETF</div></div>';
  }

  function boot(d) {
    D = d;
    $('asof').innerHTML = '구성 기준 <b>' + (d.as_of || '–') + '</b><br>생성 ' + (d.generated_at || '').replace('T', ' ').slice(0, 16);
    renderKpis(); renderOpen(); renderStocks(); renderUpcoming(); renderPast(); renderOff();
    $('note').innerHTML = esc(d.note) + ' 윈도우는 효력일 기준 D-' + d.params.pre + ' ~ D+' + d.params.post + ' 거래일. '
      + '‘평소 무매매’는 윈도우 밖 관측일 중 구성 변화가 없던 날의 비율입니다. ‘사전 매매’는 평소 조용한 ETF 가 D-5~D-2 에 축소·편출을 시작한 경우, '
      + '‘분할 편출 진행’은 D-5~D+1 사이에 일부만 줄여 놓은 종목이 남아 있는 경우입니다. 잔여 매도 가능 금액은 남은 비중을 전부 판다고 가정한 상한입니다.';
  }

  document.querySelectorAll('#past-filter button').forEach(function (b) {
    b.onclick = function () {
      PASTF = b.dataset.v;
      document.querySelectorAll('#past-filter button').forEach(function (x) { x.classList.toggle('on', x === b); });
      renderPast();
    };
  });
  fetch('data/windows.json?t=' + Date.now(), { cache: 'no-store' }).then(function (r) { return r.json(); }).then(boot)
    .catch(function () { $('open-grid').innerHTML = '<div class="empty-box">windows.json 을 불러오지 못했습니다.</div>'; });
})();
