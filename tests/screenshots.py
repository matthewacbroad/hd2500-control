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
a=app.App(); outer=a.win.get_child(); a.win.remove(outer); w=Gtk.OffscreenWindow(); w.set_default_size(760,int(sys.argv[2]) if len(sys.argv)>2 else 640); outer.set_size_request(760,int(sys.argv[2]) if len(sys.argv)>2 else 640); w.add(outer); w.show_all()
def pump(ms):
    l=GLib.MainLoop(); GLib.timeout_add(ms,l.quit); l.run()
pump(1500)
for i in range(5): a.book.set_current_page(i); pump(400); w.get_pixbuf().savev(S+'/p%d.png'%i,'png',[],[])
print(a.collect()); 
