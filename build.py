"""Pack src/ into one installer file."""
import os, re
FILES = [("common.py", "/usr/lib/hd2500-control/common.py", 644),
 ("helper.py", "/usr/lib/hd2500-control/helper", 755),
 ("app.py", "/usr/lib/hd2500-control/app.py", 644),
 ("sddm-xsetup", "/usr/lib/hd2500-control/sddm-xsetup", 755),
 ("launcher", "/usr/bin/hd2500-control", 755),
 ("app.desktop", "/usr/share/applications/hd2500-control.desktop", 644),
 ("autostart.desktop", "/etc/xdg/autostart/hd2500-control-login.desktop", 644),
 ("policy", "/usr/share/polkit-1/actions/org.hd2500control.policy", 644),
 ("service", "/usr/lib/systemd/system/hd2500-control.service", 644),
 ("sddm.conf", "/etc/sddm.conf.d/zz-hd2500-control.conf", 644)]
body = []
for src, dst, mode in FILES:
    text = open("src/" + src).read()
    if src == "helper.py": text = "#!/usr/bin/python3 -I\n" + text
    assert "HD2500_END" not in text and text.endswith("\n")
    body.append("    put %s %d <<'HD2500_END'\n%sHD2500_END" % (dst, mode, text))
version = re.search(r'VERSION = "(.*?)"', open("src/common.py").read())[1]
s = open("installer.in").read().replace("@VERSION@", version)
s = s.replace("@REMOVE@", " \\\n        ".join(d for _, d, _ in FILES if not d.startswith("/usr/lib/hd2500")))
s = s.replace("@FILES@", "\n".join(body))
open("hd2500-installer.sh", "w").write(s); os.chmod("hd2500-installer.sh", 0o755)
print("built", len(s), "bytes")
