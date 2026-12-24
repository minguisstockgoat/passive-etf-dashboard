# -*- coding: utf-8 -*-
"""정기변경 일정 감사 — 등록된 규칙이 맞는지 '실제로 구성이 바뀐 날'로 검증한다.

rebal_history 는 규칙이 예상한 효력일 전후 며칠만 조회하므로, 규칙이 틀리면
'변동 없음'으로만 나오고 진짜 날짜는 알 수 없다. 여기서는 규칙을 믿지 않고
최근 13개월 전체를 이분 탐색해 구성이 실질적으로 바뀐 모든 날을 찾는다.

  py audit_schedule.py                 # 전 종목 스캔 → _verify/audit_actual.json
  py audit_schedule.py --tickers 0115D0 0115E0
  py audit_schedule.py --report        # 스캔 결과와 등록 규칙 대조표만 출력

조회 결과는 rebal_history 와 같은 캐시(.rebal_cache)를 쓴다.
"""
from __future__ import annotations
import argparse, datetime as dt, json, os, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

import rebal_history as RH
import rebal_dates as RD

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "_verify", "audit_actual.json")
START = dt.date(2025, 11, 17)
MAX_CALLS = 110            # ETF 하나에 쓰는 조회 상한(잡음 많은 지수 복제형이 끝없이 파고들지 않게)
_lock = threading.Lock()


def big(d) -> bool:
    """정기변경급 변화: 편입·편출이 있거나 턴오버 0.5%p 이상."""
    s = d["sum"]
    return (s["in"] + s["out"] > 0) or s["to"] >= 0.5


def scan(e: dict, today: dt.date) -> dict:
    src = RH.Source(e)
    days = RH.bdays_between(START, today)
    cap = e.get("cap")
    get = lambda i: src.get(days[i])
    lo, hi = 0, len(days) - 1
    while lo < hi and get(lo) is None:
        lo += max(1, (hi - lo) // 12)              # 상장 전 구간은 성기게 건너뛴다
    lo = min(lo, hi)
    while hi > lo and get(hi) is None:
        hi -= 1
    found, truncated = [], False

    def rec(a, b):
        nonlocal truncated
        A, B = get(a), get(b)
        if A is None or B is None:
            return
        d = RH.diff(A, B, cap)
        if not big(d):
            return
        if b - a == 1:
            s = d["sum"]
            top = sorted([i for i in d["items"] if i["t"] not in ("same", "ca", "recode")],
                         key=lambda i: -abs(i["tr"]))[:4]
            found.append({"pre": days[a].isoformat(), "post": days[b].isoformat(), "to": round(s["to"], 3),
                          "in": s["in"], "out": s["out"], "up": s["up"], "down": s["down"],
                          "top": [[i["n"], i["t"], round(i["tr"], 2)] for i in top]})
            return
        if src.calls >= MAX_CALLS:
            truncated = True
            s = d["sum"]
            found.append({"pre": days[a].isoformat(), "post": days[b].isoformat(), "to": round(s["to"], 3),
                          "in": s["in"], "out": s["out"], "up": s["up"], "down": s["down"], "wide": True})
            return
        mid = (a + b) // 2
        for off in (0, 1, -1, 2, -2, 3, -3, 4, -4):
            m = mid + off
            if a < m < b and get(m) is not None:
                rec(a, m); rec(m, b)
                return
        s = d["sum"]
        found.append({"pre": days[a].isoformat(), "post": days[b].isoformat(), "to": round(s["to"], 3),
                      "in": s["in"], "out": s["out"], "up": s["up"], "down": s["down"], "wide": True})

    if lo < hi:
        rec(lo, hi)
    return {"ticker": e["ticker"], "name": e["name"], "manager": e["manager"],
            "from": days[lo].isoformat() if days else None, "to": days[hi].isoformat() if days else None,
            "calls": src.calls, "failures": src.failures, "truncated": truncated,
            "changes": sorted(found, key=lambda x: x["post"])}


def run(tickers):
    meta = json.load(open(os.path.join(RH.DATA, "etfs.json"), encoding="utf-8"))["etfs"]
    if tickers:
        meta = [e for e in meta if e["ticker"] in tickers]
    done = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    today = RH.kst_today()
    today = today if RH.is_bday(today) else RH.bday_shift(today, -1)
    by_mgr = {}
    for e in meta:
        if e["ticker"] in done and not tickers:
            continue
        by_mgr.setdefault(e["manager"], []).append(e)

    def work(mgr, L):                               # 운용사별로 한 줄(사이트별 과다요청 방지)
        for e in L:
            t0 = time.time()
            try:
                r = scan(e, today)
            except Exception as ex:
                RH.log(f"  ! {e['name']} 스캔 실패: {type(ex).__name__} {str(ex)[:80]}")
                continue
            with _lock:
                done[e["ticker"]] = r
                tmp = OUT + ".tmp"
                json.dump(done, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
                os.replace(tmp, OUT)
            RH.log(f"  {mgr:6} {e['name'][:26]:28} 변화 {len(r['changes']):2d}건 조회 {r['calls']:3d} "
                   f"실패 {r['failures']} {time.time()-t0:5.0f}s" + (" (상한)" if r["truncated"] else ""))

    with ThreadPoolExecutor(max_workers=len(by_mgr) or 1) as ex:
        for mgr, L in by_mgr.items():
            ex.submit(work, mgr, L)
    RH.log(f"AUDIT 완료 {len(done)}종 → {OUT}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", nargs="*")
    a = ap.parse_args()
    run(set(a.tickers or []))
