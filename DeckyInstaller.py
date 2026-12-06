import os, sys, json, shutil, zipfile, tempfile, threading, subprocess, time, hashlib, urllib.request, urllib.error, winreg, re, ctypes, webbrowser, locale, socket
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

APP_NAME = 'Decky Loader'
KOFI_URL = 'https://ko-fi.com/delobo'
REPO_RELEASES_URL = 'https://github.com/SteamDeckHomebrew/decky-loader/releases/latest'
REPO_API = 'https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases'
SOURCE_URL = 'https://github.com/SteamDeckHomebrew/decky-loader/archive/refs/tags/{tag}.zip'
USER_HOME = Path.home()
HOMEBREW = USER_HOME / 'homebrew'
SERVICES = HOMEBREW / 'services'
APP_SETTINGS_DIR = Path(os.environ.get('LOCALAPPDATA', str(USER_HOME / 'AppData' / 'Local'))) / 'DELOBO' / 'DeckyInstaller'
APP_SETTINGS_FILE = APP_SETTINGS_DIR / 'settings.json'

# Oculta las ventanas de consola de procesos auxiliares en Windows.
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_STARTUPINFO = None
if os.name == 'nt':
    _STARTUPINFO = subprocess.STARTUPINFO()
    _STARTUPINFO.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    _STARTUPINFO.wShowWindow = subprocess.SW_HIDE


def _hidden_subprocess_kwargs():
    """Hide helper console windows such as PowerShell and taskkill."""
    kwargs = {'creationflags': _NO_WINDOW}
    if _STARTUPINFO is not None:
        kwargs['startupinfo'] = _STARTUPINFO
    return kwargs


def _hidden_console_process_kwargs():
    """Prevent a console executable from creating a visible console window."""
    return {'creationflags': _NO_WINDOW}


def _steam_process_running(image_name='steam.exe'):
    """Return whether a Steam process with the given image name is still running."""
    try:
        result = subprocess.run(
            ['tasklist', '/FI', f'IMAGENAME eq {image_name}', '/FO', 'CSV', '/NH'],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            timeout=8, check=False, **_hidden_subprocess_kwargs()
        )
        return image_name.lower() in (result.stdout or '').lower()
    except Exception:
        # If tasklist itself fails, do not assume the process has exited.
        return True


def _get_steam_executable_for_shutdown():
    """Find Steam's executable so it can receive its own graceful shutdown command."""
    candidates = []
    for hive, keypath, value_name in (
        (winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam', 'SteamPath'),
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'),
        (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Valve\Steam', 'InstallPath'),
    ):
        try:
            with winreg.OpenKey(hive, keypath) as key:
                value, _ = winreg.QueryValueEx(key, value_name)
                if value:
                    candidates.append(Path(value) / 'steam.exe')
        except OSError:
            pass
    candidates.extend([
        Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')) / 'Steam' / 'steam.exe',
        Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')) / 'Steam' / 'steam.exe',
    ])
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def _close_steam_completely():
    """Ask Steam to shut down normally, then force-close leftovers and wait for exit."""
    if not _steam_process_running('steam.exe'):
        # Clean up orphaned web helpers too, but do not touch unrelated processes.
        if _steam_process_running('steamwebhelper.exe'):
            subprocess.run(['taskkill', '/IM', 'steamwebhelper.exe', '/T', '/F'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=12, check=False, **_hidden_subprocess_kwargs())
        return not _steam_process_running('steam.exe')

    steam_exe = _get_steam_executable_for_shutdown()
    if steam_exe:
        try:
            subprocess.run([str(steam_exe), '-shutdown'], cwd=str(steam_exe.parent),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=15, check=False, **_hidden_subprocess_kwargs())
        except Exception:
            pass

    # Give Steam time to close its client, Big Picture and child processes cleanly.
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if not _steam_process_running('steam.exe'):
            break
        time.sleep(0.5)

    # If Steam ignored -shutdown, terminate the remaining process tree.
    if _steam_process_running('steam.exe'):
        subprocess.run(['taskkill', '/IM', 'steam.exe', '/T', '/F'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15, check=False, **_hidden_subprocess_kwargs())

    # Steam's web helpers can outlive the main window; remove only its named helpers.
    if _steam_process_running('steamwebhelper.exe'):
        subprocess.run(['taskkill', '/IM', 'steamwebhelper.exe', '/T', '/F'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15, check=False, **_hidden_subprocess_kwargs())

    # Verify the main client really exited before allowing the installer to relaunch it.
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if not _steam_process_running('steam.exe'):
            return True
        time.sleep(0.5)
    return not _steam_process_running('steam.exe')


def _image_process_running(image_name):
    """Check for any process with this exact executable image name."""
    try:
        result = subprocess.run(
            ['tasklist', '/FI', f'IMAGENAME eq {image_name}', '/FO', 'CSV', '/NH'],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            timeout=8, check=False, **_hidden_subprocess_kwargs()
        )
        # tasklist returns INFO: No tasks... when there is no match.
        for line in (result.stdout or '').splitlines():
            if line.strip().startswith('"'):
                first_column = line.split('","', 1)[0].strip('"')
                if first_column.lower() == image_name.lower():
                    return True
        return False
    except Exception:
        # Fail closed: do not proceed if process detection itself failed.
        return True


def _close_all_pluginloader_instances():
    """Terminate every PluginLoader process and verify that none remain."""
    if os.name != 'nt':
        return True

    last_detail = ''
    # Short polling keeps startup responsive while still catching respawns.
    for attempt in range(3):
        if not _image_process_running('PluginLoader-win.exe'):
            return True

        try:
            result = subprocess.run(
                ['taskkill', '/IM', 'PluginLoader-win.exe', '/T', '/F'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, timeout=10, check=False, **_hidden_subprocess_kwargs()
            )
            last_detail = (result.stdout or '').strip()
            if result.returncode not in (0, 128) and not last_detail:
                last_detail = f'taskkill terminó con código {result.returncode}'
        except subprocess.TimeoutExpired:
            last_detail = 'taskkill agotó el tiempo de espera'
        except Exception as exc:
            last_detail = str(exc)

        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if not _image_process_running('PluginLoader-win.exe'):
                return True
            time.sleep(0.25)

    if _image_process_running('PluginLoader-win.exe'):
        raise RuntimeError(
            'Windows no permitió cerrar todas las instancias de PluginLoader-win.exe. '
            'Puede que estén ejecutándose como administrador o que otro proceso las reinicie. '
            f'Respuesta de taskkill: {last_detail or "sin detalles"}. '
            'Prueba ejecutar DeckyInstaller como administrador y vuelve a intentarlo.'
        )
    return True


def _local_port_is_free(port=1337):
    """Return True only when the installer can bind the local Decky port."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def close_existing_instances_and_services():
    """Close older installer instances, then fully shut down Steam and PluginLoader."""
    messages = []
    if os.name != 'nt':
        return messages

    # Match this exact executable (PyInstaller build) or this exact script path
    # (development run), so unrelated Python applications are never terminated.
    try:
        if getattr(sys, 'frozen', False):
            match_expr = f"$_.ExecutablePath -eq '{str(Path(sys.executable).resolve()).replace(chr(39), chr(39)*2)}'"
        else:
            script_path = str(Path(__file__).resolve()).replace("'", "''")
            match_expr = f"($_.CommandLine -and $_.CommandLine.Contains('{script_path}'))"
        ps = (
            "$selfPid = " + str(os.getpid()) + "; "
            "$target = Get-CimInstance Win32_Process | Where-Object { "
            "$_.ProcessId -ne $selfPid -and " + match_expr + " }; "
            "foreach ($p in $target) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }"
        )
        subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', ps],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12, check=False,
                       **_hidden_subprocess_kwargs())
        messages.append('Se comprobaron y cerraron las instancias anteriores del instalador.')
    except Exception as exc:
        messages.append(f'No se pudo comprobar otra instancia del instalador: {exc}')

    try:
        was_running = _steam_process_running('steam.exe')
        steam_closed = _close_steam_completely()
        if was_running and steam_closed:
            messages.append('Steam estaba abierto y se cerró automáticamente.')
        elif not was_running:
            messages.append('Steam no estaba abierto.')
        else:
            messages.append('No se pudo cerrar Steam completamente.')
    except Exception as exc:
        messages.append(f'No se pudo cerrar Steam: {exc}')

    try:
        loader_was_running = _image_process_running('PluginLoader-win.exe')
        loader_closed = _close_all_pluginloader_instances()
        if loader_closed and loader_was_running:
            messages.append('Todas las instancias de PluginLoader se cerraron y verificaron.')
        elif loader_closed:
            messages.append('PluginLoader no estaba abierto.')
        else:
            messages.append('ERROR: No se pudieron cerrar todas las instancias de PluginLoader.')
    except Exception as exc:
        messages.append(f'ERROR al cerrar PluginLoader: {exc}')
    return messages

LANGUAGE_NAMES = {'es': 'Español', 'en': 'English', 'pt': 'Português'}
TRANSLATIONS = {
'en': {
'INSTALADOR':'INSTALLER','DECKY LOADER':'DECKY LOADER','ACTIVIDAD':'ACTIVITY','LISTO':'READY','ACTUALIZADO':'UP TO DATE','CANCELADO':'CANCELLED','COMPLETADO':'COMPLETED','PROCESANDO':'PROCESSING',
'INVÍTAME A UN CAFÉ':'BUY ME A COFFEE','PREPARADO PARA INSTALAR':'READY TO INSTALL','MANDO: BUSCANDO...':'CONTROLLER: SEARCHING...','MANDO XBOX: CONECTADO':'XBOX CONTROLLER: CONNECTED','MANDO: DESCONECTADO':'CONTROLLER: DISCONNECTED',
'COMPROBANDO VERSIÓN...':'CHECKING VERSION...','INICIAR':'START','INSTALAR':'INSTALL','ACTUALIZAR':'UPDATE','REINTENTAR':'RETRY',
'Comprueba la última versión estable de Decky Loader.':'Checking the latest stable version of Decky Loader.',
'Decky Loader está actualizado. Inicio automático en {n} segundos. Pulsa B o ESC para cancelar.':'Decky Loader is up to date. Auto-start in {n} seconds. Press B or ESC to cancel.',
'Inicio automático cancelado. Pulsa INICIAR o A / START cuando quieras.':'Auto-start cancelled. Press START or A whenever you are ready.',
'Instalación actualizada. Inicio automático en 7 segundos; pulsa B o ESC para cancelar.':'Installation is up to date. Auto-starting in 7 seconds; press B or ESC to cancel.',
'Cuenta regresiva finalizada. Iniciando Decky Loader...':'Countdown finished. Starting Decky Loader...',
'Cuenta regresiva cancelada. El inicio automático quedó desactivado.':'Countdown cancelled. Automatic startup is disabled.',
'Preparando instalación o inicio de Decky Loader...':'Preparing Decky Loader installation or startup...',
'Este programa está diseñado para Windows 10/11.':'This application is designed for Windows 10/11.',
'No se pudo consultar GitHub; al continuar se comprobará de nuevo.':'Could not check GitHub; it will be checked again when you continue.',
'No se pudo verificar la versión ({exc}). Puedes reintentar.':'Could not verify the version ({exc}). You can retry.',
'No se pudo cargar XInput; puedes usar teclado y ratón.':'Could not load XInput; you can use the keyboard and mouse.',
'La instalación no pudo completarse.':'Installation could not be completed.',
'Buscando la última publicación estable en GitHub...':'Checking the latest stable release on GitHub...',
'Cerrando procesos anteriores...':'Closing previous processes...',
'Configurando acceso remoto CEF de Steam...':'Configuring Steam CEF remote access...',
'Descargando Source Code ZIP...':'Downloading Source Code ZIP...',
'Descargando PluginLoader-win.exe...':'Downloading PluginLoader-win.exe...',
'Preparando copia de seguridad e instalación...':'Preparing backup and installation...',
'Detectando si corresponde instalar, actualizar o iniciar...':'Checking whether to install, update, or start...',
'Abriendo la página de Ko-fi...':'Opening the Ko-fi page...','GitHub API limitó las consultas; versión obtenida desde la página oficial de Releases.':'GitHub API rate limit reached; version retrieved from the official Releases page.',
'Cuenta regresiva finalizada. Iniciando Decky Loader...':'Countdown finished. Starting Decky Loader...','Cuenta regresiva cancelada. El inicio automático quedó desactivado.':'Countdown cancelled. Automatic startup has been disabled.',
'No se pudo cargar XInput; puedes usar teclado y ratón.':'Could not load XInput; you can use the keyboard and mouse.','Mando Xbox conectado. Pulsa A o START para continuar.':'Xbox controller connected. Press A or START to continue.','Mando Xbox desconectado.':'Xbox controller disconnected.',
'El archivo CEF ya existe; se conserva sin modificar.':'The CEF file already exists; it will be left unchanged.','PluginLoader-win.exe iniciado.':'PluginLoader-win.exe started.','Steam iniciado con -dev -bigpicture.':'Steam started with -dev -bigpicture.','Proceso finalizado.':'Process completed.','Cerrando automáticamente el instalador...':'Closing the installer automatically...',
'Consultando GitHub Releases (se omiten las pre-releases).':'Checking GitHub Releases (pre-releases are skipped).','No hay metadatos guardados; consultando GitHub una sola vez...':'No cached release metadata; querying GitHub once...','Versión obtenida desde la página oficial de Releases (sin usar la API limitada).':'Version retrieved from the official Releases page (without using the rate-limited API).',
'Descargando código fuente de la misma versión...':'Downloading source code for the same version...','Preparando carpeta homebrew\\services...':'Preparing the homebrew\\services folder...','Código fuente y ejecutable instalados.':'Source code and executable installed.',
},
'pt': {
'INSTALADOR':'INSTALADOR','DECKY LOADER':'DECKY LOADER','ACTIVIDAD':'ATIVIDADE','LISTO':'PRONTO','ACTUALIZADO':'ATUALIZADO','CANCELADO':'CANCELADO','COMPLETADO':'CONCLUÍDO','PROCESANDO':'PROCESSANDO',
'INVÍTAME A UN CAFÉ':'PAGUE-ME UM CAFÉ','PREPARADO PARA INSTALAR':'PRONTO PARA INSTALAR','MANDO: BUSCANDO...':'CONTROLE: PROCURANDO...','MANDO XBOX: CONECTADO':'CONTROLE XBOX: CONECTADO','MANDO: DESCONECTADO':'CONTROLE: DESCONECTADO',
'COMPROBANDO VERSIÓN...':'VERIFICANDO VERSÃO...','INICIAR':'INICIAR','INSTALAR':'INSTALAR','ACTUALIZAR':'ATUALIZAR','REINTENTAR':'TENTAR NOVAMENTE',
'Comprueba la última versión estable de Decky Loader.':'Verificando a versão estável mais recente do Decky Loader.',
'Decky Loader está actualizado. Inicio automático en {n} segundos. Pulsa B o ESC para cancelar.':'O Decky Loader está atualizado. Início automático em {n} segundos. Pressione B ou ESC para cancelar.',
'Inicio automático cancelado. Pulsa INICIAR o A / START cuando quieras.':'Início automático cancelado. Pressione INICIAR ou A / START quando quiser.',
'Instalación actualizada. Inicio automático en 7 segundos; pulsa B o ESC para cancelar.':'Instalação atualizada. Início automático em 7 segundos; pressione B ou ESC para cancelar.',
'Cuenta regresiva finalizada. Iniciando Decky Loader...':'Contagem regressiva concluída. Iniciando Decky Loader...',
'Cuenta regresiva cancelada. El inicio automático quedó desactivado.':'Contagem regressiva cancelada. O início automático foi desativado.',
'Preparando instalación o inicio de Decky Loader...':'Preparando a instalação ou inicialização do Decky Loader...',
'Este programa está diseñado para Windows 10/11.':'Este aplicativo foi desenvolvido para Windows 10/11.',
'No se pudo consultar GitHub; al continuar se comprobará de nuevo.':'Não foi possível consultar o GitHub; uma nova verificação será feita ao continuar.',
'No se pudo verificar la versión ({exc}). Puedes reintentar.':'Não foi possível verificar a versão ({exc}). Você pode tentar novamente.',
'No se pudo cargar XInput; puedes usar teclado y ratón.':'Não foi possível carregar o XInput; você pode usar teclado e mouse.',
'La instalación no pudo completarse.':'Não foi possível concluir a instalação.',
'Buscando la última publicación estable en GitHub...':'Verificando a versão estável mais recente no GitHub...',
'Cerrando procesos anteriores...':'Fechando processos anteriores...',
'Configurando acceso remoto CEF de Steam...':'Configurando o acesso remoto CEF do Steam...',
'Descargando Source Code ZIP...':'Baixando o ZIP do código-fonte...',
'Descargando PluginLoader-win.exe...':'Baixando PluginLoader-win.exe...',
'Preparando copia de seguridad e instalación...':'Preparando backup e instalação...',
'Detectando si corresponde instalar, actualizar o iniciar...':'Verificando se é necessário instalar, atualizar ou iniciar...',
'Abriendo la página de Ko-fi...':'Abrindo a página do Ko-fi...','GitHub API limitó las consultas; versión obtenida desde la página oficial de Releases.':'O limite de consultas da API do GitHub foi atingido; versão obtida na página oficial de Releases.',
'Cuenta regresiva finalizada. Iniciando Decky Loader...':'Contagem regressiva concluída. Iniciando o Decky Loader...','Cuenta regresiva cancelada. El inicio automático quedó desactivado.':'Contagem regressiva cancelada. A inicialização automática foi desativada.',
'No se pudo cargar XInput; puedes usar teclado y ratón.':'Não foi possível carregar o XInput; você pode usar teclado e mouse.','Mando Xbox conectado. Pulsa A o START para continuar.':'Controle Xbox conectado. Pressione A ou START para continuar.','Mando Xbox desconectado.':'Controle Xbox desconectado.',
'El archivo CEF ya existe; se conserva sin modificar.':'O arquivo CEF já existe; será mantido sem alterações.','PluginLoader-win.exe iniciado.':'PluginLoader-win.exe iniciado.','Steam iniciado con -dev -bigpicture.':'Steam iniciado com -dev -bigpicture.','Proceso finalizado.':'Processo concluído.','Cerrando automáticamente el instalador...':'Fechando o instalador automaticamente...',
'Consultando GitHub Releases (se omiten las pre-releases).':'Consultando GitHub Releases (pré-lançamentos são ignorados).','No hay metadatos guardados; consultando GitHub una sola vez...':'Não há metadados salvos; consultando o GitHub uma única vez...','Versión obtenida desde la página oficial de Releases (sin usar la API limitada).':'Versão obtida na página oficial de Releases (sem usar a API limitada).',
'Descargando código fuente de la misma versión...':'Baixando o código-fonte da mesma versão...','Preparando carpeta homebrew\\services...':'Preparando a pasta homebrew\\services...','Código fuente y ejecutable instalados.':'Código-fonte e executável instalados.',
}}

class Installer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        # Ventana centrada, de tamaño fijo y sin barra de título/botones
        # estándar de Windows (minimizar, maximizar y cerrar).
        self.geometry('900x700')
        self.resizable(False, False)
        self.overrideredirect(True)
        self.configure(bg='#0b1020')
        self.update_idletasks()
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        window_w, window_h = 900, 700
        pos_x = max(0, (screen_w - window_w) // 2)
        pos_y = max(0, (screen_h - window_h) // 2)
        self.geometry(f'{window_w}x{window_h}+{pos_x}+{pos_y}')
        self.language = self._load_saved_language() or self._detect_language()
        self.busy = False
        self.startup_cleanup_done = False
        self.startup_cleanup_ok = False
        self.startup_cleanup_running = False
        self.latest_release = None
        self.is_ready_to_launch = False
        self.countdown_remaining = 0
        self.countdown_after_id = None
        self.log_messages = []
        self.controller = None
        self.controller_last_buttons = 0
        self.controller_connected = False
        self.controller_b_hold_started = None
        self.controller_b_hold_close_triggered = False
        self._style()
        self._ui()
        self._refresh_language()
        self._init_xinput()
        self.after(120, self._poll_controller)
        self.bind_all('<Return>', lambda e: self.start())
        self.bind_all('<space>', lambda e: self.start())
        self.bind_all('<Escape>', self._on_escape)
        self.bind_all('<Alt-F4>', lambda e: self._close_app())
        self.protocol('WM_DELETE_WINDOW', self._close_app)
        self.after(100, self._begin_startup_cleanup)
        self.after(350, self.check_action_label)

    # Xbox / Game Bar inspired palette: charcoal, graphite and Xbox green.
    BG = '#101214'
    PANEL = '#1b1f22'
    PANEL_ALT = '#242a2e'
    GREEN = '#107c10'
    GREEN_HOVER = '#169b16'
    WHITE = '#f3f3f3'
    MUTED = '#a7b0b5'
    BORDER = '#343b40'

    def _detect_language(self):
        """Use the Windows/system locale as the initial interface language."""
        try:
            loc = locale.getlocale()[0] or ''
        except Exception:
            loc = ''
        if not loc:
            loc = os.environ.get('LANG', '')
        code = loc.lower().replace('-', '_').split('_')[0]
        return code if code in ('es', 'en', 'pt') else 'en'

    def _load_saved_language(self):
        """Load the user's last selected language; None means use Windows locale."""
        try:
            with APP_SETTINGS_FILE.open('r', encoding='utf-8') as f:
                saved = json.load(f).get('language')
            return saved if saved in ('es', 'en', 'pt') else None
        except (OSError, ValueError, TypeError, AttributeError):
            return None

    def _save_language(self):
        """Persist the selected language outside the install folder."""
        try:
            APP_SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
            temp_file = APP_SETTINGS_FILE.with_suffix('.tmp')
            with temp_file.open('w', encoding='utf-8') as f:
                json.dump({'language': self.language}, f, ensure_ascii=False, indent=2)
            temp_file.replace(APP_SETTINGS_FILE)
        except OSError as exc:
            try:
                self.log_line(f'No se pudo guardar el idioma: {exc}')
            except Exception:
                pass

    def tr(self, text):
        return TRANSLATIONS.get(self.language, {}).get(text, text)

    def _change_language(self, _value=None):
        selected = self.language_choice.get()
        self.language = {'Español':'es', 'English':'en', 'Português':'pt'}.get(selected, self.language)
        self._save_language()
        self._refresh_language()

    def _refresh_language(self):
        self.title(self.tr(APP_NAME))
        self.kofi_btn.config(text='☕  ' + self.tr('INVÍTAME A UN CAFÉ'))
        self.activity_title.config(text=self.tr('ACTIVIDAD'))
        hints = {'es':'MANDO: A / START = INICIAR  •  B = CANCELAR CUENTA ATRÁS  •  X = CAFÉ  •  ESC = CANCELAR', 'en':'CONTROLLER: A / START = START  •  B = CANCEL COUNTDOWN  •  X = COFFEE  •  ESC = CANCEL', 'pt':'CONTROLE: A / START = INICIAR  •  B = CANCELAR CONTAGEM  •  X = CAFÉ  •  ESC = CANCELAR'}
        self.hint_label.config(text=hints[self.language])
        self._render_log()
        self.controller_status.config(text=self.tr('MANDO: BUSCANDO...') if not self.controller_connected else self.tr('MANDO XBOX: CONECTADO'))
        self.version.config(text=self.tr('INSTALADOR'))
        if self.is_ready_to_launch and self.countdown_after_id is not None:
            self._show_countdown_status()
        elif hasattr(self, 'action_label'):
            self.install_btn.config(text=self.tr(self.action_label))

    def _show_countdown_status(self):
        n = self.countdown_remaining + 1 if self.countdown_after_id is not None else self.countdown_remaining
        self.status.config(text=self.tr('Decky Loader está actualizado. Inicio automático en {n} segundos. Pulsa B o ESC para cancelar.').format(n=max(0,n)))

    def _style(self):
        s = ttk.Style(self)
        s.theme_use('clam')
        s.configure(
            'Xbox.Horizontal.TProgressbar',
            troughcolor='#30373b', background=self.GREEN,
            bordercolor='#30373b', lightcolor=self.GREEN,
            darkcolor=self.GREEN, thickness=13
        )

    def _ui(self):
        self.configure(bg=self.BG)
        root = tk.Frame(self, bg=self.BG, padx=30, pady=24)
        root.pack(fill='both', expand=True)

        header = tk.Frame(root, bg=self.BG)
        header.pack(fill='x', pady=(0, 20))
        logo = tk.Frame(header, bg=self.GREEN, width=46, height=46)
        logo.pack(side='left', padx=(0, 13))
        logo.pack_propagate(False)
        tk.Label(logo, text='D', bg=self.GREEN, fg='white',
                 font=('Segoe UI Black', 24)).pack(expand=True)
        brand = tk.Frame(header, bg=self.BG)
        brand.pack(side='left', fill='y')
        tk.Label(brand, text='ecky Loader', fg=self.WHITE, bg=self.BG,
                 font=('Segoe UI Semibold', 25)).pack(anchor='w', pady=(3, 0))
        self.kofi_btn = tk.Button(
            header, text='☕  ' + self.tr('INVÍTAME A UN CAFÉ'), command=self.open_kofi,
            bg=self.PANEL_ALT, activebackground=self.GREEN, fg='#8bd98b',
            activeforeground='white', relief='flat', bd=0, padx=16, pady=10,
            font=('Segoe UI Semibold', 9), cursor='hand2',
            highlightthickness=1, highlightbackground=self.GREEN
        )
        self.kofi_btn.pack(side='right', anchor='center')
        self.language_choice = tk.StringVar(value=LANGUAGE_NAMES[self.language])
        self.language_menu = ttk.Combobox(header, textvariable=self.language_choice, values=list(LANGUAGE_NAMES.values()), state='readonly', width=11)
        self.language_menu.pack(side='right', padx=(0, 10))
        self.language_menu.bind('<<ComboboxSelected>>', self._change_language)

        hero = tk.Frame(root, bg=self.PANEL, padx=22, pady=20,
                        highlightthickness=1, highlightbackground=self.BORDER)
        hero.pack(fill='x')
        self.version = tk.Label(hero, text=self.tr('INSTALADOR'),
                                fg=self.WHITE, bg=self.PANEL,
                                font=('Segoe UI Semibold', 15))
        self.version.pack(anchor='w')
        self.status = tk.Label(hero,
                               text=self.tr('Comprueba la última versión estable de Decky Loader.'),
                               fg=self.MUTED, bg=self.PANEL,
                               font=('Segoe UI', 10))
        self.status.pack(anchor='w', pady=(7, 17))
        self.progress = ttk.Progressbar(hero, style='Xbox.Horizontal.TProgressbar',
                                        mode='determinate', maximum=100, value=0)
        self.progress.pack(fill='x')
        row = tk.Frame(hero, bg=self.PANEL)
        row.pack(fill='x', pady=(8, 0))
        self.percent = tk.Label(row, text='0%', fg='#75c875', bg=self.PANEL,
                                font=('Segoe UI Semibold', 10))
        self.percent.pack(side='right')
        self.stage = tk.Label(row, text=self.tr('LISTO'), fg=self.MUTED, bg=self.PANEL,
                              font=('Segoe UI Semibold', 9))
        self.stage.pack(side='left')

        self.hint_label = tk.Label(root, text='MANDO: A / START = INICIAR  •  B = CANCELAR CUENTA ATRÁS  •  X = CAFÉ  •  ESC = CANCELAR',
                         fg='#75c875', bg=self.BG,
                         font=('Segoe UI Semibold', 9))
        self.hint_label.pack(anchor='w', pady=(14, 12))

        log_wrap = tk.Frame(root, bg=self.PANEL, padx=1, pady=1,
                            highlightthickness=1, highlightbackground=self.BORDER)
        log_wrap.pack(fill='both', expand=True)
        log_head = tk.Frame(log_wrap, bg=self.PANEL_ALT, padx=13, pady=9)
        log_head.pack(fill='x')
        self.activity_title = tk.Label(log_head, text=self.tr('ACTIVIDAD'), fg=self.WHITE, bg=self.PANEL_ALT,
                 font=('Segoe UI Semibold', 9))
        self.activity_title.pack(side='left')
        self.controller_status = tk.Label(log_head, text=self.tr('MANDO: BUSCANDO...'),
                                          fg=self.MUTED, bg=self.PANEL_ALT,
                                          font=('Segoe UI Semibold', 8))
        self.controller_status.pack(side='right')
        self.log = tk.Text(log_wrap, bg='#141719', fg='#c9d1d5',
                           insertbackground='white', relief='flat',
                           padx=13, pady=11, font=('Consolas', 9),
                           wrap='word', height=8, state='disabled')
        self.log.pack(fill='both', expand=True)

        bottom = tk.Frame(root, bg=self.BG)
        bottom.pack(fill='x', pady=(16, 0))
        self.install_btn = tk.Button(
            bottom, text=self.tr('COMPROBANDO VERSIÓN...'),
            command=self.start, bg=self.GREEN, activebackground=self.GREEN_HOVER,
            fg='white', activeforeground='white', relief='flat', bd=0,
            padx=20, pady=17, font=('Segoe UI Semibold', 12),
            cursor='hand2', takefocus=True, state='disabled',
            highlightthickness=2, highlightbackground=self.GREEN,
            highlightcolor='#75c875'
        )
        self.install_btn.pack(fill='x')
        self.install_btn.focus_set()
        self.log_line('Detectando si corresponde instalar, actualizar o iniciar...')

    def _begin_startup_cleanup(self):
        """Close Steam and PluginLoader as soon as the installer opens."""
        if self.startup_cleanup_running:
            return
        self.startup_cleanup_running = True
        self.install_btn.config(state='disabled')
        self.status.config(text=self.tr('Cerrando procesos anteriores...'))
        self.stage.config(text=self.tr('PROCESANDO'))
        self.log_line('Cerrando Steam y PluginLoader al iniciar el programa...')
        threading.Thread(target=self._startup_cleanup_worker, daemon=True).start()

    def _startup_cleanup_worker(self):
        try:
            messages = close_existing_instances_and_services()
            steam_ok = not _steam_process_running('steam.exe')
            loader_ok = not _image_process_running('PluginLoader-win.exe')
            success = steam_ok and loader_ok
        except Exception as exc:
            messages = [f'ERROR al cerrar procesos durante el inicio: {exc}']
            success = False
        self.after(0, self._finish_startup_cleanup, messages, success)

    def _finish_startup_cleanup(self, messages, success):
        for message in messages:
            self.log_line(message)
        self.startup_cleanup_running = False
        self.startup_cleanup_done = True
        self.startup_cleanup_ok = success
        if success:
            self.log_line('Cierre inicial de Steam y PluginLoader completado.')
            if hasattr(self, 'action_label'):
                self.install_btn.config(state='normal')
                if self.is_ready_to_launch and self.countdown_after_id is None:
                    self.countdown_remaining = 7
                    self._countdown_tick()
            else:
                self.status.config(text='Steam y PluginLoader cerrados. Comprobando versión...')
        else:
            self.log_line('ERROR: No se pudieron cerrar correctamente Steam o PluginLoader.')
            self.status.config(text='No se pudieron cerrar todos los procesos. Pulsa REINTENTAR.')
            self.install_btn.config(text=self.tr('REINTENTAR'), state='normal')
            self.is_ready_to_launch = False

    def _info_card(self, parent, key, title, desc, column):
        card = tk.Frame(parent, bg=self.PANEL_ALT, padx=12, pady=9,
                        highlightthickness=1, highlightbackground=self.BORDER)
        card.pack(side='left', fill='both', expand=True,
                  padx=(0 if column == 0 else 7, 7 if column < 2 else 0))
        tk.Label(card, text=key, fg='#75c875', bg=self.PANEL_ALT,
                 font=('Segoe UI Semibold', 11)).pack(anchor='w')
        tk.Label(card, text=title, fg=self.WHITE, bg=self.PANEL_ALT,
                 font=('Segoe UI Semibold', 8)).pack(anchor='w')
        tk.Label(card, text=desc, fg=self.MUTED, bg=self.PANEL_ALT,
                 font=('Segoe UI', 8)).pack(anchor='w', pady=(2, 0))

    def open_kofi(self):
        try:
            webbrowser.open(KOFI_URL, new=2)
            self.log_line('Abriendo la página de Ko-fi...')
        except Exception as exc:
            self.log_line(f'No se pudo abrir Ko-fi: {exc}')

    def fetch_stable_release(self):
        """Use the GitHub API first, then the public latest-release page if rate-limited."""
        api_error = None
        try:
            req = urllib.request.Request(
                REPO_API, headers={'User-Agent': 'DELOBO-Decky-Installer/1.0',
                                   'Accept': 'application/vnd.github+json'}
            )
            with urllib.request.urlopen(req, timeout=18) as response:
                releases = json.loads(response.read().decode('utf-8'))
            stable = next((x for x in releases
                           if not x.get('draft') and not x.get('prerelease')), None)
            if stable and stable.get('tag_name'):
                return stable
            api_error = 'GitHub API no devolvió una versión estable.'
        except Exception as exc:
            api_error = str(exc)

        # /releases/latest redirects to the newest stable tag and does not
        # consume the unauthenticated REST API rate limit.
        req = urllib.request.Request(
            REPO_RELEASES_URL, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) DELOBO-Decky-Installer'}
        )
        with urllib.request.urlopen(req, timeout=25) as response:
            final_url = response.geturl()
            html = response.read().decode('utf-8', errors='replace')
        match = re.search(r'/releases/tag/([^/?#"\']+)', final_url)
        if not match:
            match = re.search(r'/releases/tag/([^/?#"\']+)', html)
        if not match:
            raise RuntimeError(f'No se pudo obtener la versión estable desde GitHub. API: {api_error}')
        tag = urllib.parse.unquote(match.group(1))
        asset_match = re.search(
            r'href="([^"]*/releases/download/' + re.escape(tag) + r'/PluginLoader-win\.exe)"', html, re.IGNORECASE
        )
        if not asset_match:
            # Some GitHub page variants expose assets only on the expanded-assets endpoint.
            assets_url = f'https://github.com/SteamDeckHomebrew/decky-loader/releases/expanded_assets/{tag}'
            req_assets = urllib.request.Request(assets_url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req_assets, timeout=20) as response:
                assets_html = response.read().decode('utf-8', errors='replace')
            asset_match = re.search(
                r'href="([^"]*/releases/download/' + re.escape(tag) + r'/PluginLoader-win\.exe)"', assets_html, re.IGNORECASE
            )
        if not asset_match:
            raise RuntimeError(f'La versión estable {tag} fue detectada, pero no se encontró PluginLoader-win.exe. API: {api_error}')
        asset_url = asset_match.group(1)
        if asset_url.startswith('/'):
            asset_url = 'https://github.com' + asset_url
        return {'tag_name': tag, 'assets': [{'name': 'PluginLoader-win.exe', 'browser_download_url': asset_url}],
                'html_url': final_url, 'fallback': True}

    def check_action_label(self):
        def run_check():
            label = 'INICIAR / COMPROBAR'
            detail = 'No se pudo consultar GitHub; al continuar se comprobará de nuevo.'
            try:
                stable = self.fetch_stable_release()
                if stable and stable.get('tag_name'):
                    self.latest_release = stable
                    if stable.get('fallback'):
                        self.log_line('GitHub API limitó las consultas; versión obtenida desde la página oficial de Releases.')
                    latest = stable['tag_name']
                    current = self.installed_version()
                    if not current:
                        label = 'INSTALAR'
                        detail = f'No se detectó Decky Loader. Se instalará {latest}.'
                    elif current == latest:
                        label = 'INICIAR'
                        detail = f'Decky Loader {latest} ya está instalado y actualizado.'
                    else:
                        label = 'ACTUALIZAR'
                        detail = f'Actualización disponible: {current} → {latest}.'
            except Exception as exc:
                detail = f'No se pudo verificar la versión ({exc}). Puedes reintentar.'
            self.after(0, self._set_action_label, label, detail)

        threading.Thread(target=run_check, daemon=True).start()

    def _set_action_label(self, label, detail):
        if self.busy:
            return
        self.action_label = label
        self.is_ready_to_launch = (label == 'INICIAR')
        self.install_btn.config(text=self.tr(label), state='normal' if self.startup_cleanup_done and self.startup_cleanup_ok else 'disabled')
        self.status.config(text=self._translate_log(detail))
        self.version.config(text=self.tr('INSTALADOR'))
        if self.is_ready_to_launch:
            self.progress['value'] = 100
            self.percent.config(text='100%')
            self.stage.config(text=self.tr('ACTUALIZADO'))
            self.log_line('Instalación actualizada. Inicio automático en 7 segundos; pulsa B o ESC para cancelar.')
            if self.startup_cleanup_done and self.startup_cleanup_ok:
                self.countdown_remaining = 7
                self._countdown_tick()
        else:
            self.progress['value'] = 0
            self.percent.config(text='0%')
            self.stage.config(text=self.tr('LISTO'))
        self.log_line(detail)

    def _countdown_tick(self):
        if not self.is_ready_to_launch or self.busy:
            return
        if self.countdown_remaining <= 0:
            self.countdown_after_id = None
            self.log_line('Cuenta regresiva finalizada. Iniciando Decky Loader...')
            self.start()
            return
        self.install_btn.config(text=f"{self.tr('INICIAR')} ({self.countdown_remaining})")
        self.status.config(text=self.tr('Decky Loader está actualizado. Inicio automático en {n} segundos. Pulsa B o ESC para cancelar.').format(n=self.countdown_remaining + 1))
        self.countdown_remaining -= 1
        self.countdown_after_id = self.after(1000, self._countdown_tick)

    def cancel_countdown(self):
        if not self.is_ready_to_launch or self.busy:
            return False
        if self.countdown_after_id is not None:
            try:
                self.after_cancel(self.countdown_after_id)
            except Exception:
                pass
            self.countdown_after_id = None
        self.is_ready_to_launch = False
        self.countdown_remaining = 0
        self.install_btn.config(text=self.tr('INICIAR'), state='normal')
        self.status.config(text=self.tr('Inicio automático cancelado. Pulsa INICIAR o A / START cuando quieras.'))
        self.stage.config(text=self.tr('CANCELADO'))
        self.log_line('Cuenta regresiva cancelada. El inicio automático quedó desactivado.')
        return True

    def _close_app(self):
        self._save_language()
        self.destroy()

    def _on_escape(self, event=None):
        if self.cancel_countdown():
            return 'break'
        self._close_app()
        return 'break'

    def _activate_focused(self):
        self.install_btn.invoke()
        return 'break'

    def _init_xinput(self):
        if os.name != 'nt':
            return
        for dll_name in ('xinput1_4.dll', 'xinput9_1_0.dll', 'xinput1_3.dll'):
            try:
                dll = ctypes.WinDLL(dll_name)
                class XINPUT_GAMEPAD(ctypes.Structure):
                    _fields_ = [
                        ('wButtons', ctypes.c_ushort),
                        ('bLeftTrigger', ctypes.c_ubyte),
                        ('bRightTrigger', ctypes.c_ubyte),
                        ('sThumbLX', ctypes.c_short),
                        ('sThumbLY', ctypes.c_short),
                        ('sThumbRX', ctypes.c_short),
                        ('sThumbRY', ctypes.c_short),
                    ]
                class XINPUT_STATE(ctypes.Structure):
                    _fields_ = [('dwPacketNumber', ctypes.c_ulong),
                                ('Gamepad', XINPUT_GAMEPAD)]
                dll.XInputGetState.argtypes = [ctypes.c_uint, ctypes.POINTER(XINPUT_STATE)]
                dll.XInputGetState.restype = ctypes.c_uint
                self.controller = (dll, XINPUT_STATE)
                self.log_line(f'Soporte de mando Xbox disponible ({dll_name}).')
                return
            except (OSError, AttributeError):
                continue
        self.log_line('No se pudo cargar XInput; puedes usar teclado y ratón.')

    def _poll_controller(self):
        try:
            if self.controller:
                dll, State = self.controller
                state = State()
                connected = dll.XInputGetState(0, ctypes.byref(state)) == 0
                if connected:
                    buttons = state.Gamepad.wButtons
                    if not self.controller_connected:
                        self.controller_status.config(text=self.tr('MANDO XBOX: CONECTADO'), fg='#75c875')
                        self.log_line('Mando Xbox conectado. Pulsa A o START para continuar.')
                    self.controller_connected = True
                    pressed = buttons & ~self.controller_last_buttons
                    b_is_down = bool(buttons & 0x2000)
                    if pressed & 0x4000:  # X button
                        self.open_kofi()
                    if pressed & 0x2000:  # A short B press still cancels auto-start
                        self.cancel_countdown()
                        self.controller_b_hold_started = time.monotonic()
                        self.controller_b_hold_close_triggered = False
                    if b_is_down and self.controller_b_hold_started is not None:
                        if (not self.controller_b_hold_close_triggered and
                                time.monotonic() - self.controller_b_hold_started >= 5.0):
                            self.controller_b_hold_close_triggered = True
                            self._close_app()
                            return
                    elif not b_is_down:
                        self.controller_b_hold_started = None
                        self.controller_b_hold_close_triggered = False
                    if pressed & (0x1000 | 0x0010):  # A or Start
                        self.start()
                    self.controller_last_buttons = buttons
                else:
                    if self.controller_connected:
                        self.controller_status.config(text=self.tr('MANDO: DESCONECTADO'), fg=self.MUTED)
                        self.log_line('Mando Xbox desconectado.')
                    self.controller_connected = False
                    self.controller_last_buttons = 0
                    self.controller_b_hold_started = None
                    self.controller_b_hold_close_triggered = False
        except Exception:
            pass
        try:
            if self.winfo_exists():
                self.after(100, self._poll_controller)
        except tk.TclError:
            pass

    def _translate_log(self, msg):
        translated = self.tr(msg)
        if translated != msg:
            return translated
        lang = self.language
        # Dynamic log entries: preserve values such as version, path and DLL name.
        patterns = {
            'en': [
                (r'^No se pudo guardar el idioma: (.*)$', 'Could not save language: {}'),
                (r'^No se pudo abrir Ko-fi: (.*)$', 'Could not open Ko-fi: {}'),
                (r'^No se pudo verificar la versión \((.*)\)\. Puedes reintentar\.$', 'Could not verify the version ({}). You can retry.'),
                (r'^No se detectó Decky Loader\. Se instalará (.*)\.$', 'Decky Loader was not detected. Version {} will be installed.'),
                (r'^Decky Loader (.*) ya está instalado y actualizado\.$', 'Decky Loader {} is already installed and up to date.'),
                (r'^Actualización disponible: (.*) → (.*)\.$', 'Update available: {} → {}.'),
                (r'^Se comprobaron y cerraron las instancias anteriores del instalador\.$', 'Previous installer instances were checked and closed.'),
                (r'^No se pudo comprobar otra instancia del instalador: (.*)$', 'Could not check for another installer instance: {}'),
                (r'^(Steam|PluginLoader) estaba abierto y se cerró automáticamente\.$', '{} was running and was closed automatically.'),
                (r'^(Steam|PluginLoader) no estaba abierto\.$', '{} was not running.'),
                (r'^Comprobación de (Steam|PluginLoader) completada\.$', '{} check completed.'),
                (r'^No se pudo cerrar (Steam|PluginLoader): (.*)$', 'Could not close {}: {}'),
                (r'^Soporte de mando Xbox disponible \( (.*) \)$', 'Xbox controller support available ({}).'),
                (r'^Soporte de mando Xbox disponible \((.*)\)\.$', 'Xbox controller support available ({}).'),
                (r'^Archivo CEF creado: (.*)$', 'CEF file created: {}'),
                (r'^Versión estable: (.*)$', 'Stable version: {}'),
                (r'^Steam detectado: (.*)$', 'Steam detected: {}'),
                (r'^La versión (.*) ya está instalada\. No se descargarán ni reemplazarán archivos\.$', 'Version {} is already installed. No files will be downloaded or replaced.'),
                (r'^Actualización disponible: instalada (.*) → disponible (.*)\.$', 'Update available: installed {} → available {}.'),
                (r'^Copia de seguridad creada: (.*)$', 'Backup created: {}'),
                (r'^ERROR: (.*)$', 'ERROR: {}'),
            ],
            'pt': [
                (r'^No se pudo guardar el idioma: (.*)$', 'Não foi possível salvar o idioma: {}'),
                (r'^No se pudo abrir Ko-fi: (.*)$', 'Não foi possível abrir o Ko-fi: {}'),
                (r'^No se pudo verificar la versión \((.*)\)\. Puedes reintentar\.$', 'Não foi possível verificar a versão ({}). Você pode tentar novamente.'),
                (r'^No se detectó Decky Loader\. Se instalará (.*)\.$', 'O Decky Loader não foi detectado. A versão {} será instalada.'),
                (r'^Decky Loader (.*) ya está instalado y actualizado\.$', 'O Decky Loader {} já está instalado e atualizado.'),
                (r'^Actualización disponible: (.*) → (.*)\.$', 'Atualização disponível: {} → {}.'),
                (r'^Se comprobaron y cerraron las instancias anteriores del instalador\.$', 'As instâncias anteriores do instalador foram verificadas e fechadas.'),
                (r'^No se pudo comprobar otra instancia del instalador: (.*)$', 'Não foi possível verificar outra instância do instalador: {}'),
                (r'^(Steam|PluginLoader) estaba abierto y se cerró automáticamente\.$', '{} estava aberto e foi fechado automaticamente.'),
                (r'^(Steam|PluginLoader) no estaba abierto\.$', '{} não estava aberto.'),
                (r'^Comprobación de (Steam|PluginLoader) completada\.$', 'Verificação de {} concluída.'),
                (r'^No se pudo cerrar (Steam|PluginLoader): (.*)$', 'Não foi possível fechar {}: {}'),
                (r'^Soporte de mando Xbox disponible \((.*)\)\.$', 'Suporte ao controle Xbox disponível ({}).'),
                (r'^Archivo CEF creado: (.*)$', 'Arquivo CEF criado: {}'),
                (r'^Versión estable: (.*)$', 'Versão estável: {}'),
                (r'^Steam detectado: (.*)$', 'Steam detectado: {}'),
                (r'^La versión (.*) ya está instalada\. No se descargarán ni reemplazarán archivos\.$', 'A versão {} já está instalada. Nenhum arquivo será baixado ou substituído.'),
                (r'^Actualización disponible: instalada (.*) → disponible (.*)\.$', 'Atualização disponível: instalada {} → disponível {}.'),
                (r'^Copia de seguridad creada: (.*)$', 'Backup criado: {}'),
                (r'^ERROR: (.*)$', 'ERRO: {}'),
            ],
        }
        if lang in patterns:
            for pattern, template in patterns[lang]:
                match = re.match(pattern, msg)
                if match:
                    return template.format(*match.groups())
        return msg

    def log_line(self, msg):
        # Store source-language messages so the whole activity history can be
        # translated again immediately when the user changes the language.
        self.after(0, self._append_log, msg)

    def _append_log(self, msg):
        self.log_messages.append(msg)
        self._render_log()

    def _render_log(self):
        if not hasattr(self, 'log'):
            return
        self.log.configure(state='normal')
        self.log.delete('1.0', 'end')
        for raw in self.log_messages:
            self.log.insert('end', self._translate_log(raw) + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def update_ui(self, pct, status, title=None):
        def apply():
            self.progress['value'] = pct
            self.percent.config(text=f'{pct}%')
            self.status.config(text=self.tr(status))
            self.stage.config(text=('COMPLETADO' if pct >= 100 else 'PROCESANDO' if pct > 0 else 'LISTO'))
            if title: self.version.config(text=title)
        self.after(0, apply)

    def start(self):
        if self.busy or self.startup_cleanup_running:
            return
        if not self.startup_cleanup_done or not self.startup_cleanup_ok:
            self._begin_startup_cleanup()
            return
        if self.countdown_after_id is not None:
            try:
                self.after_cancel(self.countdown_after_id)
            except Exception:
                pass
            self.countdown_after_id = None
        self.is_ready_to_launch = False
        self.busy = True
        self.install_btn.config(state='disabled', text={'es':'EJECUTANDO...', 'en':'RUNNING...', 'pt':'EXECUTANDO...'}[self.language])
        self.status.config(text=self.tr('Preparando instalación o inicio de Decky Loader...'))
        threading.Thread(target=self.worker, daemon=True).start()

    def get_steam_path(self):
        candidates = []
        for hive, keypath in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam'), (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam'), (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Valve\Steam')):
            try:
                with winreg.OpenKey(hive, keypath) as key:
                    val, _ = winreg.QueryValueEx(key, 'SteamPath') if hive == winreg.HKEY_CURRENT_USER else winreg.QueryValueEx(key, 'InstallPath')
                    if val: candidates.append(Path(val))
            except OSError: pass
        candidates += [Path(os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)')) / 'Steam', Path(os.environ.get('PROGRAMFILES', r'C:\Program Files')) / 'Steam']
        for p in candidates:
            if (p / 'steam.exe').is_file(): return p
        raise RuntimeError('No se encontró steam.exe. Instala Steam o verifica su ubicación.')

    def download(self, url, dest, label, expected_sha=None):
        req = urllib.request.Request(url, headers={'User-Agent': 'DELOBO-Decky-Installer/1.0', 'Accept': 'application/octet-stream'})
        h = hashlib.sha256(); total = 0
        with urllib.request.urlopen(req, timeout=45) as response, open(dest, 'wb') as out:
            size = int(response.headers.get('Content-Length', '0') or 0)
            while True:
                chunk = response.read(256 * 1024)
                if not chunk: break
                out.write(chunk); h.update(chunk); total += len(chunk)
                if size:
                    pct = min(70, 15 + int(total / size * 55))
                    self.update_ui(pct, f'{label}: {total/1048576:.1f} / {size/1048576:.1f} MB')
        digest = h.hexdigest()
        if expected_sha and digest.lower() != expected_sha.lower():
            raise RuntimeError(f'La verificación SHA-256 falló para {label}. No se instalará el archivo.')
        if total == 0: raise RuntimeError(f'La descarga de {label} está vacía.')
        return digest

    def safe_extract(self, archive, dest):
        dest = Path(dest).resolve()
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                target = (dest / info.filename).resolve()
                if target != dest and dest not in target.parents:
                    raise RuntimeError('El ZIP contiene una ruta de extracción no segura.')
            z.extractall(dest)

    def installed_version(self):
        version_file = SERVICES / '.loader.version'
        loader_file = SERVICES / 'PluginLoader-win.exe'
        if not version_file.is_file() or not loader_file.is_file():
            return None
        try:
            value = version_file.read_text(encoding='utf-8').strip()
            return value or None
        except OSError:
            return None

    def ensure_cef(self, steam):
        cef = steam / '.cef-enable-remote-debugging'
        if cef.exists():
            self.log_line('El archivo CEF ya existe; se conserva sin modificar.')
        else:
            try:
                cef.touch(exist_ok=False)
                self.log_line(f'Archivo CEF creado: {cef}')
            except PermissionError:
                raise RuntimeError('Windows no permitió crear el archivo CEF en la carpeta de Steam. Ejecuta el instalador como administrador.')

    def launch(self, steam, tag):
        self.update_ui(96, 'Iniciando PluginLoader...')
        loader = SERVICES / 'PluginLoader-win.exe'
        subprocess.Popen([str(loader)], cwd=str(SERVICES), close_fds=True,
                         **_hidden_console_process_kwargs())
        self.log_line('PluginLoader-win.exe iniciado.')
        time.sleep(2)
        self.update_ui(99, 'Abriendo Steam en Big Picture...')
        if _steam_process_running('steam.exe'):
            raise RuntimeError('Steam sigue ejecutándose y no se pudo cerrar completamente. Cierra Steam desde el menú Steam > Salir y vuelve a intentarlo.')
        # Steam es una aplicación gráfica: no necesita una consola y no
        # se le pasa SW_HIDE para que Big Picture pueda mostrarse normalmente.
        subprocess.Popen([str(steam / 'steam.exe'), '-dev', '-bigpicture'],
                         cwd=str(steam), close_fds=True)
        self.log_line('Steam iniciado con -dev -bigpicture.')
        self.update_ui(100, f'Listo: {tag}', '¡PROCESO COMPLETADO!')
        self.log_line('Proceso finalizado.')
        self.log_line('Cerrando automáticamente el instalador...')
        self.after(1200, self.destroy)

    def worker(self):
        temp_root = None
        try:
            self.update_ui(2, 'Verificando procesos antes de continuar...')
            if _steam_process_running('steam.exe'):
                raise RuntimeError('Steam no se cerró completamente. Cierra Steam desde Steam > Salir y vuelve a intentarlo.')
            if _image_process_running('PluginLoader-win.exe'):
                raise RuntimeError('PluginLoader-win.exe volvió a iniciarse después de la limpieza inicial. Cierra el proceso que lo está reiniciando y vuelve a intentarlo.')
            if not _local_port_is_free(1337):
                raise RuntimeError('El puerto local 1337 sigue ocupado después de cerrar PluginLoader. El instalador no iniciará otra instancia para evitar el error WinError 10048. Comprueba qué programa está usando ese puerto y vuelve a intentarlo.')
            self.update_ui(3, 'Buscando la última publicación estable en GitHub...')
            self.log_line('Consultando GitHub Releases (se omiten las pre-releases).')
            # Reuse the release metadata fetched during the startup check.
            # This avoids a second GitHub API request and prevents rate-limit failures.
            stable = self.latest_release
            if not stable:
                self.log_line('No hay metadatos guardados; consultando GitHub una sola vez...')
                stable = self.fetch_stable_release()
                if stable and stable.get('fallback'):
                    self.log_line('Versión obtenida desde la página oficial de Releases (sin usar la API limitada).')
            if not stable: raise RuntimeError('GitHub no devolvió una versión estable.')
            tag = stable.get('tag_name')
            if not tag: raise RuntimeError('La publicación estable no tiene tag.')
            assets = {a.get('name'): a for a in stable.get('assets', [])}
            exe_asset = assets.get('PluginLoader-win.exe')
            if not exe_asset or not exe_asset.get('browser_download_url'):
                raise RuntimeError(f'La versión {tag} no contiene PluginLoader-win.exe. Se cancela para evitar una instalación incompleta.')
            self.update_ui(10, f'Versión estable detectada: {tag}', f'DECKY LOADER {tag}')
            self.log_line(f'Versión estable: {tag}')
            steam = self.get_steam_path()
            self.log_line(f'Steam detectado: {steam}')
            current_tag = self.installed_version()
            if current_tag == tag:
                self.log_line(f'La versión {tag} ya está instalada. No se descargarán ni reemplazarán archivos.')
                self.update_ui(90, f'{tag} ya está instalado; no hay cambios que aplicar.', f'DECKY LOADER {tag} — ACTUALIZADO')
                self.ensure_cef(steam)
                self.launch(steam, tag)
                return
            elif current_tag:
                self.log_line(f'Actualización disponible: instalada {current_tag} → disponible {tag}.')
            else:
                self.log_line('No se encontró una instalación registrada; se realizará una instalación inicial.')

            temp_root = Path(tempfile.mkdtemp(prefix='delobo_decky_'))
            src_zip = temp_root / 'source.zip'; exe_tmp = temp_root / 'PluginLoader-win.exe'
            self.update_ui(15, 'Descargando Source Code ZIP...')
            self.log_line('Descargando código fuente de la misma versión...')
            self.download(SOURCE_URL.format(tag=tag), src_zip, 'Source Code ZIP')
            self.update_ui(72, 'Descargando PluginLoader-win.exe...')
            self.log_line('Descargando PluginLoader-win.exe...')
            self.download(exe_asset['browser_download_url'], exe_tmp, 'PluginLoader-win.exe', (exe_asset.get('digest') or '').replace('sha256:', '') or None)

            self.update_ui(82, 'Preparando copia de seguridad e instalación...')
            self.log_line('Preparando carpeta homebrew\\services...')
            SERVICES.mkdir(parents=True, exist_ok=True)
            (HOMEBREW / 'plugins').mkdir(parents=True, exist_ok=True)
            # Back up services before changing it. Preserve plugins and unrelated homebrew data.
            backup = None
            if any(SERVICES.iterdir()):
                backup = HOMEBREW / f'services.backup-{time.strftime("%Y%m%d-%H%M%S")}'
                shutil.copytree(SERVICES, backup, dirs_exist_ok=True)
                self.log_line(f'Copia de seguridad creada: {backup}')
            extracted = temp_root / 'source'
            extracted.mkdir()
            self.safe_extract(src_zip, extracted)
            roots = list(extracted.iterdir())
            source_root = roots[0] if len(roots) == 1 and roots[0].is_dir() else extracted
            # Copy source tree into services without deleting existing user files.
            for item in source_root.iterdir():
                target = SERVICES / item.name
                if item.is_dir(): shutil.copytree(item, target, dirs_exist_ok=True)
                else: shutil.copy2(item, target)
            shutil.copy2(exe_tmp, SERVICES / 'PluginLoader-win.exe')
            (SERVICES / '.loader.version').write_text(tag, encoding='utf-8')
            self.log_line('Código fuente y ejecutable instalados.')

            self.update_ui(91, 'Configurando acceso remoto CEF de Steam...')
            self.ensure_cef(steam)
            self.launch(steam, tag)
        except Exception as e:
            self.log_line('ERROR: ' + str(e))
            self.update_ui(self.progress['value'], 'La instalación no pudo completarse.')
            self.after(0, lambda err=str(e): messagebox.showerror(APP_NAME, err))
        finally:
            if temp_root:
                shutil.rmtree(temp_root, ignore_errors=True)
            self.busy = False
            self.after(0, lambda: self.install_btn.config(state='normal', text=self.tr('REINTENTAR')))

if __name__ == '__main__':
    if os.name != 'nt':
        print('Este programa está diseñado para Windows 10/11.')
        sys.exit(1)
    # La ventana se muestra primero; Steam y PluginLoader se cierran
    # automáticamente en segundo plano durante el inicio del programa.
    app = Installer()
    app.mainloop()
