import os, sys, json, shutil, zipfile, tempfile, threading, subprocess, time, hashlib, urllib.request, urllib.error, winreg, re, ctypes, webbrowser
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


def close_existing_instances_and_services():
    """Close older copies of this installer plus Steam and PluginLoader on Windows."""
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
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12, check=False)
        messages.append('Se comprobaron y cerraron las instancias anteriores del instalador.')
    except Exception as exc:
        messages.append(f'No se pudo comprobar otra instancia del instalador: {exc}')

    # Close these applications before installation/update or launch. /T also
    # closes child processes; /F prevents Steam from remaining in the tray.
    for image_name, label in (('steam.exe', 'Steam'), ('PluginLoader-win.exe', 'PluginLoader')):
        try:
            result = subprocess.run(['taskkill', '/IM', image_name, '/T', '/F'],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, timeout=15, check=False)
            output = (result.stdout or '').lower()
            if result.returncode == 0:
                messages.append(f'{label} estaba abierto y se cerró automáticamente.')
            elif 'not found' in output or 'no se encontró' in output or 'no se encontr' in output:
                messages.append(f'{label} no estaba abierto.')
            else:
                messages.append(f'Comprobación de {label} completada.')
        except Exception as exc:
            messages.append(f'No se pudo cerrar {label}: {exc}')
    return messages

class Installer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry('900x700')
        self.minsize(820, 640)
        self.configure(bg='#0b1020')
        self.resizable(True, True)
        self.busy = False
        self.latest_release = None
        self.is_ready_to_launch = False
        self.countdown_remaining = 0
        self.countdown_after_id = None
        self.controller = None
        self.controller_last_buttons = 0
        self.controller_connected = False
        self._style()
        self._ui()
        self._init_xinput()
        self.after(120, self._poll_controller)
        self.bind_all('<Return>', lambda e: self.start())
        self.bind_all('<space>', lambda e: self.start())
        self.bind_all('<Escape>', self._on_escape)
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
            header, text='☕  INVÍTAME A UN CAFÉ', command=self.open_kofi,
            bg=self.PANEL_ALT, activebackground=self.GREEN, fg='#8bd98b',
            activeforeground='white', relief='flat', bd=0, padx=16, pady=10,
            font=('Segoe UI Semibold', 9), cursor='hand2',
            highlightthickness=1, highlightbackground=self.GREEN
        )
        self.kofi_btn.pack(side='right', anchor='center')

        hero = tk.Frame(root, bg=self.PANEL, padx=22, pady=20,
                        highlightthickness=1, highlightbackground=self.BORDER)
        hero.pack(fill='x')
        self.version = tk.Label(hero, text='PREPARADO PARA INSTALAR',
                                fg=self.WHITE, bg=self.PANEL,
                                font=('Segoe UI Semibold', 15))
        self.version.pack(anchor='w')
        self.status = tk.Label(hero,
                               text='Comprueba la última versión estable de Decky Loader.',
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
        self.stage = tk.Label(row, text='LISTO', fg=self.MUTED, bg=self.PANEL,
                              font=('Segoe UI Semibold', 9))
        self.stage.pack(side='left')

        hint = tk.Label(root, text='MANDO: A / START = INICIAR  •  B = CANCELAR CUENTA ATRÁS  •  X = CAFÉ  •  ESC = CANCELAR',
                         fg='#75c875', bg=self.BG,
                         font=('Segoe UI Semibold', 9))
        hint.pack(anchor='w', pady=(14, 12))

        log_wrap = tk.Frame(root, bg=self.PANEL, padx=1, pady=1,
                            highlightthickness=1, highlightbackground=self.BORDER)
        log_wrap.pack(fill='both', expand=True)
        log_head = tk.Frame(log_wrap, bg=self.PANEL_ALT, padx=13, pady=9)
        log_head.pack(fill='x')
        tk.Label(log_head, text='ACTIVIDAD', fg=self.WHITE, bg=self.PANEL_ALT,
                 font=('Segoe UI Semibold', 9)).pack(side='left')
        self.controller_status = tk.Label(log_head, text='MANDO: BUSCANDO...',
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
            bottom, text='COMPROBANDO VERSIÓN...',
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
        for message in STARTUP_CLEANUP_MESSAGES:
            self.log_line(message)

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
        self.install_btn.config(text=label, state='normal')
        self.status.config(text=detail)
        self.version.config(text='INSTALADOR')
        if self.is_ready_to_launch:
            self.progress['value'] = 100
            self.percent.config(text='100%')
            self.stage.config(text='ACTUALIZADO')
            self.log_line('Instalación actualizada. Inicio automático en 7 segundos; pulsa B o ESC para cancelar.')
            self.countdown_remaining = 7
            self._countdown_tick()
        else:
            self.progress['value'] = 0
            self.percent.config(text='0%')
            self.stage.config(text='LISTO')
        self.log_line(detail)

    def _countdown_tick(self):
        if not self.is_ready_to_launch or self.busy:
            return
        if self.countdown_remaining <= 0:
            self.countdown_after_id = None
            self.log_line('Cuenta regresiva finalizada. Iniciando Decky Loader...')
            self.start()
            return
        self.install_btn.config(text=f'INICIAR ({self.countdown_remaining})')
        self.status.config(text=f'Decky Loader está actualizado. Inicio automático en {self.countdown_remaining} segundos. Pulsa B o ESC para cancelar.')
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
        self.install_btn.config(text='INICIAR', state='normal')
        self.status.config(text='Inicio automático cancelado. Pulsa INICIAR o A / START cuando quieras.')
        self.stage.config(text='CANCELADO')
        self.log_line('Cuenta regresiva cancelada. El inicio automático quedó desactivado.')
        return True

    def _on_escape(self, event=None):
        if self.cancel_countdown():
            return 'break'
        self.destroy()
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
                        self.controller_status.config(text='MANDO XBOX: CONECTADO', fg='#75c875')
                        self.log_line('Mando Xbox conectado. Pulsa A o START para continuar.')
                    self.controller_connected = True
                    pressed = buttons & ~self.controller_last_buttons
                    if pressed & 0x4000:  # X button
                        self.open_kofi()
                    if pressed & 0x2000:  # B button cancels auto-start countdown
                        self.cancel_countdown()
                    if pressed & (0x1000 | 0x0010):  # A or Start
                        self.start()
                    self.controller_last_buttons = buttons
                else:
                    if self.controller_connected:
                        self.controller_status.config(text='MANDO: DESCONECTADO', fg=self.MUTED)
                        self.log_line('Mando Xbox desconectado.')
                    self.controller_connected = False
                    self.controller_last_buttons = 0
        except Exception:
            pass
        self.after(100, self._poll_controller)

    def log_line(self, msg):
        self.after(0, self._append_log, msg)

    def _append_log(self, msg):
        self.log.configure(state='normal')
        self.log.insert('end', msg + '\n')
        self.log.see('end')
        self.log.configure(state='disabled')

    def update_ui(self, pct, status, title=None):
        def apply():
            self.progress['value'] = pct
            self.percent.config(text=f'{pct}%')
            self.status.config(text=status)
            self.stage.config(text=('COMPLETADO' if pct >= 100 else 'PROCESANDO' if pct > 0 else 'LISTO'))
            if title: self.version.config(text=title)
        self.after(0, apply)

    def start(self):
        if self.busy: return
        if self.countdown_after_id is not None:
            try:
                self.after_cancel(self.countdown_after_id)
            except Exception:
                pass
            self.countdown_after_id = None
        self.is_ready_to_launch = False
        self.busy = True
        self.install_btn.config(state='disabled', text='EJECUTANDO...')
        self.status.config(text='Preparando instalación o inicio de Decky Loader...')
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
        subprocess.Popen([str(loader)], cwd=str(SERVICES), close_fds=True)
        self.log_line('PluginLoader-win.exe iniciado.')
        time.sleep(2)
        self.update_ui(99, 'Abriendo Steam en Big Picture...')
        subprocess.Popen([str(steam / 'steam.exe'), '-dev', '-bigpicture'], cwd=str(steam), close_fds=True)
        self.log_line('Steam iniciado con -dev -bigpicture.')
        self.update_ui(100, f'Listo: {tag}', '¡PROCESO COMPLETADO!')
        self.log_line('Proceso finalizado.')
        self.log_line('Cerrando automáticamente el instalador...')
        self.after(1200, self.destroy)

    def worker(self):
        temp_root = None
        try:
            self.update_ui(2, 'Cerrando procesos anteriores...')
            for message in close_existing_instances_and_services():
                self.log_line(message)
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
            self.after(0, lambda: self.install_btn.config(state='normal', text='REINTENTAR'))

if __name__ == '__main__':
    if os.name != 'nt':
        print('Este programa está diseñado para Windows 10/11.')
        sys.exit(1)
    STARTUP_CLEANUP_MESSAGES = close_existing_instances_and_services()
    app = Installer()
    app.mainloop()
