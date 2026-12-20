# GeForce NOW 4K Upscale

Prototype d’upscaling local pour Linux Mint sous **X11**.

> L’upscaling agrandit une image 1080p en 4K ; il n’ajoute pas de détail et ne force pas GeForce NOW à diffuser du 4K. Sur un écran 1080p, une fenêtre 4K sera trop grande pour être affichée entièrement. Un écran 4K ou un bureau virtuel 4K est nécessaire pour profiter de la sortie 3840×2160.

## Fonctionnalités

- capture d’une fenêtre X11, notamment une fenêtre dont le titre contient `GeForce NOW` ;
- capture hors écran avec XComposite pour permettre à la sortie de recouvrir la source ;
- prise en charge des sources X11 24 bits et 32 bits (ARGB) ;
- réaffichage redimensionné en 3840×2160 par défaut ;
- filtre XRender `bilinear` ou `nearest` ;
- liste des fenêtres pour retrouver l’identifiant de la source ;
- aucun paquet Python à installer.

## Prérequis sur Linux Mint

- Python 3 ;
- session **X11** (`echo $XDG_SESSION_TYPE` doit afficher `x11`) ;
- bibliothèques `libX11` et `libXrender` ;
- bibliothèque `libXcomposite` pour la capture hors écran (recommandée).

Si nécessaire, installez les paquets :

```bash
sudo apt update
sudo apt install python3 libx11-6 libxrender1 libxcomposite1
```

## Utilisation

Rendez le script exécutable si nécessaire :

```bash
chmod +x geforce_now_4k_upscale.py
```

Listez les fenêtres pour identifier GeForce NOW :

```bash
./geforce_now_4k_upscale.py --list-windows
```

Lancez ensuite l’upscaling avec le titre par défaut :

```bash
./geforce_now_4k_upscale.py
```

Le script utilise XComposite automatiquement lorsqu’il est disponible. Cette capture hors écran permet à la fenêtre de sortie de recouvrir la source sans capturer elle-même sa propre image. Pour forcer l’ancien chemin `XGetImage`, utilisez `--no-composite` ; dans ce mode, la sortie ne doit pas recouvrir la source.

Si plusieurs fenêtres correspondent, utilisez l’identifiant affiché :

```bash
./geforce_now_4k_upscale.py --window-id 0x1a00007
```

Options utiles :

```bash
./geforce_now_4k_upscale.py \
  --title "GeForce NOW" \
  --output-width 3840 \
  --output-height 2160 \
  --fps 30 \
  --filter bilinear
```

Pour un test sur un écran 1080p, réduisez la sortie :

```bash
./geforce_now_4k_upscale.py --output-width 1920 --output-height 1080
```

Appuyez sur **Échap** dans la fenêtre de sortie ou fermez-la pour quitter.

## Paquet Debian

Construisez le paquet `.deb` avec `dpkg-deb` :

```bash
./packaging/build-deb.sh /tmp/geforce-deb
sudo apt install /tmp/geforce-deb/geforce-now-4k-upscale_0.1.2_all.deb
```

Le paquet installe la commande `geforce-now-4k-upscale` et ses dépendances Linux Mint.

## Limites

- Ce prototype fonctionne uniquement sous X11, pas sous Wayland.
- La capture `XGetImage` de repli peut ne pas récupérer correctement les contenus accélérés par GPU ; dans ce cas, l’image capturée peut être noire ou incomplète. Sans XComposite, la fenêtre de sortie ne doit pas recouvrir la source.
- Avec XComposite, la source est redirigée hors écran ; selon le compositeur, sa présentation normale peut être interrompue pendant l’utilisation du prototype.
- Le redimensionnement ajoute de la latence et peut réduire la fluidité.
- Une sortie 4K nécessite un écran 4K ou un bureau virtuel 4K pour être visible entièrement.
- Ce projet n’est pas affilié à NVIDIA ou GeForce NOW.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```
