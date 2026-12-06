import os, sys, json, shutil, zipfile, tempfile, threading, subprocess, time, hashlib, urllib.request, urllib.error, winreg, re
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

APP_NAME = 'DELOBO Decky Installer'
REPO_API = 'https://api.github.com/repos/SteamDeckHomebrew/decky-loader/releases/latest'
SOURCE_URL = 'https://github.com/SteamDeckHomebrew/decky-loader/archive/refs/tags/{tag}.zip'
USER_HOME = Path.home()
HOMEBREW = USER_HOME / 'homebrew'
SERVICES = HOMEBREW / 'services'

class Installer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry('760x560')
        self.minsize(700, 520)
        self.configure(bg='#0b1020')
        self.resizable(True, True)
        self.busy = False
        self._style()
        self._ui()

    def _style(self):
        s = ttk.Style(self)
        s.theme_use('clam')
        s.configure('TProgressbar', troughcolor='#202a40', background='#38bdf8', bordercolor='#202a40', lightcolor='#38bdf8', darkcolor='#38bdf8', thickness=10)

    def _ui(self):
        root = tk.Frame(self, bg='#0b1020', padx=30, pady=25)
        root.pack(fill='both', expand=True)
        top = tk.Frame(root, bg='#0b1020')
        top.pack(fill='x')
        tk.Label(top, text='DELOBO', fg='#38bdf8', bg='#0b1020', font=('Segoe UI', 11, 'bold')).pack(anchor='w')
        tk.Label(top, text='Decky Installer', fg='#f8fafc', bg='#0b1020', font=('Segoe UI Semibold', 25)).pack(anchor='w', pady=(2, 0))
        tk.Label(top, text='Instalación y actualización de Decky Loader para Steam en Windows', fg='#94a3b8', bg='#0b1020', font=('Segoe UI', 10)).pack(anchor='w', pady=(4, 18))

        panel = tk.Frame(root, bg='#111a2e', padx=20, pady=18, highlightthickness=1, highlightbackground='#263653')
        panel.pack(fill='x')
        self.version = tk.Label(panel, text='Esperando inicio', fg='#e2e8f0', bg='#111a2e', font=('Segoe UI Semibold', 13))
        self.version.pack(anchor='w')
        self.status = tk.Label(panel, text='Preparado para comprobar la última versión estable.', fg='#94a3b8', bg='#111a2e', font=('Segoe UI', 9))
        self.status.pack(anchor='w', pady=(5, 14))
        self.progress = ttk.Progressbar(panel, mode='determinate', maximum=100, value=0)
        self.progress.pack(fill='x')
        self.percent = tk.Label(panel, text='0%', fg='#38bdf8', bg='#111a2e', font=('Segoe UI Semibold', 10))
        self.percent.pack(anchor='e', pady=(6, 0))

        self.steps = tk.Label(root, text='1  Comprobar versión     2  Descargar archivos     3  Instalar     4  Iniciar Steam', fg='#64748b', bg='#0b1020', font=('Segoe UI', 9))
        self.steps.pack(anchor='w', pady=(18, 10))
        log_frame = tk.Frame(root, bg='#111827', highlightthickness=1, highlightbackground='#263653')
        log_frame.pack(fill='both', expand=True)
        self.log = tk.Text(log_frame, bg='#0a1222', fg='#cbd5e1', insertbackground='white', relief='flat', padx=13, pady=11, font=('Consolas', 9), wrap='word', height=10, state='disabled')
        self.log.pack(fill='both', expand=True)
        bottom = tk.Frame(root, bg='#0b1020')
        bottom.pack(fill='x', pady=(16, 0))
        self.install_btn = tk.Button(bottom, text='INSTALAR Y ABRIR STEAM', command=self.start, bg='#0284c7', activebackground='#0369a1', fg='white', activeforeground='white', relief='flat', bd=0, padx=20, pady=12, font=('Segoe UI Semibold', 10), cursor='hand2')
        self.install_btn.pack(side='left')
        tk.Label(bottom, text='No elimina la carpeta homebrew/plugins', fg='#64748b', bg='#0b1020', font=('Segoe UI', 9)).pack(side='right', pady=12)
        self.log_line('Listo. Pulsa el botón para instalar la última versión estable.')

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
            if title: self.version.config(text=title)
        self.after(0, apply)

    def start(self):
        if self.busy: return
        self.busy = True
        self.install_btn.config(state='disabled', text='INSTALANDO...')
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

    def worker(self):
        temp_root = None
        try:
            self.update_ui(3, 'Buscando la última publicación estable en GitHub...')
            self.log_line('Consultando el endpoint oficial de GitHub para la última versión estable.')
            req = urllib.request.Request(REPO_API, headers={'User-Agent': 'DELOBO-Decky-Installer/1.0', 'Accept': 'application/vnd.github+json'})
            with urllib.request.urlopen(req, timeout=30) as r: stable = json.loads(r.read().decode('utf-8'))
            if stable.get('draft') or stable.get('prerelease'):
                raise RuntimeError('GitHub devolvió una publicación preliminar; se cancela la instalación.')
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
            # Require Steam to be closed: avoids launching into an existing process that ignores startup flags.
            try:
                tasks = subprocess.check_output(['tasklist', '/FI', 'IMAGENAME eq steam.exe'], text=True, stderr=subprocess.DEVNULL)
                if re.search(r'\bsteam\.exe\b', tasks, re.I):
                    raise RuntimeError('Steam está abierto. Cierra Steam completamente (Steam > Salir) y vuelve a ejecutar el instalador.')
            except FileNotFoundError: pass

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
            cef = steam / '.cef-enable-remote-debugging'
            if cef.exists(): self.log_line('El archivo CEF ya existe; se conserva sin modificar.')
            else:
                try:
                    cef.touch(exist_ok=False)
                    self.log_line(f'Archivo CEF creado: {cef}')
                except PermissionError:
                    raise RuntimeError('Windows no permitió crear el archivo CEF en la carpeta de Steam. Ejecuta el instalador como administrador.')

            self.update_ui(96, 'Iniciando PluginLoader...')
            loader = SERVICES / 'PluginLoader-win.exe'
            subprocess.Popen([str(loader)], cwd=str(SERVICES), close_fds=True)
            self.log_line('PluginLoader-win.exe iniciado.')
            time.sleep(2)
            self.update_ui(99, 'Abriendo Steam en Big Picture...')
            subprocess.Popen([str(steam / 'steam.exe'), '-dev', '-bigpicture'], cwd=str(steam), close_fds=True)
            self.log_line('Steam iniciado con -dev -bigpicture.')
            self.update_ui(100, f'Instalación completada: {tag}', '¡INSTALACIÓN COMPLETADA!')
            self.log_line('Proceso finalizado. Si Decky no aparece, reinicia Steam completamente.')
            self.after(0, lambda: messagebox.showinfo(APP_NAME, f'Decky Loader {tag} se instaló. PluginLoader y Steam se iniciaron.'))
        except Exception as e:
            self.log_line('ERROR: ' + str(e))
            self.update_ui(self.progress['value'], 'La instalación no pudo completarse.')
            self.after(0, lambda err=str(e): messagebox.showerror(APP_NAME, err))
        finally:
            if temp_root:
                shutil.rmtree(temp_root, ignore_errors=True)
            self.busy = False
            self.after(0, lambda: self.install_btn.config(state='normal', text='REINTENTAR' if self.progress['value'] < 100 else 'INSTALAR / ACTUALIZAR'))

if __name__ == '__main__':
    if os.name != 'nt':
        print('Este programa está diseñado para Windows 10/11.')
        sys.exit(1)
    app = Installer()
    app.mainloop()
