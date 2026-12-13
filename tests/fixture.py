import json,sys
def edid(name,clock=170,h=(30,83),v=(56,76)):
    b=bytearray(128); b[:8]=b'\0'+b'\xff'*6+b'\0'; b[8:10]=((4<<10)|(5<<5)|12).to_bytes(2,'big'); b[17]=22; b[21],b[22]=48,27; b[18],b[19]=1,3
    b[54:72]=bytes.fromhex('023a801871382d40582c4500dd0c1100001e')
    b[72:90]=b'\0\0\0\xfd\0'+bytes([v[0],v[1],h[0],h[1],clock//10,0])+b'\n'+b' '*6
    b[90:108]=b'\0\0\0\xfc\0'+(name.encode()+b'\n').ljust(13,b' '); b[108:126]=b'\0\0\0\x10'+b'\0'*14
    b[127]=-sum(b[:127])%256; return b.hex()
def m(n,i,c,w,ht,h,vt,p=0): return dict(n=n,id=i,c=c,w=w,ht=ht,h=h,vt=vt,p=p)
s=dict(id=0x100,new={},out={
 'VGA-1':dict(con=1,pri=1,cur='0x50',x=0,y=0,rot='normal',modes=[m('1024x768','0x50',65,1024,1344,768,806),m('800x600','0x51',40,800,1056,600,628),m('640x480','0x52',25.175,640,800,480,525)]),
 'DP-1':dict(con=1,pri=0,cur='0x47',x=1024,y=0,rot='normal',edid=edid('DELL P2217H'),modes=[m('1920x1080','0x47',148.5,1920,2200,1080,1125,1),m('1280x1024','0x48',135,1280,1688,1024,1066),m('1280x1024','0x49',108,1280,1688,1024,1066)]),
 'HDMI-1':dict(con=0,modes=[],x=0,y=0,rot='normal'),'DP-2':dict(con=0,modes=[],x=0,y=0,rot='normal')})
json.dump(s,open(sys.argv[1],'w'))
