"""조건 시험 장부. 정해 둔 조건을 앞으로의 시세로만 시험한다. 실제나 모의 주문은 내지 않는다.
조건(2027-01-02에 확정): 최근 20일 강한 업종 + 1년 고점 근처 + 60일 상승. 상위 10종목, 10거래일마다 점검, 상위 30% 밖이면 교체."""
import json, os, sys, numpy as np
import collect as K, store, backtest as B
START=20261230; N=10; STEP=10; KEEP=.7; URL='https://seayoanseoyeon-beep.github.io/danta-mixer/forward.json'; BUY=lambda mk:B.FEE+B.SLIP[mk]; SELL=lambda mk:B.FEE+B.SLIP[mk]+B.TAX
def rank(x,ok):
    r=np.full(x.shape,np.nan); g=np.where(ok&~np.isnan(x))[0]; r[g[np.argsort(x[g],kind='stable')]]=(np.arange(len(g))+.5)/max(len(g),1); return r
def score(D,t):
    C,H,V=D['C'],D['H'],D['V']; ok=D['mem'][t]&(V[t]>0)&(np.nanmean((C*V)[t-19:t+1],0)>=30e8)
    s=np.mean([rank(x,ok) for x in (store.group_strength('industry')[t],C[t]/np.nanmax(H[t-250:t],0),C[t]/C[t-60]-1)],0); return np.where(ok,s,np.nan)
def step(L,D,t):
    """t일 장이 끝난 상태로 장부를 하루 넘긴다. 사고파는 값은 t일 시가, 고르는 것은 그 전날까지의 자료."""
    C,O,mk,J=D['C'],D['O'],D['mk'],D['J']; d=int(D['days'][t]); px=lambda j:C[:t+1,j][~np.isnan(C[:t+1,j])][-1]
    for c,h in L['hold'].items():   # 분할로 과거 값이 고쳐졌으면 수량을 맞춘다
        j=J[c]; p=C[:t,j][~np.isnan(C[:t,j])][-1]
        if abs(p/h['last']-1)>.03: f=h['last']/p; h['u']*=f; h['buy']/=f
    if L['plan']:
        keep=set(L['plan']['keep'])
        for c in [c for c in L['hold'] if c not in keep]:
            j=J[c]
            if np.isnan(O[t,j]): continue
            h=L['hold'].pop(c); got=h['u']*O[t,j]*(1-SELL(mk[j])); L['cash']+=got; L['trades'].append(dict(code=c,name=h['name'],buy=h['day'],sell=d,net=round(got/(h['u']*h['buy'])-1,4)))
        val=L['cash']+sum(h['u']*O[t,J[c]] if not np.isnan(O[t,J[c]]) else h['u']*px(J[c]) for c,h in L['hold'].items())
        for c in L['plan']['pick']:
            if len(L['hold'])>=N: break
            j=J[c]
            if c in L['hold'] or np.isnan(O[t,j]) or O[t,j]>=C[t-1,j]*1.29: continue
            w=min(L['cash'],val/N)
            if w<val/N*.3: break
            cost=O[t,j]*(1+BUY(mk[j])); L['hold'][c]=dict(name=str(D['names'][j]),u=w/cost,buy=cost,day=d,last=0); L['cash']-=w
        L['plan']=None
    for c,h in L['hold'].items(): h['last']=float(px(J[c]))
    val=L['cash']+sum(h['u']*h['last'] for h in L['hold'].values()); m=D['mem'][t-1]; r=C[t]/C[t-1]-1; r=r[m&(np.abs(np.nan_to_num(r,nan=9))<.35)]
    L['ew']*=1+float(r.mean()); L['eq'].append([d,round(val,5),round(float(D['I'][0][t]/L['k0']),5),round(L['ew'],5)]); L['n']+=1
def decide(L,D,t):
    s=score(D,t); r=rank(s,~np.isnan(s)); pick=[str(D['codes'][j]) for j in np.argsort(-np.nan_to_num(s,nan=-9))[:N*3]]; keep=[c for c in L['hold'] if r[D['J'][c]]>=KEEP]; L['plan']=dict(day=int(D['days'][t]),keep=keep,pick=pick); L['log'].append(dict(day=int(D['days'][t]),top=[str(D['names'][D['J'][c]]) for c in pick[:N]]))
def update(path):
    """이미 적은 날은 다시 계산하지 않는다. 나중에 유리하게 고칠 수 없게 하기 위해서다."""
    D=store.load(); days=D['days']
    try: L=json.load(open(path,encoding='utf-8'))
    except (FileNotFoundError,ValueError): t=int(np.where(days==START)[0][0]); L=dict(start=START,cash=1.,hold={},eq=[[START,1.,1.,1.]],k0=float(D['I'][0][t]),ew=1.,n=0,plan=None,trades=[],log=[]); decide(L,D,t)
    for t in np.where(days>L['eq'][-1][0])[0]:
        step(L,D,t)
        if L['n']%STEP==0: decide(L,D,t)
    json.dump(L,open(path,'w',encoding='utf-8'),ensure_ascii=False,separators=(',',':')); return L
def fetch():
    """장부는 인터넷 사이트가 매일 새벽 적는다. PC에서는 읽기만 한다."""
    import requests
    try: r=requests.get(URL,timeout=8); r.raise_for_status(); L=r.json(); K.wr('forward.json',L); return L
    except Exception: return K.rd('forward.json',None)
if __name__=='__main__': L=update(sys.argv[1]); print('장부',L['eq'][-1],len(L['hold']),L['log'][-1])
