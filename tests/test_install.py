import os,subprocess,json,shutil,sys,hashlib
W=sys.argv[1]; INST=os.path.abspath('hd2500-installer.sh')
fails=0
def ck(n,c,extra=''):
    global fails
    if not c: fails+=1
    print(('PASS ' if c else 'FAIL ')+n, extra if not c else '')
def w(r,p,t=''):
    f=r+p; os.makedirs(os.path.dirname(f),exist_ok=True); open(f,'w').write(t)
def rd(r,p):
    try: return open(r+p).read()
    except OSError: return None
LOADER='/sys/firmware/efi/efivars/LoaderInfo-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f'
def mk(name,kind):
    r=W+'/'+name; shutil.rmtree(r,ignore_errors=True)
    d='/sys/class/drm/card0'
    for k,v in dict(act=650,min=650,max=1050,RPn=650,RP1=650,RP0=1050).items(): w(r,f'{d}/gt_{k}_freq_mhz',f'{v}\n')
    os.makedirs(r+'/sys/bus/i915'); os.makedirs(r+d+'/device'); os.symlink(r+'/sys/bus/i915',r+d+'/device/driver')
    w(r,d+'/device/vendor','0x8086\n'); w(r,d+'/device/device','0x0152\n')
    for c in ('VGA-1','HDMI-A-1','DP-1'): w(r,f'{d}/card0-{c}/status','disconnected\n')
    w(r,'/proc/cmdline','BOOT_IMAGE=/vmlinuz initrd=\\x root=UUID=ab rw quiet\n')
    def lid(s): 
        w(r,LOADER); open(r+LOADER,'wb').write(b'\6\0\0\0'+s.encode('utf-16-le')+b'\0\0')
    if kind=='grub':
        w(r,'/etc/default/grub','GRUB_TIMEOUT=5\nGRUB_CMDLINE_LINUX_DEFAULT="nowatchdog quiet"\n'); w(r,'/boot/grub/grub.cfg','x'); w(r,'/usr/bin/grub-mkconfig'); w(r,'/usr/bin/dracut-rebuild'); w(r,'/etc/dracut.conf.d/eos.conf')
    if kind=='eos':
        lid('systemd-boot 257'); w(r,'/etc/kernel/cmdline','nvme_load=YES rw root=UUID=ab dyndbg="file a +p"\n'); w(r,'/usr/bin/reinstall-kernels'); w(r,'/etc/dracut.conf.d/eos.conf')
        w(r,'/etc/default/grub','G=1\n')
    if kind=='entries':
        lid('systemd-boot 257'); w(r,'/boot/loader/entries/arch.conf','title Arch\nlinux /vmlinuz\noptions root=UUID=ab rw mds=off\n'); w(r,'/boot/loader/entries/arch-fallback.conf','title F\nlinux /v\noptions root=UUID=ab rw\n'); w(r,'/boot/loader/entries/memtest.conf','title m\nefi /m.efi\n')
        w(r,'/etc/mkinitcpio.conf.d/x.conf'); w(r,'/etc/mkinitcpio.d/linux.preset','x=1\n'); w(r,'/usr/bin/mkinitcpio')
    if kind=='uki':
        lid('systemd-boot 257'); w(r,'/etc/kernel/cmdline','root=UUID=ab rw\n'); w(r,'/etc/mkinitcpio.d/linux.preset','default_uki="/efi/x.efi"\n'); w(r,'/usr/bin/mkinitcpio')
    if kind=='limine': lid('Limine 10'); 
    w(r,'/etc/sddm.conf.d/custom.conf','[X11]\nDisplayCommand=/opt/mine.sh\n')
    return r
def sh(r,*a,inp='',env={}):
    p=subprocess.run(['bwrap','--ro-bind','/','/','--dev','/dev','--bind',r,r,*a],input=inp,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=dict(os.environ,**env)); return p.returncode,p.stdout
def helper(r,cmd,cfg=None,env={}): return sh(r,'python3','-I',r+'/usr/lib/hd2500-control/helper','--root',r,cmd,inp=json.dumps(cfg) if cfg is not None else '',env=env)
def snap(r): return {os.path.relpath(os.path.join(d,f),r):rd(d,'/'+f) for d,_,fs in os.walk(r) for f in fs if '/sys/' not in d+'/' or 'efivars' in d}
CFG={"displays":{"login":True,"boot":True,"outputs":[{"name":"VGA-1","enabled":True,"primary":True,"edid":"","rb":False,"w":1920,"h":1080,"hz":60.0,"x":0,"y":0,"rotate":"normal"},{"name":"HDMI1","enabled":True,"primary":False,"edid":"","rb":True,"w":1920,"h":1200,"hz":59.95,"x":1920,"y":0,"rotate":"normal"}]},"force_on":["VGA-1"],"early_kms":True,"gpu":{"fbc":"on","freq":"max"},"mitigations":{"all_off":False,"off":["meltdown","mds","gpu_residuals"]},"mesa":{"vsync":"off","glthread":"on","throttling":False,"cache":"4G","gl_version":"4.5COMPAT","video":True},"xorg":{"driver":"intel","tearfree":True,"triplebuffer":True}}
EXP="video=VGA-1:1920x1080M@60e video=HDMI-A-1:1920x1200MR@60 i915.enable_fbc=1 i915.mitigations=auto,noresiduals pti=off mds=off"
for kind in ('grub','eos','entries','uki','limine'):
    r=mk(kind,kind); before=snap(r)
    c,o=sh(r,'sh',INST,'--root',r); ck(kind+' install',c==0 and 'Done' in o,o)
    st=json.loads(rd(r,'/etc/hd2500-control/state.json')); ck(kind+' no kernel options after install',st['params']==[] and rd(r,'/commands.log') is None, rd(r,'/commands.log'))
    ck(kind+' previous sddm command kept',rd(r,'/etc/hd2500-control/sddm-previous')=='/opt/mine.sh\n')
    c,o=helper(r,'apply',CFG); log=rd(r,'/commands.log') or ''
    res=json.loads(o.split('RESULT ')[1]); ck(kind+' apply',c==0 and res['ok'],o)
    tgt={'grub':'/etc/default/grub','eos':'/etc/kernel/cmdline','uki':'/etc/kernel/cmdline','entries':'/boot/loader/entries/arch.conf'}.get(kind)
    if tgt:
        t=rd(r,tgt); 
        if kind=='grub':
            t=subprocess.run(['bash','-c','. "$1"; echo "$GRUB_CMDLINE_LINUX_DEFAULT"','x',r+tgt],capture_output=True,text=True).stdout; ck('grub options',t=='nowatchdog quiet '+EXP+'\n',t)
        elif kind=='entries': ck('entries options',('options root=UUID=ab rw mds=off '+EXP.replace(' mds=off','')) in t.split('\n'),t); ck('fallback untouched',rd(r,'/boot/loader/entries/arch-fallback.conf')==before['boot/loader/entries/arch-fallback.conf'])
        else: ck(kind+' options',t==before[tgt[1:]].strip()+' '+EXP+'\n',t)
        n=log; helper(r,'apply',CFG); ck(kind+' second apply changes nothing',rd(r,'/commands.log')==n)
    else: ck('limine gives manual options',res['manual']==EXP.split() ,o)
    print('   ran:',log.replace('\n','; '))
    ck(kind+' gpu speed',rd(r,'/sys/class/drm/card0/gt_min_freq_mhz')=='1050' and rd(r,'/sys/class/drm/card0/card0-VGA-1/status')=='on')
    if kind=='grub': print(rd(r,'/etc/X11/xorg.conf.d/20-hd2500-control.conf'),rd(r,'/usr/share/drirc.d/90-hd2500-control.conf'),rd(r,'/etc/profile.d/hd2500-control.sh'))
    # safe mode
    w(r,'/proc/cmdline','root=x hd2500.safe'); helper(r,'boot'); a=rd(r,'/etc/X11/xorg.conf.d/20-hd2500-control.conf') is None
    w(r,'/proc/cmdline','root=x'); helper(r,'boot'); ck(kind+' safe mode sets driver file aside and back',a and rd(r,'/etc/X11/xorg.conf.d/20-hd2500-control.conf') is not None)
    c,o=sh(r,'sh',INST,'--root',r); ck(kind+' update keeps settings',json.loads(rd(r,'/etc/hd2500-control/config.json'))['gpu']['freq']=='max')
    c,o=sh(r,'sh',r+'/usr/lib/hd2500-control/installer.sh','--uninstall','--root',r); ck(kind+' uninstall',c==0,o)
    after={k:v for k,v in snap(r).items() if not k.startswith('var/lib/hd2500') and k not in('commands.log','proc/cmdline')}; before.pop('proc/cmdline')
    ck(kind+' system exactly as before',after==before,{k:(before.get(k),after.get(k)) for k in set(after)|set(before) if before.get(k)!=after.get(k)})
# failure rollback
r=mk('fail','grub'); sh(r,'sh',INST,'--root',r); g=rd(r,'/etc/default/grub')
c,o=helper(r,'apply',CFG,env={'HD2500_FAIL':'grub-mkconfig'}); ck('failed grub rebuild restores file',c==1 and rd(r,'/etc/default/grub')==g,o)
# hostile input
for bad in ({"displays":{"outputs":[{"name":"VGA-1 init=/bin/sh","enabled":False,"primary":False}]}},{"force_on":["../../x"]},{"mesa":{"gl_version":"$(id)"}},{"xorg":{"driver":'a"\nLoad'}},{"custom_modes":[{"output":"VGA-1","w":4096,"h":4096,"hz":120}]},[1],{"displays":{"outputs":[{"name":"VGA-1","enabled":True,"primary":True,"w":1920,"h":1080,"hz":float('nan'),"x":0,"y":0,"rotate":"normal"}]}}, {"displays":{"outputs":5}},{"force_on":[["a"]]}):
    c,o=helper(r,'apply',bad); ck('refuses '+json.dumps(bad)[:60],c==2,o)
c,o=sh(r,'env','PKEXEC_UID=1000','python3','-I',r+'/usr/lib/hd2500-control/helper','--root',r,'reset'); ck('--root refused through pkexec',c!=0,o)
c,o=sh(r,'sh',INST,'--bogus'); ck('unknown option refused',c!=0)
print('FAILURES',fails)
sys.exit(bool(fails))
