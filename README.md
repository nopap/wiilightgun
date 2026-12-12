# wiilightgun 2 — pistolet lumineux Wiimote pour Linux (Bazzite / Steam)

Réécriture complète de [arpruss/wii-lightgun](https://github.com/arpruss/wii-lightgun) (MIT, même principe :
4 LED IR autour de l'écran + homographie), pensée pour Bazzite et la facilité de calibration.

| | Original | wiilightgun 2 |
|---|---|---|
| Langage / GUI | Python 3 + Tk/pygame, OpenCV | Python 3.11+, **Qt 6 (PySide6)**, numpy seul, wheels précompilées (`evdev-binary`, aucun compilateur requis) |
| Accès Wiimote | pile Bluetooth maison (pydbus/hidapi) | **pilote noyau `hid-wiimote` (evdev)** : reconnexion gérée par BlueZ |
| Calibration | centre (Wiimote à l'envers) + 4 coins + mesure manuelle des LED | **un seul assistant : 9 tirs**, vérification en direct, auto-diagnostic |
| Lissage | exponentiel | **One-Euro** (stable à l'arrêt, sans retard en mouvement) |
| 3 LED visibles | P3P (expérimental) | reconstruction de la 4ᵉ LED |
| Steam | — | `wiilightgun-steam %command%` (le jeu démarre toujours) |

## Installation (Bazzite)
```bash
./install.sh          # venv dans ~/.local/share, règle udev (sudo), lanceur
wiilightgun doctor    # vérifie tout, lit la caméra IR 4 s
```
1. **Appairer la Wiimote** dans les réglages Bluetooth (bouton rouge SYNC ou 1+2 → « Nintendo RVL-CNT-01 »).
   Le noyau crée alors les périphériques *Nintendo Wii Remote / IR / Nunchuk*.
2. **Montage** : 2 LED IR au-dessus et 2 en dessous de l'écran, vers 1/3 et 2/3 de la largeur
   (comme l'original ; ce placement garde les 4 LED dans le champ de la caméra jusque dans les coins).
3. `wiilightgun gui --calibrate` → suivez l'assistant (fond noir, 9 cibles, bouton B). Refaites-le si vous
   changez de distance de jeu : la calibration absorbe aussi la parallaxe visée/caméra.
4. Bouton **Activer le pointeur**, ou sans interface : `wiilightgun run`.

### Dans Steam
Options de lancement du jeu (**chemin complet**, Steam n'a pas `~/.local/bin` dans son PATH ; `install.sh` l'affiche) :

    /home/VOTRE_NOM/.local/bin/wiilightgun-steam %command%

Le jeu démarre **toujours**, même si la Wiimote est absente, non calibrée ou si `/dev/uinput` est refusé : le pointeur
s'active dès qu'il peut et s'arrête avec le jeu. Les messages vont dans `~/.cache/wiilightgun/run.log`
(Steam n'affiche pas la sortie des options de lancement). Le script `wiilightgun-steam` isole Python des variables
`LD_PRELOAD` / `LD_LIBRARY_PATH` de Steam, que le jeu retrouve intactes. Calibrez en mode Bureau ; le mode Jeu
(gamescope) utilise la calibration enregistrée.

### Configuration
`~/.config/wiilightgun/config.toml` (`wiilightgun config` le crée) : lissage, vibration, mapping des boutons
(couche alternative en maintenant « − »). Calibrations par Wiimote : `calibration.json`.

## Assistant de calibration
Le fond est noir, 9 cibles défilent. Visez le centre, appuyez sur **B** : la visée est moyennée sur les ~250 ms
*avant* l'appui (le recul de la gâchette ne fausse pas la mesure). **−** revient en arrière, **2** active le tir
automatique (maintenir la visée 1 s). À la fin, un viseur en direct permet de vérifier ; **A** enregistre,
**1** recommence, **2** refait la cible la plus décalée. Une erreur < 0,5 % de la diagonale est excellente.

**LED instables** : l'assistant tolère les coupures de moins de 0,3 s (l'état « 4/4 » ne clignote pas et la capture reste possible), mais affiche un avertissement orange si moins de 90 % des images récentes voient les 4 LED. Dans ce cas, corrigez le montage (plus de lumière : 2-3 LED par position, alimentation stable) ; la tolérance masque le symptôme, pas la cause.

## Les LED sortent du champ dans les coins ?
La caméra Wiimote ne voit que ~41° × 31° : dans un coin, une LED peut sortir du champ et la mesure est ignorée.
1. **Marge des cibles** (Réglages, ou touche **+** de la Wiimote / **M** pendant l'assistant) : 15, 20 ou 25 %
   au lieu de 10 %. La calibration extrapole jusqu'aux coins sans perte de précision (testé en simulation).
2. **Reculez** : la limite est verticale (champ de la caméra ≈ 31°). Part de l'écran où le pointeur existe en jeu,
   mesurée en simulation pour un **55″** (les LED haut/bas au ras du cadre, ou à 10 % de la hauteur) :

   | Distance | LED au ras du cadre | LED à 10 % |
   |---|---|---|
   | 2,0 m | 62 % | 44 % |
   | 2,2 m | 83 % | 63 % |
   | 2,4 m | 98 % | 80 % |
   | 2,5 m | **100 %** | 88 % |
   | 2,8 m | 100 % | 100 % |

   Ordre de grandeur : distance ≥ 3,6 × la hauteur de l'écran (LED au ras du cadre). Une marge de cibles plus
   grande permet de *calibrer* plus près, mais ne fait pas apparaître de pointeur dans les zones où les LED sont
   hors champ en jeu.
3. **Rapprochez les LED de l'écran** (haut et bas au ras du cadre plutôt qu'à 10 % de marge) et orientez-les
   vers la zone de jeu.

## Mode simulation (sans matériel)
`wiilightgun gui --simulate` : la souris joue le pistolet dans l'assistant. `pytest` valide le calcul
(calibration, étiquetage, 3 LED, filtre, boutons) sur une caméra simulée.

## Limites connues (honnêtes)
- **Non testé sur une vraie Wiimote** : l'environnement de développement n'avait ni Bluetooth ni uinput.
  Les maths et l'interface sont testées en simulation ; le lien evdev/uinput suit la documentation du noyau.
  Si quelque chose cloche : `wiilightgun doctor` puis ouvrez un ticket avec sa sortie.
- Sensibilité IR fixée par le pilote noyau (non réglable, contrairement à l'original).
- Pas de Joy-Con, Quest, Balance Board, ni de mode 2 LED (barre de capteurs) ; pas de correction par
  accéléromètre : démarrez l'arme à peu près droite (le suivi gère ensuite le roulis).
- Souris *absolue* via uinput : OK sous X11/XWayland ; sous Wayland (KDE/gamescope) à vérifier selon le jeu.
  En multi-écran, l'écran choisi dans la fenêtre est mappé dans le bureau virtuel.
