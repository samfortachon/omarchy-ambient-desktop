# Omarchy Ambient Desktop (`samfortachon.ambient-desktop`)

Plugin todo-en-uno para **Omarchy + Hyprland** que combina música ambiental única por fondo de pantalla, auto-ocultado de barra solo por ratón, subida suave sincronizada con las ventanas y animación cinemática de apertura en Slant.

## Qué incluye

1. **Servicio unificado (`Service.qml`)**:
   - **Audio ambiental por fondo (`scripts/ambience_daemon.py`)**:
     - Cada uno de los **60 fondos** (`hollow-knight`, `ciudad`, `paisajes`, `star-wars`) reproduce su propia canción normalizada (`-16 LUFS`, Opus 160 kbps) y luego continúa con la playlist del tema en bucle.
     - Solo suena cuando el workspace activo está libre (0 ventanas visibles, pantalla encendida y desbloqueada).
     - *Fade-out* gradual de **`2500 ms`** calibrado a la curva cúbica de `mpv` al abrir cualquier ventana/terminal, y *fade-in* de **`2000 ms`** al volver al escritorio.
     - *Ducking* automático de **`600 ms`** al **`55%`** del volumen al abrir el selector de fondos (`omarchy-slant` / `omarchy-image-selector`).
   - **Auto-ocultado de barra solo por ratón (`scripts/cursor_watch.py`)**:
     - Oculta la barra tras **`3 segundos`** sin mover el ratón.
     - **Ignora completamente el teclado** (escribir o usar atajos no despierta la barra).
2. **Widget opcional de barra (`BarWidget.qml` + `i18n/`)**:
   - Indicador minimalista con `PopupCard` para ver la canción actual, cambiar de pista (`prev`/`next`), silenciar, subir/bajar volumen y activar/desactivar el auto-ocultado.
   - Multi-idioma (`en.json` y `es.json`) siguiendo el idioma de Omarchy en vivo.
3. **Parches y reglas de movimiento**:
   - [patches/bar-smooth-slide.patch](patches/bar-smooth-slide.patch): deslizamiento suave (`600 ms` subida / `550 ms` bajada) en `Bar.qml`.
   - [patches/slant-pullback.patch](patches/slant-pullback.patch): animación cinemática *pullback* (`580 ms`) al abrir `Super + Ctrl + Space` y expansión suave (`420 ms`) al cancelar con `Esc`.
   - [config/hypr-animations.lua](config/hypr-animations.lua): curva `barSmooth` (`windowsMove` `speed = 5.8`) sincronizada con la barra + `no_anim` en `omarchy-slant`.

## Instalación

```bash
cd ~/Projects/omarchy-ambient-desktop
./install.sh
```

Si lo instalas en una máquina nueva sin los `.opus` descargados:

```bash
~/.config/omarchy/plugins/samfortachon.ambient-desktop/scripts/ambience_daemon.py fetch-tracks
```

También es un repositorio válido de plugin Omarchy (`omarchy plugin validate ~/Projects/omarchy-ambient-desktop`), listo para publicar en Git e instalar con `omarchy plugin add <repo-url> --enable`.

## Comandos IPC útiles

```bash
omarchy-shell samfortachon.ambient-desktop status
omarchy-shell samfortachon.ambient-desktop toggleMute
omarchy-shell samfortachon.ambient-desktop nextTrack
omarchy-shell samfortachon.ambient-desktop prevTrack
omarchy-shell samfortachon.ambient-desktop setVolume 45
omarchy-shell samfortachon.ambient-desktop toggleAutoHide
```
