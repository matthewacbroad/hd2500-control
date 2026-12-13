"""Shared code for HD 2500 Control: detection, display modes, config, reports."""
import copy
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess

APP = "hd2500-control"
VERSION = "1.0.0"
ROOT = "/"                      # changed only by the tests

CONFIG = "/etc/hd2500-control/config.json"
STATE = "/etc/hd2500-control/state.json"
XORG_CONF = "/etc/X11/xorg.conf.d/20-hd2500-control.conf"
DRIRC = "/usr/share/drirc.d/90-hd2500-control.conf"
PROFILE = "/etc/profile.d/hd2500-control.sh"
DRACUT_CONF = "/etc/dracut.conf.d/90-hd2500-control.conf"
MKINIT_CONF = "/etc/mkinitcpio.conf.d/90-hd2500-control.conf"

MAX_CLOCK = 340.4               # MHz: the HD 2500 analog output (RAMDAC) limit
MIN_CLOCK = 25.0


def path(p):
    return os.path.join(ROOT, p.lstrip("/"))


def read(p, default=""):
    try:
        with open(path(p), encoding="utf-8", errors="replace") as f:
            return f.read().strip("\0\n ")
    except OSError:
        return default


def run(args, timeout=15, env=None):
    """Run a program without a shell. Returns (exit code, output)."""
    e = dict(os.environ, LC_ALL="C")
    e.update(env or {})
    try:
        r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout, env=e, text=True, errors="replace")
        return r.returncode, r.stdout
    except FileNotFoundError:
        return 127, "%s is not installed" % args[0]
    except subprocess.TimeoutExpired:
        return 124, "%s did not finish in %s seconds" % (args[0], timeout)
    except OSError as err:
        return 126, str(err)


# ---------------------------------------------------------------- display modes

# VESA DMT timings: clock(MHz), 4 horizontal, 4 vertical, sync flags, [rb]
DMT = [
    "25.175 640 656 752 800 480 490 492 525 -HSync -VSync",
    "31.500 640 664 704 832 480 489 492 520 -HSync -VSync",
    "31.500 640 656 720 840 480 481 484 500 -HSync -VSync",
    "36.000 640 696 752 832 480 481 484 509 -HSync -VSync",
    "33.750 848 864 976 1088 480 486 494 517 +HSync +VSync",
    "36.000 800 824 896 1024 600 601 603 625 +HSync +VSync",
    "40.000 800 840 968 1056 600 601 605 628 +HSync +VSync",
    "50.000 800 856 976 1040 600 637 643 666 +HSync +VSync",
    "49.500 800 816 896 1056 600 601 604 625 +HSync +VSync",
    "56.250 800 832 896 1048 600 601 604 631 +HSync +VSync",
    "73.250 800 848 880 960 600 603 607 636 +HSync -VSync rb",
    "65.000 1024 1048 1184 1344 768 771 777 806 -HSync -VSync",
    "75.000 1024 1048 1184 1328 768 771 777 806 -HSync -VSync",
    "78.750 1024 1040 1136 1312 768 769 772 800 +HSync +VSync",
    "94.500 1024 1072 1168 1376 768 769 772 808 +HSync +VSync",
    "115.500 1024 1072 1104 1184 768 771 775 813 +HSync -VSync rb",
    "74.250 1280 1390 1430 1650 720 725 730 750 +HSync +VSync",
    "79.500 1280 1344 1472 1664 768 771 778 798 -HSync +VSync",
    "68.250 1280 1328 1360 1440 768 771 778 790 +HSync -VSync rb",
    "102.250 1280 1360 1488 1696 768 771 778 805 -HSync +VSync",
    "117.500 1280 1360 1496 1712 768 771 778 809 -HSync +VSync",
    "140.250 1280 1328 1360 1440 768 771 778 813 +HSync -VSync",
    "108.000 1152 1216 1344 1600 864 865 868 900 +HSync +VSync",
    "83.500 1280 1352 1480 1680 800 803 809 831 -HSync +VSync",
    "71.000 1280 1328 1360 1440 800 803 809 823 +HSync -VSync rb",
    "106.500 1280 1360 1488 1696 800 803 809 838 -HSync +VSync",
    "122.500 1280 1360 1496 1712 800 803 809 843 -HSync +VSync",
    "146.250 1280 1328 1360 1440 800 803 809 847 +HSync -VSync rb",
    "85.500 1360 1424 1536 1792 768 771 777 795 +HSync +VSync",
    "148.250 1360 1408 1440 1520 768 771 776 813 +HSync -VSync rb",
    "85.500 1366 1436 1579 1792 768 771 774 798 +HSync +VSync",
    "72.000 1366 1380 1436 1500 768 769 772 800 +HSync +VSync rb",
    "108.000 1280 1376 1488 1800 960 961 964 1000 +HSync +VSync",
    "148.500 1280 1344 1504 1728 960 961 964 1011 +HSync +VSync",
    "175.500 1280 1328 1360 1440 960 963 967 1017 +HSync -VSync rb",
    "106.500 1440 1520 1672 1904 900 903 909 934 -HSync +VSync",
    "88.750 1440 1488 1520 1600 900 903 909 926 +HSync -VSync rb",
    "136.750 1440 1536 1688 1936 900 903 909 942 -HSync +VSync",
    "157.000 1440 1544 1696 1952 900 903 909 948 -HSync +VSync",
    "182.750 1440 1488 1520 1600 900 903 909 953 +HSync -VSync rb",
    "108.000 1280 1328 1440 1688 1024 1025 1028 1066 +HSync +VSync",
    "135.000 1280 1296 1440 1688 1024 1025 1028 1066 +HSync +VSync",
    "157.500 1280 1344 1504 1728 1024 1025 1028 1072 +HSync +VSync",
    "187.250 1280 1328 1360 1440 1024 1027 1034 1084 +HSync -VSync rb",
    "108.000 1600 1624 1704 1800 900 901 904 1000 +HSync +VSync rb",
    "101.000 1400 1448 1480 1560 1050 1053 1057 1080 +HSync -VSync rb",
    "121.750 1400 1488 1632 1864 1050 1053 1057 1089 -HSync +VSync",
    "156.000 1400 1504 1648 1896 1050 1053 1057 1099 -HSync +VSync",
    "179.500 1400 1504 1656 1912 1050 1053 1057 1105 -HSync +VSync",
    "208.000 1400 1448 1480 1560 1050 1053 1057 1112 +HSync -VSync rb",
    "119.000 1680 1728 1760 1840 1050 1053 1059 1080 +HSync -VSync rb",
    "146.250 1680 1784 1960 2240 1050 1053 1059 1089 -HSync +VSync",
    "187.000 1680 1800 1976 2272 1050 1053 1059 1099 -HSync +VSync",
    "214.750 1680 1808 1984 2288 1050 1053 1059 1105 -HSync +VSync",
    "245.500 1680 1728 1760 1840 1050 1053 1059 1112 +HSync -VSync rb",
    "162.000 1600 1664 1856 2160 1200 1201 1204 1250 +HSync +VSync",
    "175.500 1600 1664 1856 2160 1200 1201 1204 1250 +HSync +VSync",
    "189.000 1600 1664 1856 2160 1200 1201 1204 1250 +HSync +VSync",
    "202.500 1600 1664 1856 2160 1200 1201 1204 1250 +HSync +VSync",
    "229.500 1600 1664 1856 2160 1200 1201 1204 1250 +HSync +VSync",
    "268.250 1600 1648 1680 1760 1200 1203 1207 1271 +HSync -VSync rb",
    "148.500 1920 2008 2052 2200 1080 1084 1089 1125 +HSync +VSync",
    "193.250 1920 2056 2256 2592 1200 1203 1209 1245 -HSync +VSync",
    "154.000 1920 1968 2000 2080 1200 1203 1209 1235 +HSync -VSync rb",
    "245.250 1920 2056 2264 2608 1200 1203 1209 1255 -HSync +VSync",
    "281.250 1920 2064 2272 2624 1200 1203 1209 1262 -HSync +VSync",
    "317.000 1920 1968 2000 2080 1200 1203 1209 1271 +HSync -VSync rb",
    "162.000 2048 2074 2154 2250 1152 1153 1156 1200 +HSync +VSync rb",
    "204.750 1792 1920 2120 2448 1344 1345 1348 1394 -HSync +VSync",
    "261.000 1792 1888 2104 2456 1344 1345 1348 1417 -HSync +VSync",
    "333.250 1792 1840 1872 1952 1344 1347 1351 1423 +HSync -VSync rb",
    "218.250 1856 1952 2176 2528 1392 1393 1396 1439 -HSync +VSync",
    "288.000 1856 1984 2208 2560 1392 1393 1396 1500 -HSync +VSync",
    "234.000 1920 2048 2256 2600 1440 1441 1444 1500 -HSync +VSync",
    "297.000 1920 2064 2288 2640 1440 1441 1444 1500 -HSync +VSync",
    "268.500 2560 2608 2640 2720 1600 1603 1609 1646 +HSync -VSync rb",
]


class Mode:
    def __init__(self, timing, w, h, hz, rb=False, ident=None, builtin=False,
                 current=False, preferred=False, interlaced=False, clock=0.0):
        self.timing, self.w, self.h, self.hz, self.rb = timing, w, h, hz, rb
        self.ident, self.builtin = ident, builtin
        self.current, self.preferred = current, preferred
        self.interlaced, self.clock = interlaced, clock
        self.hkhz = 0.0

    @property
    def name(self):
        return "%dx%d_%.2f%s" % (self.w, self.h, self.hz, "R" if self.rb else "")


def mode_from_timing(text):
    f = text.split()
    clock = float(f[0])
    w, htot, h, vtot = int(f[1]), int(f[4]), int(f[5]), int(f[8])
    m = Mode(" ".join(f[:11]), w, h, clock * 1e6 / htot / vtot, "rb" in f[11:],
             clock=clock)
    m.hkhz = clock * 1000 / htot
    return m


def cvt(w, h, hz, rb=False):
    """VESA Coordinated Video Timings, the same result as the `cvt` program."""
    w += -w % 8
    ratio = {(4, 3): 4, (16, 9): 5, (16, 10): 6, (5, 4): 7, (15, 9): 7}
    vsync = 10
    for (a, b), v in ratio.items():
        if h % b == 0 and h * a // b == w:
            vsync = v
            break
    if rb:
        hperiod = (1e6 / hz - 460) / h
        vbi = max(int(460 / hperiod) + 1, 3 + vsync + 6)
        vtot, htot = h + vbi, w + 160
        hss, hse = w + 48, w + 80
        clock = int(htot / hperiod / 0.25) * 0.25
        flags = "+HSync -VSync"
    else:
        hperiod = (1e6 / hz - 550) / (h + 3)
        vsbp = max(int(550 / hperiod) + 1, vsync + 6)
        vtot = h + vsbp + 3
        duty = max(30 - 300 * hperiod / 1000, 20)
        hblank = int(w * duty / (100 - duty))
        hblank -= hblank % 16
        htot = w + hblank
        hse = w + hblank // 2
        sync = int(htot * 0.08)
        sync -= sync % 8
        hss = hse - sync
        clock = int(htot / hperiod / 0.25) * 0.25
        flags = "-HSync +VSync"
    return mode_from_timing("%.3f %d %d %d %d %d %d %d %d %s%s" % (
        clock, w, hss, hse, htot, h, h + 3, h + 3 + vsync, vtot, flags,
        " rb" if rb else ""))


CVT_EXTRA = [(960, 540, 60, 0), (1024, 576, 60, 0), (1152, 864, 60, 0),
             (1280, 720, 75, 0), (1280, 720, 85, 0), (1600, 900, 60, 0),
             (1600, 900, 75, 0), (1920, 1080, 50, 0), (1920, 1080, 72, 0),
             (1920, 1080, 75, 0), (1920, 1080, 60, 1), (2048, 1152, 60, 0),
             (2048, 1536, 60, 0), (2048, 1536, 75, 0), (2560, 1440, 60, 1)]


def vga_modes():
    modes = [mode_from_timing(t) for t in DMT]
    modes += [cvt(w, h, hz, bool(rb)) for w, h, hz, rb in CVT_EXTRA]
    return [m for m in modes if MIN_CLOCK <= m.clock <= MAX_CLOCK]


def custom_mode(w, h, hz, rb=False):
    m = cvt(w, h, hz, rb)
    if not MIN_CLOCK <= m.clock <= MAX_CLOCK:
        raise ValueError("%dx%d at %g Hz needs %.1f MHz. This GPU accepts %.0f to %.0f MHz."
                         % (w, h, hz, m.clock, MIN_CLOCK, MAX_CLOCK))
    return m


def same_mode(a, w, h, hz, tol=0.6):
    return a.w == w and a.h == h and abs(a.hz - hz) < tol and not a.interlaced


# ------------------------------------------------------------------------ EDID

def parse_edid(data):
    """Monitor name and limits from raw EDID. Empty dict when not usable."""
    if len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return {}
    if sum(data[:128]) & 0xff:
        return {}
    code = data[8] << 8 | data[9]
    maker = "".join(chr(64 + (code >> s & 31)) for s in (10, 5, 0))
    out = {"maker": maker, "name": "", "id": hashlib.sha256(data).hexdigest()[:16],
           "size_cm": (data[21], data[22]), "year": 1990 + data[17]}
    for o in (54, 72, 90, 108):
        d = data[o:o + 18]
        if d[:3] != b"\0\0\0":
            continue
        if d[3] == 0xfc:
            out["name"] = d[5:].split(b"\n")[0].decode("ascii", "replace").strip()
        elif d[3] == 0xfd:
            f = d[4]
            out["limits"] = {
                "vmin": d[5] + (255 if f & 3 == 3 else 0),
                "vmax": d[6] + (255 if f & 2 else 0),
                "hmin": d[7] + (255 if f & 12 == 12 else 0),
                "hmax": d[8] + (255 if f & 8 else 0),
                "clock": d[9] * 10}
    return out


def fits_monitor(mode, edid):
    """True or False when the monitor states its limits, None when unknown."""
    lim = edid.get("limits")
    if not lim:
        return None
    if lim["clock"] and mode.clock > lim["clock"] + 0.5:
        return False
    if not lim["vmin"] - 1 <= mode.hz <= lim["vmax"] + 1:
        return False
    return not mode.hkhz or lim["hmin"] - 1 <= mode.hkhz <= lim["hmax"] + 1


# ---------------------------------------------------------------------- xrandr

class Output:
    def __init__(self, name):
        self.name = name
        self.connected = self.primary = self.enabled = False
        self.x = self.y = 0
        self.rotate = "normal"
        self.modes = []
        self.edid = {}

    @property
    def is_vga(self):
        return norm(self.name).startswith("VGA")

    @property
    def current(self):
        return next((m for m in self.modes if m.current), None)

    @property
    def label(self):
        e = self.edid
        if e:
            return e["name"] or "%s monitor" % e["maker"]
        return "Monitor without ID data" if self.connected else "Nothing detected"


def norm(name):
    """VGA-1 (modesetting, kernel) and VGA1 (Intel driver) are the same port."""
    return name.upper().replace("HDMI-A-", "HDMI-").replace("-", "")


HEAD = re.compile(r"^(\S+) (connected|disconnected|unknown connection)( primary)?"
                  r"(?: (\d+)x(\d+)\+(-?\d+)\+(-?\d+))?(?: \(0x[0-9a-f]+\))?"
                  r"(?: (normal|left|inverted|right)\b)?")
MODE = re.compile(r"^  (\S+) \((0x[0-9a-f]+)\)\s+([\d.]+)MHz(.*)")


def parse_xrandr(text):
    outs, out, mode, edid = [], None, None, None
    for line in text.splitlines():
        m = HEAD.match(line)
        if m:
            out, mode, edid = Output(m[1]), None, None
            out.connected = m[2] == "connected"
            out.primary = bool(m[3])
            if m[4]:
                out.enabled = True
                out.x, out.y = int(m[6]), int(m[7])
                out.rotate = m[8] or "normal"
            outs.append(out)
            continue
        if out is None:
            continue
        if line.strip() == "EDID:":
            edid = ""
            continue
        if edid is not None:
            s = line.strip()
            if re.fullmatch(r"[0-9a-f]{2,32}", s):
                edid += s
                continue
            out.edid = parse_edid(bytes.fromhex(edid))
            edid = None
        m = MODE.match(line)
        if m:
            mode = Mode(None, 0, 0, 0.0, ident=m[2], builtin=True,
                        current="*current" in m[4], preferred="+preferred" in m[4],
                        interlaced="Interlace" in m[4], clock=float(m[3]))
            mode.rb = m[1].endswith("R")
            out.modes.append(mode)
        elif mode is not None:
            m = re.match(r"\s+h: width\s+(\d+).*clock\s+([\d.]+)KHz", line)
            if m:
                mode.w, mode.hkhz = int(m[1]), float(m[2])
            m = re.match(r"\s+v: height\s+(\d+).*clock\s+([\d.]+)Hz", line)
            if m:
                mode.h, mode.hz = int(m[1]), float(m[2])
    for o in outs:
        o.modes = [m for m in o.modes if m.w and m.h]
        o.enabled = o.enabled and o.current is not None
    return outs


def outputs():
    code, text = run(["xrandr", "--verbose"])
    if code:
        raise RuntimeError(text.strip() or "xrandr failed")
    return parse_xrandr(text)


def all_modes(out, cfg):
    """What the output reports, plus the unlocked and custom modes."""
    modes = list(out.modes)
    extra = vga_modes() if out.is_vga and cfg["vga_unlock"] else []
    for c in cfg["custom_modes"]:
        if norm(c["output"]) == norm(out.name):
            try:
                extra.append(custom_mode(c["w"], c["h"], c["hz"], c["rb"]))
            except ValueError:
                pass
    for m in extra:
        if not any(same_mode(b, m.w, m.h, m.hz, 0.25) and
                   abs(b.clock - m.clock) < 1 for b in modes):
            modes.append(m)
    return modes


def add_mode(out, mode):
    """Register a mode with the X server. Returns an error text or ''."""
    run(["xrandr", "--newmode", mode.name] + mode.timing.split())
    code, text = run(["xrandr", "--addmode", out.name, mode.name])
    return text.strip() if code else ""


def add_extra_modes(cfg, outs):
    """Make every extra mode selectable, in Xfce's own Display panel too."""
    errors = []
    for o in outs:
        if not o.connected:
            continue
        for m in all_modes(o, cfg):
            if not m.builtin:
                e = add_mode(o, m)
                if e:
                    errors.append("%s %s: %s" % (o.name, m.name, e))
    return errors


def find_mode(out, w, h, hz):
    found = [m for m in out.modes if same_mode(m, w, h, hz)]
    return min(found, key=lambda m: abs(m.hz - hz)) if found else None


def xrandr_command(wanted, outs):
    """Build one xrandr call from saved outputs. Returns (args, notes).

    args is None when nothing has to change or nothing safe can be done.
    """
    args, notes, lit, differs = ["xrandr"], [], 0, False
    by_name = {norm(o.name): o for o in outs}
    for s in wanted:
        o = by_name.get(norm(s["name"]))
        if o is None or not o.connected:
            notes.append("%s is not connected" % s["name"])
            continue
        if not s["enabled"]:
            args += ["--output", o.name, "--off"]
            differs |= o.enabled
            continue
        if s["edid"] and o.edid and s["edid"] != o.edid["id"]:
            notes.append("%s has a different monitor; its own default is kept" % o.name)
            lit += o.enabled
            continue
        m = find_mode(o, s["w"], s["h"], s["hz"])
        if m is None:
            notes.append("%s has no %dx%d at %.2f Hz" % (o.name, s["w"], s["h"], s["hz"]))
            lit += o.enabled
            continue
        lit += 1
        args += ["--output", o.name, "--mode", m.ident, "--pos",
                 "%dx%d" % (s["x"], s["y"]), "--rotate", s["rotate"]]
        if s["primary"]:
            args.append("--primary")
        differs |= (not m.current or not o.enabled or (o.x, o.y) != (s["x"], s["y"])
                    or o.rotate != s["rotate"] or (s["primary"] and not o.primary))
    if not lit:
        notes.append("no saved display is usable, so nothing was changed")
        return None, notes
    return (args if differs else None), notes


def safe_mode():
    return "hd2500.safe" in read("/proc/cmdline").split()


def apply_saved():
    """Used by the login screen and at desktop login."""
    if safe_mode():
        return 0, ["safe mode: saved display settings skipped"]
    cfg = load_config()
    outs = outputs()
    notes = add_extra_modes(cfg, outs)
    d = cfg["displays"]
    if not d["login"] or not d["outputs"]:
        return 0, notes
    args, more = xrandr_command(d["outputs"], outputs())
    notes += more
    if args is None:
        return 0, notes
    code, text = run(args)
    if code:
        notes.append(text.strip())
    return code, notes


# ------------------------------------------------------------------ mitigations

# Security fixes the kernel applies on Ivy Bridge that cost performance.
MITIGATIONS = [
    {"id": "gpu_residuals", "cve": "CVE-2019-14615", "name": "iGPU Leak",
     "param": "i915.mitigations=auto,noresiduals", "impact": "High for 3D", "sys": None,
     "text": "Clears the graphics cores on each switch between programs. Off: a program "
             "could read leftover graphics data of another program."},
    {"id": "meltdown", "cve": "CVE-2017-5754", "name": "Meltdown",
     "param": "pti=off", "impact": "High", "sys": "meltdown",
     "text": "Separates kernel and program memory. Off: any program could read all "
             "memory, including passwords."},
    {"id": "mds", "cve": "CVE-2018-12126, -12127, -12130, CVE-2019-11091",
     "name": "MDS (ZombieLoad, RIDL, Fallout)",
     "param": "mds=off", "impact": "Medium to high", "sys": "mds",
     "text": "Clears CPU buffers on each return to a program. Off: programs could "
             "sample data from the kernel and other programs."},
    {"id": "spectre_v2", "cve": "CVE-2017-5715", "name": "Spectre variant 2",
     "param": "spectre_v2=off", "impact": "Medium", "sys": "spectre_v2",
     "text": "Protects indirect branches (retpolines, IBPB). Off: programs could steer "
             "kernel speculation and read its memory."},
    {"id": "spectre_v1", "cve": "CVE-2017-5753, CVE-2019-1125",
     "name": "Spectre variant 1 and SWAPGS",
     "param": "nospectre_v1", "impact": "Low", "sys": "spectre_v1",
     "text": "Adds speculation barriers at kernel entry. Off: reopens the SWAPGS leak."},
    {"id": "ssb", "cve": "CVE-2018-3639", "name": "Speculative Store Bypass",
     "param": "spec_store_bypass_disable=off", "impact": "Low",
     "sys": "spec_store_bypass",
     "text": "Only slows programs that ask for it. Off: sandboxes lose this protection."},
    {"id": "srbds", "cve": "CVE-2020-0543", "name": "SRBDS (CrossTalk)",
     "param": "srbds=off", "impact": "Low", "sys": "srbds",
     "text": "Slows the CPU random number instruction. Off: another core could see "
             "random numbers used for keys."},
    {"id": "l1tf", "cve": "CVE-2018-3620, CVE-2018-3646", "name": "L1 Terminal Fault",
     "param": "l1tf=off", "impact": "Virtual machines only", "sys": "l1tf",
     "text": "Flushes the L1 cache for virtual machines. Off: a guest could read host "
             "memory."},
    {"id": "itlb", "cve": "CVE-2018-12207", "name": "iTLB multihit",
     "param": "kvm.nx_huge_pages=off", "impact": "Virtual machines only",
     "sys": "itlb_multihit",
     "text": "Splits large memory pages for guests. Off: a guest could freeze this PC."},
    {"id": "vmscape", "cve": "CVE-2025-40300", "name": "VMScape",
     "param": "vmscape=off", "impact": "Virtual machines only", "sys": "vmscape",
     "text": "Clears branch predictions after running a guest. Off: a guest could read "
             "memory of the virtual machine program."},
]


def mitigation_status(m):
    """(text, active) from the running kernel; active is None when unknown."""
    if m["sys"] is None:
        for t in read("/proc/cmdline").split():
            if t.startswith("i915.mitigations="):
                off = t.split("=", 1)[1]
                if off == "off" or "noresiduals" in off or "!residuals" in off:
                    return "Turned off at boot", False
        return "Active (kernel default)", True
    s = read("/sys/devices/system/cpu/vulnerabilities/" + m["sys"])
    if not s:
        return "Not reported by this kernel", None
    if s.startswith("Not affected"):
        return s, None
    return s, not s.startswith("Vulnerable") and "Processor vulnerable" not in s


# ---------------------------------------------------------------------- config

DEFAULT = {
    "version": 1,
    "displays": {"outputs": [], "login": True, "boot": True},
    "vga_unlock": True,
    "force_on": [],
    "custom_modes": [],
    "early_kms": False,
    "mitigations": {"all_off": False, "off": []},
    "gpu": {"fbc": "auto", "freq": "auto"},
    "xorg": {"driver": "modesetting", "tearfree": False, "triplebuffer": True},
    "mesa": {"vsync": "default", "glthread": "default", "throttling": True,
             "cache": "default", "gl_version": "default", "video": True},
}
CHOICES = {
    ("gpu", "fbc"): ("auto", "on", "off"),
    ("gpu", "freq"): ("auto", "max", "low"),
    ("xorg", "driver"): ("auto", "modesetting", "intel"),
    ("mesa", "vsync"): ("default", "off", "app-off", "app-on", "always"),
    ("mesa", "glthread"): ("default", "on", "off"),
    ("mesa", "cache"): ("default", "2G", "4G", "8G", "off"),
    ("mesa", "gl_version"): ("default", "3.3COMPAT", "4.3COMPAT", "4.5COMPAT",
                             "4.6COMPAT"),
}
CONNECTOR = re.compile(r"(VGA|DP|HDMI|HDMI-A|DVI-D|DVI-I|LVDS|eDP)-?\d{1,2}")


def _int(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError("%s must be a whole number from %d to %d" % (what, lo, hi))
    return v


def _hz(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 20 <= v <= 240:
        raise ValueError("refresh rate must be from 20 to 240 Hz")
    return round(float(v), 3)


def _bool(v, what):
    if not isinstance(v, bool):
        raise ValueError("%s must be true or false" % what)
    return v


def _connector(v):
    if not isinstance(v, str) or not CONNECTOR.fullmatch(v):
        raise ValueError("unknown connector name: %r" % (v,))
    return v


def validate(raw):
    """Return a clean config. Raises ValueError for anything unexpected.

    The root helper trusts only what comes out of here.
    """
    if not isinstance(raw, dict):
        raise ValueError("settings must be an object")
    cfg = copy.deepcopy(DEFAULT)
    try:
        for part in ("xorg", "mesa", "gpu"):
            for key, val in raw.get(part, {}).items():
                if key not in cfg[part]:
                    continue
                allowed = CHOICES.get((part, key))
                if allowed is None:
                    _bool(val, key)
                elif val not in allowed:
                    raise ValueError("%s: %r is not a valid choice" % (key, val))
                cfg[part][key] = val
        cfg["vga_unlock"] = _bool(raw.get("vga_unlock", True), "vga_unlock")
        cfg["early_kms"] = _bool(raw.get("early_kms", False), "early_kms")
        cfg["force_on"] = sorted({_connector(c) for c in raw.get("force_on", [])})[:8]
        for c in raw.get("custom_modes", [])[:32]:
            item = {"output": _connector(c["output"]), "w": _int(c["w"], 320, 4096, "width"),
                    "h": _int(c["h"], 200, 4096, "height"), "hz": _hz(c["hz"]),
                    "rb": _bool(c.get("rb", False), "rb")}
            custom_mode(item["w"], item["h"], item["hz"], item["rb"])
            cfg["custom_modes"].append(item)
        mit = raw.get("mitigations", {})
        known = [m["id"] for m in MITIGATIONS]
        cfg["mitigations"] = {"all_off": _bool(mit.get("all_off", False), "all_off"),
                              "off": [i for i in known if i in mit.get("off", [])]}
        dis = raw.get("displays", {})
        cfg["displays"]["login"] = _bool(dis.get("login", True), "login")
        cfg["displays"]["boot"] = _bool(dis.get("boot", True), "boot")
        for o in dis.get("outputs", [])[:8]:
            item = {"name": _connector(o["name"]), "enabled": _bool(o["enabled"], "enabled"),
                    "edid": o.get("edid") or "", "primary": _bool(o["primary"], "primary"),
                    "rb": _bool(o.get("rb", False), "rb")}
            if not re.fullmatch(r"[0-9a-f]{0,16}", item["edid"]):
                raise ValueError("bad monitor id")
            if item["enabled"]:
                item.update(w=_int(o["w"], 320, 4096, "width"),
                            h=_int(o["h"], 200, 4096, "height"), hz=_hz(o["hz"]),
                            x=_int(o["x"], 0, 16384, "x"), y=_int(o["y"], 0, 16384, "y"),
                            rotate=o["rotate"])
                if item["rotate"] not in ("normal", "left", "right", "inverted"):
                    raise ValueError("bad rotation")
            cfg["displays"]["outputs"].append(item)
    except (KeyError, TypeError, AttributeError) as err:
        raise ValueError("settings are damaged: %r" % (err,)) from err
    return cfg


def load_config():
    try:
        return validate(json.loads(read(CONFIG) or "{}"))
    except ValueError:
        return copy.deepcopy(DEFAULT)


def load_state():
    try:
        s = json.loads(read(STATE) or "{}")
        return s if isinstance(s, dict) else {}
    except ValueError:
        return {}


def kernel_params(cfg):
    """Every kernel option the settings need, in a fixed order."""
    out = []
    names = {norm(c): c for c in connectors()}

    def kernel_name(n):
        """X name to kernel name: VGA1 -> VGA-1, HDMI-1 -> HDMI-A-1."""
        if norm(n) in names:
            return names[norm(n)]
        n = re.sub(r"^(\D+?)-?(\d+)$", r"\1-\2", n)
        return re.sub(r"^HDMI-(\d)", r"HDMI-A-\1", n)

    forced = {norm(c) for c in cfg["force_on"]}
    done = set()
    if cfg["displays"]["boot"]:
        for o in cfg["displays"]["outputs"]:
            if o["enabled"]:
                done.add(norm(o["name"]))
                out.append("video=%s:%dx%dM%s@%d%s" % (
                    kernel_name(o["name"]), o["w"], o["h"], "R" if o["rb"] else "",
                    round(o["hz"]), "e" if norm(o["name"]) in forced else ""))
    out += ["video=%s:e" % kernel_name(c) for c in cfg["force_on"] if norm(c) not in done]
    if cfg["gpu"]["fbc"] != "auto":
        out.append("i915.enable_fbc=%d" % (cfg["gpu"]["fbc"] == "on"))
    mit = cfg["mitigations"]
    if mit["all_off"]:
        out += ["mitigations=off", "i915.mitigations=off"]
    else:
        out += [m["param"] for m in MITIGATIONS if m["id"] in mit["off"]]
    return out


# ---------------------------------------------------------------- system facts

def intel_card():
    """sysfs path of the Intel GPU, such as /sys/class/drm/card0, or None."""
    for p in sorted(glob.glob(path("/sys/class/drm/card[0-9]*"))):
        if re.search(r"card\d+$", p) and \
                os.path.basename(os.path.realpath(p + "/device/driver")) == "i915":
            return "/" + os.path.relpath(p, ROOT)
    return None


def connectors():
    """{kernel connector name: sysfs path} for the Intel GPU."""
    card = intel_card()
    if not card:
        return {}
    base = os.path.basename(card)
    out = {}
    for p in sorted(glob.glob(path(card) + "/" + base + "-*")):
        out[os.path.basename(p)[len(base) + 1:]] = "/" + os.path.relpath(p, ROOT)
    return out


def boot_loader_id():
    """What the firmware says started this system, e.g. 'systemd-boot 257'."""
    try:
        with open(path("/sys/firmware/efi/efivars/LoaderInfo-"
                       "4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"), "rb") as f:
            return f.read()[4:].decode("utf-16-le", "replace").strip("\0 ")
    except OSError:
        return ""


def frequencies():
    card = intel_card()
    out = {}
    if card:
        for key, f in (("now", "gt_act_freq_mhz"), ("min", "gt_min_freq_mhz"),
                       ("max", "gt_max_freq_mhz"), ("hw_min", "gt_RPn_freq_mhz"),
                       ("hw_base", "gt_RP1_freq_mhz"), ("hw_max", "gt_RP0_freq_mhz")):
            v = read(card + "/" + f)
            if v.isdigit():
                out[key] = int(v)
    return out


def _pick(text, *keys):
    rows = []
    for k in keys:
        m = re.search(r"^\s*%s\s*[:=]\s*(.+)$" % re.escape(k), text, re.M)
        if m:
            rows.append((k, m[1].strip()))
    return rows


def report():
    """[(section, [(name, value)])] for the Information page and --info."""
    out = []
    cpu = read("/proc/cpuinfo")
    rows = [("Computer", " ".join(filter(None, (
        read("/sys/class/dmi/id/sys_vendor"), read("/sys/class/dmi/id/product_version"),
        read("/sys/class/dmi/id/product_name")))) or "Unknown"),
        ("BIOS", read("/sys/class/dmi/id/bios_version") or "Unknown")]
    rows += [({"model name": "Processor", "microcode": "CPU microcode"}[k], v)
             for k, v in _pick(cpu, "model name", "microcode")]
    rows.append(("Kernel", os.uname().release))
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)', read("/etc/os-release"), re.M)
    rows.append(("System", m[1] if m else "Unknown"))
    rows.append(("Desktop", "%s on %s" % (os.environ.get("XDG_CURRENT_DESKTOP", "Unknown"),
                                          os.environ.get("XDG_SESSION_TYPE", "unknown"))))
    out.append(("Computer", rows))

    card = intel_card()
    if card:
        pci = "%s:%s" % (read(card + "/device/vendor")[2:], read(card + "/device/device")[2:])
        name = "Intel HD Graphics 2500" if pci == "8086:0152" else "Intel graphics"
        rows = [("Graphics", "%s (%s)" % (name, pci)), ("Kernel driver", "i915")]
        f = frequencies()
        if f:
            rows.append(("GPU speed", "%s MHz now, limits %s to %s MHz" % (
                f.get("now", "?"), f.get("min", "?"), f.get("max", "?"))))
        for k in ("enable_fbc",):
            v = read("/sys/module/i915/parameters/" + k)
            if v:
                rows.append(("Framebuffer compression", {"0": "Off", "1": "On"}.get(v, v)))
    else:
        rows = [("Graphics", "No Intel GPU with the i915 driver was found")]
    code, text = run(["xrandr", "--listproviders"])
    m = re.search(r"name:(\S.*)", text) if not code else None
    rows.append(("Xorg driver", m[1] if m else "Unknown"))
    code, text = run(["glxinfo", "-B"])
    rows += [(k.replace(" string", ""), v) for k, v in _pick(
        text, "OpenGL renderer string", "OpenGL core profile version string",
        "OpenGL version string", "Accelerated", "Video memory")] if not code else \
        [("OpenGL", text.strip().splitlines()[0] if text.strip() else "Unavailable")]
    out.append(("Graphics driver", rows))

    rows = []
    code, text = run(["vulkaninfo", "--summary"])
    dev = _pick(text, "deviceName", "apiVersion", "driverInfo") if not code else []
    rows.append(("Vulkan", ", ".join(v for _, v in dev) or "Unavailable"))
    code, text = run(["vainfo"])
    drv = _pick(text, "vainfo: Driver version") if not code else []
    rows.append(("Video decoding (VA-API)", drv[0][1] if drv else "Unavailable"))
    codecs = sorted({c for c in re.findall(r"VAProfile([A-Za-z0-9]+?)(?=Simple|Main|High|"
                     r"Constrained|Advanced|Baseline|Stereo|Multiview|Version)", text)})
    if codecs and not code:
        rows.append(("Video formats", ", ".join(codecs)))
    out.append(("3D and video", rows))

    rows = []
    for n, p in connectors().items():
        modes = read(p + "/modes").splitlines()
        rows.append((n, "%s, %s" % (read(p + "/status") or "unknown",
                                    "%d modes reported" % len(modes) if modes else "no modes")))
    try:
        for o in outputs():
            if o.connected:
                c = o.current
                rows.append((o.name + " in X", "%s, %s" % (
                    o.label, "%dx%d at %.2f Hz" % (c.w, c.h, c.hz) if c else "off")))
    except RuntimeError:
        pass
    out.append(("Displays", rows or [("Displays", "None found")]))

    state = load_state()
    rows = [("Boot loader", boot_loader_id() or state.get("boot", "") or "Unknown"),
            ("Kernel options now", read("/proc/cmdline") or "Unknown"),
            ("Options set by this app", " ".join(state.get("params", [])) or "None")]
    out.append(("Startup", rows))

    rows = [(m["name"], mitigation_status(m)[0]) for m in MITIGATIONS]
    out.append(("Security fixes", rows))

    if shutil.which("pacman"):
        _, text = run(["pacman", "-Q", "mesa", "vulkan-intel", "libva-intel-driver",
                       "xorg-server", "xf86-video-intel", "intel-ucode"])
        rows = [tuple(l.split(" ", 1)) for l in text.splitlines()
                if " " in l and not l.startswith("error")]
        out.append(("Driver packages", rows))
    return out


def report_text():
    lines = ["HD 2500 Control %s report" % VERSION]
    for title, rows in report():
        lines += ["", "[%s]" % title] + ["%-26s %s" % (k + ":", v) for k, v in rows]
    return "\n".join(lines) + "\n"
