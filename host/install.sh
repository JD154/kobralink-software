#!/usr/bin/env bash
# Run as the Linux user account that owns this display, never as root.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ $EUID == 0 || $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: bash host/install.sh LAN_IPV4 [standard|afc4] (as normal user)" >&2
    exit 2
fi
address=$1
profile=${2:-standard}
root="$HOME/.local/share/kobralink"
app="$root/KlipperScreen"
dest="$root/host"
unitdir="$HOME/.config/systemd/user"
revision=402d2adbb8315cbab42f1c308be7fe762fe1934f
repo=https://github.com/KlipperScreen/KlipperScreen.git
python3 - "$address" "$profile" <<'PY'
import ipaddress, socket, sys
ip = ipaddress.IPv4Address(sys.argv[1])
if sys.argv[2] not in ('standard','afc4') or not any(ip in ipaddress.ip_network(x) for x in
        ('192.168.0.0/16','10.0.0.0/8','172.16.0.0/12')):
    sys.exit('Specify a private IPv4 address and standard or afc4.')
with socket.socket() as s:
    s.bind((str(ip),0))
PY
for program in git xvfb-run xauth dbus-run-session systemctl; do
    command -v "$program" >/dev/null || { echo "Missing $program"; exit 1; }
done
mkdir -p "$dest" "$unitdir"
if [[ ! -d "$app/.git" ]]; then
    git init -q "$app"
    git -C "$app" remote add origin "$repo"
fi
[[ "$(git -C "$app" remote get-url origin)" == "$repo" ]] || exit 1
if [[ "$(git -C "$app" rev-parse --verify HEAD 2>/dev/null || true)" != "$revision" ]]; then
    git -C "$app" fetch --depth=1 origin "$revision"
    git -C "$app" checkout --detach "$revision"
fi
python3 -m venv "$root/venv"
py="$root/venv/bin/python"
"$py" -m pip install --prefer-binary -r "$app/scripts/KlipperScreen-requirements.txt" cryptography
"$py" -m pip check
"$py" -c 'import cairo, gi, cryptography; gi.require_version("Gtk","3.0"); from gi.repository import Gtk'
"$py" -m compileall -q .
install -m 600 ./*.py "$dest/"
install -d -m 700 "$dest/kobra_ui"
install -m 600 kobra_ui/*.py "$dest/kobra_ui/"
if [[ ! -f "$dest/KlipperScreen.conf" ]]; then
    install -m 600 KlipperScreen.conf "$dest/"
fi
"$py" - "$dest" "$address" "$profile" <<'PY'
from pathlib import Path
import json, secrets, sys
folder = Path(sys.argv[1])
key = folder / "link.key"
if not key.exists():
    with key.open("xb") as f:
        f.write(secrets.token_bytes(32))
if key.is_symlink() or key.stat().st_size != 32:
    sys.exit("Invalid key. Check your existing installation.")
key.chmod(0o600)
config = dict(host=sys.argv[2], port=47652, profile=sys.argv[3])
(folder / "link.json").write_text(json.dumps(config))
PY
install -m 600 kobralink.service "$unitdir/"
systemctl --user daemon-reload
systemctl --user enable kobralink.service
rm -f "$dest/listening" "$dest/connected"
systemctl --user restart kobralink.service
for i in {1..60}; do
    if [[ -f "$dest/listening" ]] && systemctl --user is-active --quiet kobralink.service; then
        echo "KobraLink ready on $address:47652 ($profile)"
        exit 0
    fi
    sleep 1
done
echo "Check journalctl --user -u kobralink.service -n 40" >&2
exit 1
