"""저장된 자료를 계산하기 좋은 표(날짜 × 종목)로 바꿔 준다."""
import os, threading, numpy as np
import collect as K
_c={}; _lk=threading.RLock()
def clear():
    with _lk: _c.clear()
def load():
    """일봉. mem[t]는 그 시점 시가총액 상위 코스피 200 · 코스닥 100 (사라진 회사는 빠져 있음)"""
    with _lk:
        if 'd' in _c: return _c['d']
        if not os.path.exists(K.p('daily.npz')): return None
        z=np.load(K.p('daily.npz')); A=z['A'].astype(np.float64); O,H,L,C,V=A; days=z['days']; mk=z['mk']
        C=np.where(C>0,C,np.nan); raw=dict(O=O.copy(),H=H.copy(),L=L.copy(),C=C.copy(),V=V.copy()); bad=(V==0)|~(O>0)
        # 분할을 되돌려 계산한 값의 반올림 오차(0.5% 이내)는 고가·저가를 넓혀 고친다
        hi=np.fmax(O,C); lo=np.fmin(np.where(O>0,O,np.nan),C); fh=~bad&(H<hi)&(H>=hi*.995); fl=~bad&(L>lo)&(L<=lo*1.005); H=np.where(fh,hi,H); L=np.where(fl,lo,L)
        O,H,L=[np.where(bad,np.nan,x) for x in (O,H,L)]; cap=C*z['shares']; T=len(days); mem=np.zeros(C.shape,bool); sel=None
        for t in range(T):
            if t%21==0 or t==T-1:
                sel=np.zeros(C.shape[1],bool)
                for m,n in (('KOSPI',200),('KOSDAQ',100)):
                    j=np.where((mk==m)&~np.isnan(cap[t]))[0]; sel[j[np.argsort(-cap[t,j])[:n]]]=True
            mem[t]=sel
        k=mem.any(0); D=dict(O=O[:,k],H=H[:,k],L=L[:,k],C=C[:,k],V=np.nan_to_num(V[:,k]),mem=mem[:,k],mk=mk[k],codes=z['codes'][k],names=z['names'][k],I=z['I'],days=days,T=T,fixed=(fh|fl)[:,k],raw={q:v[:,k] for q,v in raw.items()},tf='일봉')
        D['J']={str(c):j for j,c in enumerate(D['codes'])}; _c['d']=D; return D
def flow():
    """외국인·기관 순매수량. 확정치는 장이 끝난 뒤 나오므로 다음 날 매매에만 쓴다."""
    with _lk:
        if 'f' in _c: return _c['f']
        D=load(); F=np.full((2,)+D['C'].shape,np.nan); pos={int(d):t for t,d in enumerate(D['days'])}
        for c,h in (K.rd('flow.json',{}) or {}).items():
            j=D['J'].get(c)
            if j is None: continue
            for d,v in h.items():
                t=pos.get(int(d))
                if t is not None: F[:,t,j]=v
        _c['f']=F; return F
def event(kinds):
    """공시가 나온 날 표. 장 마감(15:30) 뒤 공시는 다음 거래일로 넘긴다."""
    D=load(); key=('e',)+tuple(sorted(kinds))
    with _lk:
        if key in _c: return _c[key]
        E=np.zeros(D['C'].shape,bool); days=D['days']
        for c,l in (K.rd('disc.json',{}) or {}).items():
            j=D['J'].get(c)
            if j is None: continue
            for _,ts,k,_t in l:
                if k in kinds:
                    t=int(np.searchsorted(days,int(ts[:10].replace('-',''))))
                    if t<len(days) and int(days[t])==int(ts[:10].replace('-','')) and ts[11:]>='15:30': t+=1
                    if t<len(days): E[t,j]=True
        _c[key]=E; return E
def group_strength(kind,n=20):
    """업종(테마)의 최근 n일 평균 수익률 순위(0~1, 높을수록 강함). 종목이 여러 테마면 가장 강한 것."""
    D=load(); key=('g',kind,n)
    with _lk:
        if key in _c: return _c[key]
        C=D['C']; r=np.full_like(C,np.nan); r[n:]=C[n:]/C[:-n]-1; G=(K.rd('groups.json',{}) or {}).get(kind,{}); out=np.full_like(C,np.nan); M=[]
        for m in G.values():
            js=[D['J'][c] for c in m if c in D['J']]
            if len(js)>=2: M.append(js)
        if M:
            X=np.stack([np.nanmean(np.where(np.isnan(r[:,js]),np.nan,r[:,js]),1) if 1 else 0 for js in M],1); o=np.argsort(np.argsort(np.where(np.isnan(X),-9,X),1),1)/max(len(M)-1,1); o=np.where(np.isnan(X),np.nan,o)
            for g,js in enumerate(M): out[:,js]=np.fmax(out[:,js],o[:,[g]])
        _c[key]=out; return out
def bar_days(): return sorted(f[:8] for f in os.listdir(K.BARS) if f.endswith('.npz')) if os.path.isdir(K.BARS) else []
def bars(tf):
    """1분봉을 tf분봉으로 묶는다. 시간 축은 날짜를 이어 붙인 것, day는 날짜 번호"""
    key=('b',tf,len(bar_days()))
    with _lk:
        if key in _c: return _c[key]
        ds=bar_days()
        if not ds: return None
        D=load(); cur=np.where(D['mem'][-1])[0]; codes=[str(c) for c in D['codes'][cur]]; n=391//tf+(391%tf>0); S=[]
        for d in ds:
            z=np.load(os.path.join(K.BARS,d+'.npz')); J={str(c):j for j,c in enumerate(z['codes'])}; X=z['X']; Y=np.full((5,n*tf,len(codes)),np.nan,np.float32); js=[(a,J[c]) for a,c in enumerate(codes) if c in J]; a,b=[x[0] for x in js],[x[1] for x in js]; Y[:,:391,a]=X[:,:,b]
            Y=Y.reshape(5,n,tf,len(codes)).astype(np.float64); ok=~np.isnan(Y[3]); any_=ok.any(1); f=ok.argmax(1); l=tf-1-ok[:,::-1].argmax(1); tk=lambda q,ix:np.take_along_axis(Y[q],ix[:,None],1)[:,0]
            with np.errstate(all='ignore'): S.append([np.where(any_,x,np.nan) for x in (tk(0,f),np.nanmax(np.where(ok,Y[1],-np.inf),1),np.nanmin(np.where(ok,Y[2],np.inf),1),tk(3,l),np.nansum(Y[4],1))])
        O,H,L,C,V=[np.concatenate([s[q] for s in S]) for q in range(5)]; T=len(C)
        B=dict(O=O,H=H,L=L,C=C,V=np.nan_to_num(V),mem=np.ones(C.shape,bool),mk=D['mk'][cur],codes=D['codes'][cur],names=D['names'][cur],days=np.repeat([int(d) for d in ds],n),slot=np.tile(np.arange(n),len(ds)),n=n,T=T,tf=f'{tf}분봉',J={c:j for j,c in enumerate(codes)},I=None); _c[key]=B; return B
