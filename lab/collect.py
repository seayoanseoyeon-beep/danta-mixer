"""자료 수집: 일봉 · 1분봉 · 외국인/기관 수급 · 공시 · 뉴스 · 업종/테마. 받은 것은 data 폴더에만 저장한다."""
import json, os, re, time, threading, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import numpy as np, requests
HERE=os.path.dirname(os.path.abspath(__file__)); DATA=os.environ.get('LAB_DATA') or os.path.join(HERE,'data'); BARS=os.path.join(DATA,'bars')
KST=dt.timezone(dt.timedelta(hours=9)); now=lambda:dt.datetime.now(KST)
M='https://m.stock.naver.com/api'; loc=threading.local()
p=lambda n:os.path.join(DATA,n)
def rd(n,d=None):
    try:
        with open(p(n),encoding='utf-8') as f: return json.load(f)
    except (FileNotFoundError,ValueError): return d
def wr(n,o):
    os.makedirs(DATA,exist_ok=True); t=p(n)+f'.{threading.get_ident()}.tmp'
    with open(t,'w',encoding='utf-8') as f: json.dump(o,f,ensure_ascii=False)
    os.replace(t,p(n))
def savez(path,**k):
    os.makedirs(os.path.dirname(path),exist_ok=True); t=path+'.tmp.npz'; np.savez_compressed(t,**k); os.replace(t,path)
class Stop(Exception): pass
class Progress:
    """수집 진행률. 화면이 1초마다 읽어 간다."""
    def __init__(s): s.steps=[]; s.running=False; s.stop=False; s.started=s.ended=None; s.error=None
    def begin(s,names): s.steps=[{'name':n,'done':0,'total':0,'fail':0,'state':'대기'} for n in names]; s.running=True; s.stop=False; s.error=None; s.started=now().isoformat(timespec='seconds'); s.ended=None
    def step(s,i,total): s.i=i; s.steps[i].update(total=total,state='진행'); return s
    def tick(s,ok=True):
        if s.stop: raise Stop()
        x=s.steps[s.i]; x['done']+=1; x['fail']+=not ok
    def done(s,note=''): x=s.steps[s.i]; x.update(state='완료' if x['fail']<=max(2,x['total']*.03) else '일부 실패',note=note,done=x['total'])
    def view(s): return {'running':s.running,'steps':s.steps,'started':s.started,'ended':s.ended,'error':s.error}
PROG=Progress()
def get(u,tries=4):
    if not hasattr(loc,'s'): loc.s=requests.Session(); loc.s.headers.update({'User-Agent':'Mozilla/5.0'})
    err=''
    for i in range(tries):
        if PROG.stop: raise Stop()
        try:
            r=loc.s.get(u,timeout=20)
            if r.status_code==200: time.sleep(.06); return r
            err=f'응답 {r.status_code}'
        except requests.RequestException as e: err=type(e).__name__
        time.sleep(1.2*(i+1))
    raise RuntimeError(f'받지 못함: {err}')
def many(i,items,fn,workers=4):
    """items를 나눠 받으며 진행률을 올린다. 실패한 것은 빈 값으로 두고 센다."""
    PROG.step(i,len(items)); out=[None]*len(items)
    def one(k):
        try: out[k]=fn(items[k]); PROG.tick()
        except Stop: raise
        except Exception: PROG.tick(False)
    with ThreadPoolExecutor(workers) as ex: list(ex.map(one,range(len(items))))
    PROG.done(); return out
num=lambda s:float(str(s or 0).replace(',','').replace('+','').replace('%','') or 0)
# ---------- 종목 ----------
def universe(size=(600,900)):
    out=[]
    for mk,n in zip(('KOSPI','KOSDAQ'),size):
        got=0
        for pg in range(1,30):
            js=get(f'{M}/stocks/marketValue/{mk}?page={pg}&pageSize=100').json()['stocks']
            if not js or got>=n: break
            for s in js:
                c=s['itemCode']
                if got>=n or s.get('stockEndType')!='stock' or not re.fullmatch(r'\d{5}0',c) or '스팩' in s['stockName'] or '리츠' in s['stockName']: continue
                out.append((c,s['stockName'],mk,float(s['marketValueRaw'])/float(s['closePriceRaw']))); got+=1
    return out
# ---------- 일봉 ----------
ROW=re.compile(r'\["(\d{8})",\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*(\d+)')
def raw_daily(sym,a,b): return [(int(d),float(o),float(h),float(l),float(c),float(v)) for d,o,h,l,c,v in ROW.findall(get(f'https://api.finance.naver.com/siseJson.naver?symbol={sym}&requestType=1&startTime={a}&endTime={b}&timeframe=day').text)]
def daily(i,U,start,notes):
    """처음에는 전체, 다음부터는 최근 40일만 받아 이어 붙인다. 겹치는 날 값이 다르면(액면분할 등) 그 종목만 전체를 다시 받는다."""
    end=now().strftime('%Y%m%d'); old=None
    if os.path.exists(p('daily.npz')):
        z=np.load(p('daily.npz')); old={k:z[k] for k in z.files}
        if int(old['days'][0])>int(start)+10: old=None
    since=(now()-dt.timedelta(days=40)).strftime('%Y%m%d') if old is not None else start
    idx={k:raw_daily(k,start,end) for k in ('KOSPI','KOSDAQ')}; days=np.array(sorted({r[0] for r in idx['KOSPI']})); pos={int(d):k for k,d in enumerate(days)}
    J={c:j for j,c in enumerate(old['codes'])} if old is not None else {}; opos=[pos.get(int(d),-1) for d in old['days']] if old is not None else []
    A=np.full((5,len(days),len(U)),np.nan,np.float32); dup=notes.setdefault('dup',{}); redo=notes.setdefault('adj',[]); extra=notes.setdefault('extra',{})
    def one(k):
        c=U[k][0]; full=c not in J
        if not full:
            col=old['A'][:,:,J[c]]; ok=[q for q,z in enumerate(opos) if z>=0]; A[:,[opos[q] for q in ok],k]=col[:,ok]
        rows=raw_daily(c,start if full else since,end)
        if not full:
            for r in rows[:-1]:
                v=A[3,pos[r[0]],k] if r[0] in pos else np.nan
                if v>0 and abs(r[4]/v-1)>.002: redo.append(c); rows=raw_daily(c,start,end); A[:,:,k]=np.nan; break
        seen=set(); n=0
        for r in rows:
            if r[0] in seen: n+=1
            seen.add(r[0])
            if r[0] in pos: A[:,pos[r[0]],k]=r[1:]
            else: extra[c]=extra.get(c,0)+1
        if n: dup[c]=n
    many(i,list(range(len(U))),one)
    got=int((~np.isnan(A[3,-1])).sum())
    if got<len(U)*.7: raise RuntimeError(f'일봉이 {got}종목만 받아졌습니다. 저장하지 않고 멈춥니다.')
    I=np.full((2,len(days)),np.nan)
    for k,m in enumerate(('KOSPI','KOSDAQ')):
        for r in idx[m]:
            if r[0] in pos: I[k,pos[r[0]]]=r[4]
    savez(p('daily.npz'),A=A,I=I,days=days,codes=np.array([u[0] for u in U]),names=np.array([u[1] for u in U]),mk=np.array([u[2] for u in U]),shares=np.array([u[3] for u in U])); return days
# ---------- 1분봉 ----------
MINS=[f'{9+k//60:02d}{k%60:02d}' for k in range(391)]; MI={m:k for k,m in enumerate(MINS)}
def minutes(i,codes,notes):
    """날짜별 파일로 쌓는다. 공개 시세는 최근 7거래일만 주므로 매일 모아야 길어진다."""
    last=sorted(f[:8] for f in os.listdir(BARS) if f.endswith('.npz')) if os.path.isdir(BARS) else []; a=last[-2] if len(last)>1 else '20200101'
    got={}; lk=threading.Lock(); mdup=notes.setdefault('mdup',{})
    def one(k):
        js=get(f'https://api.stock.naver.com/chart/domestic/item/{codes[k]}/minute?startDateTime={a}0900&endDateTime={now():%Y%m%d}1530').json(); seen=set()
        with lk:
            for b in js:
                t=b['localDateTime']; m=MI.get(t[8:12])
                if m is None: continue
                if t in seen: mdup[codes[k]]=mdup.get(codes[k],0)+1
                seen.add(t); X=got.setdefault(t[:8],np.full((5,391,len(codes)),np.nan,np.float32)); X[:,m,k]=(b['openPrice'],b['highPrice'],b['lowPrice'],b['currentPrice'],b['accumulatedTradingVolume'])
    many(i,list(range(len(codes))),one); today=now().strftime('%Y%m%d'); done=now().strftime('%H%M')>'1540'
    for d,X in got.items():
        if d<today or done: savez(os.path.join(BARS,d+'.npz'),X=X,codes=np.array(codes))
# ---------- 수급 ----------
def flows(i,codes,start,notes):
    old=rd('flow.json',{}); stop=int(start); short=notes.setdefault('flow_short',[])
    def one(c):
        have={int(k):v for k,v in old.get(c,{}).items()}; newest=max(have,default=0); first=min(have,default=99999999); q=''
        for _ in range(60):
            js=get(f'{M}/stock/{c}/trend?pageSize=60{q}').json()
            if not js: break
            for r in js: have[int(r['bizdate'])]=[num(r['foreignerPureBuyQuant']),num(r['organPureBuyQuant'])]
            lo=int(js[-1]['bizdate'])
            if lo<=stop or len(js)<60: break
            if lo<=newest and first<=stop+10: break
            q='&bizdate='+(dt.datetime.strptime(str(lo),'%Y%m%d')-dt.timedelta(1)).strftime('%Y%m%d')
        if not have: short.append(c)
        return {str(k):v for k,v in sorted(have.items()) if k>=stop}
    r=many(i,codes,one); wr('flow.json',{c:(x if x is not None else old.get(c,{})) for c,x in zip(codes,r)})
# ---------- 공시 · 뉴스 ----------
KIND=[('유상증자','유상증자',-1),('전환사채·신주인수권','전환사채|신주인수권부사채|교환사채',-1),('감자','감자결정|자본감소',-1),('불성실·횡령·거래정지','불성실공시|횡령|배임|거래정지|상장폐지|관리종목|회생절차',-1),('소송','소송',-1),('공급계약','공급계약',1),('무상증자','무상증자',1),('자기주식 취득','자기주식취득|자기주식 취득|자사주.*취득',1),('자기주식 처분','자기주식처분|자기주식 처분',-1),('실적 발표','잠정\\)?실적|영업\\(잠정|매출액또는손익|손익구조',0),('배당','배당',1),('투자·취득','타법인.*취득|시설투자|신규시설',0),('대주주 변동','최대주주|대량보유',0),('조회공시','조회공시|풍문',0)]
KRX=[(n,re.compile(x),s) for n,x,s in KIND]
def kind(t):
    for n,x,_ in KRX:
        if x.search(t): return n
    return '기타'
def discs(i,codes,start):
    old=rd('disc.json',{}); lim=f'{start[:4]}-{start[4:6]}-{start[6:]}'
    def one(c):
        h={x[0]:x for x in old.get(c,[])}; n0=len(h)
        for pg in range(1,25):
            js=get(f'{M}/stock/{c}/disclosure?page={pg}&pageSize=100').json(); new=0
            for r in js:
                if r['disclosureId'] not in h: new+=1; h[r['disclosureId']]=[r['disclosureId'],r['datetime'][:16],kind(r['title']),r['title'][:80]]
            if len(js)<100 or js[-1]['datetime'][:10]<lim or (n0 and not new): break
        return sorted((x for x in h.values() if x[1]>=lim),key=lambda x:x[1])
    r=many(i,codes,one); wr('disc.json',{c:(x if x is not None else old.get(c,[])) for c,x in zip(codes,r)})
GOOD=re.compile('수주|공급계약|흑자|최대 실적|사상 최대|호실적|신고가|상향|승인|성공|급등|강세'); BADW=re.compile('적자|하향|급락|약세|소송|횡령|리콜|중단|부진|쇼크|우려|하락')
def news(i,codes):
    """기사 본문은 저장하지 않고 날짜별 건수와 제목의 긍정·부정 단어 수만 센다."""
    old=rd('news.json',{})
    def one(c):
        h=old.get(c,{}); ids=set(h.get('ids',[])); day=h.get('day',{}); keep=[]
        for pg in (1,2,3):
            js=get(f'{M}/news/stock/{c}?pageSize=20&page={pg}').json(); new=0
            for g in js:
                for a in g['items'][:1]:
                    keep.append(a['id'])
                    if a['id'] in ids: continue
                    ids.add(a['id']); new+=1; t=a['title']; d=day.setdefault(a['datetime'][:8],[0,0,0]); d[0]+=1; d[1]+=bool(GOOD.search(t)); d[2]+=bool(BADW.search(t))
            if len(js)<20 or not new: break
        return {'ids':list(dict.fromkeys(keep+h.get('ids',[])))[:150],'day':day}
    r=many(i,codes,one); wr('news.json',{c:(x if x is not None else old.get(c,{})) for c,x in zip(codes,r)})
# ---------- 업종 · 테마 ----------
def groups(i,codes):
    L=[]
    for t in ('industry','theme'):
        pg=1
        while True:
            j=get(f'{M}/stocks/{t}?page={pg}&pageSize=100').json(); L+=[(t,g['no'],g['name']) for g in j['groups']]
            if pg*100>=j['totalCount'] or not j['groups']: break
            pg+=1
    want=set(codes)
    def one(g):
        out=[];pg=1
        while True:
            js=get(f'{M}/stocks/{g[0]}/{g[1]}?page={pg}&pageSize=100').json()['stocks']; out+=[s['itemCode'] for s in js]
            if len(js)<100 or pg>6: return out
            pg+=1
    r=many(i,L,one); G={'industry':{},'theme':{}}
    for (t,_,n),m in zip(L,r):
        m=[c for c in (m or []) if c in want]
        if len(m)>=(2 if t=='theme' else 1): G[t][n]=m
    wr('groups.json',G)
STEPS=['종목 목록','일봉','외국인·기관 수급','공시','뉴스','업종·테마','1분봉','품질 검증']
def run(start='20150101',flow_start=None,log=lambda *a:None):
    """전체 수집. 중간에 멈춰도 이미 저장된 파일은 그대로 쓴다."""
    notes={}; PROG.begin(STEPS); t=time.time()
    try:
        PROG.step(0,1); U=universe(); PROG.tick(); PROG.done(f'{len(U)}종목')
        daily(1,U,start,notes); import store; store.clear(); D=store.load(); codes=[str(c) for c in D['codes'][D['mem'][-1]]]
        fs=flow_start or (now()-dt.timedelta(days=365*3+10)).strftime('%Y%m%d')
        flows(2,codes,fs,notes); discs(3,codes,max(start,'20160101')); news(4,codes); groups(5,codes); minutes(6,codes,notes)
        PROG.step(7,1); notes['fail']={s['name']:s['fail'] for s in PROG.steps if s['fail']}; wr('notes.json',notes); store.clear(); import quality; q=quality.check(); PROG.tick(); PROG.done(f"점수 {q['score']}")
        h=rd('history.json',[]); h.append({'at':now().isoformat(timespec='minutes'),'secs':round(time.time()-t),'score':q['score'],'fail':sum(s['fail'] for s in PROG.steps),'steps':[dict(s) for s in PROG.steps]}); wr('history.json',h[-60:]); log('수집','완료',f"{round(time.time()-t)}초, 품질 점수 {q['score']}")
    except Stop: PROG.error='사용자가 멈췄습니다.'; log('수집','중단',PROG.error)
    except Exception as e:
        PROG.error=f'{type(e).__name__}: {e}'; log('오류','수집',PROG.error)
        if PROG.steps: PROG.steps[getattr(PROG,'i',0)]['state']='실패'
    finally: PROG.running=False; PROG.ended=now().isoformat(timespec='seconds')
    return PROG.error is None
if __name__=='__main__':
    th=threading.Thread(target=run,daemon=True); th.start(); last=''
    while th.is_alive():
        time.sleep(5); s=' | '.join(f"{x['name']} {x['done']}/{x['total']}" for x in PROG.steps if x['state']=='진행')
        if s!=last: print(s,flush=True); last=s
    print(PROG.error or '완료',[(x['name'],x['state'],x['fail']) for x in PROG.steps]); raise SystemExit(1 if PROG.error else 0)
