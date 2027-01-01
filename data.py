"""시세 수집. 코스피 600 + 코스닥 900종목의 일봉을 받아 두고,
엔진이 날짜별로 그 시점 시총 상위 200/100을 다시 고른다(생존 편향 줄이기)."""
import re, json, time, sys, os, datetime as dt
from concurrent.futures import ThreadPoolExecutor
import requests, numpy as np
H={'User-Agent':'Mozilla/5.0'}
S=requests.Session(); S.headers.update(H)
def get(u,tries=4):
    for i in range(tries):
        try:
            r=S.get(u,timeout=20)
            if r.status_code==200: return r
        except requests.RequestException: pass
        time.sleep(1.5*(i+1))
    raise RuntimeError('수신 실패 '+u)
def universe():
    out=[]
    for mk,n in (('KOSPI',600),('KOSDAQ',900)):
        got=[];p=1
        while len(got)<n and p<=26:
            for s in get(f'https://m.stock.naver.com/api/stocks/marketValue/{mk}?page={p}&pageSize=100').json()['stocks']:
                c=s['itemCode']
                # ETF/ETN, 우선주(끝자리 0 아님), 스팩, 리츠 제외
                if s.get('stockEndType')!='stock' or not re.fullmatch(r'\d{5}0',c) or '스팩' in s['stockName'] or '리츠' in s['stockName']: continue
                if len(got)<n: got.append((c,s['stockName'],mk,float(s['marketValueRaw']),float(s['closePriceRaw'])))
            p+=1; time.sleep(.3)
        out+=got
    return out
ROW=re.compile(r'\["(\d{8})",\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*(\d+)')
def daily(sym,start,end):
    t=get(f'https://api.finance.naver.com/siseJson.naver?symbol={sym}&requestType=1&startTime={start}&endTime={end}&timeframe=day').text
    time.sleep(.1)
    return [(int(a),float(o),float(h),float(l),float(c),float(v)) for a,o,h,l,c,v in ROW.findall(t)]
def load(start='20150101',end=None,cache='px.npz'):
    end=end or dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime('%Y%m%d')
    U=universe()
    idx={k:daily(k,start,end) for k in ('KOSPI','KOSDAQ')}
    days=np.array([r[0] for r in idx['KOSPI']]); pos={d:i for i,d in enumerate(days)}
    A=np.full((5,len(days),len(U)),np.nan)
    with ThreadPoolExecutor(4) as ex:
        for j,rows in enumerate(ex.map(lambda u:daily(u[0],start,end),U)):
            for r in rows:
                i=pos.get(r[0])
                if i is not None: A[:,i,j]=r[1:]
    I=np.full((2,len(days)),np.nan)
    for k,m in enumerate(('KOSPI','KOSDAQ')):
        for r in idx[m]:
            if r[0] in pos: I[k,pos[r[0]]]=r[4]
    if (~np.isnan(A[3,-1])).sum()<1000: raise RuntimeError('시세가 덜 받아졌습니다')
    np.savez_compressed(cache,A=A,I=I,days=days,codes=[u[0] for u in U],names=[u[1] for u in U],mk=[u[2] for u in U],shares=[u[3]/u[4] for u in U])
    return cache
if __name__=='__main__':
    t=time.time(); load(); z=np.load('px.npz'); print(z['A'].shape,z['days'][0],z['days'][-1],round(time.time()-t),'초')
    print((~np.isnan(z['A'][3])).sum(1)[[0,500,1000,1500,2000,-1]], list(z['names'][:8]))
