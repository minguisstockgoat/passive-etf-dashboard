# -*- coding: utf-8 -*-
"""audit_actual.json(실제 구성 변경일) ↔ 등록 규칙 대조표."""
import json, os, sys, datetime as dt
import rebal_dates as RD, rebal_history as RH
HERE=os.path.dirname(os.path.abspath(__file__))
A=json.load(open(os.path.join(HERE,"_verify","audit_actual.json"),encoding="utf-8"))
E={e["ticker"]:e for e in json.load(open(os.path.join(HERE,"..","data","etfs.json"),encoding="utf-8"))["etfs"]}
def boff(a,b):
    """a→b 영업일 차 (b가 뒤면 +)."""
    if a==b: return 0
    lo,hi,s=(a,b,1) if a<b else (b,a,-1); n=0; x=lo
    while x<hi:
        x+=dt.timedelta(days=1); n+=RH.is_bday(x)
    return s*n
def describe(post):
    d=dt.date.fromisoformat(post); ex=RD.expiry(d.year,d.month)
    me=RD.month_end(d.year,d.month); mf=RD.month_first(d.year,d.month)
    return f"{d.month}월 만기{boff(ex,d):+d} / 월초+{boff(mf,d)} / 월말{boff(me,d):+d}"
def main():
  only=set(sys.argv[1:])
  for t,r in sorted(A.items(), key=lambda x:(x[1]["manager"],x[1]["name"])):
      if only and t not in only and r["manager"] not in only: continue
      e=E[t]; rb=e.get("rebalance") or {}
      print(f"\n■ {t} {r['name']} | 등록: {e.get('schedule_label')} → {rb.get('rule')} | 관측 {r['from']}~{r['to']} 조회{r['calls']}{' 상한' if r['truncated'] else ''}{' 실패%d'%r['failures'] if r['failures'] else ''}")
      for c in r["changes"]:
          big = c["to"]>=1.0 or c["in"]+c["out"]>=2
          print(f"   {'●' if big else '·'} {c['pre'][5:]}→{c['post'][5:]} to {c['to']:5.2f} 입{c['in']} 출{c['out']} {'(구간)' if c.get('wide') else ''} [{describe(c['post'])}] {' '.join(f'{n}{v:+.1f}' for n,_,v in (c.get('top') or [])[:3])}")
  
if __name__=='__main__': main()
