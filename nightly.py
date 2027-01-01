"""매일 밤 한 번: 시세 받기 → 규칙 100만 개 채점 → 가짜 시장 대조 → report.json / state.json 저장
사용: python nightly.py [--n 1000000] [--skip-data]"""
import warnings; warnings.filterwarnings('ignore')
import argparse, datetime as dt, json, os, time, math
from concurrent.futures import ThreadPoolExecutor
import numpy as np, data
from engine import *
KST=dt.timezone(dt.timedelta(hours=9))
HOL={'20261231','20270101','20270208','20270209','20270301','20270505','20270513','20270816','20270914','20270915','20270916','20271004','20271011','20271227','20271231'}
def next_open(d):
    x=dt.datetime.strptime(str(d),'%Y%m%d'); now=dt.datetime.now(KST).replace(tzinfo=None)
    while True:
        x+=dt.timedelta(1)
        if x.weekday()<5 and x.strftime('%Y%m%d') not in HOL: 
            if x.date()>=now.date(): return x.strftime('%Y%m%d')
def rd(p,d):
    try: return json.load(open(p,encoding='utf-8'))
    except Exception: return d
def orb(codes,names,mks):
    """원 캔들 전략을 5분봉으로 실측: 첫 30분 고가를 5분봉 종가로 돌파 → 고가까지 되돌림 후 재상승 → 다음 봉 시가 매수, 손절=되돌림 저가, 익절=2배, 15:20 청산"""
    def one(a):
        c,m=a; out=[]
        try: j=data.get(f'https://api.stock.naver.com/chart/domestic/item/{c}/minute5?startDateTime=202001010900&endDateTime={dt.datetime.now(KST):%Y%m%d}1530').json()
        except Exception: return out
        time.sleep(.1); D={}
        for b in j:
            if '0900'<=b['localDateTime'][8:12]<='1520': D.setdefault(b['localDateTime'][:8],[]).append((b['openPrice'],b['highPrice'],b['lowPrice'],b['currentPrice']))
        for d,x in D.items():
            if len(x)<60: continue
            hi=max(b[1] for b in x[:6]); st=0; res=None
            for k in range(6,len(x)-2):
                o,h,l,cl=x[k]
                if st==0 and cl>hi: st=1; continue
                if st==1:
                    if cl<hi*.995: break                      # 가짜 돌파
                    if l<=hi*1.001 and cl>hi and cl>o:
                        p=x[k+1][0]; sl=min(l,hi)*.999; risk=p-sl
                        if risk<=0: break
                        tp=p+2*risk; e=x[-1][3]
                        for b in x[k+1:]:
                            if b[2]<=sl: e=sl;break
                            if b[1]>=tp: e=tp;break
                        s=SLIP[m]; res=(e/p-1, e*(1-s-FEE-TAX)/(p*(1+s+FEE))-1); break
            if res: out.append((d,)+res)
        return out
    R={}
    with ThreadPoolExecutor(4) as ex:
        for r in ex.map(one,zip(codes,mks)):
            for d,a,b in r: v=R.setdefault(d,[0,0,0.,0.]); v[0]+=1; v[1]+=b>0; v[2]+=a; v[3]+=b
    return {d:[v[0],int(v[1]),round(v[2],5),round(v[3],5)] for d,v in R.items()}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--n',type=int,default=1000000); ap.add_argument('--fakes',type=int,default=8); ap.add_argument('--skip-data',action='store_true'); a=ap.parse_args(); t0=time.time(); log=lambda *x:print(f'[{time.time()-t0:5.0f}초]',*x,flush=True)
    if not a.skip_data: data.load(); log('시세 수신 완료')
    st=rd('state.json',{'trials':0,'nights':0,'rules':[],'orb':{},'history':[]})
    g=prepare(); days=g['days']; T=len(days); asof=int(days[-1]); cd=conditions(g); R,B,h=outcomes(g)
    P=[np.array([pack(np.nan_to_num(np.asarray(x[2],float)).astype(bool)) for x in s]) for s in cd]; F=np.array([pack(~np.isnan(r)) for r in R]); R=np.nan_to_num(R)
    bl=np.arange(T)//BLK; nb=int(bl[-1])+1; y=days//10000; seg=np.full(T,-1); seg[(y>=2016)&(y<=2022)]=0; seg[(y>=2023)&(y<=2025)]=1; seg[y>=2026]=2
    for b in range(nb): seg[bl==b]=seg[b*BLK]
    ok=np.array([i for i in range(len(R)) if i not in BAD]); dims=[len(x) for x in cd]; space=int(np.prod(dims))*len(ok)
    rng=np.random.default_rng(int(dt.datetime.now(KST).strftime('%Y%m%d')))
    cf=np.zeros((0,6),np.int64)
    while len(cf)<a.n:                                              # 겹치지 않는 규칙 n개
        m=int((a.n-len(cf))*1.1)+1000; x=np.stack([rng.integers(0,k,m) for k in dims]+[rng.choice(ok,m)],1); cf=np.unique(np.vstack([cf,x]),axis=0)
    cf=cf[rng.permutation(len(cf))[:a.n]]; log('후보',len(cf),'/ 전체 조합',space)
    o=score(cf,*P,F,R,B,h,bl,seg,nb,DB,0,SLOTS); log('진짜 시장 채점 완료')
    enough=lambda q:(q[:,0,2]>=100)&(q[:,0,3]>=60)
    s0=np.where(seg==0,0,-1); bins=np.arange(-12,8.01,.25); fk=np.zeros(len(bins)-1); mx=[]
    last=int(np.where(seg==0)[0][-1]); offs=np.linspace(300,T-last-30,a.fakes).astype(int)   # 신호보다 1~4년 뒤의 수익률을 짝지음. 과거로 돌리면 '이미 오른 회사'를 고르는 셈이라 앞으로만 민다
    tag=[asof,len(cf),str(dt.datetime.now(KST).date()),a.fakes]; old=rd('fakes.json',{})            # 같은 밤에 다시 돌리면 가짜 시장은 재사용
    if old.get('tag')==tag: mx=old['mx']; fk=np.array(old['fk'])
    for k in ([] if mx else offs):
        q=score(cf,*P,F,R,B,h,bl,s0,nb,DB,int(k),SLOTS); z=q[enough(q),0,0]; mx.append(float(z.max())); fk+=np.histogram(np.clip(z,-11.9,7.9),bins)[0]; log('가짜 시장',k,round(mx[-1],2))
    json.dump({'tag':tag,'mx':mx,'fk':fk.tolist()},open('fakes.json','w')); again=bool(st['history']) and st['history'][-1]['run'][:10]==str(dt.datetime.now(KST).date()); nt=st['nights']+(not again)
    # 가짜 시장 최고점들에 극값(검벨) 분포를 맞춰, 검토한 모든 밤을 통틀어 우연 통과가 5%가 되는 높이
    sc=max(float(np.std(mx,ddof=1)),.12)*6**.5/math.pi; wall=max(max(mx),float(np.mean(mx))-.5772*sc-sc*math.log(-math.log(1-.05/nt))); m1=enough(o); m2=m1&(o[:,0,1]>0)&(o[:,0,4]>0); m3=m2&(o[:,0,0]>=2); m4=m3&(o[:,1,2]>=30)&(o[:,1,4]>0)&(o[:,1,1]>0)&(o[:,1,0]>0); m5=m4&(o[:,0,0]>wall); m6=m5&(o[:,2,2]>=20)&(o[:,2,1]>0)&(o[:,2,4]>0)
    st['trials']+=0 if again else len(cf); st['nights']=nt; tt=o[m1,0,0]
    N=st['trials']
    key=lambda c:[cd[i][c[i]][0] for i in range(5)]+[ENT[c[5]//len(EXI)][0],EXI[c[5]%len(EXI)][0]]
    IX=[{x[0]:i for i,x in enumerate(s)} for s in cd]; EI={e[0]:i for i,e in enumerate(ENT)}; XI={e[0]:i for i,e in enumerate(EXI)}
    unk=lambda k:np.array([IX[i][k[i]] for i in range(5)]+[EI[k[5]]*len(EXI)+XI[k[6]]])
    def text(k): 
        c=unk(k); return {'when':' · '.join(cd[i][c[i]][1] for i in range(4) if cd[i][c[i]][1]),'where':cd[4][c[4]][1],'buy':ENT[EI[k[5]]][1],'sell':EXI[XI[k[6]]][1]}
    mask=lambda c:np.logical_and.reduce([np.nan_to_num(np.asarray(cd[i][c[i]][2],float)).astype(bool) for i in range(5)])
    ok_=lambda c:np.unpackbits(F[c[5]].view(np.uint8),axis=1,bitorder='little')[:,:g['C'].shape[1]].astype(bool)
    # 관찰 목록: 같은 성격(신호·진입)이 겹치지 않게 최대 8개
    st['rules']=[r for r in st['rules'] if r['age']<60 or r['grade']=='통과']
    for r in st['rules']: r['age']+=not again
    have={(r['key'][0],r['key'][5]) for r in st['rules']}
    for i in np.where(m4)[0][np.argsort(-o[m4,0,0])]:
        k=key(cf[i]); w=bool(m6[i])
        if len(st['rules'])>=8 and not w: break
        if (k[0],k[5]) in have or any(r['key'][0]==k[0] for r in st['rules']): continue
        have.add((k[0],k[5])); st['rules'].append({'key':k,'since':asof,'age':0,'grade':'통과' if w else '관찰'})
        if len(st['rules'])>=12: break
    rc=np.array([unk(r['key']) for r in st['rules']]).reshape(-1,6); rules=[]; sig=[]
    if len(rc):
        ro=score(rc,*P,F,R,B,h,bl,seg,nb,DB,0,SLOTS)
        for r,c,q in zip(st['rules'],rc,ro):
            M=mask(c); hit=M&ok_(c); e=c[5]; after=np.where(days>r['since'])[0]; live=[float(R[e][t,j]) for t in np.where(days>=r['since'])[0] for j in np.where(hit[t])[0]] if r['age'] else []
            w=R[e][hit&(seg>=0)[:,None]]; now=np.where(M[-1])[0]; r['grade']='통과' if (q[0,0]>wall and q[1,4]>0 and q[2,4]>0 and q[2,2]>=20) else '관찰'
            tx=text(r['key']); rules.append(dict(tx,key=r['key'],grade=r['grade'],since=r['since'],age=r['age'],t=round(float(q[0,0]),2),n=int(q[:,2].sum()),win=round(float((w>0).mean()),3),
              avg=[round(float(v),4) for v in q[:,1]],yr=[round(float(v),4) for v in q[:,4]],ns=[int(v) for v in q[:,2]],live=[len(live),round(float(np.mean(live)),4) if live else None],today=len(now)))
            for j in now[np.argsort(-(g['C'][-1]*g['V'][-1])[now])][:10]:
                C=float(g['C'][-1,j]); H=float(g['H'][-1,j]); L=float(g['L'][-1,j]); ek=r['key'][5]
                trig={'open':'시가','prevhi':f'{H:,.0f}원 돌파','vb5':f'시가 + {(H-L)*.5:,.0f}원 돌파','vb3':f'시가 + {(H-L)*.3:,.0f}원 돌파','dip2':'시가 −2% 지정가'}[ek]
                sig.append({'code':str(g['codes'][j]),'name':str(g['names'][j]),'mk':str(g['mk'][j]),'close':C,'chg':round(C/float(g['C'][-2,j])-1,4),'trigger':trig,'entry':ek,'range':H-L,'prevhi':H,'exit':r['key'][6],'sell':tx['sell'],'grade':r['grade'],'rule':len(rules)-1})
    # 영상 속 매매법 채점
    S={x[0]:np.nan_to_num(np.asarray(x[2],float)).astype(bool) for x in cd[0]}; Vv={x[0]:np.nan_to_num(np.asarray(x[2],float)).astype(bool) for x in cd[2]}; mem=g['mem']; use=(seg>=0)[:,None]
    vid=[]
    for nm,src,M,ek,xk in [('전일 고가 돌파','XoSALeSVqkI 챕터 9',mem,'prevhi','d0'),('장대양봉 + 거래량 3배','XoSALeSVqkI 챕터 11',S['bigup']&Vv['vr3'],'open','d0s3'),('돌파 후 리테스트','XoSALeSVqkI 챕터 7',S['retest20'],'open','d0s3'),('상승장악형 캔들','XoSALeSVqkI 챕터 7',S['engulf'],'open','d0s3'),('망치형 반전','XoSALeSVqkI 챕터 10',S['hammer'],'open','d0s3'),('변동성 돌파 (0.5)','비교용: 국내에서 널리 쓰는 단타 규칙',mem,'vb5','d0')]:
        e=EI[ek]*len(EXI)+XI[xk]; hit=M&mem&use&np.unpackbits(F[e].view(np.uint8),axis=1,bitorder='little')[:,:mem.shape[1]].astype(bool); w=R[e][hit]; cost=np.array([2*SLIP[m]+2*FEE+TAX for m in g['mk']]); gr=w+np.broadcast_to(cost,hit.shape)[hit]
        yy=np.broadcast_to(y[:,None],hit.shape)[hit]; vid.append({'name':nm,'src':src,'exit':EXI[XI[xk]][1],'n':int(len(w)),'win':round(float((w>0).mean()),4),'gross':round(float(gr.mean()),5),'net':round(float(w.mean()),5),'years':[[int(k),round(float(w[yy==k].mean()),5)] for k in np.unique(yy)]})
    log('영상 규칙 채점 완료')
    cur=np.where(mem[-1])[0]
    try: st['orb'].update(orb([g['codes'][j] for j in cur],None,[g['mk'][j] for j in cur])); log('5분봉 실측 완료')
    except Exception as ex: log('5분봉 실측 건너뜀',ex)
    v=np.array(list(st['orb'].values())) if st['orb'] else np.zeros((0,4)); od=sorted(st['orb'])
    ob={'days':len(od),'from':od[0] if od else None,'to':od[-1] if od else None,'n':int(v[:,0].sum()),'win':round(float(v[:,1].sum()/max(v[:,0].sum(),1)),4),'gross':round(float(v[:,2].sum()/max(v[:,0].sum(),1)),5),'net':round(float(v[:,3].sum()/max(v[:,0].sum(),1)),5)} if len(v) else None
    I=g['I']; q=lambda x,n:float(np.mean(x[-n:]))
    hr=np.histogram(np.clip(tt,-11.9,7.9),bins)[0]; npass=int(m6.sum())
    fun=[int(len(cf)),int(m1.sum()),int(m2.sum()),int(m3.sum()),int(m4.sum()),int(m5.sum()),npass]
    hist={'date':asof,'run':dt.datetime.now(KST).strftime('%Y-%m-%d %H:%M'),'funnel':fun,'wall':round(wall,2),'best':round(float(o[m3,0,0].max()) if m3.any() else 0,2),'signals':len([s for s in sig if s['grade']=='통과'])}
    st['history']=([x for x in st['history'] if x['run'][:10]!=hist['run'][:10]]+[hist])[-60:]
    rep={'asof':asof,'next':next_open(asof),'made':dt.datetime.now(KST).isoformat(timespec='seconds'),'secs':round(time.time()-t0),'n':len(cf),'space':space,'stocks':int(mem[-1].sum()),'pool':int(mem.shape[1]),'from':int(days[seg>=0][0]),'fakes':[round(x,2) for x in mx],'wall':round(wall,2),'best':hist['best'],
      'funnel':fun,'bins':[float(bins[0]),.25],'real':hr.tolist(),'fake':(fk/len(offs)).round().astype(int).tolist(),'lose':round(float((o[m1,0,1]<=0).mean()),4),'trials':N,'nights':st['nights'],'rules':rules,'signals':sig,'video':vid,'orb':ob,'history':st['history'],
      'market':{'kospi':float(I[0,-1]),'kospi_chg':round(float(I[0,-1]/I[0,-2]-1),4),'kosdaq':float(I[1,-1]),'kosdaq_chg':round(float(I[1,-1]/I[1,-2]-1),4),'ma20':bool(I[0,-1]>q(I[0],20)),'ma200':bool(I[0,-1]>q(I[0],200))},'cost':{'tax':TAX,'fee':FEE*2,'slip':[SLIP['KOSPI']*2,SLIP['KOSDAQ']*2]}}
    json.dump(rep,open('report.json','w',encoding='utf-8'),ensure_ascii=False); json.dump(st,open('state.json','w',encoding='utf-8'),ensure_ascii=False)
    log('저장 완료 · 단계별',fun,'운의 벽',round(wall,2),'최고점',hist['best'],'신호',len(sig))
if __name__=='__main__': main()
