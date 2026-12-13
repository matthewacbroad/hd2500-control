import sys,os,json,subprocess
sys.path.insert(0,'src'); os.environ['PATH']=os.path.abspath('tests/fake')+':'+os.environ['PATH']
S=sys.argv[1]; os.environ['FAKE_X']=S+'/x.json'
def fresh(): subprocess.run(['python3','tests/fixture.py',S+'/x.json'],check=True); open(S+'/x.json.log','w').close()
fresh(); import common as c
n=0
def ck(t,ok,x=''):
    global n; n+=not ok; print('PASS' if ok else 'FAIL',t,'' if ok else x)
o={x.name:x for x in c.outputs()}
ck('4 connectors',len(o)==4); ck('edid name',o['DP-1'].label=='DELL P2217H',o['DP-1'].label); ck('current',(o['VGA-1'].current.w,o['VGA-1'].primary)==(1024,True))
ck('no-EDID label',o['VGA-1'].label=='Monitor without ID data')
root=S+'/r'; os.makedirs(root+'/etc/hd2500-control',exist_ok=True); c.ROOT=root
def save(cfg): open(root+c.CONFIG,'w').write(json.dumps(c.validate(cfg)))
def out(name,w,h,hz,x=0,y=0,**k): return dict(dict(name=name,enabled=True,primary=name.startswith('VGA'),edid='',rb=False,w=w,h=h,hz=hz,x=x,y=y,rotate='normal'),**k)
log=lambda: [l for l in open(S+'/x.json.log').read().splitlines() if l.startswith('--output')]
save({}); print(c.apply_saved()); ck('nothing saved: no switch',log()==[]); v=c.outputs()[0]; ck('all VGA modes offered to X',len({(m.w,m.h) for m in v.modes})>=28 and any(m.w==2048 and m.h==1536 for m in v.modes),len(v.modes))
save({'displays':{'outputs':[out('VGA1',1600,1200,75.0),out('DP-1',1920,1080,60.0,1600,primary=False,edid=o['DP-1'].edid['id'])]}})
fresh(); r=c.apply_saved(); v=c.outputs()[0]; ck('login applies 1600x1200@75 with Intel-driver name',(v.current.w,v.current.h,round(v.current.hz))==(1600,1200,75),r); ck('one command',len(log())==1,log())
r=c.apply_saved(); ck('second login step does nothing',len(log())==1 and r==(0,[]),r)
save({'displays':{'outputs':[out('DP-1',1280,1024,75.0,primary=True,edid='ab'*8),out('VGA-1',1024,768,60.0,enabled=False)]}}); fresh(); r=c.apply_saved(); d=c.outputs()[1]; ck('different monitor keeps its default',d.current.w==1920,r); print('  ',r, c.outputs()[0].enabled)
save({'displays':{'outputs':[out('DP-2',1280,1024,75.0),out('VGA-1',1024,768,60.0,enabled=False),]}}); fresh(); r=c.apply_saved(); ck('never turns the last display off',c.outputs()[0].enabled and log()==[],r); print('  ',r)
save({'displays':{'login':False,'outputs':[out('VGA-1',800,600,60.3)]}}); fresh(); c.apply_saved(); ck('login switch off respected',log()==[])
save({'custom_modes':[{'output':'DP-1','w':1366,'h':768,'hz':60.0,'rb':False}]}); fresh(); c.apply_saved(); ck('custom mode on DP',any(m.w==1368 for m in c.outputs()[1].modes))
print('FAILURES',n)
sys.exit(bool(n))
