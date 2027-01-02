"""매매 화면의 뒤쪽. 시세와 호가, 모의 주문, 손절·익절선 감시. 주문은 모의투자로만 나간다."""
import datetime as dt, json, threading, time, requests
import numpy as np
import collect as K, broker, store, backtest as B, auto
from concurrent.futures import ThreadPoolExecutor
POLL='https://polling.finance.naver.com/api/realtime/domestic'; num=K.num; T=391
_lo=threading.local()
def get(u,tries=2):
    if not hasattr(_lo,'s'): _lo.s=requests.Session(); _lo.s.headers.update({'User-Agent':'Mozilla/5.0'})
    for i in range(tries):
        try:
            r=_lo.s.get(u,timeout=8)
            if r.status_code==200: return r
        except requests.RequestException: pass
        time.sleep(.5)
    raise RuntimeError('받지 못함: 시세')
def opened(n=None): n=n or K.now(); return n.weekday()<5 and '0900'<=n.strftime('%H%M')<'1530'
def fill(x,upto):
    """거래가 없던 1분은 앞 가격으로 잇는다. 빈 1분 때문에 신호 계산이 끊기지 않게 한다."""
    x=x[:,:upto+1].copy(); p=np.nan
    for i in range(x.shape[1]):
        if np.isnan(x[3,i]):
            if not np.isnan(p): x[:4,i]=p; x[4,i]=0
        else: p=x[3,i]
    return x
def breakout(x,i):
    """최근 20분 고점을 두 봉 연속 넘고 첫 봉 거래량이 2배 이상. 알림으로만 쓴다."""
    if i<21 or i>=370 or np.isnan(x[:,i-21:i+1]).any(): return False
    O,H,L,C,V=x; w=slice(i-21,i-1); up=H[w].max()*1.002; a=i-1
    return bool(C[a]>up and C[i]>up and V[a]>=2*max(V[w].mean(),1) and C[a]>O[a] and C[i]>=C[a] and C[i]<=up*1.01 and C[i-4:i+1].mean()>C[i-19:i+1].mean())
class Desk:
    def __init__(s,AUTO): s.A=AUTO; s.q={}; s.qt={}; s.h={}; s.m={}; s.sig={}; s.cover=None; s.acc=None; s.ord=[]; s.err=None; s.snap=None; s.last=None; s.poke=threading.Event(); s.lk=threading.Lock(); s.olk=threading.Lock(); s.nm=None; s.day={}; s.idx=(0,[]); s.cand=(None,[]); s.seen=''
    # ---------- 시세 ----------
    def names(s):
        if s.nm is None:
            z=np.load(K.p('daily.npz')) if store.load() is not None else None; s.nm=[] if z is None else [[str(c),str(n),'코스피' if m=='KOSPI' else '코스닥'] for c,n,m in zip(z['codes'],z['names'],z['mk'])]
        return s.nm
    def name(s,c): return s.q.get(c,{}).get('name') or next((n for k,n,_ in s.names() if k==c),c)
    def quotes(s,codes,age=1.5):
        codes=[c for c in dict.fromkeys(codes) if c]; t=time.time(); need=[c for c in codes if t-s.qt.get(c,0)>(age if opened() else 60)]
        for a in range(0,len(need),30):
            for x in get(f'{POLL}/stock/'+','.join(need[a:a+30])).json().get('datas',[]):
                g=lambda k:float(num(x.get(k+'Raw')) or 0); now=g('closePrice'); d=g('compareToPreviousClosePrice'); s.q[x['itemCode']]=dict(code=x['itemCode'],name=x['stockName'],now=now,prev=now-d,chg=float(num(x.get('fluctuationsRatioRaw')) or 0)/100,open=g('openPrice'),high=g('highPrice'),low=g('lowPrice'),vol=g('accumulatedTradingVolume'),val=g('accumulatedTradingValue'),open_=x.get('marketStatus')=='OPEN',halt=x.get('tradeStopType',{}).get('code')!='1'); s.qt[x['itemCode']]=time.time()
        return {c:s.q[c] for c in codes if c in s.q}
    def hoga(s,c):
        o=s.h.get(c)
        if o and time.time()-o[0]<(1.5 if opened() else 120): return o[1]
        j=get(f'{K.M}/stock/{c}/askingPrice').json(); f=lambda L:[[num(x['price']),num(x['count'])] for x in L or [] if x.get('price')]; r={'sell':f(j.get('sellInfo')),'buy':f(j.get('buyInfos'))}; s.h[c]=(time.time(),r); return r
    def index(s):
        if time.time()-s.idx[0]>(5 if opened() else 120):
            s.idx=(time.time(),[dict(name={'KOSPI':'코스피','KOSDAQ':'코스닥'}.get(x['itemCode'],x['itemCode']),now=x['closePrice'],chg=float(num(x['fluctuationsRatio']))/100) for x in get(f'{POLL}/index/KOSPI,KOSDAQ').json()['datas']])
        return s.idx[1]
    def mins(s,c,age=15):
        """{날짜: 1분봉}. 처음에는 며칠치, 그다음에는 오늘 것만 다시 받는다."""
        o=s.m.get(c); n=K.now(); d=n.strftime('%Y%m%d')
        if o and time.time()-o[0]<(age if opened() else 600): return o[1]
        a=d if o else (n-dt.timedelta(8)).strftime('%Y%m%d'); D=dict(o[1]) if o else {}; new={}
        for b in get(f'https://api.stock.naver.com/chart/domestic/item/{c}/minute?startDateTime={a}0900&endDateTime={d}1530').json():
            t=b['localDateTime']; i=K.MI.get(t[8:12])
            if i is not None: new.setdefault(t[:8],np.full((5,T),np.nan))[:,i]=(b['openPrice'],b['highPrice'],b['lowPrice'],b['currentPrice'],b['accumulatedTradingVolume'])
        D.update(new); D={k:D[k] for k in sorted(D)[-4:]}; s.m[c]=(time.time(),D); return D
    def chart(s,c,tf):
        """[[이름표, 시, 고, 저, 종, 거래량], …]"""
        if tf=='d':
            o=s.day.get(c)
            if not o or time.time()-o[0]>600:
                n=K.now(); R=K.raw_daily(c,(n-dt.timedelta(420)).strftime('%Y%m%d'),n.strftime('%Y%m%d')); s.day[c]=o=(time.time(),[[str(d),a,b,l,e,v] for d,a,b,l,e,v in R if a>0][-200:])
            return o[1]
        k=int(tf); out=[]
        for d,x in s.mins(c).items():
            for i in range(0,T,k):
                w=x[:,i:i+k]; g=~np.isnan(w[3])
                if g.any(): w=w[:,g]; out.append([d+K.MINS[i],w[0,0],w[1].max(),w[2].min(),w[3,-1],w[4].sum()])
        return out[-400:]
    # ---------- 목록 ----------
    def candidates(s):
        D=store.load(); c=auto.settings(); st=auto.strategies().get(c['strategy']) or auto.strategies()['breakflow']
        if D is None: return dict(name=st['name'],rows=[],day=None)
        key=(int(D['days'][-1]),json.dumps(st['P'],sort_keys=True))
        if s.cand[0]!=key: s.cand=(key,B.today(D,st['P']) if st['P']['tf']=='d' else [])
        r=(K.rd('summary.json',{}) or {}).get(c['strategy'],{}).get('r') or {}
        return dict(name=st['name'],desc=st['desc'],day=key[0],rows=[dict(code=x['code'],name=x['name']) for x in s.cand[1]],past={k:r.get(k) for k in ('n','win','avg')} if r.get('n') else None)
    def watch(s):
        w=auto.settings()['watch']
        if w: return w
        D=store.load()
        if D is None: return ['005930','000660']
        v=np.nan_to_num(D['C'][-1]*D['V'][-1])*D['mem'][-1]; return [str(D['codes'][j]) for j in np.argsort(-v)[:12]]
    def codes(s,sel=''): return list(dict.fromkeys(([sel] if sel else [])+[h['code'] for h in (s.acc or {}).get('have',[])]+[x['code'] for x in s.candidates()['rows']]+s.watch()))[:40]
    def sweep(s):
        """1분마다 모든 감시 종목의 완성된 1분봉을 확인한다."""
        n=K.now(); i=(n.hour-9)*60+n.minute-1; C=s.codes(s.seen); ok=[0]
        def one(c):
            try: x=s.mins(c,5).get(n.strftime('%Y%m%d'))
            except Exception: return
            ok[0]+=1
            if x is not None and i>=0 and breakout(fill(x,i),i): s.sig[c]=K.MINS[i]
        with ThreadPoolExecutor(6) as e: list(e.map(one,C))
        s.cover=[ok[0],len(C),f'{n:%H:%M}']
    # ---------- 계좌 ----------
    def blocked(s):
        """새로 사지 못하는 이유. 파는 것은 막지 않는다."""
        c=auto.settings(); d=K.now().strftime('%Y%m%d'); a=s.acc or {}; base=a.get('prev') or 0
        if auto.STOP(): return '멈춤 단추가 눌려 있어 새로 살 수 없습니다.'
        if s.A.halt and s.A.day==d or base and a['total']<base*(1-c['loss']/100): return f"하루 손실 한도 {c['loss']:g}%에 닿아 오늘은 새로 살 수 없습니다."
        if c['streak'] and auto.streak(auto.book(),d)>=c['streak']: return f"{c['streak']}번 연달아 잃어 오늘은 새로 살 수 없습니다."
    def record(s,code,name,qty,avg,px,why):
        b=auto.book(); d=K.now().strftime('%Y%m%d'); o=b['open'].get(code); net=round(px/avg-1-2*B.FEE-B.TAX,4) if avg else 0
        b['done'].append(dict(name=name,qty=qty,day=o['day'] if o else d,strategy=o['strategy'] if o else '직접',code=code,buy=avg,sell=px,out=d,net=net,why=why)); K.wr('book.json',b); auto.log('주문',f'{name} 매도',f'{qty}주 · {why} · {net*100:+.1f}%')
    def account(s):
        if not broker.masked()['mock']['on']: s.acc=None; s.ord=[]; return
        with auto.LK:
            k=broker.client('mock'); a=k.balance(); s.ord=k.orders(); s.err=None; now={h['code']:h for h in a['have']}; b=auto.book()
            if s.snap is not None:   # 손으로 낸 매도가 체결됐는지 보유 수량으로 확인한다
                for c,h in s.snap.items():
                    gone=h['qty']-now.get(c,{}).get('qty',0)-auto.SOLD.pop(c,0)
                    if gone>0: f=[x for x in k.orders(True,c) if x['side']=='sell' and x['avg']]; s.record(c,s.name(c),gone,h['price'],f[0]['avg'] if f else s.quotes([c])[c]['now'],'직접')
            s.snap=now; s.acc={**a,'at':K.now().isoformat(timespec='seconds')}; g=auto.guards(); hit=[c for c in g if c in now]
            if hit and opened():
                Q=s.quotes(hit,1)
                for c in hit:
                    L=g[c]; f=lambda p:'손절' if L.get('stop') and p<=L['stop'] else '익절' if L.get('target') and p>=L['target'] else ''
                    if c not in Q or not f(Q[c]['now']): continue
                    px=k.price(c)['now']; why=f(px)   # 팔기 전에 증권사 가격으로 한 번 더 확인한다
                    if not why: continue
                    for o in s.ord:
                        if o['code']==c and o['side']=='sell': k.cancel(o['no'],o['org'])
                    k.order('sell',c,now[c]['qty']); auto.SOLD[c]=now[c]['qty']; s.record(c,s.name(c),now[c]['qty'],now[c]['price'],px,why); g.pop(c); K.wr('guard.json',g); b=auto.book(); b['open'].pop(c,None); K.wr('book.json',b); s.poke.set()
            old=[c for c in g if c not in now and g[c].get('day')!=K.now().strftime('%Y%m%d')]
            if old: [g.pop(c) for c in old]; K.wr('guard.json',g)
    def order(s,x):
        side='sell' if x.get('side')=='sell' else 'buy'; c=str(x.get('code',''))[:6]; q=int(x.get('qty') or 0); p=x.get('price'); p=float(p) if p else None; no=lambda t:{'error':t}; S=auto.settings()
        if not broker.masked()['mock']['on']: return no('모의투자 키를 먼저 연결해 주세요.')
        if q<1: return no('수량이 0주입니다.')
        with s.olk:
            if s.last and s.last[0]==(side,c,q,p) and time.time()-s.last[1]<1.5: return no('같은 주문이 방금 나갔습니다.')
            Q=s.quotes([c],.5).get(c)
            if not Q: return no('지금 가격을 확인하지 못했습니다.')
            if not opened(): return no('장이 열리는 시간(평일 09:00~15:30)에만 주문할 수 있습니다.')
            now=Q['now']; p=broker.tick(p,side=='sell') if p else None
            if p and abs(p/now-1)>.1: return no(f'지금 가격 {now:,.0f}원과 10% 넘게 차이 나 막았습니다.')
            have={h['code']:h for h in (s.acc or {}).get('have',[])}
            if side=='buy':
                w=s.blocked()
                if w: return no(w)
                if not p and x.get('seen') and abs(now/float(x['seen'])-1)*100>S['drift']: return no(f"누르는 사이 {float(x['seen']):,.0f}원에서 {now:,.0f}원으로 움직여 사지 않았습니다.")
                wait=sum(o['left']*o['price'] for o in s.ord if o['side']=='buy')
                if s.acc and q*(p or now)*1.001>s.acc['cash']-wait: return no('살 돈이 부족합니다.')
            elif q>have.get(c,{}).get('qty',0): return no('가진 수량보다 많습니다.')
            s.last=((side,c,q,p),time.time())
            try: n=broker.client('mock').order(side,c,q,p)
            except broker.KisError as e: s.last=None; auto.log('오류',f"{Q['name']} {'매수' if side=='buy' else '매도'}",e); return no(broker.explain(str(e))['cause']+' '+str(e))
        t='매수' if side=='buy' else '매도'; auto.log('주문',f"{Q['name']} {t} 주문",f"{q}주 · {'시장가 약 '+format(now,',.0f') if not p else format(p,',')}원 · 주문번호 {n}")
        if side=='buy' and (x.get('stop') or x.get('target')) and c not in auto.guards(): s.guard(dict(code=c,stop=x.get('stop'),target=x.get('target'),quiet=1))
        s.poke.set(); return dict(ok=True,no=n,text=f"{Q['name']} {q}주 {t} 주문을 냈습니다.")
    def cancel(s,x):
        L=[o for o in s.ord if x.get('all') or o['no']==x.get('no')]; n=0; bad=''
        for o in L:
            try: broker.client('mock').cancel(o['no'],o['org']); n+=1; auto.log('주문',f"{o['name']} 주문 취소",f"{o['left']}주 · 주문번호 {o['no']}")
            except broker.KisError as e: bad=str(e); auto.log('오류',f"{o['name']} 주문 취소",e)
        s.poke.set(); return {'error':broker.explain(bad)['cause']+' '+bad} if bad and not n else dict(ok=True,n=n,text=f'주문 {n}건을 취소했습니다.' if n else '취소할 주문이 없습니다.')
    def guard(s,x):
        g=auto.guards(); c=str(x['code'])[:6]; v=lambda k:broker.tick(float(x[k])) if x.get(k) else None; L=dict(name=s.name(c),stop=v('stop'),target=v('target'),day=K.now().strftime('%Y%m%d')); now=(s.quotes([c]).get(c) or {}).get('now')
        if now and any(h['code']==c for h in (s.acc or {}).get('have',[])) and (L['stop'] and L['stop']>=now or L['target'] and L['target']<=now): return {'error':'선을 지금 가격 너머로 옮기면 바로 팔립니다. 팔려면 팔기 단추를 눌러 주세요.'}
        if L['stop'] or L['target']: g[c]=L
        else: g.pop(c,None)
        K.wr('guard.json',g)
        if not x.get('quiet'): auto.log('설정',f"{L['name']} 손절·익절선",f"손절 {L['stop'] or '없음'}, 익절 {L['target'] or '없음'}")
        return dict(ok=True,guard=g)
    def setwatch(s,x):
        w=s.watch(); c=str(x['code'])[:6]; w=[k for k in w if k!=c] if x.get('off') else [c]+[k for k in w if k!=c]; auto.set_({'watch':w}); return {'watch':w}
    def live(s,sel):
        s.seen=sel; cand=s.candidates(); C=s.codes(sel); Q=s.quotes(C); S=auto.settings()
        try: hg=s.hoga(sel) if sel else None
        except Exception: hg=None
        try: ix=s.index()
        except Exception: ix=[]
        return dict(now=K.now().isoformat(timespec='seconds'),open=opened(),q=Q,sel=sel,hoga=hg,index=ix,cand=cand,watch=s.watch(),key=broker.masked()['mock']['on'],acc=s.acc,orders=s.ord,guard=auto.guards(),sig=s.sig if s.cover else {},cover=s.cover,err=s.err,block=s.blocked(),stop=auto.STOP(),auto=S['on'],mstop=S['mstop'],mtarget=S['mtarget'])
    def run_min(s):
        last=''
        while True:
            n=K.now()
            if opened(n) and n.second>=3 and n.strftime('%H%M')!=last:
                last=n.strftime('%H%M')
                if last=='0900': s.sig={}
                try: s.sweep()
                except Exception as e: auto.log('오류','1분봉 확인',f'{type(e).__name__}: {e}')
            time.sleep(1)
    def run_acc(s):
        seen={}
        while True:
            try: s.account()
            except Exception as e:
                m=str(e) if isinstance(e,broker.KisError) else f'{type(e).__name__}: {e}'; s.err=broker.explain(m)['cause']
                if time.time()-seen.get(m,0)>600: seen[m]=time.time(); auto.log('오류','계좌 확인',m)
            s.poke.wait(4 if opened() else 60); s.poke.clear(); time.sleep(.3)
    def start(s): [threading.Thread(target=f,daemon=True).start() for f in (s.run_min,s.run_acc)]
