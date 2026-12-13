import sys,os,subprocess,shutil
sys.path.insert(0,'src'); os.environ['PATH']=os.path.abspath('tests/fake')+':'+os.environ['PATH']
S=sys.argv[1]; os.environ['FAKE_X']=S+'/x.json'; subprocess.run(['python3','tests/fixture.py',S+'/x.json'],check=True)
import app,common as c
from gi.repository import Gtk,GLib
src=open('tests/test_install.py').read(); ns={}; 
exec(src[:src.index("def sh(")].replace('W=sys.argv[1]','W=%r'%S),ns); R=ns['mk']('groot','eos')
v=R+'/sys/devices/system/cpu/vulnerabilities/'; os.makedirs(v)
for k,t in dict(meltdown='Mitigation: PTI',mds='Mitigation: Clear CPU buffers; SMT disabled',spectre_v2='Mitigation: Retpolines; IBPB: conditional; IBRS_FW',spectre_v1='Mitigation: usercopy/swapgs barriers and __user pointer sanitization',spec_store_bypass='Mitigation: Speculative Store Bypass disabled via prctl',srbds='Mitigation: Microcode',l1tf='Mitigation: PTE Inversion',itlb_multihit='KVM: Mitigation: VMX disabled',vmscape='Mitigation: IBPB before exit to userspace').items(): open(v+k,'w').write(t)
c.ROOT=R

os.environ['PAYLOAD']=os.path.abspath('src'); os.environ['FAKE_ROOT']=R; os.makedirs(R+'/etc/sddm.conf.d',exist_ok=True)
a=app.App(); bad=0
def pump(ms):
    l=GLib.MainLoop(); GLib.timeout_add(ms,l.quit); l.run()
def ck(t,ok,x=''):
    global bad; bad+=not ok; print('PASS' if ok else 'FAIL',t,'' if ok else x)
def settle():
    pump(200)
    for _ in range(100):
        if not a.busy: break
        pump(100)
    pump(200)
cmd=lambda: open(R+'/etc/kernel/cmdline').read()
keep=[True]; asked=[]; a.confirm_picture=lambda: keep[0]; a.ask=lambda *x,**k: asked.append(x) or True
vga=a.cards_list[0]; ck('vga offers all sizes',len(vga.size.get_model())>=28,len(vga.size.get_model()))
vga.size.set_active_id('1920x1080'); ck('rate picks 60',abs(vga.mode().hz-60)<.5,vga.mode().hz); a.cards_list[1].place.set_active_id('right')
keep[0]=False; a.on_apply(None); settle(); o=c.outputs()
ck('go back restores old picture',o[0].current.w==1024 and o[1].x==1024 and not os.path.exists(R+c.CONFIG),a.bar_text.get_text()); print('  ',a.bar_text.get_text())
vga=a.cards_list[0]; vga.size.set_active_id('1920x1080'); a.cards_list[1].place.set_active_id('right'); keep[0]=True; a.on_apply(None); settle(); o=c.outputs()
ck('layout applied',(o[0].current.w,o[1].x,o[1].y)==(1920,1920,0),(o[0].current.w,o[1].x)); ck('kernel options saved','video=VGA-1:1920x1080M@60 video=DP-1:1920x1080M@60' in cmd(),cmd()); print('  ',a.bar_text.get_text()); ck('no security question',asked==[])
a.fixes['meltdown'].set_active(False); a.on_apply(None); settle(); ck('security question shown once',len(asked)==1 and 'pti=off' in cmd(),(asked,cmd()))
a.on_apply(None); settle(); ck('not asked again',len(asked)==1)
a.all_off.set_active(True); a.on_apply(None); settle(); ck('all off',cmd().count('mitigations=off')==2 and 'pti=off' not in cmd(),cmd())
a.all_off.set_active(False); a.fixes['meltdown'].set_active(True); a.on_apply(None); settle(); ck('all on again','mitigations' not in cmd() and 'pti' not in cmd(),cmd())
list(a.force.values())[0].set_active(True); a.on_apply(None); settle(); ck('force on connector','video=HDMI-A-1:e' in cmd(),cmd())
a.on_detect(None); settle(); print('  ',a.bar_text.get_text())
a.cards_list[0].enabled.set_active(False); a.cards_list[1].enabled.set_active(False); a.on_apply(None); settle(); ck('last display protected','At least one' in a.bar_text.get_text())
print('FAILURES',bad)
sys.exit(bool(bad))
