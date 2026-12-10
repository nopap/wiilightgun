# Wii Lightgun – version moderne pour Linux / Bazzite

Réécriture du projet [arpruss/wii-lightgun](https://github.com/arpruss/wii-lightgun) destinée à **Bazzite (Steam)** et aux distributions Linux modernes.

## Principales améliorations

- **hidapi forcé** (plus de pydbus / sockets)
- Interface **Dear PyGui** (beaucoup plus moderne et agréable que Tkinter)
- Wizard de calibration guidé étape par étape
- Visualisation live des blobs IR + crosshair
- Configuration en TOML claire
- Structure de package propre (installable)

## Prérequis Bazzite / Fedora

```bash
# 1. Règles udev (à faire une seule fois)
sudo cp udev/99-wiilightgun.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger

# Ajouter votre utilisateur au groupe input
sudo usermod -aG input $USER
# → déconnexion / reconnexion nécessaire

# 2. Dépendances système
sudo dnf install python3-devel python3-pip hidapi libusb1
# (ou équivalent sur votre distro)
```

## Installation

```bash
cd wiilightgun
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Appairage du Wiimote (important avec hidapi)

```bash
bluetoothctl
power on
agent on
default-agent
scan on
# Appuyez 1+2 sur le Wiimote
pair XX:XX:XX:XX:XX:XX
trust XX:XX:XX:XX:XX:XX
connect XX:XX:XX:XX:XX:XX
exit
```

Le Wiimote doit être **déjà appairé et connecté** avant de lancer le programme.

## Utilisation

```bash
source .venv/bin/activate
wiilightgun
```

1. Cliquez **Connecter Wiimote** (ou laissez l’auto-connexion)
2. Vérifiez que les 4 blobs IR apparaissent dans la vue caméra
3. Lancez **Calibration guidée** la première fois
4. Cliquez **Démarrer émulation souris**
5. Lancez votre émulateur / jeu (RetroArch, etc.)

### Raccourcis utiles

| Bouton Wiimote | Action par défaut |
|----------------|-------------------|
| B              | Clic gauche (tir) |
| A              | Clic droit        |
| +              | Entrée            |
| Home           | Échap             |
| 1 / 2          | Z / X             |

Vous pouvez modifier le mapping dans `~/.config/wiilightgun/config.toml`.

## Calibration

Le wizard vous guide pour pointer plusieurs points.  
Les positions des LEDs IR autour de l’écran sont stockées dans :

```
~/.config/wiilightgun/calibration.toml
```

Pour un résultat optimal :
- 4 LEDs IR (ou une barre sensor Wii classique + 2 LEDs supplémentaires)
- LEDs bien visibles et pas trop proches des bords
- Écran en 16:9 de préférence

## Notes Bazzite / Steam Deck-like

- Fonctionne sous **Wayland** (KDE) grâce à uinput.
- Steam Input peut parfois interférer : désactivez-le pour le jeu si besoin.
- Si la souris absolue n’apparaît pas dans RetroArch, regardez les index de souris (`lightgun-mouse-index` ou équivalent).

## Limitations de cette version 0.2

- La mathématique de pose est une version **simplifiée** (homographie 4 points + fallback 2 points).  
  Les modes P3P / P2PA avancés de l’original ne sont pas encore portés.
- Le wizard de calibration est volontairement plus simple et guidé.
- Pas encore de support multi-Wiimote.

Les contributions pour réintégrer le code de pose complet de arpruss sont les bienvenues.

## Licence

Inspiré du travail original d’arpruss.  
Code réécrit – libre d’utilisation et de modification.
