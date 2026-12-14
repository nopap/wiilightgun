#!/usr/bin/env bash
# User-level install (Bazzite / Fedora Atomic friendly: nothing is written under /usr).
set -euo pipefail
cd "$(dirname "$0")"
APP="$HOME/.local/share/wiilightgun"
python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install --upgrade pip >/dev/null
# prebuilt wheels only: Bazzite has neither gcc nor kernel headers
"$APP/venv/bin/pip" install --only-binary=:all: numpy evdev-binary PySide6-Essentials
"$APP/venv/bin/pip" install --no-deps .
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
ln -sf "$APP/venv/bin/wiilightgun" "$HOME/.local/bin/wiilightgun"
install -m 755 packaging/wiilightgun-steam "$HOME/.local/bin/wiilightgun-steam"
sed "s#@BIN@#$HOME/.local/bin/wiilightgun#" packaging/wiilightgun.desktop > "$HOME/.local/share/applications/wiilightgun.desktop"
"$APP/venv/bin/wiilightgun" config >/dev/null

echo
echo "Règle udev + chargement de uinput (demande sudo ; /etc est modifiable sur Bazzite) :"
sudo install -m 644 packaging/70-wiilightgun.rules /etc/udev/rules.d/70-wiilightgun.rules
sudo install -m 644 packaging/uinput.conf /etc/modules-load.d/uinput.conf
sudo modprobe uinput || true
sudo udevadm control --reload && sudo udevadm trigger
echo
echo "OK. Appairez la Wiimote (Bluetooth), puis : wiilightgun doctor   et   wiilightgun gui --calibrate"
echo "Option de lancement Steam (chemin complet, Steam n'a pas ~/.local/bin dans son PATH) :"
echo "    $HOME/.local/bin/wiilightgun-steam %command%"
echo "House of the Dead Remake :  $HOME/.local/bin/wiilightgun-steam --hotd %command%"
echo "En cas de souci : activez les logs ([logging] enabled = true dans ~/.config/wiilightgun/config.toml, ou --log), puis : cat ~/.cache/wiilightgun/run.log"
echo "(si « wiilightgun » est introuvable : ajoutez ~/.local/bin au PATH)"
