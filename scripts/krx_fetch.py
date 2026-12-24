# -*- coding: utf-8 -*-
"""
KRX OPEN API (data-dbg.krx.co.kr) 자립형 커넥터.

krx-market-data 스킬과 동일한 엔드포인트(etp/etf_bydd_trd)를 직접 호출한다.
GitHub Actions·로컬 빌드에서 KRX_API_KEY(=AUTH_KEY 헤더)만 있으면 동작하도록
스킬 의존 없이 최소 구현.
"""
from __future__ import annotations
import os
import time
import datetime as dt
from typing import Optional

import requests

SCAN_RETRY_WAITS = (30, 60, 120, 240)  # 전 구간 오류일 때 재스캔 간격(합계 7.5분)

ETF_URL = "https://data-dbg.krx.co.kr/svc/apis/etp/etf_bydd_trd"
STOCK_URL = "https://data-dbg.krx.co.kr/svc/apis/sto/stk_bydd_trd"
KOSDAQ_URL = "https://data-dbg.krx.co.kr/svc/apis/sto/ksq_bydd_trd"
TIMEOUT = 30

FIELD_MAP = {
    "ISU_CD": "ticker", "ISU_NM": "name", "TDD_CLSPRC": "close",
    "MKTCAP": "market_cap", "LIST_SHRS": "shares",
    "IDX_IND_NM": "index_indicator_name", "NAV": "nav",
    "BAS_DD": "trade_date",
}


def _key() -> str:
    k = os.environ.get("KRX_API_KEY") or os.environ.get("KRX_AUTH_KEY")
    if not k:
        raise RuntimeError("KRX_API_KEY 환경변수가 필요합니다. (setx KRX_API_KEY \"인증키\")")
    return k.strip()


def _num(s):
    try:
        return float(str(s).replace(",", "")) if s not in (None, "", "-") else 0.0
    except ValueError:
        return 0.0


def fetch_etf_raw(bas_dd: str) -> list[dict]:
    """basDd(YYYYMMDD) ETF 전종목 일별매매정보 원본 rows."""
    r = requests.get(
        ETF_URL, params={"basDd": bas_dd},
        headers={"AUTH_KEY": _key()}, timeout=TIMEOUT,
    )
    r.raise_for_status()
    return r.json().get("OutBlock_1", []) or []


def _norm_rows(raw: list[dict]) -> list[dict]:
    out = []
    for row in raw:
        d = {}
        for k, v in FIELD_MAP.items():
            d[v] = row.get(k, "")
        d["ticker"] = str(d["ticker"]).strip()
        d["name"] = str(d["name"]).strip()
        d["market_cap"] = _num(d["market_cap"])
        d["shares"] = _num(d["shares"])
        d["close"] = _num(d["close"])
        d["nav"] = _num(d["nav"])
        d["index_indicator_name"] = str(d["index_indicator_name"]).strip()
        out.append(d)
    return out


def _has_prices(raw: list[dict]) -> bool:
    """거래가 있던 날인지: 시가총액이 채워진 행이 절반 이상."""
    filled = sum(1 for r in raw if _num(r.get("MKTCAP")) > 0)
    return filled >= 0.5 * len(raw)


KST = dt.timezone(dt.timedelta(hours=9))


def kst_today() -> dt.date:
    """KRX 기준일은 한국 날짜다. Actions 러너는 UTC라 date.today()를 쓰면 밤 시간대에 하루 어긋난다."""
    return dt.datetime.now(KST).date()


def latest_etf_snapshot(asof: Optional[dt.date] = None, lookback: int = 10) -> tuple[str, list[dict]]:
    """asof(기본 오늘 KST)부터 최대 lookback 영업일 역순으로 데이터가 있는 최신일을 찾는다.
    return (기준일 YYYYMMDD, 정규화 rows).

    ⚠ KRX OPEN API 일별매매정보는 장 마감(15:30 KST) 직후엔 아직 안 올라온다.
      너무 이른 시각에 돌리면 조용히 전 영업일로 폴백해 기준일이 계속 하루 밀린다.
      (2026-08-10 실제 사례: 16:10 KST 실행 → 매일 전전 영업일 데이터)
    ⚠ 휴장일에도 행을 돌려주는데 가격·시가총액이 빈 칸이다(상장좌수·지수명만 있음).
      2026-10-05(개천절 대체공휴일)를 기준일로 받아 시총이 전부 0 → 자동 확장 142종이
      시총 필터에서 빠지고 큐레이션 32종만 남는 사고가 있었다. 시총이 채워진 날만 쓴다.
    ⚠ '데이터 없음'과 'API 오류'를 구분한다. 예전엔 오류도 빈 응답처럼 취급해
      전 영업일로 넘어갔는데, 2026-12-24 20:40 KRX OPEN API 가 잠깐 200+비JSON/오류를
      내자 10일 전부 '없음'으로 처리돼 통째로 실패했다. 이제 오류는 그 날짜에서
      짧게 재시도하고, 그래도 전부 오류면 몇 분 쉬었다가 처음부터 다시 훑는다."""
    for wait in (0, *SCAN_RETRY_WAITS):
        if wait:
            print(f"  ! KRX OPEN API 오류로 스냅샷 없음 → {wait}초 후 재시도 ({last_err})")
            time.sleep(wait)
        d = asof or kst_today()
        last_err = ""
        for _ in range(lookback):
            if d.weekday() < 5:  # 월~금만 시도
                bas = d.strftime("%Y%m%d")
                raw = None
                for day_wait in (0, 3, 10):
                    if day_wait:
                        time.sleep(day_wait)
                    try:
                        raw = fetch_etf_raw(bas)
                        break
                    except Exception as e:
                        last_err = f"{bas} {type(e).__name__}: {str(e)[:80]}"
                if raw is None:
                    # 오류 난 날짜를 건너뛰고 전 영업일로 가면 '성공'처럼 보이지만
                    # 며칠 묵은 기준일로 배포된다. 이 스캔은 포기하고 쉬었다 처음부터.
                    break
                if raw and _has_prices(raw):
                    return bas, _norm_rows(raw)
                if raw:
                    print(f"  ! KRX {bas}: 시가총액이 빈 행뿐(휴장일 자리표시) → 전 영업일로")
            d -= dt.timedelta(days=1)
        if not last_err:
            break  # 오류 없이 정말 데이터가 없는 경우 — 기다려도 소용없다
    raise RuntimeError(f"최근 영업일 ETF 스냅샷을 찾지 못했습니다. (마지막 오류: {last_err or '없음'})")


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    asof = None
    if len(sys.argv) > 1:
        asof = dt.datetime.strptime(sys.argv[1], "%Y%m%d").date()
    bas, rows = latest_etf_snapshot(asof)
    print(f"기준일 {bas} · {len(rows)}종")
    for r in rows[:3]:
        print(" ", r["ticker"], r["name"], f"{r['market_cap']:,.0f}", r["index_indicator_name"])
