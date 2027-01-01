"""대회 챔피언들이 공개한 매매법을 일봉 규칙으로 옮겨 국내 과거 시세에서 시험한다.
진입 7가지 × 퇴장 7가지 × 시장 조건 2가지. 비용은 매도세 0.20% + 수수료 + 체결오차."""
import numpy as np, warnings; warnings.filterwarnings('ignore')
from numba import njit
from engine import roll,ma,lag,pct,SLIP,FEE,TAX,prepare
def ema(x,n):
    a=2/(n+1); o=np.full_like(x,np.nan); p=np.full(x.shape[1],np.nan)
    for t in range(len(x)):
        v=x[t]; p=np.where(np.isnan(p),v,np.where(np.isnan(v),p,a*v+(1-a)*p)); o[t]=p
    return o
PA_H=np.array([.56,.44,.40,.36]); PA_V=np.array([.46,.30,.30,.25])   # 5분봉 실측: 첫날 저가가 손절선 아래였던 날 중 산 뒤에 닿은 비율
ENT=[('williams','래리 윌리엄스 · 변동성 돌파'),('minervini','마크 미너비니 · 변동성 수축 뒤 돌파'),('kell','올리버 켈 · 이동평균 회복'),('luk','마틴 룩 · 첫 눌림목'),('kulla','크리스티안 쿨라마기 · 급등 후 횡보 돌파'),('ep','쿨라마기 · 재료 갭상승'),('bulgaemi','불개미 · 거래대금 대장주 신고가')]
EXI=[('d0','당일 종가'),('on','다음 날 시가'),('h3','3일'),('h5','5일'),('h10','10일'),('t10','10일선 이탈까지'),('t20','20일선 이탈까지')]
def setups(g):
    """t일 종가까지 본 준비 신호 S, t+1일 매수 기준가 P(그 값을 넘을 때 삼, 0이면 시가), 손절가 L"""
    O,H,L,C,V,mem=[g[k] for k in ('O','H','L','C','V','mem')]; C1=lag(C,1)
    m={n:ma(C,n) for n in (10,20,50,150,200)}; e={n:ema(C,n) for n in (9,10,20,21,50)}; va=ma(V,50); hi=lambda n:roll(H,n,np.max); lo=lambda n:roll(L,n,np.min)
    h250,l250=hi(250),lo(250); ret=lambda n:C/lag(C,n)-1; rs=pct(.4*ret(63)+.3*ret(126)+.3*ret(250),mem); atr=ma(np.fmax(H,C1)-np.fmin(L,C1),14)
    h20,l20,h10,l10,h5,l5=hi(20),lo(20),hi(10),lo(10),hi(5),lo(5); tv=pct(C*V,mem)
    with np.errstate(all='ignore'):
        tmpl=(C>m[50])&(m[50]>m[150])&(m[150]>m[200])&(m[200]>lag(m[200],21))&(C>=1.3*l250)&(C>=.75*h250)&(rs>.7)
        S={};P={};ST={}
        S['williams']=mem&(C>m[20]); P['williams']=('open+',.5*(H-L)); ST['williams']=.03
        # 추세 조건 + 최근 10일 폭이 그 전 20일 폭의 절반 이하 + 거래량 감소
        r10=(h10-l10)/C; r30=lag((h20-l20)/C,10); S['minervini']=mem&tmpl&(r10<.5*r30)&(ma(V,10)<va)&(C>.92*h20); P['minervini']=('lv',h10); ST['minervini']=.06
        # 10·20일 지수이평 아래 있다가 위로 회복한 날
        S['kell']=mem&(C>e[10])&(C>e[20])&(lag(C,1)<lag(e[10],1))&(C>m[200])&(rs>.7)&(V>va*1.0); P['kell']=('lv',H); ST['kell']=('low',L)
        # 강한 종목이 상승하는 9·21 지수이평에 처음 닿은 날
        touch=(L<=e[9]*1.005)&(C>=e[21]*.99); was=roll((L>e[9]).astype(float),5,np.mean); S['luk']=mem&(rs>.8)&(e[9]>e[21])&(e[21]>e[50])&(e[21]>lag(e[21],5))&touch&(lag(was,1)>.75); P['luk']=('lv',H); ST['luk']=('low',L)
        # 60일 안에 30% 이상 상승 → 10일 횡보(폭 15% 이내) → 10·20일선 위
        S['kulla']=mem&(h20/roll(L,60,np.min)>1.3)&((h10-l10)/C<.15)&(C>m[20])&(m[10]>m[20])&(l5>lag(l10,5)); P['kulla']=('lv',h10); ST['kulla']=('low',np.fmax(L,h10-atr))
        # 10% 이상 갭상승 + 거래량 2배 + 양봉
        S['ep']=mem&(O/C1>1.08)&(V>2*va)&(C>=O)&(C/C1<1.29); P['ep']=('lv',np.zeros_like(C)); ST['ep']=('low',L)
        # 거래대금 상위 10%, 60일 신고가 부근, 전일 급등주. 시가가 6% 이상 뜨면 제외
        S['bulgaemi']=mem&(tv>.9)&(C>=.97*hi(60))&(C/C1>1.03); P['bulgaemi']=('lv',H); ST['bulgaemi']=.03
    m['rs']=rs; return S,P,ST,m
@njit(cache=True)
def sim(S,lv,add,stp,low,day,O,H,L,C,M10,M20,slip,ex,mk,useM,gapmax,tc,wide,PA,rs):
    T,N=C.shape; out=[]
    for j in range(N):
        t=0
        while t<T-1:
            if not S[t,j] or (useM and not mk[t]): t+=1; continue
            d=t+1; o=O[d,j]; c0=C[t,j]
            if not(o>0) or o>c0*(1+gapmax) or not(H[d,j]>L[d,j]): t+=1; continue
            p=o+add[t,j] if add[t,j]>0 else max(o,lv[t,j])
            if H[d,j]<p or p>=c0*1.29: t+=1; continue
            if stp[t,j]>0: sl=p*(1-stp[t,j])
            elif low[t,j]>0: sl=max(low[t,j],p*.92)
            else: sl=p*.92
            k=d; x=0.0; e=-1
            # 첫날: 저가가 진입 뒤였는지 알 수 없으면 손절로 본다(보수적). '그날 저가' 손절은 다음 날부터
            if wide>0: sl=p*(1-wide)
            w=(p-sl)/p; f=(PA[0] if w<.015 else PA[1] if w<.025 else PA[2] if w<.035 else PA[3]); rnd=((t*7919+j*104729)%10007)/10007.0
            if L[d,j]<=sl and (C[d,j]<=sl or p<=o*1.0001 or rnd<f): x=min(sl,p); e=d
            elif ex==0: x=C[d,j]; e=d
            if e<0:
                k=d
                while True:
                    k+=1
                    if k>=T: x=C[T-1,j]; e=T-1; break
                    if not(O[k,j]>0): 
                        if k-d>60: x=C[k,j]; e=k; break
                        continue
                    if ex==1: x=O[k,j]; e=k; break
                    if L[k,j]<=sl: x=min(O[k,j],sl); e=k; break
                    n=k-d
                    if (ex==2 and n>=2) or (ex==3 and n>=4) or (ex==4 and n>=9) or (ex==5 and C[k,j]<M10[k,j]) or (ex==6 and C[k,j]<M20[k,j]) or n>=120: x=C[k,j]; e=k; break
            if x>0: out.append((d,e,j,p,sl,x*(1-slip[j]-tc)/(p*(1+slip[j]+.00015))-1, x/p-1,rs[t,j]))
            t=max(e,t+1)
    return out
def trades(g,S,P,ST,m,ek,ex,useM,wide=0.0):
    I=g['I'][0]; mk=I>ma(I[:,None],50)[:,0]; C=g['C']; z=np.zeros_like(C); kind,v=P[ek]; lv=np.nan_to_num(v) if kind=='lv' else z; add=np.nan_to_num(v) if kind!='lv' else z
    s=ST[ek]; stp=np.full_like(C,s) if isinstance(s,float) else z; low=np.nan_to_num(s[1]) if isinstance(s,tuple) and s[0]=='low' else z; day=np.nan_to_num(s[1]) if isinstance(s,tuple) and s[0]=='day' else z
    sl=np.array([SLIP[x] for x in g['mk']]); q=sim(np.nan_to_num(S[ek].astype(float)).astype(np.bool_),lv,add,stp,low,day,*[np.nan_to_num(g[k]) for k in 'OHLC'],np.nan_to_num(m[10]),np.nan_to_num(m[20]),sl,ex,mk,useM,.06 if ek=='bulgaemi' else .10,FEE+TAX,wide,PA_V if ek=='williams' else PA_H,np.nan_to_num(m['rs']))
    return np.array(q) if len(q) else np.zeros((0,8))
def portfolio(g,tr,risk=.005,maxw=.2,slots=10,start=1e7,d0=20160101):
    """계좌 1,000만 원. 한 번에 잃을 돈을 계좌의 0.5%로 맞추고, 종목당 20%, 10종목까지."""
    days=g['days']; C=g['C']; T=len(days); t0=int(np.searchsorted(days,d0)); order=np.argsort(tr[:,0],kind='stable'); by={}
    for i in order: by.setdefault(int(tr[i,0]),[]).append(tr[i])
    cash=start; pos=[]; eq=np.full(T,np.nan); n=0; last=start
    Cf=C.copy()
    for t in range(1,T): Cf[t]=np.where(np.isnan(Cf[t]),Cf[t-1],Cf[t])
    for t in range(t0,T):
        new=by.get(t,[]); 
        if len(new)>1: new=sorted(new,key=lambda r:-r[7])      # 시장 대비 강한 종목부터
        # 전날까지 끝난 것 정리 후 오늘 매수
        for r in new:
            if len(pos)>=slots: break
            w=min(maxw,risk/max((r[3]-r[4])/r[3],.005)); amt=min(last*w,cash)
            if amt<last*.01: continue
            cash-=amt; pos.append([r,amt]); n+=1
        keep=[]
        for r,a in pos:
            if int(r[1])==t: cash+=a*(1+r[5])
            else: keep.append([r,a])
        pos=keep; last=cash+sum(a*Cf[t,int(r[2])]/r[3] for r,a in pos); eq[t]=last
    e=eq[t0:]; yrs=(len(e))/245; dd=(e/np.maximum.accumulate(e)-1).min(); return e,{'end':float(e[-1]),'cagr':float((e[-1]/start)**(1/yrs)-1),'mdd':float(dd),'n':n}
