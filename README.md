# HD 2500 Control

Graphics driver setup and settings app for the **Lenovo ThinkCentre M92p** with
Intel HD Graphics 2500, on EndeavourOS or Arch Linux with Xfce.

It installs the Intel drivers from the official Arch packages and adds a settings
app that also opens inside Xfce's Settings Manager.

> **Status: not yet tested on a real M92p.** All tests pass on simulated systems.
> Reports from real hardware are welcome. Please include the output of
> `hd2500-control --info`.

![Displays page](docs/displays.png)

*Screenshots use simulated display data.*

## Made for

| Part | Expected |
| --- | --- |
| Computer | Lenovo ThinkCentre M92p |
| Processor | Intel Core i5-3470 (Ivy Bridge) |
| Graphics | Intel HD Graphics 2500 (PCI `8086:0152`) |
| System | EndeavourOS or Arch Linux |
| Desktop | Xfce 4.20, X11, SDDM |

The installer stops on other graphics hardware unless you pass `--force`.

## Install

Download [`hd2500-installer.sh`](hd2500-installer.sh) and read it: it runs as root
and changes boot settings. Then run:

```sh
sh hd2500-installer.sh
```

Restart, open **Settings Manager > Intel HD 2500 Graphics**, choose a resolution and
click **Apply and save**.

The app is inside that one file. The driver packages are downloaded by `pacman`.

## What it does

- **Displays:** lists every connector, rescans them, and can force one on when the
  monitor isn't detected.
- **VGA:** offers 91 modes up to 2048 × 1536 at 75 Hz, even when the monitor or cable
  reports nothing. Two 2560-wide modes go beyond Intel's specification. A new picture
  that isn't confirmed within 15 seconds is undone.
- **Saved resolution:** used while the kernel starts, at the SDDM login screen and on
  the desktop.
- **3D:** vertical sync, threaded OpenGL, throttling, shader cache, reported OpenGL
  version, GPU speed, framebuffer compression and the choice of Xorg driver.
- **Security fixes:** shows the CVE fixes that cost speed on this hardware, with a
  switch for each.
- **Information:** hardware, driver, display and boot details in a report you can copy.

## Security fixes (CVEs)

All fixes stay **on** unless you turn them off. Turning one off can make the computer
faster and **less safe**: harmful programs or web pages could read private data such as
passwords. Keep them on if you browse the web or run programs you don't trust.

| Flaw | CVE | Speed cost |
| --- | --- | --- |
| iGPU Leak | CVE-2019-14615 | High for 3D |
| Meltdown | CVE-2017-5754 | High |
| MDS (ZombieLoad, RIDL, Fallout) | CVE-2018-12126, CVE-2018-12127, CVE-2018-12130, CVE-2019-11091 | Medium to high |
| Spectre variant 2 | CVE-2017-5715 | Medium |
| Spectre variant 1 and SWAPGS | CVE-2017-5753, CVE-2019-1125 | Low |
| Speculative Store Bypass | CVE-2018-3639 | Low |
| SRBDS (CrossTalk) | CVE-2020-0543 | Low |
| L1 Terminal Fault | CVE-2018-3620, CVE-2018-3646 | Virtual machines only |
| iTLB multihit | CVE-2018-12207 | Virtual machines only |
| VMScape | CVE-2025-40300 | Virtual machines only |

The speed costs are general estimates, not measurements from an M92p.

![Speed and security page](docs/security.png)

## Boot loaders

GRUB, systemd-boot and unified kernel images built by mkinitcpio are set up
automatically. With any other boot loader, such as Limine or rEFInd, the app lists the
kernel options for you to add.

## If the screen stays black

1. In the boot menu, press <kbd>E</kbd> on the system entry.
2. Add `hd2500.safe` to the end of the options line, and delete any `video=` option.
3. Start the computer, then run `sudo /usr/lib/hd2500-control/helper reset`.

## Uninstall

```sh
sudo sh /usr/lib/hd2500-control/installer.sh --uninstall
```

This undoes the system changes. The driver packages stay installed.

## Development

`src/` holds the app. `build.py` packs it into `hd2500-installer.sh`, so run it after
each change and commit the result.

```sh
python3 build.py
sh tests/run.sh
```

The tests use simulated systems and change nothing on your computer. They need
bubblewrap and a running X session.

This project is not affiliated with Intel or Lenovo.

## License

[MIT](LICENSE)
