"""정기변경 '윈도우' 감시 — 일정(사전)과 일간 구성 추적(사후)을 하나로 잇는다.

왜 필요한가
-----------
평소엔 구성을 거의 안 건드리는 ETF 가 정기변경 효력일 며칠 전부터 특정 종목의
CU 수량을 줄이고 현금을 쌓기 시작하면, 그건 그 종목을 편출·축소 중이라는 뜻이다.
일간 트래커를 늘 보는 건 소음이지만 **효력일 전후 [D-10, D+3] 구간의 움직임**은
매매 판단에 쓸 수 있다. 2026-12 정기변경 실측:

  * 대형 지수형(KODEX 200·TIGER 200·코스닥150 계열)은 효력일 전후 하루에 몰아서 한다.
    (운용사마다 PDF 기준일 관행이 달라 KODEX·HANARO 는 D-1, TIGER·RISE 는 D0 에 보인다)
  * 소형 테마형 일부는 나눠서 한다 — PLUS 고배당주(D-2·D-1 각 3.6%p 선매매 후 D0 18.9%p),
    PLUS 태양광&ESS(레이크머티리얼즈 D0 −2.8%p → D+1 전량 편출, 현금 4.3%까지),
    ACE 포스코그룹포커스(포스코엠텍 D-1·D0 연속 축소 후 D+1 본 매매).

그래서 ETF 마다 '평소 얼마나 조용한지'(윈도우 밖 무매매 비율)를 기준선으로 두고,
윈도우 안에서 (1) 조용하던 ETF 가 효력일 2거래일 이상 전에 매매를 시작했거나
(2) 어떤 종목을 일부만 줄여 놓은 상태(=잔여 매도가 남았을 수 있음)를 신호로 잡는다.

산출
----
data/windows.json          — 화면용: 열린 윈도우·종목별 수급·다가오는 일정·지난 윈도우
data/windows_archive.json  — 닫힌 윈도우의 압축 기록 (history/ 는 32관측일만 남아서 따로 보존)

모든 금액은 '시가총액 × 비중 변화' 가정 금액이며 실제 체결이 아니다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

import kr_holidays as KH
import rebal_history as RH

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = DATA / "windows.json"
ARCHIVE = DATA / "windows_archive.json"
ALERT_STATE = ROOT / "logs" / "window_alerts.json"
KST = dt.timezone(dt.timedelta(hours=9))

PRE, POST = 10, 3          # 윈도우 = 효력일 D 기준 [D-10, D+3] 거래일
TRADE_MIN = 0.05           # 하루 턴오버(%p) 이 이상이면 '매매가 있었던 날'
QUIET = 0.8                # 윈도우 밖 무매매 비율이 이 이상이면 '평소 조용한 ETF'
EARLY_OFF = -2             # 효력일 2거래일 이상 전의 매매는 '사전 매매'
NEAR = -5                  # 그보다 이른(D-6 이전) 큰 매매는 사전 매매가 아니라 '일정 외 매매'로 본다
OFFSCHED_TO = 1.0          # 윈도우 밖에서 이 이상(%p) 매매하면 '일정 외 매매' (일정 오류·수시 조정)
TRIM = 0.10                # 윈도우 시작 대비 CU 수량이 10% 이상 줄었는데 남아 있으면 '축소 중'
UPCOMING_SESSIONS = 40     # 다가오는 일정에 보여줄 범위

FUT_RE = re.compile(r"선물|\bF\s*\d{6}")


def read(p, default=None):
    return json.loads(p.read_text()) if p.exists() else default


def write(p, data):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    tmp.replace(p)


# ── 영업일 ────────────────────────────────────────────────────────────────
HOL = None


def _hol():
    global HOL
    if HOL is None:
        HOL = KH.load()
    return HOL


def is_session(d: dt.date) -> bool:
    return d.weekday() < 5 and d not in _hol()


def offset(day: str, eff: str) -> int:
    """day 가 효력일 eff 로부터 몇 거래일 떨어졌나 (전이면 음수). day 가 휴장일이면
    그 다음 거래일 기준."""
    a, b = dt.date.fromisoformat(day), dt.date.fromisoformat(eff)
    if a == b:
        return 0
    lo, hi, sign = (a, b, -1) if a < b else (b, a, 1)
    n, x = 0, lo
    while x < hi:
        x += dt.timedelta(days=1)
        n += is_session(x)
    return sign * n


# ── 구성 비교 ────────────────────────────────────────────────────────────
def is_stock(code: str, name: str) -> bool:
    return len(code) == 6 and code[0].isdigit() and not FUT_RE.search(name or "")


def snap(holdings):
    s = RH.to_snap(holdings) or {}
    return {c: v for c, v in s.items() if is_stock(c, v["n"])}


def cash_pct(holdings) -> float:
    """100 − 주식 비중 합. 운용사마다 현금 행을 싣기도(TIGER '원화예금') 빼기도(KODEX)
    해서 주식 비중 합으로 통일한다. 비중이 소수 2자리라 ±0.1%p 정도는 반올림 잡음."""
    s = snap(holdings)
    return round(100 - sum(v["w"] for v in s.values()), 2) if s else None


def day_diff(a, b, cap, aum):
    A, B = snap(a["holdings"]), snap(b["holdings"])
    if not A or not B:
        return None
    r = RH.diff(A, B, cap, aum)
    moved = [i for i in r["items"] if i["t"] not in ("same", "ca", "recode")]
    to = sum(abs(i["tr"]) for i in moved) / 2
    return r, moved, round(to, 3)


# ── 일정 ─────────────────────────────────────────────────────────────────
def events_for(e: dict, rebal: dict | None, lo: str | None = None, hi: str | None = None) -> list[dict]:
    """정기변경 효력일 목록 = 규칙으로 계산한 과거일 + rebal_history 가 찾은 과거일 + 앞으로의 예정일.
    rebal_history 결과만 쓰면 그 배치가 아직 안 돈 회차(예: 2026-12 일부)가 빠져 윈도우를 놓친다."""
    out = {}
    if lo and hi:
        for x in RH.past_events(e, dt.date.fromisoformat(lo) - dt.timedelta(days=20),
                                dt.date.fromisoformat(hi)):
            d = x["date"].isoformat()
            out[d] = {"date": d, "estimated": bool(x["est"]), "rule": x["rule"]}
    rule_dates = [dt.date.fromisoformat(d) for d in out]
    for x in (rebal or {}).get("events", []):
        # 옛 규칙으로 계산해 둔 이력이 지금 규칙의 효력일과 며칠 차이로 겹치면 같은 회차다 → 지금 규칙을 따른다
        xd = dt.date.fromisoformat(x["date"])
        if x["date"] not in out and any(abs((xd - r).days) <= 6 for r in rule_dates):
            continue
        out[x["date"]] = {"date": x["date"], "estimated": bool(x.get("est")), "rule": x.get("rule")}
    rb = e.get("rebalance") or {}
    for d in rb.get("dates", []):
        out.setdefault(d, {"date": d, "estimated": bool(rb.get("estimated")), "rule": rb.get("rule")})
    return sorted(out.values(), key=lambda x: x["date"])


# ── 한 ETF 의 한 윈도우 ──────────────────────────────────────────────────
def analyse(e, ev, snaps, adv, today):
    eff = ev["date"]
    aum = float(e.get("market_cap") or 0)
    cap = e.get("cap")
    offs = [(offset(s["asof"], eff), s) for s in snaps]
    inwin = [(o, s) for o, s in offs if -PRE <= o <= POST]
    before = [s for o, s in offs if o < -PRE]
    if not inwin or not before:
        return None                      # 윈도우 시작 전 기준점이 없으면 판단 불가
    base = before[-1]
    seq = [(None, base)] + inwin

    days, last_cut = [], {}
    for (_, a), (o, b) in zip(seq, seq[1:]):
        dd = day_diff(a, b, cap, aum)
        if not dd:
            continue
        r, moved, to = dd
        s = r["sum"]
        top = sorted(moved, key=lambda i: -abs(i["tr"]))[:5]
        for i in moved:
            if i["t"] in ("down", "out"):
                last_cut[i["c"]] = o
        days.append({"d": b["asof"], "off": o, "to": to, "in": s["in"], "out": s["out"],
                     "up": s["up"], "down": s["down"], "cash": cash_pct(b["holdings"]),
                     "top": [{"c": i["c"], "n": i["n"], "t": i["t"], "tr": round(i["tr"], 3),
                              "amt": i.get("amt")} for i in top]})

    # 종목별 누적은 '가까운 윈도우'(D-5 이후) 시작점 대비로 잰다. 그보다 이른 큰 매매는
    # 일정 외 매매(far)로 따로 표시하고, 지금 움직이는 물량에는 섞지 않는다.
    latest = inwin[-1][1]
    near_base = [s for o, s in offs if o < NEAR]
    base = near_base[-1] if near_base else base
    A, B = snap(base["holdings"]), snap(latest["holdings"])
    net = RH.diff(A, B, cap, aum) if A and B else {"items": [], "sum": {}}
    # 종목별 일간 궤적 (CU 수량, 윈도우 시작=100)
    path = {}
    for _, s in [(None, base)] + [(o, x) for o, x in inwin if o >= NEAR]:
        S = snap(s["holdings"])
        for c in set(A) | set(B):
            path.setdefault(c, []).append(round(S[c]["s"] / A[c]["s"] * 100, 1)
                                          if c in A and A[c]["s"] and c in S else (0 if c in A else None))
    stocks = []
    for i in net["items"]:
        if i["t"] in ("same", "ca", "recode"):
            continue
        c = i["c"]
        s0, s1 = i["s0"], i["s1"]
        # 수량 기준 매도(t=down)이면서 비중도 10% 이상 줄었는데 아직 남아 있으면 '축소 중'.
        # (CU 크기 변경·가격효과만으로는 down 이 나오지 않게 diff 가 보정한다)
        # 그리고 마지막으로 줄인 날이 [D-5, D+1] 안이어야 한다 — 훨씬 전에 줄이고 멈췄다면
        # 그건 진행 중인 분할 매도가 아니라 이미 끝난 비중 조정이다.
        lc = last_cut.get(c)
        if i["t"] == "down" and s1 and i["w1"] < i["w0"] * (1 - TRIM) and lc is not None and NEAR <= lc <= 1:
            status = "trimming"           # 일부만 줄여 놓음 → 잔여 매도 가능성
        elif s0 and not s1:
            status = "exited"
        elif not s0 and s1:
            status = "entered"
        else:
            status = "up" if i["tr"] > 0 else "down"
        remaining = int(round(i["w1"] / 100 * aum)) if status == "trimming" else None
        a5 = (adv.get(c) or {}).get("adtv5")
        stocks.append({"c": c, "n": i["n"], "status": status, "t": i["t"],
                       "w0": i["w0"], "w1": i["w1"], "tr": round(i["tr"], 3),
                       "amt": i.get("amt"), "remaining": remaining, "adtv5": a5,
                       "path": path.get(c)})
    stocks.sort(key=lambda x: -abs(x["tr"]))

    traded = [d for d in days if d["to"] >= TRADE_MIN and d["off"] >= NEAR]
    main = max(traded, key=lambda d: d["to"]) if traded else None
    # 본 매매일 외의 '의미 있는' 매매일: 본 매매의 10% 이상 규모이고 매도(축소·편출)가 낀 날.
    # 남는 현금으로 비중 상위 몇 종목을 조금 사는 날(설정·분배 처리)은 리밸런싱이 아니다.
    sig_day = lambda d: d is not main and d["to"] >= max(0.1, 0.1 * main["to"]) and (d["down"] or d["out"])
    side = [d for d in traded if main and sig_day(d)]
    pre = [d for d in side if d["d"] < main["d"]]
    early = [d for d in traded if NEAR <= d["off"] <= EARLY_OFF and d["to"] >= 0.1 and (d["down"] or d["out"])]
    far = [d for d in days if d["off"] < NEAR and d["to"] >= OFFSCHED_TO]
    cur_off = offset(latest["asof"], eff)
    today_off = offset(today, eff)
    state = "open" if today_off <= POST else "closed"
    stale = state == "open" and offset(latest["asof"], today) < -2
    if state == "closed":                 # 끝난 윈도우의 '축소 중'은 그냥 비중 축소다
        for x in stocks:
            if x["status"] == "trimming":
                x["status"], x["remaining"] = "down", None
    return {
        "date": eff, "estimated": ev["estimated"], "rule": ev["rule"],
        "state": state, "stale": stale, "latest": latest["asof"], "off_now": cur_off,
        "days": days, "main": main["d"] if main else None,
        "main_off": main["off"] if main else None,
        "pre_days": len(pre), "early_days": len(early),
        "far": [{"d": d["d"], "off": d["off"], "to": d["to"]} for d in far],
        "split": bool(side),
        "cash_max": max((d["cash"] for d in days if d["cash"] is not None), default=None),
        "turnover": round(sum(d["to"] for d in days), 3),
        "trimming": sum(1 for s in stocks if s["status"] == "trimming"),
        "stocks": stocks[:40],
    }


def quiet_ratio(snaps, wins_dates, cap, aum):
    """윈도우 밖 날들 중 매매가 없었던 비율 — ETF 의 '평소 성격'."""
    days = n = 0
    for a, b in zip(snaps, snaps[1:]):
        if any(-PRE <= offset(b["asof"], d) <= POST for d in wins_dates):
            continue
        dd = day_diff(a, b, cap, aum)
        if not dd:
            continue
        days += 1
        n += dd[2] < TRADE_MIN
    return round(n / days, 3) if days else None


def signal(w, quiet):
    if w["state"] != "open" or w.get("stale"):
        return None
    if w["trimming"] and w["off_now"] <= 1:
        return "trimming"                 # 일부 축소만 된 종목이 남아 있다
    if w["early_days"] and (quiet or 0) >= QUIET:
        return "early"                    # 평소 조용한 ETF 가 효력일 2일+ 전에 매매 시작
    if w["main"]:
        return "done"
    return "waiting"


# ── 다가오는 일정 ────────────────────────────────────────────────────────
def upcoming(etfs, today):
    t0 = dt.date.fromisoformat(today)
    horizon, n, x = None, 0, t0
    while n < UPCOMING_SESSIONS:
        x += dt.timedelta(days=1)
        n += is_session(x)
    horizon = x.isoformat()
    by = {}
    for e in etfs:
        rb = e.get("rebalance") or {}
        for d in rb.get("dates", []):
            if today <= d <= horizon:
                by.setdefault(d, []).append({
                    "ticker": e["ticker"], "name": e["name"], "manager": e["manager"],
                    "aum": e.get("market_cap"), "estimated": bool(rb.get("estimated")),
                    "rule": rb.get("rule")})
    out = []
    for d in sorted(by):
        L = sorted(by[d], key=lambda x: -(x["aum"] or 0))
        out.append({"date": d, "off": -offset(today, d) if d > today else 0,
                    "total_aum": sum(x["aum"] or 0 for x in L), "etfs": L})
    return out


# ── 알림 (내 텔레그램 DM — 공매도 대시보드와 같은 봇) ──────────────────────
def _tg_conf():
    """keys.env 의 TELEGRAM_* 는 리포트 채널 봇이라 쓰지 않는다. 개인 DM 알림은
    공매도 대시보드 .env 의 봇/채팅을 함께 쓴다."""
    p = Path.home() / "short-dashboard" / ".env"
    conf = {}
    if p.exists():
        for line in p.read_text().splitlines():
            k, sep, v = line.partition("=")
            if sep and k.strip() in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
                conf[k.strip()] = v.strip().strip('"').strip("'")
    return conf.get("TELEGRAM_BOT_TOKEN"), conf.get("TELEGRAM_CHAT_ID")


def _send(text):
    token, chat = _tg_conf()
    if not (token and chat):
        print("window alert: telegram not configured")
        return False
    body = urllib.parse.urlencode({"chat_id": chat, "text": "[ETF 리밸런싱]\n" + text,
                                   "disable_web_page_preview": "true"}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(
                f"https://api.telegram.org/bot{token}/sendMessage", data=body), timeout=15) as r:
            return bool(json.load(r).get("ok"))
    except Exception as ex:                       # 알림 실패가 수집을 막으면 안 된다
        print("window alert failed:", type(ex).__name__)
        return False


def _eok(v):
    return "–" if v is None else f"{v/1e8:,.0f}억"


def alert(windows):
    st = read(ALERT_STATE, {}) or {}
    msgs = []
    for w in windows:
        if w["signal"] not in ("early", "trimming"):
            continue
        key = f"{w['ticker']}|{w['date']}|{w['latest']}"
        if key in st:
            continue
        st[key] = dt.datetime.now(KST).isoformat(timespec="seconds")
        head = "사전 매매 감지" if w["signal"] == "early" else "분할 편출 진행 중"
        lines = [f"■ {w['name']} — {head} (효력 {w['date'][5:]}, 현재 D{w['off_now']:+d}, 평소 무매매 {round((w['quiet'] or 0)*100)}%)"]
        for s in [s for s in w["stocks"] if s["status"] in ("trimming", "exited", "entered")][:4]:
            tag = {"trimming": "축소 중", "exited": "편출", "entered": "편입"}[s["status"]]
            rem = f" · 잔여 {_eok(s['remaining'])}" if s["remaining"] else ""
            lines.append(f"  {s['n']} {tag} {s['w0']:.2f}→{s['w1']:.2f}%{rem}")
        msgs.append("\n".join(lines))
    if msgs:
        ok = _send("🔎 정기변경 윈도우 신호\n\n" + "\n\n".join(msgs[:8])
                   + "\n\nhttps://minguisstockgoat.github.io/passive-etf-dashboard/")
        if ok:
            ALERT_STATE.parent.mkdir(exist_ok=True)
            write(ALERT_STATE, {k: v for k, v in sorted(st.items())[-500:]})
    return len(msgs)


# ── 본체 ─────────────────────────────────────────────────────────────────
def build(send_alerts=False):
    meta = read(DATA / "etfs.json")
    adv = (read(DATA / "impact" / "market.json", {}) or {}).get("stocks", {})
    archive = read(ARCHIVE, {}) or {}
    today = dt.datetime.now(KST).date().isoformat()
    windows, offsched = [], []
    for e in meta["etfs"]:
        h = read(DATA / "history" / f"{e['ticker']}.json", {"snapshots": []})
        snaps = [s for s in h["snapshots"] if s.get("holdings")]
        if len(snaps) < 3:
            continue
        lo, hi = snaps[0]["asof"], snaps[-1]["asof"]
        evs = events_for(e, read(DATA / "rebal" / f"{e['ticker']}.json"), lo, hi)
        relevant = [ev for ev in evs if offset(lo, ev["date"]) <= POST and offset(hi, ev["date"]) >= -PRE]
        q = quiet_ratio(snaps, [ev["date"] for ev in relevant], e.get("cap"), float(e.get("market_cap") or 0))
        # 최근 10거래일 중 어느 윈도우에도 안 걸리는 큰 매매 → 일정 오류이거나 수시 조정
        aum_e = float(e.get("market_cap") or 0)
        for x, y in zip(snaps[-11:], snaps[-10:]):
            if any(-PRE <= offset(y["asof"], ev["date"]) <= POST for ev in evs):
                continue
            dd = day_diff(x, y, e.get("cap"), aum_e)
            if dd and dd[2] >= OFFSCHED_TO and (q or 0) >= QUIET:
                r, moved, to = dd
                nearest = min(evs, key=lambda ev: abs(offset(y["asof"], ev["date"])), default=None)
                offsched.append({"ticker": e["ticker"], "name": e["name"], "manager": e["manager"],
                                 "aum": e.get("market_cap"), "d": y["asof"], "to": to, "quiet": q,
                                 "schedule": e.get("schedule_label"),
                                 "nearest": nearest["date"] if nearest else None,
                                 "nearest_off": offset(y["asof"], nearest["date"]) if nearest else None,
                                 "top": [{"c": i["c"], "n": i["n"], "t": i["t"], "tr": round(i["tr"], 3)}
                                         for i in sorted(moved, key=lambda i: -abs(i["tr"]))[:5]]})
        for ev in relevant:
            w = analyse(e, ev, snaps, adv, today)
            if not w:
                continue
            w.update({"ticker": e["ticker"], "name": e["name"], "manager": e["manager"],
                      "aum": e.get("market_cap"), "quiet": q, "index": e.get("index_name")})
            w["signal"] = signal(w, q)
            windows.append(w)
            if w["state"] == "closed" and w["main"]:
                archive[f"{e['ticker']}|{w['date']}"] = {k: w[k] for k in (
                    "ticker", "name", "manager", "date", "aum", "quiet", "main", "main_off",
                    "pre_days", "early_days", "split", "cash_max", "turnover", "days")} | {
                    "stocks": [{k: s[k] for k in ("c", "n", "status", "w0", "w1", "tr", "amt")}
                               for s in w["stocks"][:15]]}

    open_w = [w for w in windows if w["state"] == "open"]
    # 종목별 합산 — 열린 윈도우만 (지금 매매 판단에 쓰는 표)
    agg = {}
    for w in open_w:
        for s in w["stocks"]:
            a = agg.setdefault(s["c"], {"c": s["c"], "n": s["n"], "sell": 0, "buy": 0,
                                        "remaining": 0, "adtv5": s["adtv5"], "etfs": []})
            amt = s["amt"] or 0
            a["sell" if amt < 0 else "buy"] += abs(amt)
            a["remaining"] += s["remaining"] or 0
            a["etfs"].append({"ticker": w["ticker"], "name": w["name"], "status": s["status"],
                              "tr": s["tr"], "date": w["date"]})
    stocks = sorted(agg.values(), key=lambda a: -(a["sell"] + a["buy"] + a["remaining"]))
    for a in stocks:
        tot = a["sell"] + a["remaining"]
        a["net"] = a["buy"] - a["sell"]
        a["adv_days"] = round(max(tot, a["buy"]) / a["adtv5"], 2) if a["adtv5"] else None
    # 거래대금 대비 미미한 건 화면에서 뺀다 (0.02일치 미만이면서 잔여 매도도 없는 종목)
    stocks = [a for a in stocks if a["remaining"] or (a["adv_days"] or 0) >= 0.02
              or (a["adv_days"] is None and a["sell"] + a["buy"] >= 1e9)]

    order = {"trimming": 0, "early": 1, "waiting": 2, "done": 3, None: 4}
    windows.sort(key=lambda w: (order[w["signal"]], w["date"], -(w["aum"] or 0)))
    past = sorted(archive.values(), key=lambda w: (w["date"], -(w["aum"] or 0)), reverse=True)
    payload = {
        "generated_at": dt.datetime.now(KST).isoformat(timespec="seconds"),
        "as_of": max((w["latest"] for w in windows), default=None),
        "params": {"pre": PRE, "post": POST, "trade_min": TRADE_MIN, "quiet": QUIET,
                   "early_off": EARLY_OFF, "trim": TRIM},
        "open": open_w,
        "stocks": stocks[:80],
        "upcoming": upcoming(meta["etfs"], today),
        "offschedule": sorted(offsched, key=lambda x: (x["d"], -x["to"]), reverse=True)[:40],
        "past": past[:200],
        "note": "금액은 시가총액 × 비중 변화로 계산한 가정 금액이며 실제 체결이 아닙니다. "
                "운용사마다 PDF 기준일 관행이 달라 같은 매매가 하루 어긋나 보일 수 있습니다.",
    }
    write(OUT, payload)
    write(ARCHIVE, archive)
    sig = {k: sum(1 for w in open_w if w["signal"] == k) for k in ("trimming", "early", "waiting", "done")}
    print(f"WINDOWS open {len(open_w)} {sig} · upcoming {len(payload['upcoming'])} dates · archive {len(archive)}")
    if send_alerts:
        n = alert(open_w)
        if n:
            print(f"WINDOWS alerts sent: {n}")
    return payload


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--alert", action="store_true", help="새 신호를 텔레그램으로 보낸다")
    a = ap.parse_args()
    build(send_alerts=a.alert)
