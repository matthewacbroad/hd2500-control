import gi,subprocess,os,sys; gi.require_version('Gtk','3.0')
from gi.repository import Gtk,GLib
w=Gtk.Window(type=Gtk.WindowType.POPUP); w.move(-4000,-4000); w.resize(700,500); s=Gtk.Socket(); w.add(s); r=[]
s.connect('plug-added',lambda *_:r.append('added')); s.connect('plug-removed',lambda *_:r.append('removed')); w.show_all()
env=dict(os.environ,PATH=os.path.abspath('tests/fake')+':'+os.environ['PATH'],FAKE_X=sys.argv[1]+'/x.json')
p=subprocess.Popen(['python3','-I',os.path.abspath('src/app.py'),'--socket-id=%d'%s.get_id()],env=env,stderr=subprocess.PIPE,text=True)
GLib.timeout_add(4000,Gtk.main_quit); Gtk.main(); print('embedded:',r,'running:',p.poll() is None); w.destroy(); GLib.timeout_add(1500,Gtk.main_quit); Gtk.main()
try: p.wait(5)
except Exception: pass
print('exits with the panel:',p.poll()); p.poll() is None and p.kill(); print(p.stderr.read()[-600:])
sys.exit(r[:1]!=['added'] or p.returncode!=0)
