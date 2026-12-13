#!/bin/sh
# Run every test on simulated systems. Nothing on this computer is changed.
# Needs python-gobject, gtk3, bubblewrap, xorg-server (cvt) and an X session.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/roots" "$work/display"
python3 build.py
sh -n hd2500-installer.sh
python3 tests/test_timings.py
python3 tests/test_install.py "$work/roots"
python3 tests/test_display.py "$work/display"
python3 tests/test_app.py "$work/display"
python3 tests/test_embed.py "$work/display"
echo "All tests passed."
