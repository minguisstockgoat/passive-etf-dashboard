# -*- coding: utf-8 -*-
"""실측 변경일 → 규칙 추론 요약. 정기변경급(턴오버 2%p+ 또는 편입·편출 2종목+)만 본다.
KODEX·HANARO 는 PDF 가 효력일 전일에 바뀌므로 +1영업일 해서 효력일로 환산."""
import json, os, sys, datetime as dt, collections
import rebal_dates as RD, rebal_history as RH
from audit_report import A, E, boff
PRE1={"KODEX","HANARO"}
rows=[]
for t,r in A.items():
    e=E[t]; rb=e.get("rebalance") or {}
    kind,n,rule,guess=RD.parse_rule(e.get("schedule_label",""),e.get("schedule_detail",""))
    ev=[]
    for c in r["changes"]:
        if c.get("wide"): continue
        if not (c["to"]>=2 or c["in"]+c["out"]>=2): continue
        d=dt.date.fromisoformat(c["post"])
        pass
        ex=RD.expiry(d.year,d.month)
        nwf=RD.next_week_first(ex)
        ev.append((d,boff(ex,d),boff(RD.month_end(d.year,d.month),d),d==nwf,c["to"]))
    months=sorted({d.month for d,*_ in ev})
    offs=collections.Counter(o for _,o,*_ in ev)
    # 등록 규칙이 예측한 날과 일치하는 이벤트 수
    hit=0
    for d,*_ in ev:
        try: p=RD.rule_date(kind,n,d.year,d.month)
        except Exception: p=None
        hit+= (p==d) and (d.month in (e.get("months") or []))
    rows.append((r["manager"],t,r["name"],e.get("schedule_label"),rule,e.get("months"),months,dict(offs),hit,len(ev),
                 [f"{d:%m/%d}(만기{o:+d}{',익주첫' if nw else ''},말{me:+d},{to:.0f}%)" for d,o,me,nw,to in ev], r["from"]))
only=set(sys.argv[1:])
for m,t,nm,lab,rule,mo,months,offs,hit,n,evs,fr in sorted(rows):
    if only and m not in only: continue
    flag="OK " if n and hit==n and set(months)<=set(mo or []) else "?? "
    print(f"{flag}{t} {nm} | 등록 {lab} [{rule}] | 실측 {n}건 중 일치 {hit} (관측 {fr}~)\n      {' '.join(evs)}")
