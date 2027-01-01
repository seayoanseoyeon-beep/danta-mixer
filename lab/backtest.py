"""전략 조건 → 신호 → 매매 → 성과. 신호는 봉이 끝난 뒤 정해지고, 사는 것은 항상 다음 봉 시가다."""
import numpy as np, warnings, hashlib, json, threading
import collect as K, store
warnings.filterwarnings('ignore')
TAX=.0020; FEE=.00015; SLIP={'KOSPI':.0010,'KOSDAQ':.0015}
BASE=dict(tf='d',start='20180101',end='',uni='all',sectorName='',ma='align',maxvol='off',mvN=60,resN=20,body=2.0,wick=.4,vol=2.0,flow='off',flowN=5,flowR=1.0,sector=0,theme=0,badN=10,goodN=0,mkt=0,value=30,stop=8.0,target=0.0,hold=20,trail=10,risk=.5,slots=10,maxw=20)
PRESET=[('breakout','저항선 돌파','20일 최고가를 거래량과 함께 넘은 양봉. 5·10·30일선 정배열',{}),
 ('breakflow','돌파 + 수급','돌파 조건에 외국인이나 기관의 5일 순매수를 더함',dict(flow='any')),
 ('maxvol','최대거래량선 돌파','최근 60일 중 거래량이 가장 많았던 봉의 고가를 넘은 날',dict(resN=0,maxvol='break',vol=1.5,body=1.0)),
 ('support','최대거래량선 지지','정배열 종목이 최대거래량 봉의 종가 근처까지 내려와 버틴 날',dict(resN=0,maxvol='support',vol=0,body=0,wick=1)),
 ('sector','강한 업종 돌파','업종 강도 상위 30% 안에서만 저항선 돌파를 삼',dict(sector=30)),
 ('calm','장 좋을 때만 돌파','코스피가 50일선 위일 때만 저항선 돌파를 삼',dict(mkt=50)),
 ('intra5','5분봉 당일 돌파','5분봉에서 20봉 최고가를 넘으면 사고 그날 팔기',dict(tf='5',start='',stop=2.0,target=4.0,hold=40,body=.5,vol=3.0,badN=0,value=0))]
def params(x):
    """화면에서 온 값을 안전한 범위로 맞춘다."""
    P=dict(BASE)
    for k,v in (x or {}).items():
        if k not in P: continue
        d=P[k]; P[k]=(str(v)[:60] if isinstance(d,str) else float(v or 0) if isinstance(d,float) else int(float(v or 0)))
    cl=lambda k,a,b:P.__setitem__(k,min(max(P[k],a),b))
    for k,a,b in (('mvN',5,250),('resN',0,250),('body',0,20),('wick',0,1),('vol',0,20),('flowN',1,60),('flowR',-50,50),('sector',0,100),('theme',0,100),('badN',0,60),('goodN',0,60),('mkt',0,250),('value',0,10000),('stop',0,50),('target',0,200),('hold',1,120),('trail',0,60),('risk',.05,5),('slots',1,50),('maxw',1,100)): cl(k,a,b)
    if P['tf'] not in ('d','1','5','15'): P['tf']='d'
    for k in ('start','end'): P[k]=''.join(c for c in P[k] if c.isdigit())[:8]
    return P
def ma(x,n):
    a=np.nan_to_num(x); ok=~np.isnan(x); c=np.cumsum(np.vstack([np.zeros((1,x.shape[1])),a]),0); k=np.cumsum(np.vstack([np.zeros((1,x.shape[1])),ok]),0); out=np.full_like(x,np.nan)
    if len(x)>=n: m=k[n:]-k[:-n]; out[n-1:]=np.where(m>=n*.9,(c[n:]-c[:-n])/np.maximum(m,1),np.nan)
    return out
def lag(x,n=1): o=np.full_like(x,np.nan,dtype=float); o[n:]=x[:-n]; return o
def prevmax(x,n):
    """바로 앞 n봉의 최댓값(오늘 제외)"""
    o=np.full_like(x,np.nan)
    if len(x)>n:
        v=np.lib.stride_tricks.sliding_window_view(np.nan_to_num(x,nan=-1e18),n,axis=0)
        for i in range(0,len(x)-n,400): j=min(i+400,len(x)-n); o[n+i:n+j]=v[i:j].max(-1)
    return np.where(o<-1e17,np.nan,o)
def maxvol(D,n):
    """최대거래량선: 앞 n봉 중 거래량이 가장 큰 봉의 고가와 종가"""
    T=len(D['C']); h=np.full_like(D['C'],np.nan); c=h.copy()
    if T>n:
        v=np.lib.stride_tricks.sliding_window_view(D['V'],n,axis=0); js=np.arange(D['C'].shape[1])[None]
        for i in range(0,T-n,400):
            j=min(i+400,T-n); a=v[i:j].argmax(-1)+np.arange(i,j)[:,None]; h[n+i:n+j]=D['H'][a,js]; c[n+i:n+j]=D['C'][a,js]
    return h,c
def rollany(E,n):
    c=np.cumsum(np.vstack([np.zeros((1,E.shape[1])),E]),0); o=np.zeros(E.shape,bool)
    for t in range(len(E)): o[t]=(c[t+1]-c[max(0,t+1-n)])>0
    return o
def dataset(P):
    if P['tf']=='d': return store.load()
    return store.bars(int(P['tf']))
def conditions(D,P):
    """(이름, 화면 설명, 통과 표) 목록. 앞에서부터 차례로 거른다."""
    O,H,L,C,V=[D[k] for k in 'OHLCV']; day=P['tf']=='d'; u='일' if day else '봉'; out=[]; n=C.shape[1]; col=np.ones(n,bool)
    if P['uni']=='k200': col=D['mk']=='KOSPI'
    elif P['uni']=='q100': col=D['mk']=='KOSDAQ'
    elif P['uni']=='sector':
        m=set((K.rd('groups.json',{}) or {}).get('industry',{}).get(P['sectorName'],[])); col=np.array([str(c) in m for c in D['codes']])
    elif P['uni']=='list':
        m=set(P['sectorName'].replace(' ','').split(',')); col=np.array([str(c) in m or str(a).replace(' ','') in m for c,a in zip(D['codes'],D['names'])])
    C1=lag(C); live=~np.isnan(O)&(V>0)
    ok=D['mem']&col[None]&live
    if day: ok&=~(np.abs(C/C1-1)>.305)&(H>=L)
    out.append(('uni','종목군 안에 있고 거래되는 날',ok)); e=lambda x:np.repeat(x[:,None],n,1)
    if day and P['value']: out.append(('value',f"하루 거래대금 {P['value']}억 원 이상",ma(C*V,20)>=P['value']*1e8))
    if day and P['mkt']: I=D['I'][0]; out.append(('mkt',f"코스피가 {P['mkt']}일선 위",e(I>ma(I[:,None],P['mkt'])[:,0])))
    m5,m10,m30=ma(C,5),ma(C,10),ma(C,30)
    if P['ma']=='above': out.append(('ma',f'종가가 30{u}선 위',C>m30))
    if P['ma']=='align': out.append(('ma',f'5·10·30{u}선 정배열',(m5>m10)&(m10>m30)&(C>m5)))
    if P['ma']=='cross': out.append(('ma',f'5{u}선이 10{u}선을 올라섬',(m5>m10)&(lag(m5)<=lag(m10))&(C>m30)))
    if P['resN']: out.append(('resN',f"{P['resN']}{u} 저항선(최고가) 돌파 마감",C>prevmax(H,P['resN'])))
    if P['maxvol']!='off':
        h,c=maxvol(D,P['mvN'])
        if P['maxvol']=='break': out.append(('maxvol',f"{P['mvN']}{u} 최대거래량 봉 고가를 오늘 넘음",(C>h)&(C1<=h)))
        if P['maxvol']=='above': out.append(('maxvol',f"{P['mvN']}{u} 최대거래량 봉 종가 위",C>c))
        if P['maxvol']=='support': out.append(('maxvol',f"{P['mvN']}{u} 최대거래량선 근처에서 지지",(L<=c*1.02)&(C>=c)&(C<=c*1.05)))
    if P['body']: out.append(('body',f"양봉 몸통 {P['body']:g}% 이상",C/O-1>=P['body']/100))
    if P['wick']<1: out.append(('wick',f"윗꼬리가 봉 길이의 {P['wick']*100:.0f}% 이하",(H-C)<=P['wick']*np.maximum(H-L,1e-9)))
    if P['vol']: out.append(('vol',f"거래량이 20{u} 평균의 {P['vol']:g}배 이상",V>=P['vol']*lag(ma(np.where(live,V,np.nan),20))))
    if day and P['flow']!='off':
        F=store.flow(); q=P['flowN']; vs=ma(np.where(live,V,np.nan),q); f,i=[ma(F[k],q)/vs*100 for k in (0,1)]; r=P['flowR']; M={'f':f>=r,'i':i>=r,'any':(f>=r)|(i>=r),'both':(f>=r)&(i>=r)}.get(P['flow'],f>=r)
        out.append(('flow',{'f':'외국인','i':'기관','any':'외국인이나 기관','both':'외국인과 기관 모두'}.get(P['flow'],'외국인')+f" {q}일 순매수가 거래량의 {r:g}% 이상",M))
    if day and P['sector']: out.append(('sector',f"업종 강도 상위 {P['sector']}%",store.group_strength('industry')>=1-P['sector']/100))
    if day and P['theme']: out.append(('theme',f"테마 강도 상위 {P['theme']}%",store.group_strength('theme')>=1-P['theme']/100))
    if day and P['badN']: out.append(('badN',f"최근 {P['badN']}일 안에 나쁜 공시 없음",~rollany(store.event([k for k,_,s in K.KIND if s<0]),P['badN'])))
    if day and P['goodN']: out.append(('goodN',f"최근 {P['goodN']}일 안에 좋은 공시 있음",rollany(store.event([k for k,_,s in K.KIND if s>0]),P['goodN'])))
    return out
def window(D,P):
    a,b=P['start'] or '0',P['end'] or '99999999'; w=(D['days']>=int(a))&(D['days']<=int(b))
    if P['tf']=='d': w&=np.arange(D['T'])>=min(250,D['T']//4)
    return w
def signals(D,P,w):
    cs=conditions(D,P); M=np.ones(D['C'].shape,bool)
    for _,_,m in cs: M&=m
    return cs,M&w[:,None]
def simulate(D,P,M):
    """각 신호를 다음 봉 시가에 사서 정한 규칙으로 판다. 같은 봉에서 손절과 익절에 모두 닿으면 손절로 본다."""
    O,H,L,C=[D[k] for k in 'OHLC']; T=len(C); day=P['tf']=='d'; t,j=np.where(M); e=t+1; ok=e<T; t,j,e=t[ok],j[ok],e[ok]
    if not day: ok=(D['days'][e]==D['days'][t])&(D['slot'][e]<D['n']*.85); t,j,e=t[ok],j[ok],e[ok]
    p=O[e,j]; ok=(p>0)&(H[e,j]>L[e,j])&(p<C[t,j]*(1.29 if day else 1.1)); t,j,e,p=t[ok],j[ok],e[ok],p[ok]; n=len(t)
    sl=p*(1-P['stop']/100) if P['stop'] else np.zeros(n); tp=p*(1+P['target']/100) if P['target'] else np.full(n,np.inf); mv=ma(C,P['trail']) if P['trail'] else None
    x=np.full(n,np.nan); xe=np.full(n,-1); why=np.zeros(n,int); on=np.ones(n,bool)
    for k in range(P['hold']+(60 if day else 0)):
        if not on.any(): break
        i=np.where(on)[0]; b=e[i]+k
        over=b>=T
        if over.any(): q=i[over]; on[q]=False; xe[q]=T-1; why[q]=5; x[q]=[next((C[z,a] for z in range(T-1,-1,-1) if C[z,a]>0),np.nan) for a in j[q]]; i=i[~over]; b=b[~over]
        o,h,l,c=O[b,j[i]],H[b,j[i]],L[b,j[i]],C[b,j[i]]; tr=o>0
        last=np.zeros(len(i),bool) if day else (D['slot'][b]>=int(D['n']*.96))
        hs=tr&(l<=sl[i]); ht=tr&~hs&(h>=tp[i]); rest=tr&~hs&~ht; tm=rest&((k>=P['hold']-1)|last); ma_=rest&~tm&(k>=1)&((c<mv[b,j[i]]) if mv is not None else False)
        for m,val,w in ((hs,np.where(k==0,sl[i],np.fmin(o,sl[i])),1),(ht,np.where(k==0,tp[i],np.fmax(o,tp[i])),2),(tm,c,3),(ma_,c,4)):
            if m.any(): q=i[m]; x[q]=val[m]; xe[q]=b[m]; why[q]=w; on[q]=False
    s=np.array([SLIP[m] for m in D['mk']])[j]; net=x*(1-s-FEE-TAX)/(p*(1+s+FEE))-1; ok=~np.isnan(net); R=[a[ok] for a in (t,e,xe,j,p,x,net,why)]
    o=np.argsort(R[1],kind='stable'); R=[a[o] for a in R]; busy=np.full(C.shape[1],-1); keep=np.zeros(len(R[0]),bool)
    for z in range(len(keep)):
        if R[1][z]>busy[R[3][z]]: keep[z]=True; busy[R[3][z]]=R[2][z]
    return [a[keep] for a in R]
WHY={1:'손절',2:'익절',3:'기간 끝',4:'평균선 이탈',5:'보유 중'}
def account(D,P,R,w):
    """1,000만 원 계좌. 거래대금이 큰 신호부터, 정한 종목 수까지만 산다."""
    t,e,xe,j,p,x,net,_=R; ti=np.where(w)[0]
    if not len(ti): return np.array([1.]),np.array([0]),np.zeros(0,bool)
    a,b=ti[0],min(ti[-1]+P['hold']+1,D['T']-1); C=D['C'].copy()
    for z in range(1,len(C)): C[z]=np.where(np.isnan(C[z]),C[z-1],C[z])
    val=D['C'][t,j]*D['V'][t,j]; by={}
    for z in np.lexsort((-val,e)): by.setdefault(int(e[z]),[]).append(z)
    wt=min(P['maxw']/100,(P['risk']/P['stop']) if P['stop'] else P['maxw']/100); cash=eq=1.; pos=[]; took=np.zeros(len(t),bool); out=[]
    for z in range(a,b+1):
        for q in by.get(z,[]):
            if len(pos)>=P['slots']: break
            m=min(eq*wt,cash)
            if m<eq*.005: continue
            cash-=m; pos.append((q,m)); took[q]=True
        kp=[]
        for q,m in pos:
            if xe[q]==z: cash+=m*(1+net[q])
            else: kp.append((q,m))
        pos=kp; eq=cash+sum(m*C[z,j[q]]/p[q] for q,m in pos); out.append(eq)
    return np.array(out),np.arange(a,b+1),took
def metrics(net):
    if not len(net): return dict(n=0,win=None,avg=None,payoff=None,up=None,down=None)
    w=net>0; u=net[w].mean() if w.any() else 0; d=-net[~w].mean() if (~w).any() else 0
    return dict(n=int(len(net)),win=float(w.mean()),avg=float(net.mean()),payoff=float(u/d) if d else None,up=float(u),down=float(-d))
def run(x,brief=False):
    P=params(x); D=dataset(P)
    if D is None: return {'error':'자료가 없습니다. 자료 화면에서 먼저 수집해 주세요.','P':P}
    w=window(D,P); note=[]
    if not w.any(): return {'error':'고른 기간에 자료가 없습니다.','P':P}
    if P['flow']!='off' and P['tf']=='d':
        F=store.flow(); has=(~np.isnan(F[0])).sum(1)>50
        if has.any():
            f0=int(np.argmax(has))+P['flowN']
            if np.argmax(w)<f0: w&=np.arange(D['T'])>=f0; note.append(f"수급 자료가 있는 {int(D['days'][min(f0,D['T']-1)])}부터 계산했습니다.")
        else: return {'error':'수급 자료가 아직 없습니다.','P':P}
    cs,M=signals(D,P,w); R=simulate(D,P,M); eq,ix,took=account(D,P,R,w); net=R[6]; r=metrics(net[took]); hb=5; day=P['tf']=='d'
    C,O=D['C'],D['O']; f=np.full_like(C,np.nan); f[:-hb-1]=C[hb+1:]/O[1:-hb]-1
    if not day: same=np.zeros(len(C),bool); same[:-hb-1]=D['days'][hb+1:]==D['days'][:-hb-1]; f[~same]=np.nan
    b=D['mem']&w[:,None]&~np.isnan(f); hs=M&~np.isnan(f); dd=eq/np.maximum.accumulate(eq)-1; nd=len(np.unique(D['days'][w])); yr=nd/245
    r.update(signals=int(M.sum()),mdd=float(dd.min()),total=float(eq[-1]-1),cagr=float(eq[-1]**(1/yr)-1) if yr>=1 else None,permonth=r['n']/max(nd/20.4,.1),hit=float((f[hs]>0).mean()) if hs.any() else None,hitbase=float((f[b]>0).mean()) if b.any() else None,days=nd,hold=float((R[2]-R[1]+1)[took].mean()) if took.any() else None)
    yrs=D['days'][ix]//10000; Y=[]; pv=1.
    for y in np.unique(yrs): v=eq[yrs==y][-1]; Y.append([int(y),round(float(v/pv-1),4),int((D['days'][R[1][took]]//10000==y).sum())]); pv=v
    r['years']=Y; r['goodyears']=float(np.mean([a[1]>0 for a in Y])) if Y else None
    cut=D['days'][w][int(w.sum()*.7)]; z=D['days'][R[1]]; r['front']=metrics(net[took&(z<cut)]); r['back']=metrics(net[took&(z>=cut)]); r['cut']=int(cut)
    if r['n']<100: note.append(f"거래가 {r['n']}번뿐이라 결과를 믿기에 부족합니다. 100번은 넘어야 합니다.")
    if not day: note.append(f'분봉 자료가 {nd}거래일뿐이라 참고만 하세요.')
    r.update(P=P,note=note,since=int(D['days'][w][0]))
    if brief: return r
    if day:
        I=D['I'][0]; k=I[ix]/I[ix[0]]; r['kospi']=float(k[-1]-1); r['kospimdd']=float((k/np.maximum.accumulate(k)-1).min())
    st=max(1,len(eq)//260); r['curve']=[[int(D['days'][a]),round(float(v),4)]+([round(float(k[q]),4)] if day else []) for q,(a,v) in enumerate(zip(ix,eq)) if q%st==0 or q==len(eq)-1]
    lab=lambda a:int(D['days'][a]) if day else f"{D['days'][a]} {K.MINS[min(int(D['slot'][a])*int(P['tf']),390)]}"
    q=np.where(took)[0][::-1][:300]; r['trades']=[dict(name=str(D['names'][R[3][a]]),code=str(D['codes'][R[3][a]]),buy=lab(R[1][a]),sell=lab(R[2][a]),p=float(R[4][a]),x=round(float(R[5][a]),1),net=round(float(net[a]),4),why=WHY[int(R[7][a])]) for a in q]
    wy=R[7][took]; r['why']=[[WHY[a],int((wy==a).sum()),round(float(net[took][wy==a].mean()),4)] for a in WHY if (wy==a).any()]
    r['today']=today(D,P,cs); return r
def today(D,P,cs=None):
    """마지막 봉에서 조건을 모두 통과한 종목 = 다음 거래일 후보"""
    cs=cs or conditions(D,P); M=np.ones(D['C'].shape[1],bool)
    for _,_,m in cs: M&=m[-1]
    j=np.where(M)[0]; j=j[np.argsort(-(D['C'][-1,j]*D['V'][-1,j]))]
    return [dict(code=str(D['codes'][k]),name=str(D['names'][k]),mk=str(D['mk'][k]),close=float(D['C'][-1,k]),chg=round(float(D['C'][-1,k]/D['C'][-2,k]-1),4)) for k in j[:30]]
# ---------- 관망 진단 ----------
def diagnose(x):
    P=params(x); D=dataset(P)
    if D is None: return {'error':'자료가 없습니다. 먼저 수집해 주세요.'}
    w=window(D,P); cs=conditions(D,P); W=w[:,None]; base=cs[0][2]; n0=int((base&W).sum()); nd=max(int(len(np.unique(D['days'][w]))),1); full=np.ones(base.shape,bool); rows=[]
    if not n0: return {'error':'고른 기간과 종목군에 해당하는 자료가 없습니다.'}
    for _,_,m in cs: full&=m
    for i,(k,l,m) in enumerate(cs):
        pre=np.ones(base.shape,bool)
        for z in cs[:i+1]: pre&=z[2]
        oth=np.ones(base.shape,bool)
        for a,z in enumerate(cs):
            if a!=i: oth&=z[2]
        rows.append(dict(k=k,label=l,left=int((pre&W).sum()),last=int(pre[-1].sum()),solo=float((m&base&W).sum()/n0),without=int((oth&W).sum()),withoutLast=int(oth[-1].sum())))
    tot=int((full&W).sum()); c=[r for r in rows[1:] if r['without']>tot]; top=max(c,key=lambda r:r['without'],default=None); act=(full&W).any(1); dz=np.unique(D['days'][act]); near=[]
    cnt=sum(m[-1].astype(int) for _,_,m in cs); js=np.where(base[-1])[0]; js=js[np.argsort(-cnt[js],kind='stable')][:12]
    for j in js: near.append(dict(name=str(D['names'][j]),code=str(D['codes'][j]),ok=int(cnt[j]),miss=[l for _,l,m in cs if not m[-1,j]]))
    return dict(rows=rows,total=tot,perday=tot/nd,days=nd,active=len(dz),lastsig=int(dz[-1]) if len(dz) else None,asof=int(D['days'][-1]),today=int(full[-1].sum()),top=top,near=near,n=len(cs),P=P)
# ---------- 완화 · 강화 ----------
def shift(P,l):
    """l<0 완화, l>0 강화. 한 단계에 조건을 약 15~25%씩 바꾼다."""
    Q=dict(P); Q['vol']=round(P['vol']*(1+.2*l),2) if P['vol'] else 0; Q['body']=round(P['body']*(1+.25*l),2) if P['body'] else 0
    if P['wick']<1: Q['wick']=round(min(max(P['wick']*(1-.2*l),.05),.98),2)
    if P['resN']: Q['resN']=max(3,round(P['resN']*(1+.25*l)))
    if P['flow']!='off': Q['flowR']=round(P['flowR']+.5*l*max(abs(P['flowR']),1),2)
    for k in ('sector','theme'):
        if P[k]: Q[k]=int(min(100,max(5,round(P[k]*(1-.2*l)))))
    if P['value']: Q['value']=int(max(1,round(P['value']*(1+.3*l))))
    return Q
def compare(x):
    P=params(x); out=[]
    for l in range(-3,4):
        r=run(shift(P,l),True)
        if 'error' in r: return r
        out.append({**{k:r[k] for k in ('n','signals','permonth','win','avg','payoff','mdd','total','cagr','hit','goodyears')},'l':l,'diff':{k:r['P'][k] for k in P if r['P'][k]!=P[k]}})
    sw=[]; q0=run(P,True).get('since') if P['tf']=='d' and P['flow']!='off' else None; W={**P,'start':str(q0)} if q0 else P   # 수급을 빼도 같은 기간끼리 비교한다
    for k,l,off in (('ma','이동평균 조건','off'),('resN','저항선 돌파',0),('maxvol','최대거래량선','off'),('body','양봉 몸통',0),('wick','윗꼬리',1),('vol','거래량',0),('flow','수급','off'),('sector','업종 강도',0),('theme','테마 강도',0),('badN','나쁜 공시 제외',0),('mkt','장 상황',0),('value','거래대금',0)):
        if P[k]!=off and not (P['tf']!='d' and k in ('flow','sector','theme','badN','mkt','value')): r=run({**W,k:off},True); sw.append({'k':k,'label':l,**{q:r.get(q) for q in ('n','permonth','win','avg','payoff','mdd','total')}})
    b=out[3]; return {'levels':out,'without':sw,'base':b,'P':P}
# ---------- 무엇이 실제로 영향을 줬나 ----------
def effects(start='20180101'):
    """조건 하나가 맞은 다음 날 시가에 사서 1·5·20일 뒤, 같은 날 전체 평균보다 얼마나 나았나 (비용 빼기 전)"""
    D=store.load(); C,O,V=D['C'],D['O'],D['V']; w=(D['days']>=int(start))[:,None]&D['mem']&(O>0); F={}
    for h in (1,5,20): f=np.full_like(C,np.nan); f[:-h]=C[h:]/np.vstack([O[1:],O[:1]*np.nan])[:-h]-1; f[np.abs(f)>1.5]=np.nan; F[h]=f-np.nanmean(np.where(w,f,np.nan),1,keepdims=True)
    fl=store.flow(); vs=ma(V,5); fr,ir=[ma(fl[k],5)/vs for k in (0,1)]; P=params({}); q=lambda d:{k:m for k,_,m in conditions(D,params({**P,**d}))}; mv,_=maxvol(D,60); m5,m10,m30=ma(C,5),ma(C,10),ma(C,30)
    g=store.group_strength('industry'); th=store.group_strength('theme')
    L=[('추세','5·10·30일선 정배열',(m5>m10)&(m10>m30)),('추세','20일 저항선 돌파',C>prevmax(D['H'],20)),('추세','최대거래량선 돌파 (60일)',(C>mv)&(lag(C)<=mv)),('수급','외국인 5일 순매수 (거래량 5% 이상)',fr>.05),('수급','기관 5일 순매수 (거래량 5% 이상)',ir>.05),('수급','외국인·기관 동시 순매수',(fr>.03)&(ir>.03)),('수급','외국인·기관 동시 순매도',(fr<-.03)&(ir<-.03)),('업종·테마','업종 강도 상위 10%',g>=.9),('업종·테마','업종 강도 하위 10%',g<=.1),('업종·테마','테마 강도 상위 10%',th>=.9)]+[('공시',k,store.event([k])) for k,_,_ in K.KIND]
    N=K.rd('news.json',{}) or {}; A=np.zeros(C.shape,bool); B=A.copy(); pos={int(d):t for t,d in enumerate(D['days'])}
    for c,h in N.items():
        j=D['J'].get(c)
        if j is None: continue
        for d,(n,a,b) in h.get('day',{}).items():
            t=pos.get(int(d))
            if t is not None and n>=3: A[t,j]=a>b; B[t,j]=b>a
    L+=[('뉴스','좋은 제목이 더 많은 날',A),('뉴스','나쁜 제목이 더 많은 날',B)]; out=[]
    for gp,l,m in L:
        r={'g':gp,'label':l}
        for h in (1,5,20):
            x=np.where(m&w,F[h],np.nan); d=np.nanmean(x,1); d=d[~np.isnan(d)]; k=int((~np.isnan(x)).sum()); r['n']=max(r.get('n',0),k); r[f'd{h}']=round(float(np.nanmean(x)),5) if k else None
            if h==5: z=d[:len(d)//5*5].reshape(-1,5).mean(1) if len(d)>=40 else d; r['t']=round(float(z.mean()/z.std(ddof=1)*len(z)**.5),2) if len(z)>7 and z.std()>0 else None
        out.append(r)
    K.wr('effects.json',{'at':K.now().isoformat(timespec='minutes'),'start':start,'rows':out}); return out
