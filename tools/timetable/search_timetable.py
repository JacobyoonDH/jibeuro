"""셔틀 출발 시각 4개 고르기: 01:00~03:30 퇴근자가 모두 40분 안에 탈 수 있는 조합(첫 회 01:20~01:40, 간격 30~50분) 중
수요 3수준 × 7일 가상 신청에서 추천 운행안이 태우는 인원이 가장 많은 조합(같으면 평균 대기가 짧은 쪽).
실행: JIBEURO_DB=/tmp/x.json PYTHONPATH=. python3 tools/timetable/search_timetable.py
결과(2026-12-07, 걷기 15분·버스 비교·올빼미 14개 노선): 01:40·02:20·02:50·03:40 = 664건 중 470명(71%), 평균 대기 22분 → data/reference.json candidate_runs."""
import copy, itertools, time, sys
import jibeuro.service as S
from jibeuro import timeutil as T
from jibeuro.contracts import DispatchInput
from jibeuro.engines.milp_optimizer import MilpOptimizer
base=S._ref(); opt=MilpOptimizer()
dates=["2026-12-0%d"%d for d in range(1,8)]
sets={}
for d in dates:
    S.service_date=lambda d=d: d
    for lv in ["low","normal","high"]:
        sets[(d,lv)]=S._dispatch_applications(lv)[1]
res=[]
for f in ["01:20","01:30","01:40"]:
  for g in itertools.product([30,40,50],repeat=3):
    runs=[f]
    for x in g: runs.append(T.add(runs[-1],x))
    if not (T.to_min("03:40")<=T.to_min(runs[-1])<=T.to_min("03:50")): continue
    ref=copy.deepcopy(base); ref["candidate_runs"]=runs
    tot=n=0; waits=[]; cost=0
    for (d,lv),apps in sets.items():
        data=DispatchInput(service_date=d,demand_level=lv,applications=apps,vehicles=ref["vehicles"],policy=ref["policy"],reference=ref)
        c=[p for p in opt.optimize(data) if p.recommended]
        n+=len(apps)
        if not c: continue
        c=c[0]; tot+=c.served; cost+=c.total_cost
        byid={a.id:a for a in apps}
        for t in c.trips:
            for s in t.stops:
                for i in s.board: waits.append(T.diff(s.time,byid[i].ready_time))
    w=sum(waits)/max(1,len(waits))
    res.append((tot,-w,runs,n,round(w,1),cost)); print(runs,tot,n,round(w,1),cost,flush=True,file=sys.stderr)
res.sort(reverse=True)
for r in res[:10]: print(r[2],r[0],r[3],round(r[0]/r[3]*100,1),r[4],r[5])
print("count",len(res))
