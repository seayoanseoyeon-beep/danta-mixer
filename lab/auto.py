"""모의투자 자동매매와 관망 이유 기록. 사지 않은 종목도 왜 안 샀는지 모두 적는다."""
import datetime as dt, json, os, threading, time
import numpy as np
import collect as K, broker, store, backtest as B
DEF=dict(on=False,strategy='breakflow',won=500000,slots=10,loss=2.0,collect='05:40',auto_collect=True,streak=3,drift=.35,mstop=3.,mtarget=6.,watch=[]); LOG=threading.Lock(); SOLD={}; LK=threading.RLock()   # LK: 자동매매와 손절 감시가 같은 종목을 두 번 팔지 않게 한다
STOP=lambda:os.path.exists(os.path.join(K.DATA,'STOP'))
def settings(): return {**DEF,**(K.rd('settings.json',{}) or {})}
def set_(x):
    s=settings()
    for k,f in (('on',bool),('strategy',str),('won',lambda v:min(max(int(float(v)),10000),100000000)),('slots',lambda v:min(max(int(float(v)),1),30)),('loss',lambda v:min(max(float(v),.1),20)),('auto_collect',bool),('streak',lambda v:min(max(int(float(v)),0),20)),('drift',lambda v:min(max(float(v),.05),5)),('mstop',lambda v:min(max(float(v),0),30)),('mtarget',lambda v:min(max(float(v),0),100)),('watch',lambda v:[c for c in dict.fromkeys(map(str,v)) if c.isalnum() and len(c)==6][:30])):
        if k in x: s[k]=f(x[k])
    K.wr('settings.json',s); return s
def log(kind,title,msg='',**k):
    """kind: 수집 주문 판단 연결 설정 오류"""
    r={'at':K.now().isoformat(timespec='seconds'),'kind':kind,'title':title,'msg':str(msg)[:400],**k}
    if kind=='오류': r.update(broker.explain(str(msg)),open=True)
    with LOG:
        os.makedirs(K.DATA,exist_ok=True)
        with open(K.p('log.jsonl'),'a',encoding='utf-8') as f: f.write(json.dumps(r,ensure_ascii=False)+'\n')
    return r
def logs(n=400):
    try:
        with open(K.p('log.jsonl'),encoding='utf-8') as f: L=f.readlines()[-4000:]
    except FileNotFoundError: return []
    fixed=set(K.rd('resolved.json',[]) or []); out=[]
    for l in L:
        try: r=json.loads(l)
        except ValueError: continue
        if r['kind']=='오류': r['open']=r['at']+r['title'] not in fixed
        out.append(r)
    return out[::-1][:n]
def strategies(): return {**{k:dict(name=n,desc=d,P=B.params(p),preset=True) for k,n,d,p in B.PRESET},**(K.rd('strategies.json',{}) or {})}
book=lambda:K.rd('book.json',None) or {'open':{},'done':[],'days':[]}
guards=lambda:K.rd('guard.json',{}) or {}
def streak(b,d):
    """오늘 연달아 잃은 횟수"""
    n=0
    for x in reversed(b['done']):
        if x['out']!=d or x['net']>=0: break
        n+=1
    return n
def trading_day(d): return d.weekday()<5
def gates(live=False):
    """주문까지 가는 길목. 위에서부터 하나라도 막히면 그날은 관망한다."""
    s=settings(); st=strategies().get(s['strategy']) or strategies()['breakflow']; c=(K.rd('conn.json',{}) or {}).get('mock') or {}; n=K.now(); D=store.load(); G=[]; g=lambda name,ok,why,fix:G.append(dict(name=name,ok=ok,why=why,fix=fix))
    g('자동매매 스위치',s['on'],'켜져 있습니다.' if s['on'] else '꺼져 있습니다.','안전 점검 화면에서 모의 자동매매를 켜세요.')
    g('멈춤 단추',not STOP(),'눌려 있지 않습니다.' if not STOP() else '눌려 있어 새로 사지 않습니다.','안전 점검 화면에서 멈춤을 푸세요.')
    k=broker.masked()['mock']['on']; g('모의투자 키',k,'등록돼 있습니다.' if k else '등록되지 않았습니다.','안전 점검 화면의 계좌 연결에서 키를 넣으세요.')
    g('증권사 연결',bool(c.get('ok')),f"마지막 확인 {c['at'][5:16].replace('T',' ')}" if c.get('ok') else c.get('cause','아직 확인하지 않았습니다.'),c.get('fix') or '연결 확인을 누르세요.')
    if D is None: g('시세 자료',False,'자료가 없습니다.','자료 화면에서 수집을 시작하세요.')
    else:
        a=dt.datetime.strptime(str(D['days'][-1]),'%Y%m%d').date(); p=n.date()-dt.timedelta(1)
        while not trading_day(p): p-=dt.timedelta(1)
        h=(K.rd('history.json',[]) or [{}])[-1].get('at',''); ok=h>=f'{p}T16:00'   # 바로 앞 평일 장이 끝난 뒤에 받은 자료여야 오늘 신호로 쓸 수 있다
        g('시세 자료',ok,f'{a.month}월 {a.day}일 종가까지 있습니다.'+('' if ok else f' {p.month}월 {p.day}일 장이 끝난 뒤 새로 받지 않았습니다.'),'자료 화면에서 지금 수집을 누르세요.')
    if st:
        P=st['P']; t=B.today(B.dataset(P),P) if D is not None and P['tf']=='d' else []; g('오늘 후보',bool(t),f"{st['name']} 조건에 맞는 종목 {len(t)}개" if t else f"{st['name']} 조건에 맞는 종목이 없습니다.",'아래 표에서 가장 많이 막은 조건을 보고 완화·강화 화면에서 비교해 보세요.')
        if P['tf']!='d': g('전략 종류',False,'분봉 전략은 아직 자동 주문을 지원하지 않습니다.','일봉 전략을 고르세요.')
    b=book(); g('빈자리',len(b['open'])<s['slots'],f"{len(b['open'])} / {s['slots']}종목 보유",'동시에 살 종목 수를 늘리거나 보유 종목이 팔릴 때까지 기다리세요.')
    if c.get('ok'): g('살 돈',c['cash']>=s['won'],f"현금 {c['cash']:,.0f}원, 종목당 {s['won']:,}원",'종목당 금액을 줄이세요.')
    o=trading_day(n.date()) and '0900'<=n.strftime('%H%M')<'1520'; g('장 시간',o,'지금 사고팔 수 있는 시간입니다.' if o else '지금은 사고파는 시간이 아닙니다.','평일 09:00부터 15:20 사이에 움직입니다.'); return G
class Auto(threading.Thread):
    """20초마다 확인한다. 모의투자 계좌로만 주문한다."""
    def __init__(s): super().__init__(daemon=True); s.day=''; s.wait=[]; s.start_eq=None; s.halt=False; s.beat=None; s.col='' ; s.err={}
    def note(s,name,act,why): d=K.rd('decisions.json',[]) or []; d.append({'at':K.now().isoformat(timespec='seconds'),'name':name,'act':act,'why':why}); K.wr('decisions.json',d[-500:]); log('판단',f'{name} {act}',why)
    def run(s):
        while True:
            try: s.once()
            except Exception as e:
                m=f'{type(e).__name__}: {e}' if not isinstance(e,broker.KisError) else str(e)
                if time.time()-s.err.get(m,0)>600: s.err[m]=time.time(); log('오류','자동매매',m)
            time.sleep(20)
    def once(s):
        with LK: s._once()
    def _once(s):
        n=K.now(); s.beat=n.isoformat(timespec='seconds'); c=settings(); hm=n.strftime('%H:%M'); d=n.strftime('%Y%m%d')
        if c['auto_collect'] and trading_day(n.date()) and '05:40'<=hm<'08:30' and s.col!=d and not K.PROG.running:
            h=K.rd('history.json',[]) or []; s.col=d
            if not h or h[-1]['at'][:10]!=n.strftime('%Y-%m-%d'): log('수집','새벽 자동 수집 시작'); threading.Thread(target=K.run,kwargs={'log':log},daemon=True).start()
        if not c['on'] or not trading_day(n.date()) or not '09:00'<=hm<'15:20': return
        k=broker.client('mock'); b=book()
        if s.day!=d:
            bal=k.balance(); s.start_eq=bal['total']; s.halt=False; st=strategies().get(c['strategy']) or strategies()['breakflow']; D=store.load()
            if D is None: raise RuntimeError('시세 자료가 없습니다')
            if k.price('005930')['open']<=0:
                if hm<'09:10': return
                s.day=d; s.note('오늘','관망','장이 열리지 않은 날로 보입니다.'); return
            s.day=d; s.strat=st; 
            if d not in b['days']: b['days'].append(d); K.wr('book.json',b)
            stale=[x for x in gates() if x['name']=='시세 자료' and not x['ok']]; s.wait=[]
            if stale: s.note('오늘','관망',stale[0]['why'])
            elif hm>='09:20': s.note('오늘','관망','9시 20분이 지나 오늘은 새로 사지 않습니다. 앱을 9시 전에 켜 두세요.')
            elif STOP(): s.note('오늘','관망','멈춤 단추가 눌려 있습니다.')
            elif st['P']['tf']!='d': s.note('오늘','관망','분봉 전략은 자동 주문을 지원하지 않습니다.')
            else:
                s.wait=B.today(D,st['P'])
                if not s.wait: q=B.diagnose(st['P']); s.note('오늘','관망',f"{st['name']} 조건에 맞는 종목이 없습니다."+(f" 가장 많이 막은 조건: {q['top']['label']}" if q.get('top') else ''))
        bal=k.balance(); have={h['code']:h for h in bal['have']}
        if not s.halt and s.start_eq and bal['total']<s.start_eq*(1-c['loss']/100): s.halt=True; s.note('오늘','매수 멈춤',f"하루 손실 한도 {c['loss']}%에 닿았습니다."); s.wait=[]
        if STOP() and s.wait: s.note('오늘','매수 멈춤','멈춤 단추가 눌렸습니다.'); s.wait=[]
        if c['streak'] and streak(b,d)>=c['streak'] and s.wait: s.note('오늘','매수 멈춤',f"{c['streak']}번 연달아 잃어 오늘은 새로 사지 않습니다."); s.wait=[]
        for x in list(s.wait):
            s.wait.remove(x)
            if x['code'] in have: s.note(x['name'],'건너뜀','이미 가지고 있습니다.'); continue
            if any(z['code']==x['code'] and z['out']==d for z in b['done']): s.note(x['name'],'건너뜀','오늘 이미 샀다가 판 종목입니다.'); continue
            if len(b['open'])>=c['slots']: s.note(x['name'],'건너뜀',f"빈자리가 없습니다. {c['slots']}종목까지 삽니다."); continue
            q=k.price(x['code'])
            if q['open']<=0: s.note(x['name'],'건너뜀','거래가 멈춘 종목입니다.'); continue
            if q['open']>=x['close']*1.29: s.note(x['name'],'건너뜀','상한가로 시작해 살 수 없습니다.'); continue
            m=int(min(c['won'],bal['cash'])//q['now'])
            if m<1: s.note(x['name'],'건너뜀',f"한 주가 {q['now']:,.0f}원이라 종목당 금액보다 비쌉니다."); continue
            try: no=k.order('buy',x['code'],m)
            except broker.KisError as e: log('오류',f"{x['name']} 매수",e); s.note(x['name'],'주문 실패',str(e)); continue
            b['open'][x['code']]=dict(name=x['name'],qty=m,price=q['now'],day=d,strategy=s.strat['name'],P={z:s.strat['P'][z] for z in ('stop','target','hold','trail')}); K.wr('book.json',b); bal['cash']-=m*q['now']; s.note(x['name'],'매수',f"{s.strat['name']} 조건 통과"); log('주문',f"{x['name']} 매수",f"{m}주 · 약 {q['now']:,.0f}원 · 주문번호 {no}")
        gd=guards()
        for code,h in list(b['open'].items()):
            if code not in have:
                if h['day']!=d: b['open'].pop(code); K.wr('book.json',b); log('주문',f"{h['name']} 정리",'계좌에 없어 보유 목록에서 뺐습니다.')
                continue
            P=dict(h['P']); 
            if code in gd: P['stop']=P['target']=0   # 화면에서 직접 그은 선이 있으면 그 선을 따른다
            a=have[code]['price'] or h['price']; px=k.price(code)['now']; r=px/a-1; held=b['days'].index(d)-b['days'].index(h['day']) if h['day'] in b['days'] else 0; why=''
            if P['stop'] and r<=-P['stop']/100: why='손절'
            elif P['target'] and r>=P['target']/100: why='익절'
            elif hm>='15:12' and held>=P['hold']-1: why='기간 끝'
            elif hm>='15:12' and held>=1 and P['trail']:
                D=store.load(); j=D['J'].get(code); z=D['C'][-(P['trail']-1):,j] if j is not None else []
                if len(z) and px<(np.nansum(z)+px)/(len(z)+1): why='평균선 이탈'
            if why:
                try: no=k.order('sell',code,have[code]['qty'])
                except broker.KisError as e: log('오류',f"{h['name']} 매도",e); continue
                SOLD[code]=have[code]['qty']; b['open'].pop(code); cost=2*B.FEE+B.TAX; b['done'].append(dict(h,code=code,buy=a,sell=px,out=d,net=round(r-cost,4),why=why)); K.wr('book.json',b); log('주문',f"{h['name']} 매도",f"{have[code]['qty']}주 · {why} · {(r-cost)*100:+.1f}% · 주문번호 {no}")
