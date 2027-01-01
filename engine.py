"""밤샘 검토 엔진: 매매 규칙 100만 개를 실제 시세로 채점하고, 운으로 나올 수 있는 점수보다 나은 것만 남긴다."""
import numpy as np, json, time, sys, os, math, datetime as dt
from numba import njit, prange
from statistics import NormalDist
ND=NormalDist(); W0=np.array([1],dtype=np.uint64)
TAX=.0020; FEE=.00015; SLIP={'KOSPI':.0010,'KOSDAQ':.0015}   # 매도세 0.20%, 수수료 편도 0.015%, 체결오차 편도
SLOTS=10; BLK=21

# ---------- 준비 ----------
def roll(x,n,f):
    out=np.full_like(x,np.nan)
    if len(x)>=n:
        v=np.lib.stride_tricks.sliding_window_view(x,n,axis=0); 
        for i in range(0,v.shape[0],256): out[n-1+i:n-1+i+256]=f(v[i:i+256],axis=-1)
    return out
def ma(x,n):
    c=np.cumsum(np.vstack([np.zeros((1,)+x.shape[1:]),np.nan_to_num(x)]),0); k=np.cumsum(np.vstack([np.zeros((1,)+x.shape[1:]),~np.isnan(x)]),0)
    out=np.full_like(x,np.nan); s=c[n:]-c[:-n]; m=k[n:]-k[:-n]; out[n-1:]=np.where(m>=n*.9,s/np.maximum(m,1),np.nan); return out
def lag(x,n): 
    o=np.full_like(x,np.nan); o[n:]=x[:-n]; return o
def lead(x,n):
    o=np.full_like(x,np.nan); o[:-n]=x[n:]; return o
def pct(x,mem):   # 그날 구성종목 안에서의 순위(0~1)
    y=np.where(mem,x,np.nan); r=np.argsort(np.argsort(np.where(np.isnan(y),np.inf,y),1),1).astype(float); n=(~np.isnan(y)).sum(1,keepdims=True)
    return np.where(np.isnan(y),np.nan,(r+.5)/np.maximum(n,1))
def pack(m):
    T,N=m.shape; w=(N+63)//64; p=np.zeros((T,w*64),bool); p[:,:N]=m
    return np.packbits(p,axis=1,bitorder='little').view(np.uint64).reshape(T,w)

def prepare(path='px.npz'):
    z=np.load(path); O,H,L,C,V=[z['A'][i].copy() for i in range(5)]; days=z['days']; mk=z['mk']; I=z['I']
    bad=(V==0)|(O<=0)|np.isnan(O); 
    for x in (O,H,L): x[bad]=np.nan
    C=np.where(C>0,C,np.nan)
    cap=C*z['shares']; T=len(days); mem=np.zeros(C.shape,bool)
    for t in range(0,T):                                   # 매달 다시 뽑는 그 시점 시총 상위
        if t%21==0 or t==T-1:
            sel=np.zeros(C.shape[1],bool)
            for m,n in (('KOSPI',200),('KOSDAQ',100)):
                j=np.where((mk==m)&~np.isnan(cap[t]))[0]; sel[j[np.argsort(-cap[t,j])[:n]]]=True
        mem[t]=sel
    keep=mem.any(0); g=dict(O=O[:,keep],H=H[:,keep],L=L[:,keep],C=C[:,keep],V=V[:,keep],mem=mem[:,keep],mk=mk[keep],I=I,days=days,codes=z['codes'][keep],names=z['names'][keep])
    return g

def conditions(g):
    O,H,L,C,V,mem,I=[g[k] for k in ('O','H','L','C','V','mem','I')]
    C1,O1,H1,L1=lag(C,1),lag(O,1),lag(H,1),lag(L,1); r1=C/C1-1; rg=np.maximum(H-L,1e-9); body=C-O; ab=abs(body)
    ibs=(C-L)/rg; up=np.minimum(O,C)-L; dn=H-np.maximum(O,C); m={n:ma(C,n) for n in (5,20,60,120,200)}; va=ma(V,20); vr=V/lag(va,1)
    hh={n:lag(roll(H,n,np.max),1) for n in (5,20,55,120,250)}; tr=np.fmax(H,C1)-np.fmin(L,C1); atr=ma(tr/C1,20)
    d=np.nan_to_num(r1); g_=np.where(d>0,d,0); l_=np.where(d<0,-d,0); rsi=100*ma(g_,2)/(ma(g_,2)+ma(l_,2)+1e-12)
    ret=lambda n:C/lag(C,n)-1
    on=ma(O/C1-1,20); idr=ma(C/O-1,20); vol=roll(r1,60,np.nanstd); mx=roll(r1,20,np.nanmax); mkt=np.nanmean(np.where(mem,r1,np.nan),1); tv=ma(C*V,20)
    trn=pct(V*C/np.where(mem,ma(C*V,120),np.nan),mem)
    with np.errstate(all='ignore'):
        A=[('hammer','망치형 (아래꼬리가 몸통의 2배)',(up>2*ab)&(dn<ab+.1*rg)&(rg/C>.015)),
        ('engulf','상승장악형',(body>0)&(C1<O1)&(C>=O1)&(O<=C1)),
        ('invham','역망치형',(dn>2*ab)&(up<ab+.1*rg)&(rg/C>.015)),
        ('inside','안쪽봉 (전일 범위 안)',(H<H1)&(L>L1)),('outside_up','바깥 양봉',(H>H1)&(L<L1)&(body>0)),
        ('bigup','장대양봉 +5% 이상',(C/O-1>.05)),('bigup3','양봉 +3% 이상',(C/O-1>.03)),('bigdn','장대음봉 −5% 이하',(C/O-1<-.05)),('bigdn3','음봉 −3% 이하',(C/O-1<-.03)),
        ('doji','도지형',(ab<.1*rg)&(rg/C>.01)),('gapup','갭 상승 +2%',O/C1-1>.02),('gapdn','갭 하락 −2%',O/C1-1<-.02),('gapfill','갭 하락 후 양봉 회복',(O/C1-1<-.01)&(C>C1)),
        ('red3','3일 연속 하락',(r1<0)&(lag(r1,1)<0)&(lag(r1,2)<0)),('red4','4일 연속 하락',(r1<0)&(lag(r1,1)<0)&(lag(r1,2)<0)&(lag(r1,3)<0)),('blue3','3일 연속 상승',(r1>0)&(lag(r1,1)>0)&(lag(r1,2)>0)),
        ('drop3','하루 −3% 이하',r1<-.03),('drop5','하루 −5% 이하',r1<-.05),('drop8','하루 −8% 이하',r1<-.08),('jump5','하루 +5% 이상',r1>.05),('jump10','하루 +10% 이상',r1>.10),
        ('rsi5','RSI(2) 5 미만',rsi<5),('rsi10','RSI(2) 10 미만',rsi<10),('rsi90','RSI(2) 90 초과',rsi>90),('ibs_lo','저가 부근 마감',ibs<.15),('ibs_hi','고가 부근 마감',ibs>.85)]
        for n in (5,20,55,120,250): A.append((f'brk{n}',f'{n}일 최고가 돌파 마감',C>hh[n]))
        A+=[('retest20','20일 돌파 후 되돌림 (리테스트)',(roll((C>hh[20]).astype(float),10,np.max)>0)&(C<lag(roll(C,5,np.max),1))&(abs(C/lag(hh[20],5)-1)<.02)),
        ('retest55','55일 돌파 후 되돌림 (리테스트)',(roll((C>hh[55]).astype(float),15,np.max)>0)&(C<lag(roll(C,5,np.max),1))&(abs(C/lag(hh[55],8)-1)<.03)),
        ('pull20','상승추세 중 20일선 눌림',(m[20]>m[60])&(L<=m[20]*1.005)&(C>m[20])),('ma5x','5일선 상향 돌파',(C>m[5])&(C1<lag(m[5],1))),('ma20x','20일선 상향 돌파',(C>m[20])&(C1<lag(m[20],1))),
        ('nr7','7일 중 가장 좁은 봉',rg<=roll(rg,7,np.min)*1.0001),('low20','20일 최저가 이탈',C<lag(roll(L,20,np.min),1)),('low60','60일 최저가 이탈',C<lag(roll(L,60,np.min),1)),
        ('w5lo','5일 수익률 하위 10%',pct(ret(5),mem)<.1),('w5hi','5일 수익률 상위 10%',pct(ret(5),mem)>.9),('w20lo','20일 수익률 하위 10%',pct(ret(20),mem)<.1),('w20hi','20일 수익률 상위 10%',pct(ret(20),mem)>.9),
        ('onlo','야간수익률 하위 10%',pct(on,mem)<.1),('onhi','야간수익률 상위 10%',pct(on,mem)>.9),('idhi','장중수익률 상위 10%',pct(idr,mem)>.9),('idlo','장중수익률 하위 10%',pct(idr,mem)<.1)]
        ok=np.ones(C.shape,bool); mom=pct(lag(C,21)/lag(C,252)-1,mem)
        B=[('any','',ok)]
        for n in (20,60,120,200): B+=[(f'a{n}',f'주가가 {n}일선 위',C>m[n]),(f'b{n}',f'주가가 {n}일선 아래',C<m[n])]
        B+=[('align','정배열 (20>60>120일선)',(m[20]>m[60])&(m[60]>m[120])),('ralign','역배열',(m[20]<m[60])&(m[60]<m[120])),
        ('momhi','12개월 모멘텀 상위 30%',mom>.7),('momtop','12개월 모멘텀 상위 10%',mom>.9),('momlo','12개월 모멘텀 하위 30%',mom<.3),('m60hi','3개월 수익률 상위 30%',pct(ret(60),mem)>.7),('m60lo','3개월 수익률 하위 30%',pct(ret(60),mem)<.3),
        ('m20hi','1개월 수익률 상위 30%',pct(ret(20),mem)>.7),('m20lo','1개월 수익률 하위 30%',pct(ret(20),mem)<.3),('hi52','52주 고점의 95% 이상',C>=.95*np.fmax(hh[250],H)),('lo52','52주 고점의 60% 이하',C<=.6*hh[250]),
        ('onq','야간수익률 하위 30%',pct(on,mem)<.3),('onp','야간수익률 상위 30%',pct(on,mem)>.7)]
        D=[('any','',ok),('vr15','거래량 1.5배 이상',vr>1.5),('vr2','거래량 2배 이상',vr>2),('vr3','거래량 3배 이상',vr>3),('vr5','거래량 5배 이상',vr>5),('vrlo','거래량 0.7배 이하',vr<.7),('vrlo5','거래량 0.5배 이하',vr<.5),
        ('vlo','변동성 하위 30%',pct(vol,mem)<.3),('vhi','변동성 상위 30%',pct(vol,mem)>.7),('atlo','일중 폭 하위 30%',pct(atr,mem)<.3),('athi','일중 폭 상위 30%',pct(atr,mem)>.7),('mxlo','급등 이력 하위 30%',pct(mx,mem)<.3),('mxhi','급등 이력 상위 30%',pct(mx,mem)>.7),
        ('tvhi','거래대금 상위 30%',pct(tv,mem)>.7),('tvlo','거래대금 하위 50%',pct(tv,mem)<.5),('trhi','회전 급증 상위 20%',trn>.8),('trlo','회전 감소 하위 20%',trn<.2)]
        ix=I[0]; e=lambda c:np.repeat(c[:,None],C.shape[1],1); iv=roll(np.r_[np.nan,ix[1:]/ix[:-1]-1][:,None],20,np.nanstd)[:,0]; ivm=ma(iv[:,None],250)[:,0]; r=np.r_[np.nan,ix[1:]/ix[:-1]-1]
        G=[('any','',ok)]
        for n in (20,60,200): q=ma(ix[:,None],n)[:,0]; G+=[(f'ka{n}',f'코스피가 {n}일선 위',e(ix>q)),(f'kb{n}',f'코스피가 {n}일선 아래',e(ix<q))]
        G+=[('kup','코스피 상승일',e(r>0)),('kdn','코스피 하락일',e(r<0)),('kcrash','코스피 −1.5% 이하',e(r<-.015)),('kcalm','시장 변동성 낮음',e(iv<ivm)),('kwild','시장 변동성 높음',e(iv>ivm))]
        kp=np.repeat((g['mk']=='KOSPI')[None],len(C),0); U=[('all','코스피200+코스닥100',mem),('k200','코스피200',mem&kp),('q100','코스닥100',mem&~kp)]
    return A,B,D,G,U

ENT=[('open','다음 날 시가 매수'),('prevhi','전일 고가 돌파 시 매수'),('vb5','시가 + 전일폭×0.5 돌파 시 매수'),('vb3','시가 + 전일폭×0.3 돌파 시 매수'),('dip2','시가 −2%에 지정가 매수')]
EXI=[('d0','당일 종가 매도',1,0),('on','다음 날 시가 매도',1,0),('d0s2','당일 매도 · 손절 2% 익절 4%',1,.02),('d0s3','당일 매도 · 손절 3% 익절 6%',1,.03),('h2','2일 보유',2,0),('h3','3일 보유',3,0),('h5','5일 보유',5,0),('h10','10일 보유',10,0),('h20','20일 보유',20,0),('h5s5','최대 5일 · 손절 5% 익절 10%',5,.05),('h10s7','최대 10일 · 손절 7% 익절 14%',10,.07)]

BRK=('prevhi','vb5','vb3')
BAD=[i*len(EXI)+j for i,(e,_) in enumerate(ENT) for j,x in enumerate(EXI) if e in BRK and x[0] in('d0s2','d0s3')]   # 5분봉이 있어야 판정 가능한 조합
def outcomes(g):
    """t일 신호 → t+1일 진입했을 때의 비용 뺀 수익률. 못 사는 경우(거래정지·상한가 시작·미체결)는 NaN."""
    O,H,L,C=[g[k] for k in 'OHLC']; T,N=C.shape; o,h,l,c=[lead(x,1) for x in (O,H,L,C)]; slip=np.array([SLIP[m] for m in g['mk']])
    prng=H-L; can=(o<C*1.29)&(h>l); mem=g['mem']; R=[];B=[];hold=[]
    ff=lambda x:x
    for ek,_ in ENT:
        if ek=='open': p=o.copy(); f=can
        elif ek=='dip2': p=o*.98; f=can&(l<p*.999)
        else:
            lv=H if ek=='prevhi' else o+prng*(.5 if ek=='vb5' else .3); p=np.maximum(o,lv); f=can&(h>=lv)&(p<C*1.29)
        p=np.where(f,p,np.nan)
        for xk,_,n,s in EXI:
            if xk=='on': x=lead(O,2)
            elif s==0: x=lead(C,n)
            else:
                x=np.full(C.shape,np.nan); done=np.zeros(C.shape,bool)
                for k in range(1,n+1):
                    hk,lk,ck,ok=lead(H,k),lead(L,k),lead(C,k),lead(O,k); sl=p*(1-s); tp=p*(1+2*s)
                    # 돌파 진입 첫날은 저가가 진입 전인지 후인지 일봉으로 알 수 없어 종가로만 손절 판정
                    hs=(~done)&((ck<=sl) if (k==1 and ek in BRK) else (lk<=sl)); x=np.where(hs,sl if k==1 else np.fmin(ok,sl),x); done|=hs      # 같은 날 둘 다 닿으면 손절로 계산
                    ht=(~done)&((hk>=tp) if (k>1 or ek=='open') else (ck>=tp)); x=np.where(ht,tp,x); done|=ht
                x=np.where(done,x,lead(C,n)); x=np.where(np.isnan(lead(C,n)),np.nan,x)
            net=x*(1-slip-FEE-TAX)/(p*(1+slip+FEE))-1
            gross=(lead(O,2) if xk=='on' else lead(C,n))/o-1
            with np.errstate(all='ignore'): b=np.nanmean(np.where(mem,gross,np.nan),1)
            R.append(net.astype(np.float32)); B.append(np.nan_to_num(b).astype(np.float32)); hold.append(n+(xk=='on'))
    return np.array(R),np.array(B),np.array(hold)

DB=np.zeros(64,np.int64)
for i in range(64): DB[((1<<i)*0x03f79d71b4cb0a89&(2**64-1))>>58]=i
@njit(parallel=True,fastmath=True,cache=True)
def score(cf,MA,MB,MD,MG,MU,F,R,B,hold,bl,seg,nb,DB,shift,slots):
    n=len(cf); T=MA.shape[1]; w=MA.shape[2]; out=np.zeros((n,3,5),np.float32)   # 구간별: t(초과), 평균순익/건, 건수, 일수, 연환산 순수익
    K=np.uint64(0x03f79d71b4cb0a89); S58=np.uint64(58); one=np.uint64(1)
    for q in prange(n):
        a,b,d,g,u,e=cf[q]; ex=np.zeros(nb); ne=np.zeros(nb); cnt=np.zeros(3); dy=np.zeros(3); sm=np.zeros(3); h=hold[e]
        for t in range(T):
            s=seg[t]
            if s<0: continue
            tr=t+shift
            if tr>=T: tr-=T
            m=0; sn=0.0
            for i in range(w):
                x=MA[a,t,i]&MB[b,t,i]&MD[d,t,i]&MG[g,t,i]&MU[u,t,i]&F[e,tr,i]
                while x:
                    lo=x&(~x+one); j=i*64+DB[(lo*K)>>S58]; sn+=R[e,tr,j]; m+=1; x^=lo
            if m:
                wt=1.0/max(slots,m)/h; ne[bl[t]]+=sn*wt; ex[bl[t]]+=(sn-m*B[e,tr])*wt; cnt[s]+=m; dy[s]+=1; sm[s]+=sn
        for s in range(3):
            k=0; me=0.0; v=0.0; mn=0.0
            for y in range(nb):
                if seg[min(y*21,T-1)]==s: k+=1; me+=ex[y]; mn+=ne[y]
            if k>3:
                me/=k
                for y in range(nb):
                    if seg[min(y*21,T-1)]==s: v+=(ex[y]-me)**2
                v=(v/(k-1))**.5
                if v>0: out[q,s,0]=me/v*k**.5
                out[q,s,4]=mn/k*12
            if cnt[s]: out[q,s,1]=sm[s]/cnt[s]
            out[q,s,2]=cnt[s]; out[q,s,3]=dy[s]
    return out
