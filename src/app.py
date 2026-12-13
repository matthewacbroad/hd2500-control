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
