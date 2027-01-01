"""손잡이 믹서 화면 자료(app.json): 7가지 방법 × 파는 때 7 × 손절폭 4 × 장 나쁠 때 2 의 과거 성적과 오늘의 후보"""
import json,datetime as dt
from champ import *
STOPS=[.03,.05,.08,.12]
def main():
    g=prepare(); S,P,ST,m=setups(g); days=g['days']; yr=days//10000; I=g['I'][0]; i0=int(np.searchsorted(days,20160101)); out={}
    for e,_ in ENT:
        for ix,(x,_) in enumerate(EXI):
            for si,s in enumerate(STOPS):
                for um in (0,1):
                    q=trades(g,S,P,ST,m,e,ix,bool(um),s); q=q[q[:,0]>=i0]; r=q[:,5]; y=yr[q[:,0].astype(int)]; _,p=portfolio(g,q); w=r>0
                    f=lambda a:round(float(a.mean())*100,2) if len(a) else 0
                    out[f'{e}.{ix}.{si}.{um}']=[f(r),f(r[y<=2022]),f(r[y>=2023]),round(float(w.mean())*100),f(r[w]),f(r[~w]),len(r),round(p['end']/1e4),round(p['mdd']*100)]
    C=g['C']; cand=[]
    for e,_ in ENT:
        j=np.where(S[e][-1]&~np.isnan(C[-1]))[0]; j=j[np.argsort(-np.nan_to_num(m['rs'][-1,j]))]
        for k in j[:5]:
            kind,v=P[e]; c=float(C[-1,k]); v=float(v[-1,k]); cand.append({'m':e,'code':str(g['codes'][k]),'name':str(g['names'][k]),'close':c,'chg':round(c/float(C[-2,k])-1,4),'kind':'open+' if kind!='lv' else 'lv','lv':v if kind!='lv' else max(v,c)})
    k=I[i0:]/I[i0]*1000; n50=float(I[-50:].mean())
    from nightly import next_open
    json.dump({'asof':int(days[-1]),'next':next_open(int(days[-1])),'made':dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).isoformat(timespec='minutes'),'stops':STOPS,'grid':out,'cand':cand,
      'kospi':{'now':float(I[-1]),'ma50':round(n50,2),'rest':bool(I[-1]<=n50),'end':round(float(k[-1])),'mdd':round(float((k/np.maximum.accumulate(k)-1).min())*100)},'cost':{'tax':TAX,'fee':FEE}},open('app.json','w',encoding='utf-8'),ensure_ascii=False)
if __name__=='__main__': main()
