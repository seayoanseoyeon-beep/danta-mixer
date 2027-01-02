"""PC용 앱 묶음. 자료와 키는 절대 넣지 않는다."""
import glob, os, zipfile
H=os.path.dirname(os.path.abspath(__file__)); out=os.path.join(H,'..','site','danta-lab.zip'); T='단타작업실/'
def add(z,path,name,mode=0o644,crlf=False,bom=False):
    b=open(path,'rb').read()
    if crlf: b=b.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')
    if name.endswith('.bat'): b=b.decode('utf-8').encode('cp949')   # 한글 윈도우 명령창이 읽는 글자 방식
    if bom: b=b'\xef\xbb\xbf'+b
    i=zipfile.ZipInfo(T+name,(2027,1,2,9,0,0)); i.external_attr=(0o100000|mode)<<16; i.compress_type=zipfile.ZIP_DEFLATED; i.create_system=3; z.writestr(i,b)
with zipfile.ZipFile(out,'w') as z:
    for f in ('run','collect','store','quality','backtest','broker','auto','checks','trade','forward'): add(z,f'{H}/{f}.py',f+'.py')
    for n in ('index.html','trade.html','PretendardVariable.woff2','Pretendard_LICENSE.txt'): add(z,f'{H}/web/{n}','web/'+n)
    for f in glob.glob(f'{H}/pc/*'):
        n=os.path.basename(f); add(z,f,n,0o755 if n.endswith('.command') else 0o644,n.endswith(('.bat','.txt')),n.endswith('.txt'))
print('묶음',os.path.getsize(out))
