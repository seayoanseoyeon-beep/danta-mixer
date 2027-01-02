"""단타 작업실 실행. 이 PC 안에서만 열리는 화면을 띄운다.  python run.py"""
import http.server, json, urllib.parse, os, sys, threading, time, traceback, webbrowser
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import collect as K, store, quality, backtest as B, broker, auto, checks, trade, forward
PORT=int(os.environ.get('LAB_PORT','8765')); WEB=os.path.join(K.HERE,'web'); AUTO=auto.Auto(); DESK=trade.Desk(AUTO); CL=threading.Lock()
TYPE={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.png':'image/png','.woff2':'font/woff2'}
def state():
    return dict(live=True,now=K.now().isoformat(timespec='seconds'),keys=broker.masked(),conn=K.rd('conn.json',{}) or {},progress=K.PROG.view(),quality=K.rd('quality.json',None),history=(K.rd('history.json',[]) or [])[-14:],settings=auto.settings(),stop=auto.STOP(),beat=AUTO.beat,strategies=auto.strategies(),book=auto.book(),decisions=(K.rd('decisions.json',[]) or [])[-60:][::-1],logs=auto.logs(200),sectors=sorted((K.rd('groups.json',{}) or {}).get('industry',{})),board=checks.board(),base=B.BASE,effects=K.rd('effects.json',None),errs=[[k,c,f] for k,(c,f) in broker.ERR.items()])
def collect(x):
    if K.PROG.running: return {'error':'이미 수집하고 있습니다.'}
    s=''.join(c for c in str(x.get('start','')) if c.isdigit())[:8] or '20150101'; auto.log('수집','수집 시작'); threading.Thread(target=K.run,kwargs={'start':s,'log':auto.log},daemon=True).start(); time.sleep(.3); return K.PROG.view()
def stopfile(x):
    f=K.p('STOP')
    if x.get('on'): os.makedirs(K.DATA,exist_ok=True); open(f,'w').close()
    elif os.path.exists(f): os.remove(f)
    auto.log('설정','멈춤 단추 '+('누름' if x.get('on') else '풂')); return {'stop':auto.STOP()}
def setkeys(x):
    e='real' if x.get('env')=='real' else 'mock'; a=''.join(c for c in str(x.get('account','')) if c.isdigit())
    if len(a)!=10: return {'error':'계좌번호는 숫자 10자리입니다. 앞 8자리 뒤에 상품번호 2자리(보통 01)를 붙여 주세요.'}
    if len(str(x.get('appkey','')).strip())<20 or len(str(x.get('appsecret','')).strip())<40: return {'error':'앱키나 시크릿이 너무 짧습니다. 전체를 복사했는지 확인하세요.'}
    broker.save_keys(e,x['appkey'],x['appsecret'],a); auto.log('설정',broker.NAME[e]+' 키 등록'); return connect({'env':e})
def delkeys(x): e='real' if x.get('env')=='real' else 'mock'; k=broker.keys(); k.pop(e,None); K.wr('keys.json',k); broker.drop_token(e); broker._C.pop(e,None); c=K.rd('conn.json',{}) or {}; c.pop(e,None); K.wr('conn.json',c); auto.log('설정',broker.NAME[e]+' 키 지움'); return {'keys':broker.masked()}
def connect(x):
    e='real' if x.get('env')=='real' else 'mock'; r=broker.connect(e); auto.log('연결' if r['ok'] else '오류',broker.NAME[e]+' 연결',f"{r['ms']}ms" if r['ok'] else r['msg']); return r
def setting(x):
    o=auto.settings(); s=auto.set_(x)
    if o['on']!=s['on']: auto.log('설정','모의 자동매매 '+('켬' if s['on'] else '끔'))
    return s
def strat(x):
    S=K.rd('strategies.json',{}) or {}
    if x.get('del'): S.pop(x['del'],None)
    else: i='my'+str(int(time.time())); S[i]=dict(name=str(x.get('name') or '내 전략')[:30],desc='직접 만든 조건',P=B.params(x.get('P')),preset=False)
    K.wr('strategies.json',S); return auto.strategies()
def check(x): c=K.rd('checks.json',{}) or {}; c[str(x['id'])[:20]]=bool(x['v']); K.wr('checks.json',c); return {'ok':True}
def resolve(x): r=K.rd('resolved.json',[]) or []; r.append(str(x['id'])); K.wr('resolved.json',r[-2000:]); return {'ok':True}
def explain(x):
    out=[]
    for l in str(x.get('text','')).splitlines()[:3000]:
        e=broker.explain(l)
        if e['code'] and not any(o['code']==e['code'] for o in out): out.append({**e,'line':l.strip()[:160]})
    return out
def summary(x):
    """전략마다 대표 성적. 자료나 조건이 바뀐 것만 다시 계산한다."""
    c=K.rd('summary.json',{}) or {}; D=store.load()
    if D is None: return {}
    out={}; a=int(D['days'][-1])
    for k,v in auto.strategies().items():
        t=f"{a}{len(K.rd('disc.json',{}) or {})}{json.dumps(v['P'],sort_keys=True)}"
        r=c[k]['r'] if c.get(k,{}).get('t')==t else B.run(v['P'],True)
        out[k]={'t':t,'r':{q:r.get(q) for q in ('n','win','avg','payoff','mdd','total','permonth','hit','hitbase','front','back','error')}}
    K.wr('summary.json',out); return {k:v['r'] for k,v in out.items()}
POST={'order':DESK.order,'cancel':DESK.cancel,'guard':DESK.guard,'watch':DESK.setwatch,'summary':summary,'quality':lambda x:quality.check(),'collect':collect,'collect/stop':lambda x:(setattr(K.PROG,'stop',True),{'ok':True})[1],'backtest':B.run,'diagnose':B.diagnose,'compare':B.compare,'effects':lambda x:{'rows':B.effects()},'keys':setkeys,'keys/delete':delkeys,'connect':connect,'settings':setting,'stop':stopfile,'strategy':strat,'check':check,'resolve':resolve,'explain':explain,'gates':lambda x:auto.gates(),'checklist':lambda x:checks.checklist()}
HEAVY={'summary','quality','backtest','diagnose','compare','effects','checklist'}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def ok_host(s): return s.headers.get('Host','') in (f'127.0.0.1:{PORT}',f'localhost:{PORT}')
    def send(s,code,body,t='application/json; charset=utf-8'):
        b=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode(); s.send_response(code); s.send_header('Content-Type',t); s.send_header('Content-Length',str(len(b))); s.send_header('Cache-Control','no-store'); s.send_header('X-Content-Type-Options','nosniff'); s.send_header('X-Frame-Options','DENY'); s.end_headers(); s.wfile.write(b)
    def do_GET(s):
        if not s.ok_host(): return s.send(403,{'error':'이 PC에서만 열 수 있습니다.'})
        u,_,qs=s.path.partition('?'); a=dict(urllib.parse.parse_qsl(qs)); c=''.join(x for x in a.get('c','') if x.isalnum())[:6]
        try:
            if u=='/api/live': return s.send(200,DESK.live(c))
            if u=='/api/chart': return s.send(200,DESK.chart(c,a.get('tf') if a.get('tf') in ('1','5','15','d') else '1'))
            if u=='/api/names': return s.send(200,DESK.names())
            if u=='/api/forward': return s.send(200,forward.fetch())
        except BrokenPipeError: return
        except Exception as e: return s.send(502,{'error':'시세를 받지 못했습니다. 인터넷 연결을 확인해 주세요.','why':type(e).__name__})
        if u=='/api/state': return s.send(200,state())
        if u=='/api/progress': return s.send(200,K.PROG.view())
        f=os.path.basename(u) or 'trade.html'; q=os.path.join(WEB,f); e=os.path.splitext(f)[1]
        if e in TYPE and os.path.isfile(q): return s.send(200,open(q,'rb').read(),TYPE[e])
        s.send(404,{'error':'없는 주소입니다.'})
    def do_POST(s):
        # 다른 웹페이지가 몰래 명령을 보내지 못하게 막는다
        if not s.ok_host() or s.headers.get('X-Lab')!='1': return s.send(403,{'error':'허용되지 않은 요청입니다.'})
        n=s.path.split('?')[0].replace('/api/','',1); f=POST.get(n); L=int(s.headers.get('Content-Length') or 0)
        if not f or L>2_000_000: return s.send(404,{'error':'없는 기능입니다.'})
        try:
            x=json.loads(s.rfile.read(L) or b'{}')
            if n in HEAVY:
                with CL: r=f(x)
            else: r=f(x)
            s.send(200,r)
        except BrokenPipeError: pass
        except Exception as e: traceback.print_exc(); auto.log('오류',n,f'{type(e).__name__}: {e}'); s.send(500,{'error':f'{type(e).__name__}: {e}'})
def warm():
    """켜자마자 전략 성적을 미리 계산해 둔다."""
    try:
        with CL: summary({})
    except Exception as e: auto.log('오류','전략 성적',f'{type(e).__name__}: {e}')
def main():
    os.makedirs(K.DATA,exist_ok=True)
    try: srv=http.server.ThreadingHTTPServer(('127.0.0.1',PORT),H)
    except OSError: print('이미 켜져 있습니다. 열려 있는 화면을 쓰세요.'); webbrowser.open(f'http://127.0.0.1:{PORT}/'); return
    AUTO.start(); DESK.start(); threading.Thread(target=warm,daemon=True).start(); print(f'단타 작업실이 켜졌습니다. http://127.0.0.1:{PORT}/\n이 창을 닫으면 자동매매도 멈춥니다.')
    if '--no-open' not in sys.argv: webbrowser.open(f'http://127.0.0.1:{PORT}/')
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
if __name__=='__main__': main()
