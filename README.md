# DELOBO Decky Installer

Instalador gráfico para Windows que consulta la última release estable de Decky Loader, descarga el código fuente y `PluginLoader-win.exe`, prepara `homebrew/services`, crea el indicador CEF si falta y abre PluginLoader y Steam en Big Picture.

## Compilar sin instalar Python en tu PC

Este proyecto incluye GitHub Actions. Consulta [`LEEME_GITHUB.txt`](LEEME_GITHUB.txt): GitHub compila el EXE en una máquina Windows y publica el archivo como artefacto descargable.

## Avisos

- Cierra Steam completamente antes de instalar.
- Se conserva `homebrew/plugins` y se respalda `homebrew/services` antes de modificarlo.
- Si la release estable no contiene `PluginLoader-win.exe`, la instalación se cancela.
- Decky se desarrolla principalmente para Steam Deck/SteamOS. La compatibilidad de plugins en Windows no está garantizada.
