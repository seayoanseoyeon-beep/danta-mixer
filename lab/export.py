"""인터넷용 보기 전용 자료(lab.json). 시세 원본은 넣지 않고 계산 결과만 담는다."""
import json, sys
import run, collect as K, backtest as B, auto, checks
def main(out):
    s=run.state(); s.update(live=False,logs=[],decisions=[],conn={},book={'open':{},'done':[],'days':[]},keys={'mock':{'on':False},'real':{'on':False}},settings=dict(auto.DEF),beat=None,stop=False); s['strategies']={k:v for k,v in s['strategies'].items() if v.get('preset')}
    s['quality']['rows']=s['quality']['rows'][:40]; r={'state':s,'backtest':{},'diagnose':{},'compare':{}}; B.effects(); s['effects']=K.rd('effects.json')
    for k,_,_,p in B.PRESET: r['backtest'][k]=B.run(p); r['backtest'][k]['trades']=r['backtest'][k].get('trades',[])[:60]; r['diagnose'][k]=B.diagnose(p); r['compare'][k]=B.compare(p)
    r['summary']={k:{q:v.get(q) for q in ('n','win','avg','payoff','mdd','total','permonth','hit','hitbase','front','back')} for k,v in r['backtest'].items()}
    r['checklist']=checks.checklist(r['backtest']['breakflow']); json.dump(r,open(out,'w',encoding='utf-8'),ensure_ascii=False,separators=(',',':')); print('저장',out)
if __name__=='__main__': main(sys.argv[1] if len(sys.argv)>1 else 'lab.json')
