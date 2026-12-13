import sys,subprocess,re; sys.path.insert(0,'src')
import common as c
bad=0
for w,h in [(640,480),(960,540),(1024,576),(1152,864),(1280,720),(1280,1024),(1366,768),(1440,900),(1600,900),(1680,1050),(1920,1080),(1920,1200),(2048,1152),(2048,1536),(2560,1440),(1000,700)]:
  for hz in (50,56,60,72,75,85):
    for rb in (0,1):
      if rb and hz!=60: continue
      o=subprocess.run(['cvt']+(['-r'] if rb else [])+[str(w),str(h),str(hz)],capture_output=True,text=True).stdout
      ref=re.search(r'"[^"]+"\s+(.*)',o)[1].lower().split(); m=c.cvt(w,h,hz,bool(rb)).timing.lower().split()
      if [float(x) for x in ref[:9]]!=[float(x) for x in m[:9]] or ref[9:]!=m[9:]: bad+=1; print(w,h,hz,rb,ref,m)
print('mismatches',bad,'vga modes',len(c.vga_modes()), 'sizes',len({(m.w,m.h) for m in c.vga_modes()}), 'max', max(m.clock for m in c.vga_modes()))
sys.exit(bool(bad))
