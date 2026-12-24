# -*- coding: utf-8 -*-
"""KRX 정보데이터시스템의 ETF PDF(구성종목) 조회 — 운용사 사이트의 대체 경로.

왜 필요한가
  * 운용사 사이트가 죽거나 바뀌면 그 운용사 전체가 멈춘다. 2026-12-25 plusetf.co.kr 가
    모든 상품 경로를 브랜드 페이지로 돌려보내 PLUS 11종의 과거 조회가 통째로 막혔다.
  * RISE 는 과거 60영업일만 준다. KRX 는 날짜 제한 없이 준다.
  * SOL 일부 종목(450910·0141S0)은 운용사 API 가 빈 응답을 준다.

KRX [13108] PDF(Portfolio Deposit File) 화면(MDCSTAT05001)은 로그인 회원 전용이다.
로그인은 여기서 하지 않는다 — 공매도 대시보드(~/short-dashboard)의 keepalive 가 유지하는
크롬 세션 쿠키를 그쪽 파이썬으로 한 번 읽어 와 메모리에서만 쓴다. 세션이 없으면
조용히 '사용 불가'가 되고 호출부는 기존 경로만 쓴다.

기준일은 운용사 PDF 와 같다(2026-12 여러 ETF·여러 날짜를 대조해 같은 날짜끼리
현금 행을 뺀 전 종목 CU 수량 일치 확인).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import threading
import time

import requests

SHORT = os.path.expanduser("~/short-dashboard")
URL = "https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd"
BLD = "dbms/MDC/STAT/standard/MDCSTAT05001"
GAP = 0.6                       # 요청 간 최소 간격(초)

_lock = threading.Lock()
_state = {"s": None, "tried": False, "last": 0.0, "fails": 0}


def _session():
    if _state["tried"]:
        return _state["s"]
    _state["tried"] = True
    py = os.path.join(SHORT, ".venv", "bin", "python")
    if not os.path.exists(py):
        return None
    code = ("import json,krx_session as K;"
            "print('@@'+json.dumps({'ua':K.browser_ua(),'c':K.get_cookies()}))")
    try:
        out = subprocess.run([py, "-c", code], cwd=os.path.join(SHORT, "scripts"),
                             capture_output=True, text=True, timeout=30).stdout
        j = json.loads([l for l in out.splitlines() if l.startswith("@@")][-1][2:])
    except Exception:
        return None
    if not j.get("c"):
        return None
    s = requests.Session()
    s.headers.update({
        "User-Agent": j["ua"], "Accept": "application/json, text/javascript, */*; q=0.01",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Origin": "https://data.krx.co.kr", "X-Requested-With": "XMLHttpRequest",
        "Referer": "https://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd"})
    for c in j["c"]:
        s.cookies.set(c["name"], c["value"], domain=c["domain"].lstrip("."), path=c.get("path", "/"))
    _state["s"] = s
    return s


def available() -> bool:
    with _lock:
        return _session() is not None and _state["fails"] < 5


def _num(v) -> float:
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return 0.0


def fetch(isin: str, day: dt.date) -> list[dict] | None:
    """그날의 PDF → [{code,name,shares,weight,amount}]. 자료 없음·세션 없음이면 None.
    네트워크·세션 오류는 예외 대신 None 을 주고 연속 5회면 스스로 꺼진다."""
    if not isin:
        return None
    with _lock:
        s = _session()
        if s is None or _state["fails"] >= 5:
            return None
        wait = _state["last"] + GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        try:
            r = s.post(URL, data={"bld": BLD, "locale": "ko_KR", "isuCd": isin,
                                  "trdDd": day.strftime("%Y%m%d"), "share": "1", "money": "1"},
                       timeout=30)
            _state["last"] = time.time()
            rows = r.json().get("output")
        except Exception:
            _state["fails"] += 1
            return None
        if rows is None:                       # 로그아웃되면 output 키 자체가 없다
            _state["fails"] += 1
            return None
        _state["fails"] = 0
    out = [{"code": str(x.get("COMPST_ISU_CD", "")).strip(), "name": str(x.get("COMPST_ISU_NM", "")).strip(),
            "shares": _num(x.get("COMPST_ISU_CU1_SHRS")), "weight": _num(x.get("COMPST_RTO")),
            "amount": _num(x.get("COMPST_AMT"))} for x in rows]
    out = [h for h in out if h["code"] and (h["shares"] or h["amount"])]
    # 휴장일에도 행은 오는데 비중·금액이 전부 0 이다(자리표시) → 자료 없음으로 본다
    if sum(h["weight"] for h in out) < 50:
        return None
    return out


def _holidays():
    try:
        import kr_holidays
        return kr_holidays.load()
    except Exception:
        return set()


def latest(isin: str, today: dt.date, back: int = 6):
    """오늘부터 거슬러 올라가며 자료가 있는 가장 최근 날 → (holdings, 'YYYY-MM-DD') 또는 (None, None)."""
    d = today
    for _ in range(back):
        if d.weekday() < 5 and d not in _holidays():
            hs = fetch(isin, d)
            if hs:
                return hs, d.isoformat()
        d -= dt.timedelta(days=1)
    return None, None


if __name__ == "__main__":
    import sys
    isin = sys.argv[1] if len(sys.argv) > 1 else "KR7161510003"
    print("available:", available())
    hs, asof = latest(isin, dt.date.today())
    print(asof, len(hs or []), (hs or [])[:2])
