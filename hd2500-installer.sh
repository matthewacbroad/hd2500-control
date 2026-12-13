#!/bin/sh
# HD 2500 Control installer, version 1.0.0
#
# For Lenovo ThinkCentre M92p, Intel Core i5-3470, Intel HD Graphics 2500
# (8086:0152), EndeavourOS or Arch Linux, Xfce 4.20, X11 and SDDM.
#
# Everything is inside this file. Drivers come from the official Arch packages.
#
#   sh hd2500-installer.sh               install or update
#   sh hd2500-installer.sh --uninstall   undo everything except packages
#   sh hd2500-installer.sh --help        all options

set -eu
umask 022

ROOT=""
YES=0
FORCE=0
PACKAGES=1
ACTION=install
LIB=/usr/lib/hd2500-control

# Needed for the app to work at all.
REQUIRED="mesa xorg-server xorg-xrandr python python-gobject gtk3 polkit"
# Drivers and tools. A missing one is skipped with a warning.
OPTIONAL="vulkan-intel libva-intel-driver libvdpau-va-gl xf86-video-intel intel-ucode
mesa-utils vulkan-tools libva-utils intel-gpu-tools polkit-gnome"
LIB32="lib32-mesa lib32-vulkan-intel lib32-libva-intel-driver"

say() { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

ask() {
    [ "$YES" = 1 ] && return 0
    printf '%s [y/N] ' "$1"
    read -r answer </dev/tty || return 1
    case $answer in [Yy]*) return 0 ;; *) return 1 ;; esac
}

usage() {
    cat <<'HD2500_USAGE'
Usage: sh hd2500-installer.sh [options]

  --uninstall     remove the app and undo its system changes
  --no-packages   do not install or check packages
  --force         install even when the Intel HD 2500 is not found
  -y, --yes       answer yes to every question
  -h, --help      show this help
HD2500_USAGE
}

# put PATH MODE: write standard input to PATH in one step
put() {
    mkdir -p "$ROOT$(dirname "$1")"
    cat >"$ROOT$1.hd2500-new"
    chmod "$2" "$ROOT$1.hd2500-new"
    mv -f "$ROOT$1.hd2500-new" "$ROOT$1"
}

helper() {
    if [ -n "$ROOT" ]; then
        python3 -I "$ROOT$LIB/helper" --root "$ROOT" "$@"
    else
        "$LIB/helper" "$@"
    fi
}

# ---------------------------------------------------------------------- checks

gpu_found() {
    for d in /sys/bus/pci/devices/*; do
        [ "$(cat "$d/vendor" 2>/dev/null)" = 0x8086 ] || continue
        [ "$(cat "$d/device" 2>/dev/null)" = 0x0152 ] && return 0
    done
    return 1
}

check_system() {
    step "Checking this computer"
    command -v pacman >/dev/null 2>&1 || die "pacman was not found. This installer is for EndeavourOS and Arch Linux."
    if gpu_found; then
        say "Intel HD Graphics 2500 (8086:0152) found."
    elif [ "$FORCE" = 1 ]; then
        warn "Intel HD Graphics 2500 was not found. Continuing because of --force."
    else
        die "Intel HD Graphics 2500 (8086:0152) was not found, so nothing was changed. Use --force to install anyway."
    fi
    for word in $(cat /proc/cmdline); do
        case $word in
            nomodeset | i915.modeset=0)
                warn "The kernel option '$word' turns the Intel driver off. Remove it from your boot options, or no resolution setting can work." ;;
        esac
    done
    dm=$(readlink /etc/systemd/system/display-manager.service 2>/dev/null || true)
    case $dm in
        *sddm*) ;;
        *) warn "SDDM is not the active login screen. The saved resolution is then applied after login only." ;;
    esac
    for f in /etc/X11/xorg.conf /etc/X11/xorg.conf.d/*.conf; do
        [ -f "$f" ] || continue
        case $f in *hd2500-control*) continue ;; esac
        if grep -Eqi '^[[:space:]]*Driver[[:space:]]+"(intel|modesetting|fbdev|vesa)"' "$f"; then
            warn "$f also chooses a graphics driver and can override this app."
        fi
    done
}

check_sddm() {
    for f in "$ROOT"/etc/sddm.conf "$ROOT"/etc/sddm.conf.d/*.conf; do
        [ -f "$f" ] || continue
        case $f in *hd2500-control*) continue ;; esac
        if grep -Eq '^[[:space:]]*DisplayServer[[:space:]]*=[[:space:]]*wayland' "$f"; then
            warn "$f runs the login screen on Wayland. Saved resolutions work there only with X11."
        fi
    done
    if [ -f "$ROOT/etc/sddm.conf" ] && grep -Eq '^[[:space:]]*DisplayCommand[[:space:]]*=' "$ROOT/etc/sddm.conf"; then
        warn "/etc/sddm.conf sets its own DisplayCommand. Remove that line to use the saved resolution at the login screen."
    fi
}

# -------------------------------------------------------------------- packages

install_packages() {
    step "Installing drivers and tools"
    wanted=$REQUIRED
    for p in $REQUIRED; do
        pacman -Si "$p" >/dev/null 2>&1 || pacman -Qi "$p" >/dev/null 2>&1 ||
            die "The package $p is not available. Run 'sudo pacman -Syu', then try again."
    done
    extra=$OPTIONAL
    if pacman-conf --repo-list 2>/dev/null | grep -qx multilib; then
        extra="$extra $LIB32"
    fi
    for p in $extra; do
        if pacman -Si "$p" >/dev/null 2>&1; then
            wanted="$wanted $p"
        else
            warn "The package $p is not available and was skipped."
        fi
    done
    flags=""
    [ "$YES" = 1 ] && flags=--noconfirm
    # shellcheck disable=SC2086
    if ! pacman -S --needed $flags $wanted; then
        say ""
        say "The packages could not be installed. Usually the system needs an update first."
        ask "Update the whole system now (pacman -Syu) and install them?" ||
            die "Stopped. Nothing else was changed."
        # shellcheck disable=SC2086
        pacman -Syu --needed $flags $wanted || die "pacman failed. Nothing else was changed."
    fi
}

# ----------------------------------------------------------------------- files

write_files() {
    step "Installing the app"
    put /usr/lib/hd2500-control/common.py 644 <<'HD2500_END'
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
HD2500_END
    put /usr/lib/hd2500-control/helper 755 <<'HD2500_END'
#!/usr/bin/python3 -I
"""Root helper for HD 2500 Control. Started through pkexec, systemd or sudo.

  helper apply    read settings (JSON) from standard input and install them
  helper detect   ask the GPU to look at every connector again
  helper boot     start-up tasks, run by hd2500-control.service
  helper reset    back to safe defaults, keeping the app installed
  helper remove   undo every system change, used by the uninstaller
"""
import glob
import json
import os
import re
import shutil
import sys
import time

LIB = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, LIB)
import common as c  # noqa: E402

BACKUP = "/var/lib/hd2500-control/backup"
HEADER = "# Written by HD 2500 Control. Changes here are overwritten.\n"
BEGIN, END = "# >>> hd2500-control >>>", "# <<< hd2500-control <<<"
TESTING = False


def say(text):
    print(text, flush=True)


def write(p, text, mode=0o644):
    """Replace a file in one step, so a crash never leaves half a file."""
    full = c.path(p)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    tmp = full + ".hd2500-new"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if os.path.exists(full):
        mode = os.stat(full).st_mode & 0o777
    os.chmod(tmp, mode)
    os.replace(tmp, full)


def content(p):
    try:
        with open(c.path(p), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def put(p, text):
    """Write, or delete when text is None. Returns True when something changed."""
    if content(p) == text:
        return False
    if text is None:
        os.unlink(c.path(p))
    else:
        write(p, text)
    return True


def backup(p):
    dst = c.path(BACKUP + p)
    if os.path.exists(c.path(p)) and not os.path.exists(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(c.path(p), dst)


def tool(args):
    """Run a system tool; in tests only note that it would have run."""
    say("Running: " + " ".join(args))
    if TESTING:
        with open(c.path("/commands.log"), "a", encoding="utf-8") as f:
            f.write(" ".join(args) + "\n")
        return os.environ.get("HD2500_FAIL") != args[0]
    code, text = c.run(args, timeout=900)
    if code:
        say(text.strip()[-2000:])
    return code == 0


def have(name):
    if TESTING:
        return os.path.exists(c.path("/usr/bin/" + name))
    return shutil.which(name) is not None


# ----------------------------------------------------------------- boot loader

def entry_files():
    out = []
    for d in ("/boot", "/efi", "/boot/efi"):
        for p in sorted(glob.glob(c.path(d + "/loader/entries/*.conf"))):
            text = open(p, encoding="utf-8", errors="replace").read()
            # The fallback entry stays untouched as a way back in.
            if re.search(r"^options\s", text, re.M) and "fallback" not in p:
                out.append("/" + os.path.relpath(p, c.ROOT))
    return out


def uki_preset():
    return any(re.search(r"^\s*\w+_uki=", open(p, encoding="utf-8").read(), re.M)
               for p in glob.glob(c.path("/etc/mkinitcpio.d/*.preset")))


def boot_kind():
    ident = c.boot_loader_id().lower()
    grub = have("grub-mkconfig") and content("/etc/default/grub") is not None \
        and os.path.exists(c.path("/boot/grub/grub.cfg"))
    if grub and (not ident or "grub" in ident):
        return "grub"
    if "limine" in ident or "refind" in ident:
        return None
    if have("reinstall-kernels"):
        return "kernel-install"
    if content("/etc/kernel/cmdline") is not None and have("mkinitcpio") and uki_preset():
        return "uki"
    if entry_files():
        return "entries"
    return "grub" if grub else None


def edit_line(line, old, new):
    """Drop our old options and add the new ones. Other options stay as they are."""
    for t in old:
        line = re.sub(r"(?<!\S)%s(?!\S)[ \t]*" % re.escape(t), "", line)
    line = line.rstrip()
    have_now = line.split()
    added = [t for t in new if t not in have_now]
    return " ".join([line] + added).strip() if added else line, added


def set_boot_params(new, old):
    """Put options on the kernel command line. Returns (kind, managed, ok)."""
    kind = boot_kind()
    if kind is None:
        return None, [], True       # the app lists the options to add by hand
    saved, managed = {}, []

    def change(p, text):
        saved[p] = content(p)
        backup(p)
        return put(p, text)

    changed = False
    if kind == "grub":
        p = "/etc/default/grub"
        text = re.sub(r"\n?%s.*?%s\n?" % (re.escape(BEGIN), re.escape(END)), "\n",
                      content(p), flags=re.S).rstrip("\n") + "\n"
        if new:
            text += '\n%s\nGRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT} %s"\n%s\n' \
                % (BEGIN, " ".join(new), END)
        managed = list(new)
        if text != content(p):
            changed = change(p, text)
        rebuild = ["grub-mkconfig", "-o", "/boot/grub/grub.cfg"]
    elif kind in ("kernel-install", "uki"):
        p = "/etc/kernel/cmdline"
        line = content(p)
        if line is None:        # kernel-install then uses the running command line
            line = " ".join(t for t in c.read("/proc/cmdline").split()
                            if not re.match(r"(initrd|BOOT_IMAGE)=|hd2500\.safe$", t))
        text, managed = edit_line(" ".join(line.split("\n")), old, new)
        if text.strip() != (content(p) or "").strip() and (new or old):
            changed = change(p, text + "\n")
        rebuild = ["reinstall-kernels"] if kind == "kernel-install" else ["mkinitcpio", "-P"]
    else:
        found = set()
        for p in entry_files():
            lines = content(p).split("\n")
            for i, line in enumerate(lines):
                if re.match(r"options\s", line):
                    lines[i], added = edit_line(line, old, new)
                    found |= set(added)
                    break
            text = "\n".join(lines)
            if text != content(p):
                changed |= change(p, text)
        managed = [t for t in new if t in found]
        rebuild = None
    if changed and rebuild and not tool(rebuild):
        say("The boot menu could not be rebuilt, so the old boot options were put back.")
        for p, text in saved.items():
            put(p, text)
        return kind, old, False
    return kind, managed, True


def rebuild_initramfs():
    if have("mkinitcpio") and glob.glob(c.path("/etc/mkinitcpio.d/*.preset")):
        return tool(["mkinitcpio", "-P"])
    for name in ("reinstall-kernels", "dracut-rebuild"):
        if have(name):
            return tool([name])
    if have("dracut"):
        return tool(["dracut", "--regenerate-all", "--force"])
    say("No initramfs tool was found.")
    return False


# ------------------------------------------------------------- generated files

def xorg_conf(x):
    if x["driver"] == "auto":
        return None
    if x["driver"] == "modesetting":
        opts = [("AccelMethod", "glamor"), ("PageFlip", "true")]
    else:
        opts = [("AccelMethod", "sna"), ("DRI", "3"),
                ("TearFree", str(x["tearfree"]).lower()),
                ("TripleBuffer", str(x["triplebuffer"]).lower())]
    # MatchDriver means this has no effect on a computer without an Intel GPU.
    return HEADER + 'Section "OutputClass"\n    Identifier "HD 2500 Control"\n' \
        '    MatchDriver "i915"\n    Driver "%s"\n' % x["driver"] + \
        "".join('    Option "%s" "%s"\n' % o for o in opts) + "EndSection\n"


def drirc(m):
    opts = []
    vs = {"off": 0, "app-off": 1, "app-on": 2, "always": 3}.get(m["vsync"])
    if vs is not None:
        opts.append(("vblank_mode", vs))
    if m["glthread"] != "default":
        opts.append(("mesa_glthread", "true" if m["glthread"] == "on" else "false"))
    if not m["throttling"]:
        opts.append(("disable_throttling", "true"))
    if not opts:
        return None
    return '<?xml version="1.0"?>\n<!-- Written by HD 2500 Control -->\n<driconf>\n' \
        '  <device>\n    <application name="Default">\n' + \
        "".join('      <option name="%s" value="%s" />\n' % o for o in opts) + \
        "    </application>\n  </device>\n</driconf>\n"


def profile(m):
    env = []
    if m["cache"] == "off":
        env.append("MESA_SHADER_CACHE_DISABLE=true")
    elif m["cache"] != "default":
        env.append("MESA_SHADER_CACHE_MAX_SIZE=" + m["cache"])
    if m["gl_version"] != "default":
        glsl = {"3.3": "330", "4.3": "430", "4.5": "450", "4.6": "460"}
        env += ["MESA_GL_VERSION_OVERRIDE=" + m["gl_version"],
                "MESA_GLSL_VERSION_OVERRIDE=" + glsl[m["gl_version"][:3]]]
    if m["video"]:
        # HD 2500 needs the older i965 driver; the newer iHD one starts at Broadwell.
        env += ["LIBVA_DRIVER_NAME=i965", "VDPAU_DRIVER=va_gl"]
    return HEADER + "".join("export %s\n" % e for e in env) if env else None


# ---------------------------------------------------------------- live changes

def sysfs(p, value):
    try:
        with open(c.path(p), "w", encoding="ascii") as f:
            f.write(str(value))
        return True
    except OSError as err:
        say("%s: %s" % (p, err.strerror))
        return False


def set_frequency(choice):
    card, f = c.intel_card(), c.frequencies()
    if not card or "hw_min" not in f or "hw_max" not in f:
        return
    low, high = f["hw_min"], f["hw_max"]
    if choice == "max":
        low = high
    elif choice == "low":
        high = f.get("hw_base", low)
    # The driver refuses min above max, so open the range before narrowing it.
    sysfs(card + "/gt_min_freq_mhz", f["hw_min"])
    sysfs(card + "/gt_max_freq_mhz", high)
    sysfs(card + "/gt_min_freq_mhz", low)


def live(cfg):
    set_frequency(cfg["gpu"]["freq"])
    forced = {c.norm(n) for n in cfg["force_on"]}
    for name, p in c.connectors().items():
        if c.norm(name) in forced:
            sysfs(p + "/status", "on")


def detect():
    forced = {c.norm(n) for n in c.load_config()["force_on"]}
    for name, p in c.connectors().items():
        sysfs(p + "/status", "on" if c.norm(name) in forced else "detect")
        say("%s: %s" % (name, c.read(p + "/status")))


def apply(cfg):
    old = c.load_config()
    state = c.load_state()
    write(c.CONFIG, json.dumps(cfg, indent=2) + "\n")

    relogin = put(c.XORG_CONF, xorg_conf(cfg["xorg"]))
    relogin |= put(c.DRIRC, drirc(cfg["mesa"]))
    relogin |= put(c.PROFILE, profile(cfg["mesa"]))

    ok = True
    early = cfg["early_kms"]
    files = [(c.DRACUT_CONF, "/etc/dracut.conf.d", 'force_drivers+=" i915 "\n'),
             (c.MKINIT_CONF, "/etc/mkinitcpio.conf.d", "MODULES+=(i915)\n")]
    changed = False
    for p, folder, text in files:
        if os.path.isdir(c.path(folder)) or not early:
            changed |= put(p, HEADER + text if early else None)
    if changed and not rebuild_initramfs():
        ok = False
        for p, _, _ in files:
            put(p, None)
        cfg["early_kms"] = False
        write(c.CONFIG, json.dumps(cfg, indent=2) + "\n")
        say("The early graphics start was not enabled.")

    params = c.kernel_params(cfg)
    kind, managed, done = set_boot_params(params, state.get("params", []))
    ok &= done
    reboot = changed or (done and managed != state.get("params", []))
    if kind is None and params:
        say("This boot loader is not supported. Add these kernel options yourself:\n  "
            + " ".join(params))
    write(c.STATE, json.dumps({"boot": kind or "", "params": managed,
                               "manual": params if kind is None else []}, indent=2) + "\n")

    for name in set(old["force_on"]) - set(cfg["force_on"]):
        p = {c.norm(k): v for k, v in c.connectors().items()}.get(c.norm(name))
        if p:
            sysfs(p + "/status", "detect")
    live(cfg)
    # A machine-readable last line for the app.
    say("RESULT " + json.dumps({"ok": bool(ok), "reboot": bool(reboot),
                                "relogin": bool(relogin), "boot": kind or "",
                                "manual": params if kind is None else []}))
    return 0 if ok else 1


def boot():
    safe = c.safe_mode()
    aside = c.XORG_CONF + ".off"
    if safe and os.path.exists(c.path(c.XORG_CONF)):
        os.replace(c.path(c.XORG_CONF), c.path(aside))
    elif not safe and os.path.exists(c.path(aside)):
        os.replace(c.path(aside), c.path(c.XORG_CONF))
    if safe:
        say("Safe mode: settings skipped.")
        return 0
    for _ in range(25):                     # i915 may still be loading
        if c.intel_card():
            break
        time.sleep(0.2)
    live(c.load_config())
    return 0


def remove():
    state = c.load_state()
    for p in (c.XORG_CONF, c.XORG_CONF + ".off", c.DRIRC, c.PROFILE):
        put(p, None)
    early = [put(p, None) for p in (c.DRACUT_CONF, c.MKINIT_CONF)]
    ok = rebuild_initramfs() if any(early) else True
    if state.get("params") or BEGIN in (content("/etc/default/grub") or ""):
        ok &= set_boot_params([], state.get("params", []))[2]
    live(c.validate({}))
    if ok:
        for p in (c.CONFIG, c.STATE):
            put(p, None)
    return 0 if ok else 1


def main(argv):
    global TESTING
    # --root exists for the tests and is refused for pkexec callers.
    if len(argv) > 2 and argv[1] == "--root" and "PKEXEC_UID" not in os.environ:
        c.ROOT, TESTING = os.path.abspath(argv[2]), True
        argv = argv[:1] + argv[3:]
    cmd = argv[1] if len(argv) == 2 else ""
    if not TESTING and os.geteuid() != 0 and cmd:
        say("This needs administrator rights.")
        return 1
    if cmd == "apply":
        try:
            return apply(c.validate(json.loads(sys.stdin.read(1 << 20))))
        except ValueError as err:
            say("Settings refused: %s" % err)
            return 2
    if cmd == "detect":
        return detect() or 0
    if cmd == "boot":
        return boot()
    if cmd == "reset":
        return apply(c.validate({}))
    if cmd == "remove":
        return remove()
    say(__doc__)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))
HD2500_END
    put /usr/lib/hd2500-control/app.py 644 <<'HD2500_END'
"""HD 2500 Control: settings app and Xfce Settings Manager panel."""
import copy
import json
import os
import shutil
import subprocess
import sys
import threading

LIB = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, LIB)
import common as c  # noqa: E402

HELPER = "/usr/lib/hd2500-control/helper"
REVERT_SECONDS = 15


def command_line(argv):
    """Options that need no window. Returns an exit code, or None for the GUI."""
    if "--version" in argv:
        print("HD 2500 Control", c.VERSION)
        return 0
    if "--info" in argv:
        print(c.report_text(), end="")
        return 0
    if "--apply-saved" in argv:
        if "--session" in argv:         # let Xfce load its own display profile first
            import time
            time.sleep(3)
        try:
            code, notes = c.apply_saved()
        except RuntimeError as err:
            code, notes = 1, [str(err)]
        for n in notes:
            print("hd2500-control:", n, file=sys.stderr)
        return code
    if "--help" in argv or "-h" in argv:
        print("Usage: hd2500-control [--info | --apply-saved | --version]\n"
              "Without options, the settings window opens.")
        return 0
    return None


if __name__ == "__main__":
    _code = command_line(sys.argv[1:])
    if _code is not None:
        sys.exit(_code)

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

ROTATIONS = [("normal", "Normal"), ("left", "Turned left"), ("right", "Turned right"),
             ("inverted", "Upside down")]
PLACES = [("right", "Right of"), ("left", "Left of"), ("above", "Above"),
          ("below", "Below"), ("same", "Same picture as")]


def ratio(w, h):
    for a, b in ((4, 3), (5, 4), (16, 9), (16, 10), (5, 3), (3, 2), (21, 9)):
        if abs(w / h - a / b) < 0.012:
            return "%d:%d" % (a, b)
    return ""


def label(text, wrap=False, dim=False, bold=False, select=False):
    w = Gtk.Label(label=text, xalign=0)
    if wrap:
        w.set_line_wrap(True)
        w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        w.set_max_width_chars(60)
    if dim:
        w.get_style_context().add_class("dim-label")
    if bold:
        a = Pango.AttrList()
        a.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
        w.set_attributes(a)
    w.set_selectable(select)
    return w


def combo(items, active=None, changed=None):
    w = Gtk.ComboBoxText()
    for key, text in items:
        w.append(str(key), text)
    w.set_active_id(str(active))
    if w.get_active() < 0 and items:
        w.set_active(0)
    if changed:
        w.connect("changed", changed)
    return w


def page():
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, border_width=12)
    scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
    scroll.add(box)
    return scroll, box


def section(parent, title):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.pack_start(label(title, bold=True), False, False, 0)
    grid = Gtk.Grid(column_spacing=12, row_spacing=8, margin_start=12)
    box.pack_start(grid, False, False, 0)
    parent.pack_start(box, False, False, 0)
    grid.rows = 0
    return grid


def row(grid, title, widget, hint=None):
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True,
                   valign=Gtk.Align.CENTER)
    name = label(title, wrap=True)
    name.set_mnemonic_widget(widget)
    text.pack_start(name, False, False, 0)
    if hint:
        text.pack_start(label(hint, wrap=True, dim=True), False, False, 0)
    widget.set_halign(Gtk.Align.END)
    widget.set_valign(Gtk.Align.CENTER)
    widget.get_accessible().set_name(title)
    grid.attach(text, 0, grid.rows, 1, 1)
    grid.attach(widget, 1, grid.rows, 1, 1)
    grid.rows += 1
    return widget


class OutputCard:
    """Controls for one connected display."""

    def __init__(self, ui, out, others):
        self.ui, self.out = ui, out
        self.modes = [m for m in c.all_modes(out, ui.cfg) if not m.interlaced]
        self.modes.sort(key=lambda m: (-m.w * m.h, -m.w, -m.hz))
        self.grid = section(ui.cards, "%s – %s" % (out.name, out.label))
        cur = out.current or next((m for m in self.modes if m.preferred),
                                  self.modes[0] if self.modes else None)
        self.enabled = row(self.grid, "Use this display",
                           Gtk.Switch(active=out.enabled))
        self.primary = row(self.grid, "Main display (panel and login box)",
                           Gtk.RadioButton.new_from_widget(ui.primary_group))
        ui.primary_group = ui.primary_group or self.primary
        self.primary.set_active(out.primary)
        sizes, seen = [], set()
        for m in self.modes:
            if (m.w, m.h) in seen:
                continue
            seen.add((m.w, m.h))
            group = [x for x in self.modes if (x.w, x.h) == (m.w, m.h)]
            r = ratio(m.w, m.h)
            text = "%d × %d" % (m.w, m.h) + (" (%s)" % r if r else "")
            if any(x.preferred for x in group):
                text += " – recommended"
            elif all(c.fits_monitor(x, out.edid) is False for x in group):
                text += " – beyond this monitor"
            sizes.append(("%dx%d" % (m.w, m.h), text))
        self.size = row(self.grid, "Resolution", combo(
            sizes, "%dx%d" % (cur.w, cur.h) if cur else None, self.fill_rates))
        self.rate = row(self.grid, "Refresh rate", Gtk.ComboBoxText())
        self.fill_rates(want=cur)
        self.rotate = row(self.grid, "Rotation", combo(ROTATIONS, out.rotate))
        self.place = self.ref = None
        if others:
            box = Gtk.Box(spacing=6)
            self.place = combo([("keep", "Keep current place")] + PLACES, "keep")
            self.ref = combo([(o.name, o.name) for o in others], others[0].name)
            box.pack_start(self.place, False, False, 0)
            box.pack_start(self.ref, False, False, 0)
            row(self.grid, "Position", box)
            self.place.connect("changed", lambda w: self.ref.set_sensitive(
                w.get_active_id() != "keep"))
            self.ref.set_sensitive(False)

    def fill_rates(self, _widget=None, want=None):
        self.rate.remove_all()
        size = self.size.get_active_id()
        self.rates = [m for m in self.modes if "%dx%d" % (m.w, m.h) == size]
        best = None
        for i, m in enumerate(self.rates):
            text = "%.2f Hz" % m.hz
            if m.rb:
                text += ", reduced blanking"
            if m.preferred:
                text += " – recommended"
            elif c.fits_monitor(m, self.out.edid) is False:
                text += " – beyond this monitor"
            self.rate.append(str(i), text)
            if best is None or (m is want) or (want is None and (
                    m.preferred or (not self.rates[best].preferred and
                                    abs(m.hz - 60) < abs(self.rates[best].hz - 60)))):
                best = i
        if best is not None:
            self.rate.set_active(best)

    def mode(self):
        i = self.rate.get_active()
        return self.rates[i] if i >= 0 else None

    def wanted(self):
        m = self.mode()
        out = {"name": self.out.name, "edid": self.out.edid.get("id", ""),
               "enabled": self.enabled.get_active() and m is not None,
               "primary": self.primary.get_active(), "rb": bool(m and m.rb)}
        if out["enabled"]:
            out.update(w=m.w, h=m.h, hz=round(m.hz, 3), x=self.out.x, y=self.out.y,
                       rotate=self.rotate.get_active_id())
        return out


def arrange(cards, wanted):
    """Turn 'right of VGA-1' choices into coordinates that start at 0,0."""
    by_name = {w["name"]: w for w in wanted if w["enabled"]}

    def size(w):
        return (w["h"], w["w"]) if w["rotate"] in ("left", "right") else (w["w"], w["h"])

    todo = [k for k in cards if k.place and k.out.name in by_name and
            k.place.get_active_id() != "keep" and k.ref.get_active_id() in by_name]
    moving = {k.out.name for k in todo}
    while todo:
        # Place displays whose reference is settled first; break loops by taking one.
        k = next((x for x in todo if x.ref.get_active_id() not in moving), todo[0])
        todo.remove(k)
        moving.discard(k.out.name)
        w, r = by_name[k.out.name], by_name[k.ref.get_active_id()]
        (ww, wh), (rw, rh) = size(w), size(r)
        w["x"], w["y"] = {"right": (r["x"] + rw, r["y"]), "left": (r["x"] - ww, r["y"]),
                          "above": (r["x"], r["y"] - wh), "below": (r["x"], r["y"] + rh),
                          "same": (r["x"], r["y"])}[k.place.get_active_id()]
    if by_name:
        dx = min(w["x"] for w in by_name.values())
        dy = min(w["y"] for w in by_name.values())
        for w in by_name.values():
            w["x"] -= dx
            w["y"] -= dy
    return wanted


class App:
    def __init__(self, socket=None):
        self.cfg = c.load_config()
        self.cards_list, self.busy = [], False
        if socket:
            self.win = Gtk.Plug.new(socket)
            # Leave when Settings Manager closes the panel.
            self.win.connect("notify::embedded", lambda w, _p:
                             None if w.get_embedded() else Gtk.main_quit())
        else:
            self.win = Gtk.Window(title="Intel HD 2500 Graphics",
                                  icon_name="video-display")
            self.win.set_default_size(760, 640)
        self.win.connect("destroy", Gtk.main_quit)
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.win.add(outer)

        self.bar = Gtk.InfoBar(no_show_all=True, show_close_button=True)
        self.bar_text = label("", wrap=True)
        self.bar_text.show()
        self.bar.get_content_area().add(self.bar_text)
        self.bar.connect("response", lambda b, _r: b.hide())
        outer.pack_start(self.bar, False, False, 0)

        self.book = Gtk.Notebook(show_border=False)
        outer.pack_start(self.book, True, True, 0)
        for title, build in (("Displays", self.page_displays), ("3D graphics", self.page_3d),
                             ("Speed and security", self.page_speed),
                             ("Startup", self.page_startup),
                             ("Information", self.page_info)):
            self.book.append_page(build(), Gtk.Label(label=title))

        actions = Gtk.Box(spacing=6, border_width=8)
        self.spinner = Gtk.Spinner()
        self.status = label("", dim=True)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.apply_button = Gtk.Button(label="_Apply and save", use_underline=True)
        self.apply_button.get_style_context().add_class("suggested-action")
        self.apply_button.connect("clicked", self.on_apply)
        actions.pack_start(self.spinner, False, False, 0)
        actions.pack_start(self.status, True, True, 0)
        actions.pack_end(self.apply_button, False, False, 0)
        outer.pack_end(actions, False, False, 0)

        if c.intel_card() is None:
            self.message("No Intel graphics were found on this computer. The settings are "
                         "made for the Intel HD Graphics 2500.", Gtk.MessageType.WARNING)
        elif c.safe_mode():
            self.message("Safe mode is on (hd2500.safe), so saved settings were skipped "
                         "at startup.", Gtk.MessageType.WARNING)
        screen = Gdk.Screen.get_default()
        if screen:
            screen.connect("monitors-changed", lambda _s: self.busy or self.load_displays())

    # ---------------------------------------------------------------- helpers

    def message(self, text, kind=Gtk.MessageType.INFO):
        self.bar.set_message_type(kind)
        self.bar_text.set_text(text)
        self.bar.show()

    def parent(self):
        return self.win if isinstance(self.win, Gtk.Window) and \
            not isinstance(self.win, Gtk.Plug) else None

    def ask(self, title, text, yes, kind=Gtk.MessageType.WARNING):
        d = Gtk.MessageDialog(transient_for=self.parent(), modal=True, message_type=kind,
                              text=title, secondary_text=text)
        d.add_button("Cancel", Gtk.ResponseType.CANCEL)
        d.add_button(yes, Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)
        answer = d.run()
        d.destroy()
        return answer == Gtk.ResponseType.OK

    def work(self, text, job, done):
        """Run job() in a thread, then done(result) in the window."""
        self.busy = True
        self.apply_button.set_sensitive(False)
        self.status.set_text(text)
        self.spinner.start()

        def finish(result):
            self.busy = False
            self.apply_button.set_sensitive(True)
            self.status.set_text("")
            self.spinner.stop()
            done(result)
            return False

        def thread():
            try:
                result = job()
            except Exception as err:    # shown to the user, never lost
                result = err
            GLib.idle_add(finish, result)
        threading.Thread(target=thread, daemon=True).start()

    @staticmethod
    def root(command, text=None):
        try:
            r = subprocess.run(["pkexec", HELPER, command], input=text or "", text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except FileNotFoundError:
            return 127, "pkexec is not installed. Install the polkit package."
        if r.returncode == 126:
            return 126, "The password request was cancelled, so nothing was saved."
        if r.returncode == 127 and "agent" in r.stdout.lower():
            return 127, "No password window is available. Start polkit-gnome, then try again."
        return r.returncode, r.stdout

    # --------------------------------------------------------------- displays

    def page_displays(self):
        scroll, box = page()
        self.cards = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.pack_start(self.cards, False, False, 0)
        buttons = Gtk.Box(spacing=6)
        for text, func in (("_Detect displays", self.on_detect),
                           ("Add _resolution…", self.on_custom)):
            b = Gtk.Button(label=text, use_underline=True)
            b.connect("clicked", func)
            buttons.pack_start(b, False, False, 0)
        box.pack_start(buttons, False, False, 0)
        g = section(box, "Saved resolution")
        self.at_login = row(g, "Use at the login screen and on the desktop",
                            Gtk.Switch(active=self.cfg["displays"]["login"]))
        self.at_boot = row(g, "Use while the kernel starts",
                           Gtk.Switch(active=self.cfg["displays"]["boot"]),
                           "Sets the video= option for each display.")
        g = section(box, "VGA")
        self.unlock = row(g, "Offer all VGA resolutions",
                          Gtk.Switch(active=self.cfg["vga_unlock"]),
                          "Up to 2048 × 1536 at 75 Hz, even when the monitor or cable reports "
                          "nothing. 2560-wide modes are beyond Intel's specification.")
        self.unlock.connect("notify::active", self.on_unlock)
        self.load_displays()
        return scroll

    def load_displays(self):
        for w in self.cards.get_children():
            w.destroy()
        self.cards_list, self.primary_group, self.force = [], None, {}
        try:
            self.outs = c.outputs()
        except RuntimeError as err:
            self.outs = []
            self.cards.pack_start(label("The displays could not be read: %s" % err,
                                        wrap=True), False, False, 0)
        live = [o for o in self.outs if o.connected]
        for o in live:
            self.cards_list.append(OutputCard(self, o, [x for x in live if x is not o]))
        idle = [o for o in self.outs if not o.connected]
        forced = {c.norm(n) for n in self.cfg["force_on"]}
        listed = idle + [o for o in live if c.norm(o.name) in forced]
        if listed:
            g = section(self.cards, "Other connectors")
            for o in listed:
                self.force[o.name] = row(
                    g, "Force %s on" % o.name,
                    Gtk.Switch(active=c.norm(o.name) in forced),
                    "Nothing detected. Use this if a monitor is plugged in."
                    if not o.connected else "Kept on, even when no monitor answers.")
        self.cards.show_all()
        return False

    def on_unlock(self, switch, _p):
        self.cfg["vga_unlock"] = switch.get_active()
        self.load_displays()

    def on_detect(self, _b):
        def done(result):
            self.load_displays()
            n = sum(o.connected for o in self.outs)
            if isinstance(result, Exception) or result[0]:
                self.message("The full scan did not run. %s" % (
                    result if isinstance(result, Exception) else result[1].strip()),
                    Gtk.MessageType.WARNING)
            else:
                self.message("%d display%s found." % (n, "" if n == 1 else "s"))
        self.work("Looking for displays…", lambda: self.root("detect"), done)

    def on_custom(self, _b):
        if not self.outs:
            return
        d = Gtk.Dialog(title="Add a resolution", transient_for=self.parent(), modal=True)
        d.add_button("Cancel", Gtk.ResponseType.CANCEL)
        d.add_button("Add", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        g = Gtk.Grid(column_spacing=12, row_spacing=8, border_width=12)
        g.rows = 0
        d.get_content_area().add(g)
        names = [(o.name, o.name) for o in sorted(self.outs, key=lambda o: not o.connected)]
        out = row(g, "Display", combo(names, names[0][0]))
        w = row(g, "Width", Gtk.SpinButton.new_with_range(320, 4096, 8))
        h = row(g, "Height", Gtk.SpinButton.new_with_range(200, 4096, 1))
        hz = row(g, "Refresh rate (Hz)", Gtk.SpinButton.new_with_range(24, 200, 1))
        rb = row(g, "Reduced blanking", Gtk.Switch(),
                 "For flat panels only. Turn it off for tube monitors.")
        w.set_value(1920)
        h.set_value(1080)
        hz.set_value(60)
        error = label("", wrap=True)
        g.attach(error, 0, g.rows, 2, 1)
        d.show_all()
        while d.run() == Gtk.ResponseType.OK:
            item = {"output": out.get_active_id(), "w": w.get_value_as_int(),
                    "h": h.get_value_as_int(), "hz": float(hz.get_value_as_int()),
                    "rb": rb.get_active()}
            try:
                m = c.custom_mode(item["w"], item["h"], item["hz"], item["rb"])
            except ValueError as err:
                error.set_text(str(err))
                continue
            if item not in self.cfg["custom_modes"]:
                self.cfg["custom_modes"].append(item)
            self.load_displays()
            self.message("%d × %d at %.2f Hz was added to the list for %s. Choose it, then "
                         "click Apply and save." % (m.w, m.h, m.hz, item["output"]))
            break
        d.destroy()

    def confirm_picture(self):
        d = Gtk.MessageDialog(transient_for=self.parent(), modal=True,
                              message_type=Gtk.MessageType.QUESTION,
                              text="Keep this picture?")
        d.add_button("Go back", Gtk.ResponseType.CANCEL)
        d.add_button("Keep", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.CANCEL)
        d.set_keep_above(True)
        left = [REVERT_SECONDS]

        def tick():
            d.format_secondary_text("The old settings come back in %d seconds." % left[0])
            if left[0] <= 0:
                d.response(Gtk.ResponseType.CANCEL)
                return False
            left[0] -= 1
            return True
        tick()
        timer = GLib.timeout_add_seconds(1, tick)
        answer = d.run()
        if left[0] > 0:
            GLib.source_remove(timer)
        d.destroy()
        return answer == Gtk.ResponseType.OK

    def test_displays(self, wanted):
        """Try the chosen layout. Returns True when it is in use and confirmed."""
        before = c.outputs()
        for card, w in zip(self.cards_list, wanted):
            m = card.mode()
            if w["enabled"] and not m.builtin:
                err = c.add_mode(card.out, m)
                if err:
                    self.message("%s refused %d × %d: %s" % (card.out.name, m.w, m.h, err),
                                 Gtk.MessageType.ERROR)
                    return False
        args, notes = c.xrandr_command(wanted, c.outputs())
        if args is None:
            if notes:
                self.message("; ".join(notes), Gtk.MessageType.ERROR)
            return not notes
        code, text = c.run(args)
        if not code and self.confirm_picture():
            return True
        back = ["xrandr"]
        for o in before:
            if o.enabled:
                back += ["--output", o.name, "--mode", o.current.ident, "--pos",
                         "%dx%d" % (o.x, o.y), "--rotate", o.rotate]
                back += ["--primary"] if o.primary else []
            elif o.connected:
                back += ["--output", o.name, "--off"]
        c.run(back)
        self.message("The display did not accept these settings: %s" % text.strip()
                     if code else "The old display settings are back. Nothing was saved.",
                     Gtk.MessageType.ERROR if code else Gtk.MessageType.INFO)
        return False

    # --------------------------------------------------------------- 3D page

    def page_3d(self):
        scroll, box = page()
        m, x = self.cfg["mesa"], self.cfg["xorg"]
        g = section(box, "OpenGL programs")
        self.vsync = row(g, "Vertical sync", combo([
            ("default", "Driver default"), ("off", "Always off (highest frame rate)"),
            ("app-off", "Off unless the program asks"),
            ("app-on", "On unless the program asks"), ("always", "Always on")], m["vsync"]))
        self.glthread = row(g, "OpenGL on a second CPU core", combo([
            ("default", "Driver default"), ("on", "On"), ("off", "Off")], m["glthread"]),
            "Helps games that are limited by the processor.")
        self.throttle = row(g, "Frame throttling", Gtk.Switch(active=m["throttling"]),
                            "Off can raise frame rates, with more input delay.")
        self.cache = row(g, "Shader cache size", combo([
            ("default", "Driver default"), ("2G", "2 GB"), ("4G", "4 GB"), ("8G", "8 GB"),
            ("off", "Off")], m["cache"]), "A larger cache means fewer stutters in big games.")
        self.gl = row(g, "Reported OpenGL version", combo([
            ("default", "Real version (4.2)"), ("3.3COMPAT", "3.3 compatibility"),
            ("4.3COMPAT", "4.3 compatibility"), ("4.5COMPAT", "4.5 compatibility"),
            ("4.6COMPAT", "4.6 compatibility")], m["gl_version"]),
            "Lets some programs start. It adds no missing features and may cause errors.")
        b = Gtk.Button(label="Run _test", use_underline=True)
        b.connect("clicked", self.on_test)
        row(g, "3D test with a frame rate display", b, "Uses the vertical sync and second "
            "core choices above without saving them.")

        g = section(box, "Display driver")
        intel = shutil.which("Xorg") is None or os.path.exists(
            "/usr/lib/xorg/modules/drivers/intel_drv.so")
        self.driver = row(g, "Xorg driver", combo([
            ("modesetting", "Modesetting (recommended)"),
            ("intel", "Intel SNA" + ("" if intel else " (not installed)")),
            ("auto", "Let Xorg choose")], x["driver"]),
            "Intel SNA has its own tear-free mode. Connector names can differ; saved "
            "resolutions work with both.")
        self.tear = row(g, "Tear-free picture", Gtk.Switch(active=x["tearfree"]),
                        "Works with the Intel SNA driver only.")
        self.triple = row(g, "Triple buffering", Gtk.Switch(active=x["triplebuffer"]),
                          "Works with the Intel SNA driver only.")

        def sna(*_a):
            on = self.driver.get_active_id() == "intel"
            self.tear.set_sensitive(on)
            self.triple.set_sensitive(on)
        self.driver.connect("changed", sna)
        sna()

        g = section(box, "Video and desktop")
        self.video = row(g, "Hardware video decoding", Gtk.Switch(active=m["video"]),
                         "Selects the i965 driver for H.264, MPEG-2 and VC-1.")
        self.comp = self.comp_start = None
        code, text = c.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing"])
        if not code and text.strip() in ("true", "false"):
            self.comp_start = text.strip() == "true"
            self.comp = row(g, "Desktop effects (compositing)",
                            Gtk.Switch(active=self.comp_start),
                            "Off frees graphics power for games. Shadows and transparency "
                            "disappear.")
        return scroll

    def on_test(self, _b):
        env = dict(os.environ, GALLIUM_HUD="simple,fps")
        v = {"off": "0", "app-off": "1", "app-on": "2", "always": "3"}.get(
            self.vsync.get_active_id())
        if v:
            env["vblank_mode"] = v
        if self.glthread.get_active_id() != "default":
            env["mesa_glthread"] = "true" if self.glthread.get_active_id() == "on" else "false"
        tool = shutil.which("glxgears")
        if not tool:
            self.message("The test needs the mesa-utils package.", Gtk.MessageType.ERROR)
            return
        subprocess.Popen([tool], env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)

    # ---------------------------------------------------- speed and security

    def page_speed(self):
        scroll, box = page()
        g = section(box, "Graphics processor")
        self.freq = row(g, "GPU speed", combo([
            ("auto", "Automatic"), ("max", "Always highest"), ("low", "Save power")],
            self.cfg["gpu"]["freq"]), "Applied at once and at every start.")
        self.fbc = row(g, "Framebuffer compression", combo([
            ("auto", "Kernel default (off)"), ("on", "On"), ("off", "Off")],
            self.cfg["gpu"]["fbc"]),
            "Frees memory bandwidth. The kernel leaves it off on this GPU, so turn it off "
            "again if you see flicker.")
        g = section(box, "Security fixes that cost speed")
        g.attach(label("Each fix protects against a known processor or graphics flaw (CVE). "
                       "Turning one off can speed up this computer and makes it less safe. "
                       "Keep them on if you browse the web or run programs you don't trust.",
                       wrap=True), 0, 0, 2, 1)
        g.rows = 1
        mit = self.cfg["mitigations"]
        self.all_off = row(g, "Turn off every fix", Gtk.Switch(active=mit["all_off"]),
                           "Sets mitigations=off and i915.mitigations=off.")
        self.fixes = {}
        for m in c.MITIGATIONS:
            text, active = c.mitigation_status(m)
            s = Gtk.Switch(active=not mit["all_off"] and m["id"] not in mit["off"])
            s.set_sensitive(not mit["all_off"])
            row(g, "%s (%s)" % (m["name"], m["cve"]), s,
                "Speed cost: %s. %s\nNow: %s" % (m["impact"], m["text"], text))
            self.fixes[m["id"]] = s

        def toggled(sw, _p):
            for mid, s in self.fixes.items():
                s.set_active(not sw.get_active() and mid not in mit["off"])
                s.set_sensitive(not sw.get_active())
        self.all_off.connect("notify::active", toggled)
        return scroll

    # ---------------------------------------------------------------- startup

    def page_startup(self):
        scroll, box = page()
        g = section(box, "Kernel start")
        self.early = row(g, "Start the graphics driver early",
                         Gtk.Switch(active=self.cfg["early_kms"]),
                         "Sets the saved resolution sooner by adding i915 to the boot image. "
                         "Saving this takes a minute.")
        self.boot_grid = section(box, "Boot options")
        self.fill_boot()
        g = section(box, "If the screen stays black")
        g.attach(label("1. In the boot menu, press E on the system entry.\n"
                       "2. Add hd2500.safe to the end of the options line. Also delete any "
                       "video= option there.\n"
                       "3. Start the computer. Saved displays, forced connectors and the Xorg "
                       "driver choice are skipped for that start.\n"
                       "4. Change the settings here, or run this in a terminal:\n"
                       "    sudo /usr/lib/hd2500-control/helper reset", wrap=True, select=True),
                 0, 0, 2, 1)
        return scroll

    def fill_boot(self):
        for w in self.boot_grid.get_children():
            w.destroy()
        s = c.load_state()
        names = {"grub": "GRUB", "kernel-install": "systemd-boot (EndeavourOS kernel-install)",
                 "uki": "Unified kernel image", "entries": "systemd-boot"}
        rows = [("Boot loader", names.get(s.get("boot"), c.boot_loader_id() or "Not known yet")),
                ("Set by this app", " ".join(s.get("params", [])) or "None"),
                ("In use now", c.read("/proc/cmdline"))]
        if s.get("manual"):
            rows.insert(1, ("Add by hand", " ".join(s["manual"])))
        for i, (k, v) in enumerate(rows):
            self.boot_grid.attach(label(k), 0, i, 1, 1)
            self.boot_grid.attach(label(v, wrap=True, select=True), 1, i, 1, 1)
        self.boot_grid.show_all()

    # ------------------------------------------------------------ information

    def page_info(self):
        scroll, self.info_box = page()
        buttons = Gtk.Box(spacing=6)
        for text, func in (("_Refresh", lambda _b: self.load_info()),
                           ("_Copy report", self.on_copy), ("_Save report…", self.on_save)):
            b = Gtk.Button(label=text, use_underline=True)
            b.connect("clicked", func)
            buttons.pack_start(b, False, False, 0)
        self.info_box.pack_start(buttons, False, False, 0)
        self.info_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.info_rows.pack_start(label("Reading…", dim=True), False, False, 0)
        self.info_box.pack_start(self.info_rows, False, False, 0)
        self.load_info()
        return scroll

    def load_info(self):
        def show(rep):
            for w in self.info_rows.get_children():
                w.destroy()
            for title, rows in rep:
                g = section(self.info_rows, title)
                for i, (k, v) in enumerate(rows):
                    name = label(k, wrap=True, dim=True)
                    name.set_width_chars(24)
                    name.set_max_width_chars(24)
                    name.set_valign(Gtk.Align.START)
                    g.attach(name, 0, i, 1, 1)
                    value = label(v, wrap=True, select=True)
                    value.set_hexpand(True)
                    g.attach(value, 1, i, 1, 1)
            self.info_rows.show_all()
            return False

        def thread():
            try:
                rep = c.report()
            except Exception as err:
                rep = [("Report failed", [("Reason", str(err))])]
            GLib.idle_add(show, rep)
        threading.Thread(target=thread, daemon=True).start()

    def on_copy(self, _b):
        def done(text):
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(str(text), -1)
            self.message("The report was copied.")
        self.work("Reading…", c.report_text, done)

    def on_save(self, _b):
        d = Gtk.FileChooserDialog(title="Save report", transient_for=self.parent(),
                                  action=Gtk.FileChooserAction.SAVE,
                                  do_overwrite_confirmation=True)
        d.add_button("Cancel", Gtk.ResponseType.CANCEL)
        d.add_button("Save", Gtk.ResponseType.OK)
        d.set_current_name("hd2500-report.txt")
        name = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        if not name:
            return

        def job():
            with open(name, "w", encoding="utf-8") as f:
                f.write(c.report_text())
            return name
        self.work("Saving…", job, lambda r: self.message(
            "The report was not saved: %s" % r if isinstance(r, Exception)
            else "Report saved to %s." % r))

    # ------------------------------------------------------------------ apply

    def collect(self):
        cfg = copy.deepcopy(self.cfg)
        cfg["displays"]["login"] = self.at_login.get_active()
        cfg["displays"]["boot"] = self.at_boot.get_active()
        cfg["vga_unlock"] = self.unlock.get_active()
        shown = {c.norm(n) for n in self.force}
        cfg["force_on"] = sorted({n for n, s in self.force.items() if s.get_active()} |
                                 {n for n in cfg["force_on"] if c.norm(n) not in shown})
        cfg["early_kms"] = self.early.get_active()
        cfg["gpu"] = {"freq": self.freq.get_active_id(), "fbc": self.fbc.get_active_id()}
        cfg["xorg"] = {"driver": self.driver.get_active_id(),
                       "tearfree": self.tear.get_active(),
                       "triplebuffer": self.triple.get_active()}
        cfg["mesa"] = {"vsync": self.vsync.get_active_id(),
                       "glthread": self.glthread.get_active_id(),
                       "throttling": self.throttle.get_active(),
                       "cache": self.cache.get_active_id(),
                       "gl_version": self.gl.get_active_id(),
                       "video": self.video.get_active()}
        every = self.all_off.get_active()
        cfg["mitigations"] = {"all_off": every, "off": self.cfg["mitigations"]["off"] if every
                              else [i for i, s in self.fixes.items() if not s.get_active()]}
        return cfg

    def newly_unsafe(self, cfg):
        old, new = self.saved_mitigations(), cfg["mitigations"]
        if new["all_off"]:
            return [] if old["all_off"] else [m["name"] for m in c.MITIGATIONS]
        return [m["name"] for m in c.MITIGATIONS if m["id"] in new["off"]
                and not old["all_off"] and m["id"] not in old["off"]]

    @staticmethod
    def saved_mitigations():
        return c.load_config()["mitigations"]

    def on_apply(self, _b):
        cfg = self.collect()
        if cfg["xorg"]["driver"] == "intel" and not os.path.exists(
                "/usr/lib/xorg/modules/drivers/intel_drv.so"):
            self.message("The Intel SNA driver needs the xf86-video-intel package. Install it, "
                         "or choose Modesetting.", Gtk.MessageType.ERROR)
            return
        risky = self.newly_unsafe(cfg)
        if risky and not self.ask(
                "Turn off %d security fix%s?" % (len(risky), "" if len(risky) == 1 else "es"),
                "Harmful programs or web pages could then read private data such as passwords. "
                "The change starts at the next restart, and you can turn the fixes on again "
                "here.\n\n%s" % "\n".join(risky), "Turn off"):
            return
        if self.cards_list:
            wanted = arrange(self.cards_list, [k.wanted() for k in self.cards_list])
            if not any(w["enabled"] for w in wanted):
                self.message("At least one display must stay on.", Gtk.MessageType.ERROR)
                return
            self.busy = True
            try:
                kept = self.test_displays(wanted)
            finally:
                self.busy = False
            if not kept:
                self.load_displays()
                return
            # A display that is unplugged right now keeps its saved settings.
            here = {c.norm(w["name"]) for w in wanted}
            cfg["displays"]["outputs"] = wanted + [
                o for o in cfg["displays"]["outputs"] if c.norm(o["name"]) not in here]
        if self.comp and self.comp.get_active() != self.comp_start:
            self.comp_start = self.comp.get_active()
            c.run(["xfconf-query", "-c", "xfwm4", "-p", "/general/use_compositing", "-s",
                   str(self.comp_start).lower()])
        try:
            cfg = c.validate(cfg)
        except ValueError as err:
            self.message(str(err), Gtk.MessageType.ERROR)
            return
        self.work("Saving…", lambda: self.root("apply", json.dumps(cfg)),
                  lambda r: self.applied(cfg, r))

    def applied(self, cfg, result):
        if isinstance(result, Exception):
            self.message(str(result), Gtk.MessageType.ERROR)
            return
        code, text = result
        info = {}
        for line in text.splitlines():
            if line.startswith("RESULT "):
                info = json.loads(line[7:])
        if not info:
            self.message(text.strip() or "The settings were not saved.", Gtk.MessageType.ERROR)
            return
        self.cfg = c.load_config()
        self.load_displays()
        self.fill_boot()
        self.load_info()
        if code:
            self.message("Saved, except for the boot options: %s" % "\n".join(
                l for l in text.splitlines() if not l.startswith(("RESULT", "Running"))),
                Gtk.MessageType.ERROR)
        elif info["manual"]:
            self.message("Saved. This boot loader is not supported, so add the kernel options "
                         "listed under Startup yourself.", Gtk.MessageType.WARNING)
        elif info["reboot"]:
            self.message("Saved. Restart the computer to use the new boot options.")
        elif info["relogin"]:
            self.message("Saved. Log out and in again to use the new 3D and driver settings.")
        else:
            self.message("Saved.")


def main():
    socket = None
    for i, a in enumerate(sys.argv):
        if a.startswith("--socket-id="):
            socket = a.split("=", 1)[1]
        elif a == "--socket-id" and i + 1 < len(sys.argv):
            socket = sys.argv[i + 1]
    if not Gtk.init_check(sys.argv)[0]:
        print("hd2500-control: no display. Use --info in a terminal.", file=sys.stderr)
        return 1
    GLib.set_prgname("hd2500-control")
    app = App(int(socket) if socket and socket.isdigit() else None)
    app.win.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
HD2500_END
    put /usr/lib/hd2500-control/sddm-xsetup 755 <<'HD2500_END'
#!/bin/sh
# Run by SDDM as root before the login screen appears.
prev=$(cat /etc/hd2500-control/sddm-previous 2>/dev/null)
if [ -n "$prev" ] && [ -x "${prev%% *}" ]; then
    $prev
fi
# Never let a display problem stop the login screen.
timeout 20 /usr/bin/hd2500-control --apply-saved 2>&1 | logger -t hd2500-control
exit 0
HD2500_END
    put /usr/bin/hd2500-control 755 <<'HD2500_END'
#!/bin/sh
exec /usr/bin/python3 -I /usr/lib/hd2500-control/app.py "$@"
HD2500_END
    put /usr/share/applications/hd2500-control.desktop 644 <<'HD2500_END'
[Desktop Entry]
Version=1.0
Type=Application
Name=Intel HD 2500 Graphics
GenericName=Graphics Driver Settings
Comment=Set resolutions, 3D options, GPU speed and security fixes
Keywords=intel;graphics;driver;display;resolution;vga;monitor;3d;opengl;cve;mitigations;
Exec=hd2500-control
Icon=video-display
Terminal=false
StartupNotify=true
Categories=XFCE;GTK;Settings;DesktopSettings;HardwareSettings;X-XFCE-SettingsDialog;X-XFCE-HardwareSettings;
X-XfcePluggable=true
HD2500_END
    put /etc/xdg/autostart/hd2500-control-login.desktop 644 <<'HD2500_END'
[Desktop Entry]
Version=1.0
Type=Application
Name=HD 2500 saved resolution
Comment=Applies the saved resolution at login
Exec=hd2500-control --apply-saved --session
Icon=video-display
Terminal=false
NoDisplay=true
HD2500_END
    put /usr/share/polkit-1/actions/org.hd2500control.policy 644 <<'HD2500_END'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/software/polkit/policyconfig-1.dtd">
<policyconfig>
  <action id="org.hd2500control.helper">
    <description>Change graphics driver settings</description>
    <message>Enter the password to change graphics driver and boot settings</message>
    <icon_name>video-display</icon_name>
    <defaults>
      <allow_any>no</allow_any>
      <allow_inactive>no</allow_inactive>
      <allow_active>auth_admin_keep</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/lib/hd2500-control/helper</annotate>
  </action>
</policyconfig>
HD2500_END
    put /usr/lib/systemd/system/hd2500-control.service 644 <<'HD2500_END'
[Unit]
Description=HD 2500 Control start-up settings
After=systemd-modules-load.service systemd-udev-trigger.service
Before=display-manager.service
ConditionPathExists=/etc/hd2500-control/config.json

[Service]
Type=oneshot
ExecStart=/usr/lib/hd2500-control/helper boot
TimeoutStartSec=20

[Install]
WantedBy=graphical.target
HD2500_END
    put /etc/sddm.conf.d/zz-hd2500-control.conf 644 <<'HD2500_END'
# Installed by HD 2500 Control: use the saved resolution at the login screen.
[X11]
DisplayCommand=/usr/lib/hd2500-control/sddm-xsetup
HD2500_END
}

previous_sddm_command() {
    # Keep another DisplayCommand working: ours calls it first.
    prev=/usr/share/sddm/scripts/Xsetup
    for f in "$ROOT"/usr/lib/sddm/sddm.conf.d/*.conf "$ROOT"/etc/sddm.conf.d/*.conf; do
        [ -f "$f" ] || continue
        case $f in *hd2500-control*) continue ;; esac
        found=$(sed -n 's/^[[:space:]]*DisplayCommand[[:space:]]*=[[:space:]]*//p' "$f" | tail -n 1)
        [ -n "$found" ] && prev=$found
    done
    printf '%s\n' "$prev" | put /etc/hd2500-control/sddm-previous 644
}

do_install() {
    if [ -z "$ROOT" ]; then
        check_system
        say ""
        say "This installs the Intel drivers, the HD 2500 Control app and its start-up parts."
        say "Security fixes stay on unless you turn them off in the app."
        ask "Continue?" || die "Stopped. Nothing was changed."
        if [ "$PACKAGES" = 1 ]; then install_packages; fi
    fi
    command -v python3 >/dev/null 2>&1 || die "python3 is missing. Run again without --no-packages."

    write_files
    previous_sddm_command
    check_sddm
    if [ -f "$0" ] && [ ! "$0" -ef "$ROOT$LIB/installer.sh" ]; then
        put $LIB/installer.sh 755 <"$0"
    fi

    step "Applying settings"
    cfg=$ROOT/etc/hd2500-control/config.json
    if [ -s "$cfg" ]; then
        say "Keeping your saved settings."
        helper apply <"$cfg" || warn "Some settings were not applied. See the messages above."
    else
        helper reset || warn "Some settings were not applied. See the messages above."
    fi

    if [ -z "$ROOT" ]; then
        systemctl daemon-reload
        systemctl enable hd2500-control.service
        command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q || true
    fi

    step "Done"
    say "1. Restart the computer."
    say "2. Open Settings Manager > Intel HD 2500 Graphics, or run: hd2500-control"
    say "3. Choose your resolution and click Apply and save."
    say ""
    say "To uninstall: sudo sh $LIB/installer.sh --uninstall"
}

do_uninstall() {
    [ -f "$ROOT$LIB/helper" ] || die "HD 2500 Control is not installed."
    ask "Remove HD 2500 Control and undo its system changes?" || die "Stopped. Nothing was changed."
    step "Undoing settings"
    helper remove || die "The boot options could not be restored, so the app was kept. See the messages above."
    [ -z "$ROOT" ] && { systemctl disable hd2500-control.service || true; }
    step "Removing the app"
    for f in /usr/bin/hd2500-control \
        /usr/share/applications/hd2500-control.desktop \
        /etc/xdg/autostart/hd2500-control-login.desktop \
        /usr/share/polkit-1/actions/org.hd2500control.policy \
        /usr/lib/systemd/system/hd2500-control.service \
        /etc/sddm.conf.d/zz-hd2500-control.conf; do
        rm -f "$ROOT$f"
    done
    rm -f "$ROOT/etc/hd2500-control/sddm-previous"
    rmdir "$ROOT/etc/hd2500-control" 2>/dev/null || true
    rm -rf "$ROOT${LIB:?}"
    [ -z "$ROOT" ] && systemctl daemon-reload
    step "Done"
    say "Restart the computer to finish. The driver packages were kept."
    if [ -d "$ROOT/var/lib/hd2500-control/backup" ]; then
        say "Copies of your original boot files are in /var/lib/hd2500-control/backup."
    fi
}

main() {
    args=""
    while [ $# -gt 0 ]; do
        case $1 in
            --uninstall) ACTION=uninstall ;;
            --no-packages) PACKAGES=0 ;;
            --force) FORCE=1 ;;
            -y | --yes) YES=1 ;;
            --root)     # for tests: install into a folder, run no system tools
                [ $# -gt 1 ] || die "--root needs a folder."
                ROOT=$(cd "$2" && pwd) && YES=1
                [ "$ROOT" != / ] || die "--root needs a folder other than /."
                shift ;;
            -h | --help) usage; exit 0 ;;
            *) usage >&2; die "Unknown option: $1" ;;
        esac
        [ "$1" = -y ] || [ "$1" = --yes ] || [ "${1#--}" != "$1" ] && args="$args $1"
        shift
    done
    if [ -z "$ROOT" ] && [ "$(id -u)" != 0 ]; then
        [ -f "$0" ] || die "Save this file first, then run: sh hd2500-installer.sh"
        command -v sudo >/dev/null 2>&1 || die "Run this as root."
        say "Administrator rights are needed."
        # shellcheck disable=SC2086
        exec sudo sh "$0" $args
    fi
    case $ACTION in
        install) do_install ;;
        uninstall) do_uninstall ;;
    esac
}

# Last line on purpose: an incomplete download runs nothing.
main "$@"
