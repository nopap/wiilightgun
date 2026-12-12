"""Traductions FR / EN minimalistes (langue du système par défaut)."""
import locale
import os

LANG = "fr" if (os.environ.get("LANGUAGE") or os.environ.get("LC_ALL") or os.environ.get("LANG")
                or (locale.getlocale()[0] or "")).lower().startswith("fr") else "en"

S = {
    "app_sub": ("Pistolet lumineux Wiimote", "Wiimote light gun"),
    "wiimote": ("Wiimote", "Wiimote"),
    "pointer": ("Pointeur virtuel", "Virtual pointer"),
    "calib": ("Calibration", "Calibration"),
    "leds": ("LED IR vues", "IR LEDs seen"),
    "st_wait": ("en attente — appuyez sur 1+2", "waiting — press 1+2"),
    "st_conn": ("connectée", "connected"),
    "st_perm": ("accès refusé (règle udev manquante)", "access denied (udev rule missing)"),
    "st_sim": ("simulée (souris)", "simulated (mouse)"),
    "pt_off": ("inactif", "off"),
    "pt_on": ("actif", "on"),
    "cal_none": ("aucune — cliquez sur « Calibrer »", "none — click “Calibrate”"),
    "cal_ok": ("{q} (erreur {rms:.2f} %, {date})", "{q} (error {rms:.2f} %, {date})"),
    "q_great": ("excellente", "excellent"), "q_good": ("bonne", "good"), "q_poor": ("imprécise", "inaccurate"),
    "btn_cal": ("Calibrer…", "Calibrate…"),
    "btn_on": ("Activer le pointeur", "Enable pointer"),
    "btn_off": ("Désactiver le pointeur", "Disable pointer"),
    "grp_set": ("Réglages", "Settings"),
    "smooth": ("Lissage", "Smoothing"),
    "rumble": ("Vibrer au tir", "Rumble on fire"),
    "grab": ("Masquer les boutons au bureau / Steam", "Hide buttons from desktop / Steam"),
    "screen": ("Écran du jeu", "Game screen"),
    "margin": ("Marge des cibles (si les LED sortent du champ dans les coins)", "Target margin (if LEDs leave the view in the corners)"),
    "reset": ("Effacer la calibration", "Clear calibration"),
    "help": ("Aide", "Help"),
    "help_title": ("Appairage et dépannage", "Pairing and troubleshooting"),
    "help_body": (
        "1. Appairage (une seule fois) : appuyez sur le bouton rouge SYNC (sous le cache piles) ou sur 1+2, puis "
        "dans les réglages Bluetooth du système, ajoutez « Nintendo RVL-CNT-01 ». "
        "Ensuite, un appui sur un bouton suffit à reconnecter.\n\n"
        "2. Si rien n'apparaît : lancez « wiilightgun doctor » dans un terminal.\n\n"
        "3. Montage : 2 LED IR au-dessus et 2 en dessous de l'écran, vers 1/3 et 2/3 de la largeur.\n\n"
        "4. Dans Steam : option de lancement  wiilightgun run -- %command%",
        "1. Pairing (once): press the red SYNC button (under the battery cover) or 1+2, then in the system "
        "Bluetooth settings add “Nintendo RVL-CNT-01”. Afterwards any button press reconnects it.\n\n"
        "2. If nothing shows up: run “wiilightgun doctor” in a terminal.\n\n"
        "3. Layout: 2 IR LEDs above and 2 below the screen, at about 1/3 and 2/3 of the width.\n\n"
        "4. In Steam, launch option:  wiilightgun run -- %command%"),
    "uinput_err": (
        "Impossible de créer la souris virtuelle (/dev/uinput).\n\nInstallez la règle udev fournie "
        "(install.sh) puis rebranchez ou redémarrez.\n\nDétail : {e}",
        "Cannot create the virtual mouse (/dev/uinput).\n\nInstall the provided udev rule (install.sh), "
        "then replug or reboot.\n\nDetails: {e}"),
    "need_cal": ("Calibrez d'abord.", "Calibrate first."),
    # assistant
    "w_title": ("Calibration du pistolet", "Light gun calibration"),
    "w_intro1": ("Placez-vous à votre distance de jeu habituelle, arme tenue comme en jeu.",
                 "Stand at your usual play distance, holding the gun as you play."),
    "w_intro2": ("Les 4 LED doivent rester visibles sur tout l'écran. Visez le centre pour vérifier.",
                 "All 4 LEDs must stay visible across the screen. Aim at the centre to check."),
    "w_intro3": ("Puis tirez sur 9 cibles : visez bien le centre de chaque cible et appuyez sur B.",
                 "Then shoot 9 targets: aim at the centre of each one and press B."),
    "w_leds": ("{n}/4 LED détectées", "{n}/4 LEDs detected"),
    "w_start": ("Appuyez sur B pour commencer", "Press B to begin"),
    "w_noled": ("Visez l'écran (ou éloignez-vous) jusqu'à voir 4 LED", "Aim at the screen (or step back) until 4 LEDs show"),
    "w_target": ("Cible {i}/{n}", "Target {i}/{n}"),
    "w_hint": ("B : valider    − : revenir    + : marge    2 : tir auto {auto}    Home : quitter",
               "B: confirm    −: back    +: margin    2: auto-shoot {auto}    Home: quit"),
    "w_unstable": ("LED instables ({pct} % des images) — vérifiez alimentation/contacts, ajoutez des LED",
                   "Unstable LEDs ({pct} % of frames) — check power/contacts, add more LEDs"),
    "w_outofview": ("LED hors champ dans ce coin : éloignez-vous, ou appuyez sur + pour éloigner les cibles des bords ({m} %)",
                    "LEDs out of view here: step back, or press + to move targets away from the edges ({m} %)"),
    "w_noled_t": ("LED non détectées — la mesure est ignorée", "LEDs not detected — measurement ignored"),
    "w_done": ("Calibration terminée : {q} ({rms:.2f} %)", "Calibration done: {q} ({rms:.2f} %)"),
    "w_verify": ("Testez : le viseur doit suivre votre visée, sur toute la surface.",
                 "Test it: the crosshair should follow your aim everywhere."),
    "w_verify_keys": ("A : enregistrer    1 : tout recommencer    {two}    Home : annuler",
                      "A: save    1: redo all    {two}    Home: cancel"),
    "w_redo_worst": ("2 : refaire la cible {k}", "2: redo target {k}"),
    "w_advice": ("Erreur élevée : vérifiez que les LED sont fixes et refaites la calibration.",
                 "High error: make sure the LEDs are fixed and redo the calibration."),
}


def tr(key: str, **kw) -> str:
    fr, en = S[key]
    s = fr if LANG == "fr" else en
    return s.format(**kw) if kw else s
