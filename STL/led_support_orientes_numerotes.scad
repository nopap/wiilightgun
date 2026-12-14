$fn = 200;

// Numérotation vue de face, écran devant toi :
// 1 — Haut gauche
// 2 — Haut droite
// 3 — Bas gauche
// 4 — Bas droite

// Dimensions du support
led_diam = 5.15;
led_height = 2;
depth = 16;
length = 30;
epaisseur = 2;
epaisseur_cyl = 4;

// Dimensions de l'ecran (mm) : a adapter a votre tele
largeur_ecran = 1230;
hauteur_ecran = 705;
marge_bord = 5;       // retrait des supports par rapport aux bords haut/bas

// Position du lightgun, dans le repere de l'ecran :
// distance_ecran = distance perpendiculaire entre l'ecran et la Wiimote (mm)
// hauteur_gun = hauteur de la Wiimote mesuree depuis le bas de l'ecran (mm)
distance_ecran = 2000;
hauteur_gun = 530;

// Abscisse du lightgun : par defaut, il est au centre de l'ecran.
// Modifiez cette valeur si le joueur vise depuis un cote.
largeur_gun = largeur_ecran / 2;

// Les quatre LED sont placees a 1/3 et 2/3 de la largeur,
// en haut et en bas de l'ecran.
positions_x = [largeur_ecran / 3, 2 * largeur_ecran / 3];
positions_y = [marge_bord, hauteur_ecran - marge_bord];

// Geometrie du support : elle reste toujours horizontale.
module corps_support(numero) {
    union() {
        difference() {
            union() {
                cylinder(h = depth, r = (led_diam + epaisseur_cyl)/2, center=true);
                translate([(led_diam + epaisseur_cyl)/2, 0, 0])
                    cube([(led_diam + epaisseur_cyl), led_diam + epaisseur_cyl, depth], center=true);
            }
            // Les perçages sont réalisés séparément dans support_oriente()
            // afin de pouvoir incliner uniquement leur axe.
        }

        translate([(led_diam + epaisseur_cyl) - epaisseur/2, 0, 0])
            cube([epaisseur, length, depth], center=true);

        // Numero en relief sur la face laterale de la branche.
        // Il reste solidaire du support lors des rotations haut/bas.
        translate([led_diam + epaisseur_cyl -3, 10, 0])
            rotate([90, 0, 90])
                linear_extrude(height=2)
                    text(str(numero), size=5, halign="center", valign="center");
    }
}

// Le corps reste horizontal. Seuls les cylindres qui forment le trou
// et son lamage sont inclinés vers la position de la Wiimote.
module support_oriente(x_led, y_led, numero) {
    dx = largeur_gun - x_led;
    dy = hauteur_gun - y_led;
    dz = distance_ecran;

    longueur = sqrt(dx*dx + dy*dy + dz*dz);
    angle = acos(dz / longueur);
    axe = [-dy, dx, 0];

    // La rangée du haut est retournée verticalement par rapport à celle du bas.
    // Le trou reste centré sur la position LED et conserve son axe de visee.
    est_bas = (y_led == positions_y[0]);

    // Apres rotation, le corps du support s'etend de -3.575 a +7.15 mm
    // en hauteur. On descend uniquement le corps du bas de 1.425 mm :
    // son bord inferieur arrive ainsi exactement a y=0 (bas de l'ecran),
    // sans deplacer le trou de LED situe a y=marge_bord.
    decalage_corps_y = est_bas ? -1.425 : 0;

    translate([x_led, y_led, 0])
        difference() {
            // La branche devient horizontale dans le plan de l'ecran.
            // En haut, miroir sur X pour retourner verticalement le support.
            // En bas, pas de miroir ; le corps est simplement abaisse.
            translate([0, decalage_corps_y, 0])
                rotate([0, 0, 90]) {
                    if (est_bas)
                        corps_support(numero);
                    else
                        mirror([1, 0, 0]) corps_support(numero);
                }

            // Trou traversant pour la LED
            rotate(a = angle, v = axe)
                cylinder(h = depth + 2, r = led_diam/2, center=true);

            // Lamage / dégagement côté arrière, coaxial au trou incliné
            rotate(a = angle, v = axe)
                translate([0, 0, -led_height])
                    cylinder(h = depth + 0.2, r = (led_diam + 1)/2, center=true);
        }
}

// ---------------- APERCU 3D ----------------
// true  : affiche l'ecran, la Wiimote et les axes de visee.
// false : affiche uniquement les 4 supports pour l'export STL.
apercu = false;
afficher_rayons = true;

// Position de la Wiimote dans l'espace OpenSCAD.
// L'ecran est dans le plan XY (Z=0), le joueur est devant (Z positif).
module repere_gun() {
    // Corps simplifie de la Wiimote / du lightgun
    color("dimgray")
        translate([largeur_gun, hauteur_gun, distance_ecran])
            rotate([90, 0, 0])
                union() {
                    hull() {
                        translate([0, 0, -35]) cylinder(h=70, r=13, center=true);
                        translate([0, 0, 35]) cylinder(h=12, r=8, center=true);
                    }
                    translate([0, 0, 43]) sphere(r=8);
                }

    // Point de reference exact utilise pour les calculs
    color("red")
        translate([largeur_gun, hauteur_gun, distance_ecran])
            sphere(r=5);
}

// Trait de visée entre chaque LED et la position de la Wiimote
module rayon_vers_gun(x_led, y_led) {
    dx = largeur_gun - x_led;
    dy = hauteur_gun - y_led;
    dz = distance_ecran;
    longueur = sqrt(dx*dx + dy*dy + dz*dz);

    color("orange")
        translate([x_led, y_led, 0])
            rotate(a=acos(dz/longueur), v=[-dy, dx, 0])
                cylinder(h=longueur, r=0.8, center=false);
}

module ecran_apercu() {
    // Plaque fine et translucide, uniquement visuelle
    color([0.25, 0.55, 0.85, 0.22])
        translate([largeur_ecran/2, hauteur_ecran/2, -2])
            cube([largeur_ecran, hauteur_ecran, 4], center=true);
}

module supports_led() {
    // Numerotation vue de face : 1 haut-gauche, 2 haut-droite,
    // 3 bas-gauche, 4 bas-droite.
    support_oriente(positions_x[0], positions_y[1], 1);
    support_oriente(positions_x[1], positions_y[1], 2);
    support_oriente(positions_x[0], positions_y[0], 3);
    support_oriente(positions_x[1], positions_y[0], 4);
}

if (apercu) {
    ecran_apercu();
    supports_led();
    repere_gun();

    if (afficher_rayons) {
        for (x = positions_x) {
            for (y = positions_y) {
                rayon_vers_gun(x, y);
            }
        }
    }
} else {
    // Pour exporter les STL : passer apercu a false.
    supports_led();
}
