# Utiliser Shrimp'It avec une IA (MCP)

Shrimp'It MCP est un petit serveur local qui donne à une IA les outils d'image de Shrimp'It : **compresser, convertir (JPEG, PNG, WebP), redimensionner et agrandir** les images de votre PC. L'IA envoie ses demandes au serveur, qui appelle le même moteur que l'application : mêmes formats, mêmes réglages, mêmes limites.

- **Local** : aucune image ne quitte le PC et le serveur n'ouvre aucun port réseau. Le client IA le lance à la demande (transport `stdio`), sans fenêtre, et il s'arrête avec la session.
- **Limité à vos dossiers** : l'IA ne lit et n'écrit que dans les dossiers que vous déclarez.
- **Originaux intacts** : chaque résultat est un nouveau fichier ; un fichier existant n'est jamais écrasé (`photo-min.jpg`, puis `photo-min-2.jpg`…).
- **Indépendant de la fenêtre** : Shrimp'It n'a pas besoin d'être ouvert, ni même installé.

> **Quels clients ?** Ce paquet est un programme local : il s'installe dans un client capable de **lancer une commande `stdio`** sur votre PC (Codex, Claude Code, Claude Desktop, Google Antigravity…). Ce n'est **pas** un connecteur web : ChatGPT, Claude et Gemini dans un navigateur ne peuvent pas le lancer (voir [Applications web](#applications-web)).

## Les outils

| Outil | Rôle | Nom de sortie |
| --- | --- | --- |
| `shrimpit_info` | Version, dossiers autorisés, formats, limites, moteur de palette PNG | — |
| `shrimpit_compress_images` | Allège sans redimensionner (métadonnées retirées, palette PNG automatique) ; format d'origine par défaut | `nom-min.ext` |
| `shrimpit_convert_images` | Convertit en JPEG, PNG ou WebP à la même taille | `nom-min.ext` |
| `shrimpit_upscale_images` | Agrandit ×2, ×3 ou ×4 : photo, illustration ou Pixel Art, netteté réglable | `nom-x2.ext` |
| `shrimpit_resize_images` | Agrandit vers une largeur (proportions conservées) ou vers largeur × hauteur | `nom-LxH.ext` |

Règles communes :

- **Entrées** : chemins absolus de fichiers et/ou de dossiers (100 fichiers au plus par appel). Un dossier désigne les JPEG, PNG et WebP qu'il contient ; ses sous-dossiers ne sont parcourus que si `recursive` vaut `true` (désactivé par défaut).
- **Sortie** : `output_dir` (dossier absolu autorisé en écriture, créé au besoin). Sans lui, le premier dossier de sortie configuré.
- **Résultat par fichier** : chemin de sortie, format, dimensions et poids avant/après, encodage PNG retenu, erreur éventuelle. Dans un lot, un fichier en échec n'empêche pas les autres ; la réponse ne contient jamais de pixels.
- **Mêmes limites que l'application** : images statiques JPEG, PNG ou WebP de 25 mégapixels au plus ; sortie de 400 mégapixels au plus et contrôle de la mémoire ; côté de 65 500 px (JPEG) ou 16 383 px (WebP). Le redimensionnement **n'agrandit que** (comme le champ « Dimensions » de l'application : la réduction n'existe pas encore) ; avec `keep_ratio` (par défaut), seule la largeur est donnée et la hauteur en découle. Le mode Pixel Art donne toujours du PNG.
- **Qualité** : `quality` de 1 à 95 pour JPEG et WebP, ignorée en PNG. La transparence devient un fond blanc en JPEG.

## Télécharger et vérifier

Les fichiers se trouvent dans la section *Assets* de la [dernière release](https://github.com/AoHaneX/Shrimp-it/releases/latest), à partir de la première version qui les publie (les versions 1.3.0 et antérieures n'en contiennent pas). Les noms sont stables, `X.Y.Z` étant le numéro de version :

| Fichier | Pour qui |
| --- | --- |
| `ShrimpIt-MCP-vX.Y.Z-win64.zip` | Tous les clients : Codex, Claude Code, Antigravity, ou Claude Desktop en configuration manuelle |
| `ShrimpIt-MCP-vX.Y.Z.mcpb` | Claude Desktop : extension à ouvrir d'un double-clic |
| `SHA256SUMS.txt` | Empreintes SHA-256 de tous les fichiers de la release, MCP compris |

Les fichiers `ShrimpIt-vX.Y.Z-win64.zip` et `ShrimpIt-vX.Y.Z-setup.exe` sont l'application avec fenêtre ; à partir de la première version qui publie le serveur MCP, ils le contiennent aussi, dans le sous-dossier `mcp\` (`mcp\shrimpit-mcp.exe`), pour que ReefKit Launcher l'installe avec l'application et que ReefKit Tools le trouve sans configuration. Windows 10 ou 11 en 64 bits ; Python n'est pas nécessaire. Les exécutables ne sont pas signés : si SmartScreen s'affiche, choisissez « Informations complémentaires », puis « Exécuter quand même ».

Vérifiez le téléchargement (la ligne affichée doit être celle de `SHA256SUMS.txt`) :

```powershell
Get-FileHash .\ShrimpIt-MCP-v1.4.0-win64.zip -Algorithm SHA256
Select-String -Path .\SHA256SUMS.txt -Pattern 'ShrimpIt-MCP'
```

Ces empreintes protègent d'un téléchargement corrompu ; elles sont publiées par le même compte GitHub que les fichiers.

## Installation manuelle (ZIP)

1. Choisissez un dossier stable, par exemple `C:\Users\Jean Dupont\Outils\ShrimpIt-MCP` (évitez l'apostrophe dans ce chemin : elle complique les fichiers TOML).
2. Extrayez **toute** l'archive dedans : `shrimpit-mcp.exe` et le dossier `_internal` restent côte à côte.

   ```powershell
   Expand-Archive .\ShrimpIt-MCP-v1.4.0-win64.zip -DestinationPath "$env:USERPROFILE\Outils\ShrimpIt-MCP"
   ```

3. Créez un dossier dédié aux images que l'IA peut traiter, par exemple `C:\Users\Jean Dupont\Documents\ShrimpIt MCP`. Plus le dossier est précis, mieux c'est : évitez un disque entier (refusé) ou tout votre profil.
4. Vérifiez le programme :

   ```powershell
   & "$env:USERPROFILE\Outils\ShrimpIt-MCP\shrimpit-mcp.exe" --version
   ```

5. Déclarez-le dans votre client (sections suivantes), puis [vérifiez la connexion](#verifier-la-connexion).

### Choisir les dossiers accessibles

| Option | Variable d'environnement | Effet |
| --- | --- | --- |
| `--allow-dir DOSSIER…` | `SHRIMPIT_MCP_ALLOWED_DIRS` | Lecture **et** écriture |
| `--input-dir DOSSIER…` | `SHRIMPIT_MCP_INPUT_DIRS` | Lecture seule |
| `--output-dir DOSSIER…` | `SHRIMPIT_MCP_OUTPUT_DIRS` | Écriture seule |

Les options se répètent ou acceptent plusieurs dossiers (`--allow-dir "C:\A" "D:\B"`) ; dans les variables, séparez-les par `;`. Les deux sources s'additionnent. Les dossiers doivent exister ; le premier dossier de sortie reçoit les résultats quand l'IA n'indique pas `output_dir`.

Les limites s'appliquent aux **chemins résolus** : un chemin relatif, un `..` qui sort du dossier, un lien symbolique ou une jonction qui pointe hors des dossiers autorisés sont refusés, y compris pendant le parcours d'un dossier. Sans aucun dossier configuré, le serveur démarre mais refuse tout, et `shrimpit_info` l'indique.

## Configurer un client

Dans les exemples, le programme est `C:\Users\Jean Dupont\Outils\ShrimpIt-MCP\shrimpit-mcp.exe` et le dossier autorisé `C:\Users\Jean Dupont\Documents\ShrimpIt MCP`. Remplacez-les par vos chemins. **Ne remplacez jamais un fichier de configuration entier** : ajoutez ou mettez à jour la seule entrée `shrimpit`.

Des appels longs (gros lots, agrandissements) peuvent dépasser le délai d'un client : 60 s par outil par défaut dans Codex, 180 s dans Antigravity. Augmentez-le (`tool_timeout_sec`, `timeoutSeconds`) ou traitez moins de fichiers par appel.

### Codex (CLI, extension IDE, application ChatGPT/Codex pour Windows)

Ces trois clients partagent `%USERPROFILE%\.codex\config.toml` (documentation OpenAI, serveurs MCP).

```powershell
codex mcp add shrimpit -- "C:\Users\Jean Dupont\Outils\ShrimpIt-MCP\shrimpit-mcp.exe" --allow-dir "C:\Users\Jean Dupont\Documents\ShrimpIt MCP"
codex mcp get shrimpit
```

La commande ajoute la table `[mcp_servers.shrimpit]` sans toucher au reste. Pour changer les dossiers ou le chemin, `codex mcp remove shrimpit` puis relancez `add`, ou modifiez cette seule table. Écriture manuelle (chaînes TOML littérales entre apostrophes, sans doubler les `\`) :

```toml
[mcp_servers.shrimpit]
command = 'C:\Users\Jean Dupont\Outils\ShrimpIt-MCP\shrimpit-mcp.exe'
args = ['--allow-dir', 'C:\Users\Jean Dupont\Documents\ShrimpIt MCP']
startup_timeout_sec = 30
tool_timeout_sec = 300
```

Un chemin contenant une apostrophe ne peut pas être écrit ainsi : doublez alors les barres obliques inverses dans une chaîne entre guillemets (`"C:\\Users\\…"`). Une erreur de syntaxe invalide tout le fichier, pas seulement cette entrée.

- **Rechargement** : relancez `codex` ; dans l'application ou l'extension, *Paramètres › MCP servers* (ou le menu ⚙ de l'extension) puis *Restart*.
- **Vérification** : `/mcp` dans une session, ou `codex mcp list`.
- **Application ChatGPT/Codex pour Windows** : seule l'exécution locale peut lancer ce programme ; elle lit la même configuration. Les libellés exacts des menus varient selon la version de l'application.

### Claude Code

```powershell
claude mcp add --transport stdio --scope user shrimpit -- "C:\Users\Jean Dupont\Outils\ShrimpIt-MCP\shrimpit-mcp.exe" --allow-dir "C:\Users\Jean Dupont\Documents\ShrimpIt MCP"
claude mcp list
```

`--scope user` rend le serveur disponible dans tous vos projets ; `--scope project` l'écrit dans le `.mcp.json` du projet (partagé via Git : n'y mettez pas de chemin personnel) ; sans option, il est réservé au projet courant. Les options (`--transport`, `--scope`, `--env`) se placent **avant** le nom ; `--` sépare la commande du serveur. Pour modifier : `claude mcp remove shrimpit --scope user`, puis `add`. Dans une session, `/mcp` affiche l'état ; relancez la session après un changement.

### Claude Desktop

**Extension (recommandé)** : double-cliquez sur `ShrimpIt-MCP-vX.Y.Z.mcpb`, ou ouvrez *Paramètres › Extensions › Paramètres avancés › Installer l'extension…* (les libellés changent selon la version) et choisissez le fichier. Claude Desktop demande les **dossiers accessibles** (un ou plusieurs) : choisissez-les, activez l'extension et ouvrez une nouvelle conversation. L'extension embarque le programme : rien d'autre à télécharger. L'extension n'est pas signée ; Claude Desktop peut le signaler. Pour mettre à jour, installez le `.mcpb` de la nouvelle version ; pour désinstaller, supprimez l'extension dans *Paramètres › Extensions*.

**Configuration manuelle (ZIP)** : *Paramètres › Développeur › Modifier la configuration* ouvre le bon `claude_desktop_config.json` (`%APPDATA%\Claude\` ; l'installation depuis le Microsoft Store utilise un dossier sous `%LOCALAPPDATA%\Packages\Claude_…\`). Ajoutez la seule entrée `shrimpit` dans l'objet `mcpServers` existant, en gardant les autres entrées, puis quittez complètement Claude Desktop et relancez-le.

```json
{
  "mcpServers": {
    "shrimpit": {
      "command": "C:\\Users\\Jean Dupont\\Outils\\ShrimpIt-MCP\\shrimpit-mcp.exe",
      "args": ["--allow-dir", "C:\\Users\\Jean Dupont\\Documents\\ShrimpIt MCP"]
    }
  }
}
```

N'utilisez pas à la fois l'extension et l'entrée manuelle : l'IA verrait deux serveurs `shrimpit`.

### Google Antigravity (Gemini)

Ouvrez le panneau de l'agent, menu **…** › *MCP Servers* › *Manage MCP Servers* › *View raw config* : le fichier qui s'ouvre est le bon (`mcp_config.json`, sous `%USERPROFILE%\.gemini\` ; l'emplacement exact a changé entre versions, ne le devinez pas). Ajoutez l'entrée dans l'objet `mcpServers` existant :

```json
{
  "mcpServers": {
    "shrimpit": {
      "command": "C:\\Users\\Jean Dupont\\Outils\\ShrimpIt-MCP\\shrimpit-mcp.exe",
      "args": ["--allow-dir", "C:\\Users\\Jean Dupont\\Documents\\ShrimpIt MCP"],
      "timeoutSeconds": 300
    }
  }
}
```

Rechargez depuis le gestionnaire MCP (redémarrer le serveur) ou relancez Antigravity. Les outils MCP demandent une approbation tant que vous ne les autorisez pas.

### Applications web

ChatGPT, Claude et Gemini dans un navigateur ne lancent pas de programme sur votre PC : ils n'acceptent que des serveurs MCP **distants**, joignables en HTTPS depuis Internet (ChatGPT : *Plugins › Ajouter un serveur MCP personnalisé*, selon l'offre ; Claude : *Paramètres › Connecteurs › Ajouter un connecteur personnalisé*). Le ZIP et le `.mcpb` ne sont pas de tels connecteurs et ne doivent pas y être installés. Depuis un navigateur, installez Shrimp'It MCP dans une application locale (Codex, Claude Desktop, Claude Code) ou utilisez l'application Shrimp'It elle-même.

## Vérifier la connexion

1. Demandez à l'IA : « Appelle `shrimpit_info` ». La réponse doit afficher la version, vos dossiers et `png_palette_engine: true`.
2. Essayez : « Convertis en WebP les images de `C:\Users\Jean Dupont\Documents\ShrimpIt MCP`. » Les nouveaux fichiers apparaissent à côté, les originaux sont inchangés.
3. Sans client, le programme répond au protocole (il s'arrête à la fin de l'entrée) :

   ```powershell
   '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"1"}}}' | & .\shrimpit-mcp.exe --allow-dir "C:\Users\Jean Dupont\Documents\ShrimpIt MCP"
   ```

4. Pour un contrôle complet (outils, résultats, limites, collisions) avec le dépôt cloné : `.venv\Scripts\python.exe scripts\verify_mcp.py --exe "C:\…\shrimpit-mcp.exe"`.

Le serveur n'écrit sur `stdout` que le protocole ; ses diagnostics vont sur `stderr`, que les clients affichent dans leurs journaux. Claude Desktop conserve ces journaux dans le dossier `logs` de son dossier de données (`mcp-server-….log`).

## Mettre à jour ou désinstaller

- **Mise à jour** : téléchargez la nouvelle release, vérifiez-la, fermez le client, remplacez **tout** le dossier d'installation par le contenu du nouveau ZIP (ou installez le nouveau `.mcpb`). La configuration du client ne change pas tant que le chemin reste le même.
- **Désinstallation** : supprimez l'entrée `shrimpit` du client (`codex mcp remove shrimpit`, `claude mcp remove shrimpit --scope user`, la section du fichier JSON ou l'extension), puis le dossier d'installation. Vos images et les fichiers produits ne sont jamais supprimés.

## Dépannage

| Symptôme | Piste |
| --- | --- |
| Le client indique que le serveur n'a pas démarré | Lancez `shrimpit-mcp.exe --version` dans un terminal ; vérifiez que `_internal` est à côté de l'exécutable et que les dossiers `--allow-dir` existent (le message d'erreur est sur `stderr`). |
| « Chemin hors des dossiers autorisés » | Le chemin (une fois les liens et jonctions résolus) n'est pas dans un dossier déclaré ; appelez `shrimpit_info`. |
| « Aucun dossier de sortie autorisé » | Aucun dossier d'écriture n'est configuré : ajoutez `--allow-dir` ou `--output-dir`. |
| Délai dépassé sur un gros lot | Augmentez le délai du client ou envoyez moins de fichiers par appel. |
| Le fichier de configuration du client devient illisible | Un guillemet ou une barre oblique inverse mal échappé : en JSON, doublez les `\` ; en TOML, préférez les apostrophes simples. |

## Prompt IA — installer Shrimp'It MCP automatiquement

Collez ce texte dans un assistant **local** qui a accès à votre PC (Codex, Claude Code, Claude Desktop avec accès aux fichiers…). Il suit ce guide, installe le programme et vérifie le résultat ; seule une confirmation dans l'interface du client peut vous être demandée.

````text
Installe et configure Shrimp'It MCP sur mon PC Windows. Utilise ton accès au poste pour effectuer les étapes et vérifier le résultat. Commence par lire la section MCP du README officiel de `AoHaneX/Shrimp-it` et suis le guide qu'elle indique (docs/mcp.md).

1. Identifie le client local depuis lequel je te parle. Si je t'ai nommé un autre client, configure celui-là. Si la cible reste ambiguë, pose-moi une seule question sur le client à configurer.
2. Repère la dernière release stable officielle qui publie un artefact MCP compatible avec ce poste : `ShrimpIt-MCP-vX.Y.Z-win64.zip`, ou `ShrimpIt-MCP-vX.Y.Z.mcpb` pour Claude Desktop. Télécharge l'artefact approprié depuis `https://github.com/AoHaneX/Shrimp-it/releases` et vérifie sa somme dans le fichier `SHA256SUMS.txt` de la même release (Get-FileHash -Algorithm SHA256). Si aucune release compatible n'existe, indique-le et arrête l'installation.
3. Installe le programme dans un dossier utilisateur stable, par exemple `%USERPROFILE%\Outils\ShrimpIt-MCP` (extrais tout le ZIP : `shrimpit-mcp.exe` et `_internal` côte à côte). Pour Claude Desktop, utilise le `.mcpb`. Choisis les dossiers accessibles selon ma demande. Si je n'en ai précisé aucun, crée et utilise `%USERPROFILE%\Documents\ShrimpIt MCP` pour les entrées et les exports (option `--allow-dir`).
4. Enregistre ou mets à jour uniquement l'entrée `shrimpit` du client choisi (Codex : `codex mcp add shrimpit -- <exe> --allow-dir <dossier>` ; Claude Code : `claude mcp add --transport stdio --scope user shrimpit -- <exe> --allow-dir <dossier>` ; Claude Desktop : extension `.mcpb`, ou entrée `mcpServers.shrimpit` de son fichier de configuration ; Antigravity : entrée `mcpServers.shrimpit` du `mcp_config.json` ouvert par « View raw config »). Préserve les autres réglages et évite de créer une entrée en double : si `shrimpit` existe déjà, remplace-la. Suis la procédure du client pour recharger la configuration. Si une confirmation dans son interface exige ma participation (installer l'extension, approuver le serveur ou ses outils), amène-moi jusqu'à cette étape et indique le clic exact.
5. Vérifie que le serveur répond et que les outils sont visibles (`shrimpit_info` doit lister cinq outils, mes dossiers et `png_palette_engine: true`). Fais une conversion de test sur une petite image temporaire créée pour l'occasion dans le dossier autorisé (par exemple un PNG de 64 × 64 px converti en WebP avec `shrimpit_convert_images`). Vérifie que le fichier de sortie s'ouvre, que l'original a été préservé (même empreinte) et que le résultat correspond au format demandé. Supprime uniquement les fichiers temporaires que tu as créés pour ce test.
6. Donne-moi le résultat réel, la version installée (`shrimpit-mcp.exe --version`), le client configuré, les dossiers accessibles et une phrase prête à envoyer pour utiliser Shrimp'It, par exemple : « Compresse en WebP les images du dossier … avec Shrimp'It. » Si tu n'as pas accès à mon poste ou que la session est dans le navigateur, indique précisément ce qui bloque et donne le chemin le plus court pour poursuivre depuis un assistant local.
````
