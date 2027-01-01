"""품질 검증: 중복 · 결측 · 이상치 · 날짜 어긋남. 고칠 수 있는 것과 사람이 봐야 하는 것을 나눈다."""
import numpy as np, warnings
import collect as K, store
def check():
    warnings.filterwarnings('ignore'); D=store.load()
    if D is None: return {'score':0,'items':[],'rows':[]}
    R=D['raw']; O,H,L,C,V=[R[k] for k in 'OHLCV']; days=D['days']; nm=D['names']; cd=D['codes']; mem=D['mem']; T,N=C.shape; notes=K.rd('notes.json',{}) or {}; rows=[]; s0=int(np.searchsorted(days,20160101))
    first=np.array([np.argmax(~np.isnan(C[:,j])) if (~np.isnan(C[:,j])).any() else T for j in range(N)]); listed=(np.arange(T)[:,None]>=first[None]); listed[:s0]=False
    def add(kind,M,fix,val):
        ts,js=np.where(M)
        for t,j in sorted(zip(ts,js),reverse=True)[:60]: rows.append({'k':kind,'d':int(days[t]),'code':str(cd[j]),'name':str(nm[j]),'v':val(t,j),'fix':fix})
        return int(M.sum())
    miss=listed&np.isnan(C)&mem; n1=add('결측',miss,'그날 그 종목을 매매 대상에서 뺌',lambda t,j:'종가 없음')
    halt=listed&~np.isnan(C)&((V==0)|~(O>0))&mem; n2=int(halt.sum())
    fx=int((D['fixed']&listed&mem).sum()); bad=listed&mem&(O>0)&(V>0)&((H<np.fmax(O,C)*.995)|(L>np.fmin(O,C)*1.005)|(H<L*.999)); n3=add('고가·저가 모순',bad,'그날 매매 대상에서 뺌',lambda t,j:f'시{O[t,j]:,.0f} 고{H[t,j]:,.0f} 저{L[t,j]:,.0f} 종{C[t,j]:,.0f}')
    P=np.full_like(C,np.nan); x=np.full(N,np.nan)
    for t in range(T): P[t]=x; x=np.where(np.isnan(C[t]),x,C[t])
    jump=listed&mem&(np.abs(C/P-1)>.305); n4=add('하루 30% 넘는 변동',jump,'재상장·분할 여부 확인 필요. 진입 신호에서는 뺌',lambda t,j:f'{(C[t,j]/P[t,j]-1)*100:+.1f}%')
    with np.errstate(all='ignore'): mv=np.nanmedian(np.where(V[-250:]>0,V[-250:],np.nan),0)
    spike=np.zeros_like(mem); spike[-250:]=mem[-250:]&(V[-250:]>mv*50); n5=add('거래량 50배 급증',spike,'실제 급등일 수 있어 그대로 둠',lambda t,j:f'평소의 {V[t,j]/mv[j]:.0f}배')
    dup=sum(notes.get('dup',{}).values())+sum(notes.get('mdup',{}).values())
    F=store.flow(); cur=mem[-1]; fd=~np.isnan(F[0][:,cur]); fs=np.argmax(fd.any(1)) if fd.any() else T; fcov=float(fd[fs:].mean()) if fs<T else 0; fl=float(fd[-1].mean()) if T else 0
    bd=store.bar_days(); bc=[]
    for d in bd[-10:]:
        X=np.load(f'{K.BARS}/{d}.npz')['X']; bc.append([d,round(float((~np.isnan(X[3])).any(0).mean()),3),round(float((~np.isnan(X[3])).mean()),3)])
    total=int((listed&mem).sum()); G=K.rd('groups.json',{}) or {}; disc=K.rd('disc.json',{}) or {}; news=K.rd('news.json',{}) or {}; ind={c for m in G.get('industry',{}).values() for c in m}; cc=[str(c) for c in cd[cur]]
    st=lambda ok,warn:'정상' if ok else '주의' if warn else '문제'
    items=[{'n':'중복된 줄','v':f'{dup}건','s':st(dup==0,dup<500),'d':'같은 날짜가 두 번 오면 마지막 값만 씁니다.'},
     {'n':'결측 (종가 없음)','v':f'{n1:,}건 / {total:,}','s':st(n1/total<.001,n1/total<.01),'d':'상장된 뒤 시세가 빠진 날입니다.'},
     {'n':'거래정지로 보이는 날','v':f'{n2:,}건','s':'정상','d':'거래량이 0인 날은 사고팔 수 없는 날로 처리합니다.'},
     {'n':'고가·저가 모순','v':f'{n3:,}건','s':st(n3==0,n3/total<.001),'d':'고가가 종가보다 낮은 것처럼 있을 수 없는 값입니다.'},
     {'n':'반올림 오차 자동 수정','v':f'{fx:,}건','s':'정상','d':'분할을 되돌려 계산할 때 생긴 0.5% 이내 오차라 고가·저가를 맞춰 고쳤습니다.'},
     {'n':'하루 30% 넘는 변동','v':f'{n4:,}건','s':st(n4<30,n4<200),'d':'가격 제한폭을 넘은 값으로 분할·재상장·감자일 가능성이 큽니다.'},
     {'n':'거래량 50배 급증','v':f'{n5:,}건 (최근 1년)','s':'정상','d':'실제 급등일 수 있어 지우지 않습니다.'},
     {'n':'수정주가가 바뀐 종목','v':f"{len(notes.get('adj',[]))}종목",'s':'정상','d':'분할 등으로 과거 값이 바뀌면 그 종목만 처음부터 다시 받습니다.'},
     {'n':'외국인·기관 수급','v':f"{int(days[fs]) if fs<T else '없음'}부터 {fcov*100:.1f}%",'s':st(fcov>.97 and fl>.9,fcov>.85),'d':'확정치는 장이 끝난 뒤 나오므로 다음 날 매매에만 씁니다.'},
     {'n':'1분봉','v':f'{len(bd)}거래일','s':st(len(bd)>=120,len(bd)>=1),'d':'공개 시세는 최근 7거래일만 주므로 매일 쌓아야 합니다. 120일은 되어야 믿을 만합니다.'},
     {'n':'공시','v':f"{sum(len(v) for v in disc.values()):,}건",'s':st(sum(c in disc for c in cc)>len(cc)*.97,bool(disc)),'d':'제목으로 종류를 나눕니다. 본문은 읽지 않습니다.'},
     {'n':'뉴스','v':f"{sum(x[0] for h in news.values() for x in h.get('day',{}).values()):,}건",'s':'주의' if news else '문제','d':'종목마다 최근 며칠치만 구할 수 있어 쌓는 중입니다.'},
     {'n':'업종 분류','v':f'{sum(c in ind for c in cc)} / {len(cc)}종목','s':st(sum(c in ind for c in cc)>len(cc)*.97,bool(ind)),'d':'지금의 분류를 과거에도 그대로 적용합니다.'}]
    score=round(100-sum({'정상':0,'주의':4,'문제':15}[x['s']] for x in items)); asof=int(days[-1]); late=(K.now().date()-K.dt.datetime.strptime(str(asof),'%Y%m%d').date()).days
    q={'score':max(score,0),'items':items,'rows':sorted(rows,key=lambda r:-r['d'])[:200],'asof':asof,'late':late,'from':int(days[0]),'stocks':int(cur.sum()),'pool':N,'bars':bc,'at':K.now().isoformat(timespec='minutes')}; K.wr('quality.json',q); return q
