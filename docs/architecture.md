# Architecture et choix techniques

Document destiné aux personnes qui modifient le code. L’installation et l’utilisation sont décrites
dans le [README](../README.md).

## Organisation

```text
Shrimpit/
├── README.md                 Installation et utilisation
├── CHANGELOG.md              Historique des versions, repris dans les notes de release
├── pyproject.toml            Version, dépendances et outils
├── requirements-tested.txt   Versions directes de référence
├── LICENSE                   Licence du code
├── docs/                     Ce document, la distribution Windows et les captures du README
├── scripts/
│   ├── check.ps1             Ruff, formatage et tests
│   ├── security.ps1          pip check, Bandit et pip-audit
│   ├── verify_compression.py Mesure des sorties de compression
│   ├── build_windows.ps1     Livrables Windows dans release\ : PyInstaller, ZIP, autotest, installateur, MCP
│   ├── build_mcp.ps1         Serveur MCP : ZIP et .mcpb dans release\, essais stdio, sommes SHA-256
│   ├── verify_mcp.py         Session stdio réelle contre les sources ou un shrimpit-mcp.exe empaqueté
│   └── build_preview_examples.py Régénération des exemples avant/après
├── packaging/                Recettes PyInstaller (application et serveur MCP), Inno Setup, extension .mcpb
│                             (mcpb/manifest.json), convention de release ReefKit et son complément MCP
├── .github/workflows/        Contrôles à chaque push, audit hebdomadaire, release Windows sur tag vX.Y.Z
├── .github/dependabot.yml    Mises à jour hebdomadaires des actions (épinglées par SHA) et de pip
├── tests/                    Tests du moteur et de l’interface
└── src/shrimpit/
    ├── __main__.py           Point d’entrée
    ├── engine.py             Compression et agrandissement Pillow
    ├── png_compression.py    Choix automatique entre PNG fidèle et PNG à palette
    ├── upscale.py            Modes, interpolation et netteté d’agrandissement
    ├── limits.py             Plafonds de sortie et contrôle de la RAM
    ├── processing.py         Aperçus, options et planification des sorties
    ├── history.py            Historique local et écritures JSON atomiques
    ├── examples.py           Lecture des aperçus de démonstration
    ├── filenames.py          Validation des noms de fichiers Windows
    ├── errors.py             Erreurs métier et messages d’erreur en français
    ├── preferences.py        Lecture fiable des préférences
    ├── diagnostics.py        Journaux locaux de taille limitée
    ├── resources.py          Chemins des assets et du dossier de données
    ├── selftest.py           Autotest d’une version installée ou empaquetée
    ├── mcp_server.py         Serveur MCP stdio : outils, résultats structurés, point d’entrée shrimpit-mcp
    ├── mcp_access.py         Dossiers autorisés, chemins résolus, noms de sortie sans collision
    ├── assets/               Images, GIF, sons, police et licence
    └── gui/
        ├── main_window.py    Fenêtre principale et navigation
        ├── navigation.py     Sidebar et son animation
        ├── theme.py          Couleurs, police et icônes
        ├── widgets.py        Widgets réutilisables
        ├── comparison.py     Comparaison avant/après avec séparation mobile
        ├── workers.py        Traitements dans des threads Qt
        ├── history_thumbnails.py Miniatures de l’historique hors du thread d’interface
        ├── output_settings.py Format, qualité, facteur, dimensions et modèle de nom
        ├── upscale_controls.py Choix du mode et réglages de netteté
        ├── notifications.py  Son et notification de fin
        └── pages/
            ├── common.py     En-têtes partagés
            ├── home.py       Accueil
            ├── processing.py Compression et agrandissement
            ├── progress.py   Progression et bilan
            ├── history.py    Lots, fiches de détails et suppressions des références
            └── settings.py   Paramètres
```

## Principes

- Le moteur (`engine.py`, `upscale.py`, `limits.py`, `processing.py`, `history.py`) ne dépend pas de Qt.
  L’interface construit des `Options`, puis confie les calculs aux workers.
- Les workers transmettent les résultats par signaux ; les widgets ne sont modifiés que dans le thread
  principal. Les workers d’aperçu et d’export partagent un verrou : un seul calcul Pillow lourd à la fois,
  avec une attente annulable.
- Une sortie est créée en mode exclusif (`open("xb")`) : un fichier existant n’est jamais remplacé.
  En cas d’erreur gérée, le fichier partiel est supprimé.
- Les erreurs de Pillow et du système sont traduites par `errors.describe_error` ; le détail technique
  reste dans les journaux (`%LOCALAPPDATA%\BlueShrimp\Shrimpit\logs`, trois fichiers de 1 Mo au maximum).
  Si une autre instance garde le journal ouvert, Windows refuse sa rotation : l’écriture continue alors dans
  le fichier courant, qui peut dépasser temporairement 1 Mo, au lieu de perdre le message.
- Les pixels sont normalisés en RGB/RGBA 8 bits ; l’orientation EXIF est appliquée, puis les métadonnées
  et profils ICC sont retirés en recréant l’image. Les niveaux de gris 16 bits (`I;16`) sont divisés par
  256 avant conversion, car une conversion directe de Pillow écrête les valeurs et blanchit l’image.
- Interface et documentation en français ; commentaires et docstrings en anglais.

`gui/pages/processing.py` gère la liste d’images, les aperçus et l’export ; les réglages de sortie et le
modèle de nom sont dans `gui/output_settings.py`.

## Compression PNG

`png_compression.choose_png` reçoit les pixels normalisés d’une compression PNG (jamais d’un agrandissement)
et renvoie les octets à écrire avec l’encodage retenu (`lossless`, `original`, `palette`, `palette_refined`
ou `palette_alpha`),
exposé par `ConversionResult.png_encoding`, l’aperçu et l’historique.

- Encodage d’origine (`original`, 1.2.0) : quand la source est un PNG, `engine` passe ses octets à
  `choose_png`. `strip_png` ne garde que `IHDR`, `PLTE`, `tRNS`, `IDAT` et `IEND`, après contrôle des longueurs
  et des CRC ; il refuse les PNG 16 bits et tout bloc critique inconnu. `original_encoding` relit le résultat
  et le compare par bandes aux pixels normalisés : il n’est utilisé que s’il est identique et plus léger que le
  PNG fidèle de Pillow. Les palettes doivent alors être plus légères que lui pour l’emporter.

- Candidats, dans l’ordre : palette exacte si l’image a 256 valeurs RGBA ou moins (`exact_palette`, sans
  perte), sinon octree de Pillow sur l’image dont les couleurs cachées sous l’alpha 0 sont vidées ; puis
  palette affinée ExoQuant (`refined_palette_candidate`, 1.3.0) ; puis, si l’image a des pixels
  semi-transparents, couleurs réduites avec l’alpha d’origine recopié. Le premier candidat plus léger que
  le PNG fidèle et accepté par `Fidelity.acceptable` l’emporte. Les seuils sont les mêmes pour tous.
- `measure` rouvre le candidat encodé et le compare sur fond blanc et noir : PSNR global, pire bloc 4 × 4,
  faux contours (bandes) et erreur des pixels semi-transparents ; un pixel transparent qui ne l’est plus
  rejette le candidat. Les seuils sont des constantes du module, justifiées par les mesures du README.
- Les variantes sont facultatives : une `MemoryError` pendant leur construction ou leur mesure conserve le PNG
  fidèle déjà encodé (avertissement dans les journaux). Seul un manque de mémoire pendant l’encodage fidèle fait
  échouer l’image.
- Libimagequant (pngquant) n’est pas utilisé : sous GPL v3 ou licence commerciale, il imposerait la GPL à la
  distribution, qui doit rester sous MIT. `MEDIANCUT` et `MAXCOVERAGE` de Pillow n’acceptent pas l’alpha, et leurs
  k-moyennes coûtent plusieurs secondes.
- `measure` compare les images par bandes de `BAND_ROWS` lignes (256) et additionne exactement chaque critère :
  le résultat est identique à une comparaison de l’image entière, sans copies pleine taille. Pic mesuré sur
  une image transparente de 25 MP : 0,74 Gio (1,6 Gio en comparant l’image entière), contre 0,5 Gio pour le
  seul PNG fidèle ; durée 7,1 s contre 2,2 s. L’aperçu de compression appelle le même code, sans raccourci,
  pour afficher le poids et l’encodage réels.

### Palette affinée (ExoQuant)

- `native/exoquant.c` et `exoquant.h` : ExoQuant v0.7 de Dennis Ranke (MIT), copié depuis
  `exoticorn/exoquant@4ec54ab` puis modifié (liste en tête du fichier) : échecs d’allocation signalés par
  `exq_failed`, tri de l’histogramme en tri fusion itératif recevant sa direction en paramètre (plus de
  variable globale ni de récursion profonde), direction nulle au lieu de NaN pour un nœud de couleurs
  identiques, cache des couleurs absentes de l’histogramme dans `exq_map_image`, suppression de
  `exq_map_image_random` (`rand()`). Le code C n’a plus d’état global : plusieurs threads peuvent l’appeler.
- `scripts/build_png_engine.py` compile `native/exoquant.dll` avec `ziglang` (extra `build`, Zig 0.15.2) en
  `-O2 -Wall -Werror`, cible `x86_64-windows-gnu`. La DLL ne dépend que de `KERNEL32` et de l’UCRT
  (`api-ms-win-crt-*`), présents sur Windows 10 et 11 ; deux compilations donnent le même fichier. Elle n’est
  pas versionnée : `check.ps1`, les workflows et `build_windows.ps1` la compilent. `shrimpit.spec` la déclare
  comme binaire et refuse de construire sans elle ; les sources C ne sont pas embarquées.
- `refined_palette.py` charge la DLL par `ctypes` (une seule fois, `functools.cache`) et déclare chaque
  signature. DLL absente, illisible ou incomplète : `builder` renvoie `None` et la variante est ignorée.
  `PaletteBuilder` vide les couleurs cachées sous l’alpha 0, échantillonne une grille de 192 × 192 pixels au
  plus proche voisin, réserve l’entrée 255 entièrement transparente aux pixels d’opacité nulle et demande au
  plus autant de couleurs que l’échantillon en contient (ExoQuant ne peut pas diviser une couleur unique).
  Les pixels de l’image sont passés en lecture seule (`bytes`) ; les sorties sont des `bytearray`.
- `refine` compare le candidat à la source sur fond blanc et noir par bandes de 256 lignes et ajoute à
  l’histogramme, avec un pas régulier, au plus 32 768 pixels dont l’écart dépasse 16 niveaux.
- `png_compression.refined_palette_candidate` construit la palette, la mesure avec `measure`, et l’affine
  au plus `MAX_REFINEMENTS` (3) fois : il s’arrête dès qu’une passe est acceptée, ou renvoie `None` dès qu’une
  passe échoue sur les faux contours ou le PSNR global, que l’affinage ne corrige pas. `choose_png` refait
  ensuite le contrôle sur le fichier encodé, comme pour les autres variantes.
- Limites : `MAX_PIXELS` (2³¹ − 1) protège les compteurs `int` du code C, bien au-delà des 25 MP acceptés en
  entrée. Un échec d’allocation dans le C lève `MemoryError`, que `choose_png` traite comme pour les autres
  variantes (PNG fidèle conservé). Le traitement reste sérialisé par `gui/workers.processing_slot`.
- Tests : `tests/test_refined_palette.py` (couleurs rares retrouvées par l’affinage, arrêt sur les bandes,
  entrée transparente réservée, images de 1 pixel, uniformes ou transparentes, déterminisme entre threads,
  DLL absente ou endommagée). Avec `SHRIMPIT_REQUIRE_PNG_ENGINE=1` (`check.ps1`, CI), une DLL absente fait
  échouer les tests au lieu de les ignorer. L’autotest du portable vérifie aussi qu’elle se charge.
- Les images personnelles de comparaison restent dans `tests/n/`, exclu de Git.

## Agrandissement

| Mode | Traitement |
| --- | --- |
| Photographie | Lanczos, puis masque de netteté (40 %, 0,8 px, seuil 3 par défaut, désactivable) |
| Illustration | Bicubic par défaut, Lanczos au choix, sans netteté |
| Pixel Art | Nearest Neighbor, facteurs entiers et PNG uniquement |

**Réglage photo.** Quatre variantes ont été comparées en ×2, ×3 et ×4 sur la photographie de référence
`astronaut` de [scikit-image](https://scikit-image.org/docs/0.25.x/api/skimage.data.html#skimage.data.astronaut),
réduite puis réagrandie : sans netteté, 40 %/0,8 px/3, 60 %/1,0 px/3 et 100 %/1,5 px/2. La variante
forte accentue visiblement les contours. 40 %/0,8 px/3 a été retenue comme compromis discret ; ce choix
repose sur une seule image de référence, pas sur une validation universelle.

**Illustration.** Sur une transition nette, Bicubic dépasse de 11 à 12 niveaux contre 17 à 19 pour Lanczos,
d’où un halo moins marqué : Bicubic est donc le réglage par défaut.

**Transparence.** Pillow redimensionne les RGBA en alpha prémultiplié, ce qui évite les franges de couleurs
cachées. La netteté n’agit que sur RGB, hors des zones transparentes et de leur voisinage. En JPEG, le fond
blanc est appliqué après le redimensionnement. Pixel Art répète les valeurs exactes, sans prémultiplication.

**xBRZ** n’est pas intégré : sa licence GPLv3 imposerait ses conditions au projet MIT, il n’existe pas de
wrapper Python/Windows maintenu, et son lissage modifie le dessin des pixels.

## Grands exports

- Entrée limitée à 25 MP ; sortie d’agrandissement limitée à 400 MP (×4 d’une source de 25 MP).
- WebP : 16 383 pixels maximum par côté, JPEG : 65 500. Ces limites des encodeurs sont vérifiées avant le
  décodage, en compression comme en agrandissement, pour éviter un calcul inutile et un message d’erreur
  trompeur.
- Aperçu automatique jusqu’à 25 MP de sortie ; au-delà, seul l’export complet est proposé.
- L’aperçu d’agrandissement encode le PNG sans optimisation (`fast_png`) : pixels identiques, environ six fois
  plus rapide sur une sortie de 16 MP (1,1 s au lieu de 6,7 s), mais fichier un peu plus lourd. Son poids est
  donc affiché comme une estimation (« ≈ »). L’export et l’aperçu de compression restent optimisés.
- Au-delà de 25 MP, `limits.py` lit la RAM disponible avec l’API Windows et estime le besoin :
  12 octets par pixel de sortie en Pixel Art, 20 en Illustration ou photo sans netteté, 32 avec netteté,
  plus 16 octets par pixel source et 128 Mio de marge. L’estimation doit tenir dans 80 % de la RAM
  disponible. Si la RAM ne peut pas être lue (hors Windows), ces grands exports sont refusés.

Ces coefficients sont prudents mais ne garantissent pas l’absence de `MemoryError`, qui reste gérée.

## Historique

Fichier : `%LOCALAPPDATA%\BlueShrimp\Shrimpit\history.json`. Il ne contient que des chemins et des
métadonnées, jamais d’image ni de miniature. Les dates sont en UTC.

```text
{ "version": 1, "batches": [ { "id", "created_at", "images": [
    { "id", "created_at", "source", "destination",
      "operation": "compression" | "upscale",
      "parameters": { …réglages et dimensions réellement appliqués… },
      "input_bytes", "output_bytes" } ] } ] }
```

- Chaque image réussie est enregistrée depuis le worker d’export. Une erreur d’historique est signalée
  dans le bilan sans invalider l’image exportée.
- Écriture atomique : fichier temporaire dans le même dossier, `fsync`, puis `os.replace`. Un verrou de
  fichier (`history.lock`) empêche deux instances d’écrire en même temps ; une instance attend jusqu’à
  2 secondes que l’autre ait terminé avant de signaler une erreur.
- Un JSON invalide, ou une date impossible à convertir en heure locale, est copié dans
  `history-invalid-<id>.json`, puis remplacé par un historique vide. Au-delà de 32 Mio, le fichier n’est
  pas chargé ; « Effacer tout l’historique » reste disponible et le remplace après confirmation.
- Le fichier entier est réécrit à chaque image. Pour borner ce coût, seules les 5 000 dernières entrées
  (`MAX_HISTORY_ENTRIES`) sont conservées : à chaque ajout, les références des lots les plus anciens sont
  oubliées en premier, puis celles du lot en cours, sans jamais retirer l’entrée qui vient d’être ajoutée.
  Mesuré sous Windows : environ 5 Mo et 0,2 s d’écriture au maximum, contre 0,9 s par image et un blocage au
  plafond de 32 Mio (vers 31 000 entrées) sans cette limite. Les images ne sont jamais supprimées.
- Dans l’interface, les lots se déplient par groupes de 20 et les miniatures sont décodées une à une hors
  du thread d’interface. Supprimer une référence ne supprime jamais l’image sur le disque.

## Assets

- `backgrounds/` : `ocean.png` (pixel art dessiné sur une grille de 4 pixels, réduit de moitié au plus
  proche voisin sans perte) et `sidebar-shrimpy.png`.
- `icons/` : `home`, `image`, `expand`, `history` et `settings`, en carrés de 256 px. Les marges
  transparentes sont compensées au rendu ; si un PNG manque, un dessin Qt simple le remplace.
- `branding/shrimpy.png`, `animations/*.gif` et `sounds/finish.ogg`.
- `examples/` : aperçus de démonstration, régénérables avec `scripts/build_preview_examples.py`
  (voir [leur documentation](../src/shrimpit/assets/examples/README.md)).
- La police Chakra Petch est fournie avec sa licence dans `assets/licenses/`. Elle ne contient pas
  l’apostrophe typographique : le nom affiché est donc `Shrimp'It`.

Les droits des ressources sont décrits dans la section « Licence et ressources » du
[README](../README.md#licence-et-ressources).

## Distribution Windows

`scripts/build_windows.ps1` enchaîne les étapes suivantes (mode d’emploi : [Distribution Windows](distribution-windows.md)) :

1. La version est lue dans `src/shrimpit/__init__.py` ; elle nomme les livrables
   `ShrimpIt-vX.Y.Z-win64.zip` et `ShrimpIt-vX.Y.Z-setup.exe`, déposés dans `release\` avec
   `SHA256SUMS.txt` et `release-notes.md` (convention de release ReefKit, `packaging/reefkit_release.py`).
   L’interpréteur (3.11+, 64 bits) est vérifié et l’extra `build` installé dans `.venv` s’il manque.
2. PyInstaller construit un dossier `dist\ShrimpIt\` (mode « un dossier », sans console) à partir de
   `packaging/shrimpit.spec`. L’icône `.ico` est générée depuis `branding/shrimpy.png` et les informations
   de version Windows depuis `shrimpit.__version__`.
3. Le rendu OpenGL logiciel, Qt Quick/QML et les traductions Qt autres que le français sont retirés :
   l’application n’utilise que Qt Widgets et Qt Multimedia (environ 116 Mo au lieu de 156 Mo).
4. Le dossier est compressé avec `ShrimpIt.exe` à la racine de l’archive. Python écrit l’archive : le
   `ZipFile` de .NET Framework utilisé par Windows PowerShell 5.1 produit des chemins avec `\`, que certains
   outils d’extraction refusent.
5. L’archive est extraite dans un dossier temporaire dont le nom contient des espaces, puis
   `ShrimpIt.exe --self-test <rapport>` y est lancé avec un `PATH` réduit aux dossiers de Windows et sans
   variable `PYTHON*`. L’autotest (`selftest.py`) convertit les exemples dans les trois formats, essaie les
   trois modes d’agrandissement, lit la mémoire disponible avec l’API Windows utilisée pour les grands
   exports, décode les animations et le son, vérifie la traduction Qt et construit la
   fenêtre principale avec des préférences et un historique temporaires.
6. Inno Setup compile `packaging/shrimpit.iss` ; le script lui transmet la version et le nom du fichier.

L’installateur s’installe par défaut pour l’utilisateur courant (`{autopf}` sans droits administrateur),
supprime `_internal\` avant une mise à jour pour ne garder aucune ancienne bibliothèque, et enregistre
l’identifiant `BlueShrimp.Shrimpit` sur le raccourci pour que la barre des tâches regroupe les fenêtres.
L’`AppId` de `shrimpit.iss` ne doit jamais changer : Windows l’utilise pour reconnaître les mises à jour.
La désinstallation ne supprime jamais les images. Elle propose de supprimer
`%LOCALAPPDATA%\BlueShrimp\Shrimpit` et la clé `HKEY_CURRENT_USER\Software\BlueShrimp\Shrimpit` (réponse
par défaut : non) ; une désinstallation silencieuse les conserve. Le dossier et la clé `BlueShrimp` parents ne
sont retirés que s’ils sont vides, car d’autres applications ReefKit peuvent les utiliser.

## Serveur MCP

`shrimpit-mcp` (`mcp_server.py`, guide utilisateur : [mcp.md](mcp.md)) expose le moteur à un client IA par le
SDK Python `mcp` et le transport `stdio` : le client lance le processus à la demande, sans fenêtre ni port. Il
n'importe jamais Qt (un test le vérifie) et appelle directement `processing.process`, donc `convert_image` et
`upscale_image` : formats, réglages, algorithmes et limites sont ceux de l'application, y compris la règle
qui n'autorise que l'agrandissement pour les dimensions personnalisées. `stdout` est réservé au protocole ;
les diagnostics vont sur `stderr`.

- **Outils** : `shrimpit_info`, `shrimpit_compress_images`, `shrimpit_convert_images`,
  `shrimpit_upscale_images`, `shrimpit_resize_images`. Les schémas viennent des annotations (bornes de
  qualité, énumérations des modes) ; les réglages sont revalidés par le moteur (`UpscaleSettings.validate`).
  Une erreur de paramètre échoue l'appel ; une erreur de fichier reste dans le résultat de ce fichier, les
  autres résultats d'un lot restant utilisables. La réponse est un `BatchResult` structuré, jamais de pixels.
- **Dossiers** (`mcp_access.py`) : `--input-dir`, `--output-dir`, `--allow-dir` et variables
  `SHRIMPIT_MCP_*`. Chaque chemin demandé passe par `os.path.realpath` avant d'être comparé aux dossiers
  configurés : liens symboliques et jonctions sont suivis, un chemin relatif est refusé, et le parcours
  récursif (désactivé par défaut) n'entre pas dans un dossier qui sort de la zone autorisée. Une
  racine de disque est refusée comme dossier autorisé. Limite connue : entre le contrôle et l'écriture, un
  lien créé par un autre processus local pourrait rediriger la sortie (fenêtre très courte, même compte).
- **Sorties sans collision** : le moteur écrit sous un nom temporaire privé (`.shrimpit-<hex>.ext`, création
  exclusive), puis `claim_name` renomme vers le premier nom libre (`nom-min.jpg`, `nom-min-2.jpg`…). Sous
  Windows, renommer vers un fichier existant échoue : deux clients simultanés ne s'écrasent jamais, ce que
  `scripts/verify_mcp.py` éprouve avec quatre processus. Les originaux ne sont jamais ouverts en écriture.
- **Traitement** : un fichier à la fois dans un thread de travail (la boucle d'événements répond aux
  annulations et signale la progression). Plafond de 100 fichiers par appel, pour rester sous les délais
  des clients.
- **Empaquetage** : `packaging/shrimpit-mcp.spec` (PyInstaller, console, sans PySide6) embarque `exoquant.dll` et les licences
  tierces ; `packaging/mcp_release.py` produit le ZIP (`shrimpit-mcp.exe` à la racine) et prépare le dossier
  de l'extension, que la CLI `@anthropic-ai/mcpb` (version épinglée dans `build_mcp.ps1`) valide et emballe à
  partir de `packaging/mcpb/manifest.json`. `build_mcp.ps1` extrait chaque artefact dans un dossier à espaces
  et accents et lance `verify_mcp.py --exe` avec un `PATH` réduit à Windows. `mcp_release.py finalize` ajoute
  les deux fichiers à `SHA256SUMS.txt` et aux notes ; son `verify` contrôle le fichier entier, car l'outil
  commun `reefkit_release.py` (identique dans chaque dépôt ReefKit) refuse les noms hors convention.

## Vérifications

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check.ps1
.\.venv\Scripts\python.exe .\scripts\verify_compression.py --output "$env:TEMP\shrimpit-mesures"
```

`scripts/verify_mcp.py` éprouve le serveur MCP par une session `stdio` réelle (découverte des outils,
parité octet pour octet avec le moteur, collisions, clients simultanés, jonctions, chemins refusés) ; le
test `tests/test_mcp_server.py` le lance sur les sources.

`verify_compression.py` convertit les PNG des assets (ou les images passées avec `--inputs`) en PNG,
JPEG et WebP à plusieurs qualités, contrôle dimensions et transparence, exige des pixels identiques pour un
PNG fidèle et le critère de `png_compression.measure` pour un PNG à palette, puis écrit
`measurements.csv` et `summary.json` dans un nouveau dossier. Les tests graphiques s’exécutent hors écran :
l’affichage réel, les notifications et le son restent à vérifier manuellement.
