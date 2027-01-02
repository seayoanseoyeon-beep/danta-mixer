"""실전매매 전 안전 점검표와 개발 현황"""
import collect as K, broker, auto, store, backtest as B
MANUAL=[('stoptest','멈춤 단추를 눌러 매수가 멈추는 것을 직접 확인했다'),('money','잃어도 생활에 지장 없는 돈으로만 한다'),('credit','미수와 신용을 쓰지 않는다'),('tax','매도할 때마다 세금과 수수료가 나가는 것을 안다'),('log','모의투자 매매 기록을 하나하나 읽어 봤다')]
def checklist(res=None):
    s=auto.settings(); st=auto.strategies().get(s['strategy']) or auto.strategies()['breakflow']; c=(K.rd('conn.json',{}) or {}).get('mock') or {}; q=K.rd('quality.json',{}) or {}; b=auto.book(); man=K.rd('checks.json',{}) or {}; L=[]
    a=lambda i,t,ok,why:L.append(dict(id=i,t=t,ok=bool(ok),why=why,auto=True))
    a('conn','모의투자 계좌가 연결된다',c.get('ok'),'연결됨' if c.get('ok') else c.get('cause','아직 확인하지 않음'))
    a('fresh','시세 자료가 최신이다',q.get('asof') and q.get('late',99)<=5,f"마지막 자료 {q.get('asof','없음')}"); a('quality','자료 품질에 문제 항목이 없다',q.get('items') and not any(x['s']=='문제' for x in q['items']),f"품질 점수 {q.get('score',0)}")
    r=res if res is not None else (B.run(st['P'],True) if store.load() is not None else {}); f=lambda v:'–' if v is None else f'{v*100:+.2f}%'
    if 'n' in r:
        a('n100',f"고른 전략의 과거 거래가 100번을 넘는다",r['n']>=100,f"{st['name']} {r['n']}번"); a('both','앞 기간과 뒤 기간 모두 흑자다',(r['front']['avg'] or 0)>0 and (r['back']['avg'] or 0)>0,f"앞 {f(r['front']['avg'])}, 뒤 {f(r['back']['avg'])}")
        a('mdd','과거 최대낙폭이 20%보다 얕다',r['mdd']>-.2,f"{r['mdd']*100:.0f}%"); a('hit','예측 적중률이 아무 때나 샀을 때보다 높다',(r['hit'] or 0)>(r['hitbase'] or 1),f"{(r['hit'] or 0)*100:.1f}% 대 {(r['hitbase'] or 0)*100:.1f}%")
    d=b['done']; net=[x['net'] for x in d]; a('mockn','모의투자로 20거래일, 30번 넘게 매매했다',len(b['days'])>=20 and len(d)>=30,f"{len(b['days'])}거래일, {len(d)}번"); a('mockp','모의투자 결과가 흑자다',len(d)>=30 and sum(net)>0,f"평균 {sum(net)/len(net)*100:+.2f}%" if d else '기록 없음')
    a('err','해결하지 않은 오류가 없다',not any(x.get('open') for x in auto.logs() if x['kind']=='오류'),f"{sum(bool(x.get('open')) for x in auto.logs() if x['kind']=='오류')}건 남음"); a('loss','하루 손실 한도가 3% 이하다',s['loss']<=3,f"{s['loss']:g}%")
    for i,t in MANUAL: L.append(dict(id=i,t=t,ok=bool(man.get(i)),why='직접 확인',auto=False))
    return L
def board():
    bd=len(store.bar_days()); c=(K.rd('conn.json',{}) or {}); nw=K.rd('news.json',{}) or {}
    return {'완료':[('일봉 자동 수집','2015년부터, 새벽마다 최근 값만 이어받기'),('외국인·기관 수급 수집','최근 3년'),('공시 수집','2016년부터, 제목으로 14가지 분류'),('업종·테마 분류와 강도','20일 수익률 순위'),('품질 검증','중복·결측·이상치·반올림 오차'),('백테스트','기간·종목군·조건 수정, 비용 포함'),('5·10·30일선, 최대거래량선, 저항선 돌파',''),('관망 진단','조건별 통과 수, 하나씩 뺐을 때, 주문 길목'),('완화·강화 비교','일곱 단계와 조건별 제거'),('실전·모의 계좌 구분','키, 토큰, 기록을 따로 보관'),('매매 로그, 오류 원인과 해결 방법',''),('안전 점검표',''),('매매 화면','차트와 호가가 같은 가격 눈금, 호가 눌러 모의 주문과 취소, 손절선 끌기'),('1분봉 전 종목 확인','장중 1분마다 최대 40종목'),('조건 시험 장부','코스피와 300종목 평균을 매일 견줌'),('연패와 급변 방지','3번 연달아 잃거나 0.35% 넘게 움직이면 사지 않음')],
     '확인 필요':[('증권사 연결',"모의투자 계좌로 연결됨" if (c.get('mock') or {}).get('ok') else '가짜 증권사 서버로만 시험했습니다. 실제 모의투자 키로 연결 확인이 필요합니다.'),('모의투자 주문과 취소','가짜 증권사로만 시험했습니다. 실제 장에서 첫 주문과 체결을 지켜봐야 합니다.'),('호가와 체결 속도','공개 시세를 1.5초마다 받습니다. 장중에 얼마나 늦는지 증권사 화면과 비교해야 합니다.'),('1·5·15분봉 분석',f'{bd}거래일치뿐입니다. 120거래일은 쌓여야 믿을 만합니다.'),('뉴스 영향',f'최근 며칠치 {len(nw)}종목뿐이라 결론을 내리기 이릅니다. 제목의 낱말만 셉니다.'),('코스피200·코스닥100 명단','거래소 공식 명단이 아니라 시가총액 상위입니다.'),('업종·테마','지금의 분류를 과거에도 적용해 결과가 좋게 나올 수 있습니다.'),('사라진 회사','상장폐지된 종목이 빠져 과거 성적이 좋게 나올 수 있습니다.')],
     '추가 개발':[('실전 계좌 주문','일부러 잠가 두었습니다. 점검표를 모두 통과한 전략이 나온 뒤에 검토합니다.'),('1년치 1분봉 받기','실전용 앱키가 있으면 증권사에서 하루씩 받을 수 있습니다.'),('분봉 전략 자동 주문','지금은 분석만 됩니다.'),('공시 본문 분석','금융감독원 공시 키를 받아 금액과 비율까지 읽기'),('휴대폰 알림','매수·매도와 오류를 알려 주기'),('자동매매 지정가 주문','화면에서 직접 내는 주문은 지정가가 되고, 자동매매는 시장가만 씁니다.'),('호가 10단계와 체결 내역','지금은 5단계입니다.')]}
