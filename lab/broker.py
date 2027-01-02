"""한국투자증권 연결. 모의투자와 실전 계좌를 완전히 나눈다.
실전 계좌는 잔고 조회만 된다. 주문 함수는 모의투자가 아니면 무조건 멈춘다(LOCK)."""
import datetime as dt, json, math, os, threading, time, requests
import collect as K
URL={'mock':os.environ.get('LAB_TEST_KIS') or 'https://openapivts.koreainvestment.com:29443','real':'https://openapi.koreainvestment.com:9443'}
GAP={'mock':1.1,'real':.25}; BAL={'mock':'VTTC8434R','real':'TTTC8434R'}; NAME={'mock':'모의투자','real':'실전'}
LOCK='실전 주문은 이 앱에서 잠겨 있습니다.'
ERR={ # 코드나 낱말 : (원인, 해결)
 'EGW00201':('짧은 시간에 너무 많이 물어봤습니다.','앱이 간격을 두고 다시 시도합니다. 같은 키를 쓰는 다른 프로그램이 켜져 있으면 끄세요.'),
 'EGW00121':('접속 토큰이 올바르지 않습니다.','연결 확인을 다시 누르면 토큰을 새로 받습니다.'),
 'EGW00123':('접속 토큰이 만료됐습니다. 토큰은 하루 동안만 쓸 수 있습니다.','앱이 새로 받습니다. 계속 나오면 PC 시계가 맞는지 확인하세요.'),
 'EGW00133':('토큰을 너무 자주 새로 받으려 했습니다.','1분 뒤 다시 누르세요.'),
 'AppKey':('앱키가 맞지 않습니다.','모의투자용 앱키인지 확인하고 다시 넣으세요. 모의와 실전은 키가 다릅니다.'),
 'AppSecret':('앱 시크릿이 맞지 않습니다.','시크릿 전체를 빠짐없이 복사했는지 확인하고 다시 넣으세요.'),
 'LOCK':('실전 계좌로 주문하려 했습니다.','이 앱은 실전 주문을 막아 두었습니다. 안전 점검 화면을 확인하세요.'),
 'HTTP403':('증권사가 접속을 거절했습니다. 키가 틀렸거나 모의용과 실전용 키가 바뀐 경우가 많습니다.','KIS Developers에서 그 계좌용 앱키인지 확인하고 다시 넣으세요.'),
 'HTTP500':('증권사 서버가 요청을 처리하지 못했습니다.','잠시 뒤 다시 시도하세요. 점검 시간일 수 있습니다.'),
 'Timeout':('증권사 서버가 제때 답하지 않았습니다.','인터넷 연결을 확인하고 잠시 뒤 다시 시도하세요.'),
 'ConnectionError':('인터넷이나 증권사 서버에 닿지 못했습니다.','인터넷 연결, 백신이나 방화벽이 막는지 확인하세요.'),
 'NoKey':('앱키가 등록되지 않았습니다.','안전 점검 화면의 계좌 연결에서 모의투자 키를 넣으세요.'),
 '장종료':('장이 끝났거나 열리지 않은 시간에 주문했습니다.','평일 09:00부터 15:30 사이에 다시 시도하세요.'),
 '장운영일자':('장이 열리지 않는 날에 주문했습니다.','다음 거래일까지 기다리세요.'),
 '주문가능금액':('계좌에 살 돈이 부족합니다.','종목당 금액이나 동시에 살 종목 수를 줄이세요.'),
 '잔고':('팔려는 수량보다 보유 수량이 적습니다.','다른 곳에서 이미 팔았는지 확인하세요. 앱은 다음 확인 때 보유 목록을 맞춥니다.'),
 '호가단위':('가격이 호가 단위에 맞지 않습니다.','시장가로 주문하거나 호가 단위에 맞춰 주세요.'),
 '계좌':('계좌번호가 키와 맞지 않습니다.','앞 8자리와 뒤 2자리를 확인하세요. 모의투자 계좌번호는 실전과 다릅니다.'),
 '받지 못함':('시세 사이트에서 자료를 받지 못했습니다.','인터넷을 확인하고 자료 화면에서 다시 수집하세요. 이미 받은 자료는 남아 있습니다.'),
 'MemoryError':('PC 메모리가 부족합니다.','다른 프로그램을 끄거나 분석 기간을 줄이세요.')}
def explain(msg):
    for k,(c,s) in ERR.items():
        if k in str(msg): return {'code':k,'cause':c,'fix':s}
    return {'code':'','cause':'아직 정리되지 않은 오류입니다.','fix':'오류 글자를 그대로 복사해 두세요. 비밀 키나 계좌번호는 지우고 물어보면 됩니다.'}
class KisError(Exception): pass
def keys(): return K.rd('keys.json',{}) or {}
def save_keys(env,appkey,secret,account):
    k=keys(); k[env]={'appkey':appkey.strip(),'appsecret':secret.strip(),'account':''.join(c for c in account if c.isdigit())}; K.wr('keys.json',k)
    try: os.chmod(K.p('keys.json'),0o600)
    except OSError: pass
    drop_token(env); _C.pop(env,None)
def drop_token(env):
    try: os.remove(K.p(f'token_{env}.json'))
    except FileNotFoundError: pass
def masked():
    k=keys(); return {e:({'on':True,'key':'····'+k[e]['appkey'][-4:],'account':'····'+k[e]['account'][-4:]} if k.get(e,{}).get('appkey') else {'on':False}) for e in ('mock','real')}
def tick(x,up=False):
    for lim,t in ((2000,1),(5000,5),(20000,10),(50000,50),(200000,100),(500000,500),(9e18,1000)):
        if x<lim: return int((math.ceil(x/t-1e-9) if up else math.floor(x/t+1e-9))*t)
class KIS:
    def __init__(s,env):
        s.env=env; s.k=keys().get(env) or {}; s.last=0; s.lk=threading.RLock(); s.tok=None
        if not s.k.get('appkey'): raise KisError('NoKey 앱키 없음')
        if len(s.k['account'])!=10: raise KisError('계좌번호는 숫자 10자리여야 합니다')
    def token(s):
        t=K.rd(f'token_{s.env}.json',{}) or {}
        if t.get('until','')>K.now().isoformat(): s.tok=t['token']; return
        try: r=requests.post(URL[s.env]+'/oauth2/tokenP',json={'grant_type':'client_credentials','appkey':s.k['appkey'],'appsecret':s.k['appsecret']},timeout=10)
        except requests.RequestException as e: raise KisError(type(e).__name__)
        try: j=r.json()
        except ValueError: j={}
        if not j.get('access_token'): raise KisError(f"{j.get('error_code') or 'HTTP'+str(r.status_code)} {j.get('error_description','토큰을 받지 못함')}")
        s.tok=j['access_token']; K.wr(f'token_{s.env}.json',{'token':s.tok,'until':(K.now()+dt.timedelta(hours=22)).isoformat()})
        try: os.chmod(K.p(f'token_{s.env}.json'),0o600)
        except OSError: pass
    def call(s,m,path,tr,again=2,**kw):
        with s.lk:
            if not s.tok: s.token()
            time.sleep(max(0,GAP[s.env]-(time.time()-s.last))); s.last=time.time(); h={'authorization':'Bearer '+s.tok,'appkey':s.k['appkey'],'appsecret':s.k['appsecret'],'tr_id':tr,'custtype':'P','content-type':'application/json; charset=utf-8',**kw.pop('extra',{})}
            try: r=requests.request(m,URL[s.env]+path,timeout=10,headers=h,**kw)
            except requests.RequestException as e: raise KisError(type(e).__name__)
            try: j=r.json()
            except ValueError: raise KisError(f'HTTP{r.status_code}')
            c=j.get('msg_cd','')
            if c in ('EGW00121','EGW00123') and again: drop_token(s.env); s.tok=None; return s.call(m,path,tr,again-1,**kw)
            # 주문은 중복될 수 있어 다시 보내지 않는다
            if c=='EGW00201' and again and m=='GET': time.sleep(1.5); return s.call(m,path,tr,again-1,**kw)
            if j.get('rt_cd')!='0': raise KisError(f"{c or 'HTTP'+str(r.status_code)} {j.get('msg1','').strip()}")
            return j
    def price(s,code):
        o=s.call('GET','/uapi/domestic-stock/v1/quotations/inquire-price','FHKST01010100',params={'FID_COND_MRKT_DIV_CODE':'J','FID_INPUT_ISCD':code})['output']; return {'now':float(o['stck_prpr']),'open':float(o['stck_oprc'])}
    def balance(s):
        j=s.call('GET','/uapi/domestic-stock/v1/trading/inquire-balance',BAL[s.env],params={'CANO':s.k['account'][:8],'ACNT_PRDT_CD':s.k['account'][8:],'AFHR_FLPR_YN':'N','OFL_YN':'','INQR_DVSN':'02','UNPR_DVSN':'01','FUND_STTL_ICLD_YN':'N','FNCG_AMT_AUTO_RDPT_YN':'N','PRCS_DVSN':'00','CTX_AREA_FK100':'','CTX_AREA_NK100':''}); o=j['output2'][0]
        f=lambda n:float(o.get(n) or 0)   # 예수금은 이틀 뒤 정산될 금액을 쓴다. 오늘 산 만큼이 빠져 있다
        return {'total':float(o['tot_evlu_amt']),'cash':f('prvs_rcdl_excc_amt') if o.get('prvs_rcdl_excc_amt') not in (None,'') else float(o['dnca_tot_amt']),'prev':f('bfdy_tot_asst_evlu_amt'),'have':[dict(code=x['pdno'],name=x.get('prdt_name',''),qty=int(x['hldg_qty']),price=float(x['pchs_avg_pric'])) for x in j['output1'] if int(x['hldg_qty'])]}
    def lock(s):
        if s.env!='mock' or 'openapi.koreainvestment.com' in URL[s.env]: raise KisError('LOCK '+LOCK)
    def post(s,path,tr,body):
        s.lock(); b=json.dumps({'CANO':s.k['account'][:8],'ACNT_PRDT_CD':s.k['account'][8:],**body}); ex={}
        try: ex={'hashkey':requests.post(URL[s.env]+'/uapi/hashkey',data=b,timeout=10,headers={'content-type':'application/json; charset=utf-8','appkey':s.k['appkey'],'appsecret':s.k['appsecret']}).json()['HASH']}
        except Exception: pass
        return s.call('POST',path,tr,data=b,extra=ex)['output']
    def order(s,side,code,qty,price=None):
        """price가 없으면 시장가, 있으면 지정가. 모의투자에서만 된다."""
        return s.post('/uapi/domestic-stock/v1/trading/order-cash',{'buy':'VTTC0012U','sell':'VTTC0011U'}[side],{'PDNO':code,'ORD_DVSN':'00' if price else '01','ORD_QTY':str(int(qty)),'ORD_UNPR':str(int(price or 0)),'EXCG_ID_DVSN_CD':'KRX'}).get('ODNO')
    def cancel(s,no,org):
        return s.post('/uapi/domestic-stock/v1/trading/order-rvsecncl','VTTC0013U',{'KRX_FWDG_ORD_ORGNO':org,'ORGN_ODNO':no,'ORD_DVSN':'00','RVSE_CNCL_DVSN_CD':'02','ORD_QTY':'0','ORD_UNPR':'0','QTY_ALL_ORD_YN':'Y','EXCG_ID_DVSN_CD':'KRX'}).get('ODNO')
    def orders(s,done=False,code=''):
        """오늘 주문. done이면 체결된 것, 아니면 아직 기다리는 것"""
        d=K.now().strftime('%Y%m%d'); j=s.call('GET','/uapi/domestic-stock/v1/trading/inquire-daily-ccld',{'mock':'VTTC0081R','real':'TTTC0081R'}[s.env],params={'CANO':s.k['account'][:8],'ACNT_PRDT_CD':s.k['account'][8:],'INQR_STRT_DT':d,'INQR_END_DT':d,'SLL_BUY_DVSN_CD':'00','PDNO':code,'CCLD_DVSN':'01' if done else '02','INQR_DVSN':'00','INQR_DVSN_3':'00','ORD_GNO_BRNO':'','ODNO':'','INQR_DVSN_1':'','CTX_AREA_FK100':'','CTX_AREA_NK100':'','EXCG_ID_DVSN_CD':'KRX'}); f=lambda x,n:float(x.get(n) or 0)
        L=[dict(no=x['odno'],org=x.get('ord_gno_brno',''),code=x['pdno'],name=x.get('prdt_name',''),side='sell' if x['sll_buy_dvsn_cd']=='01' else 'buy',qty=int(f(x,'ord_qty')),price=f(x,'ord_unpr'),left=int(f(x,'rmn_qty')),filled=int(f(x,'tot_ccld_qty')),avg=f(x,'avg_prvs'),at=x.get('ord_tmd','')) for x in j.get('output1',[]) if x.get('cncl_yn')!='Y']
        return L if done else [x for x in L if x['left']>0]
_C={}
def client(env):
    if env not in _C: _C[env]=KIS(env)
    return _C[env]
def connect(env):
    """연결 확인. 결과는 화면의 불빛에 쓴다."""
    t=time.time(); r={'at':K.now().isoformat(timespec='seconds'),'env':env}
    try: _C.pop(env,None); b=client(env).balance(); r.update(ok=True,total=b['total'],cash=b['cash'],have=b['have'],ms=round((time.time()-t)*1000))
    except Exception as e: r.update(ok=False,msg=str(e)[:200],**explain(str(e)))
    c=K.rd('conn.json',{}) or {}; c[env]=r; K.wr('conn.json',c); return r
