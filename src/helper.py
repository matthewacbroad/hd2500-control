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
