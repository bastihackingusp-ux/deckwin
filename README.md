::: {align="center"}
# 🎮 DELOBO Decky Loader Installer

**A clean, controller-friendly Windows installer and launcher for Decky
Loader.**

[![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D4?style=for-the-badge&logo=windows&logoColor=white)](#-requirements)
[![Language](https://img.shields.io/badge/languages-English%20%7C%20Español%20%7C%20Português-107C10?style=for-the-badge)](#-interface-and-language)
[![UI](https://img.shields.io/badge/interface-Tkinter-555555?style=for-the-badge)](#-interface)

*A simple way to check, install, update, and launch Decky Loader on
Windows.*
:::

------------------------------------------------------------------------

## ✨ Features

-   **Automatic version detection** --- checks the latest stable Decky
    Loader release on GitHub and skips drafts and pre-releases.
-   **Install or update automatically** --- detects whether Decky Loader
    is missing, current, or has an update available.
-   **Launch when already up to date** --- starts the existing
    installation without downloading or replacing its files.
-   **GitHub API fallback** --- if the GitHub REST API is rate-limited
    or unavailable, the installer tries the official latest-release
    page.
-   **Downloads the matching files** --- retrieves the source ZIP and
    `PluginLoader-win.exe` from the same stable release.
-   **SHA-256 verification when available** --- checks the executable
    against the digest published in the GitHub release when one is
    provided.
-   **Automatic backup** --- creates a timestamped backup of the
    existing `homebrew/services` folder before changing its contents.
-   **Preserves existing data** --- merges the new source files without
    intentionally deleting unrelated files or the user's plugins.
-   **Steam CEF configuration** --- creates
    `.cef-enable-remote-debugging` in the Steam installation folder when
    it does not already exist.
-   **Steam Big Picture launch** --- starts PluginLoader and then opens
    Steam with `-dev -bigpicture`.
-   **No extra console windows** --- hides the helper PowerShell/CMD
    windows and prevents PluginLoader from opening a console window.
    Steam remains visible as a normal graphical application.
-   **Xbox controller support** --- use the controller for the main
    actions, including a five-second hold on **B** to close the
    installer.
-   **Keyboard support** --- start, cancel the countdown, or close the
    app without a controller.
-   **Three interface languages** --- English, Spanish, and Portuguese.
-   **Persistent language choice** --- remembers the selected language
    between launches.
-   **Live activity log** --- displays progress, detected versions,
    download activity, and errors.
-   **Ko-fi support link** --- opens the developer's Ko-fi page from the
    app.

## 🖥️ Interface

The application uses a dark charcoal interface with Xbox-green accents,
a centered borderless window, a progress bar, a live activity log, and a
controller connection indicator.

The window is designed at a fixed **900 × 700** size.

## 🎮 Controller and keyboard controls

  -----------------------------------------------------------------------
  Input                               Action
  ----------------------------------- -----------------------------------
  Xbox **A**                          Start the install, update, or
                                      launch process

  Xbox **START**                      Start the install, update, or
                                      launch process

  Xbox **B** (short press)            Cancel the automatic launch
                                      countdown

  Xbox **B** (hold for 5 seconds)     Close the installer

  Xbox **X**                          Open the developer's Ko-fi page

  **Enter** / **Space**               Start the main action

  **Esc**                             Cancel the countdown; if no
                                      countdown is active, close the
                                      installer

  **Alt + F4**                        Close the installer
  -----------------------------------------------------------------------

> **Tip:** When Decky Loader is already installed and up to date, the
> app begins a 7-second automatic launch countdown. Press **B** or
> **Esc** to cancel it and launch manually later.

Controller input is read through Windows **XInput**. If XInput cannot be
loaded or no supported controller is available, the installer can still
be operated with the keyboard and mouse.

## ⚙️ How it works

1.  **Checks the latest stable release** from the official Decky Loader
    GitHub repository.
2.  **Detects the local installation** by checking
    `~/homebrew/services/.loader.version` and `PluginLoader-win.exe`.
3.  **Chooses the appropriate action:**
    -   **Install** if no registered installation is found.
    -   **Update** if a newer stable release is available.
    -   **Start** if the installed version matches the latest stable
        release.
4.  **Finds the Steam installation** using Windows registry entries and
    standard Program Files locations.
5.  **Closes previous installer instances**, Steam, and PluginLoader
    before the installation/launch workflow.
6.  If installation or updating is required:
    -   Downloads the source ZIP for the selected release.
    -   Downloads that release's `PluginLoader-win.exe`.
    -   Creates the required `homebrew/services` and `homebrew/plugins`
        directories.
    -   Backs up existing service files when the folder is not empty.
    -   Safely checks ZIP paths before extracting.
    -   Copies the source files and executable into `homebrew/services`.
    -   Records the installed release tag in `.loader.version`.
7.  **Ensures Steam CEF remote debugging is enabled** by creating
    `.cef-enable-remote-debugging` if needed.
8.  **Launches PluginLoader**, then starts Steam in Big Picture mode.
9.  **Closes the installer automatically** after the launch sequence
    completes.

If the installed version is already current, the installer skips
downloads and file replacement, then proceeds to the Steam configuration
and launch steps.

## 📦 Requirements

-   Windows 10 or Windows 11.
-   Steam installed on the computer.
-   An active internet connection to check GitHub and download release
    files.
-   Permission to write to the user's homebrew directory and, when
    needed, the Steam installation directory.
-   An Xbox-compatible controller is optional; keyboard and mouse are
    also supported.

## 🌐 Interface and language

The installer supports:

-   🇬🇧 English
-   🇪🇸 Spanish
-   🇧🇷 Portuguese

On first launch, it uses the Windows/system locale when it matches a
supported language. You can change the language from the dropdown in the
app. Your selection is saved in:

``` text
%LOCALAPPDATA%\DELOBO\DeckyInstaller\settings.json
```

## 📁 Installation locations

The installer uses the current Windows user's home directory:

``` text
%USERPROFILE%\homebrew\
├── services\
│   ├── PluginLoader-win.exe
│   ├── .loader.version
│   └── ...Decky Loader source files
└── plugins\
```

Before modifying a non-empty `services` folder, it creates a timestamped
backup alongside it:

``` text
%USERPROFILE%\homebrew\services.backup-YYYYMMDD-HHMMSS
```

The Steam CEF marker file is created in the Steam installation
directory:

``` text
<Steam folder>\.cef-enable-remote-debugging
```

## 🔗 Official links

-   **Decky Loader releases:**
    https://github.com/SteamDeckHomebrew/decky-loader/releases
-   **Decky Loader repository:**
    https://github.com/SteamDeckHomebrew/decky-loader
-   **Developer support:** https://ko-fi.com/delobo

## 🛡️ Notes

-   The installer retrieves Decky Loader release files from the official
    `SteamDeckHomebrew/decky-loader` GitHub project.
-   Only stable releases are selected; draft releases and pre-releases
    are skipped.
-   The executable's SHA-256 digest is verified when GitHub provides a
    release digest. A digest check is not possible when the release does
    not publish one.
-   Existing service files are backed up before installation/update when
    the folder contains files. The installer copies new files over the
    existing structure and does not intentionally remove unrelated
    files.
-   The installer is designed for Windows 10/11. Its Windows-specific
    process management, registry lookup, and XInput controller support
    are not intended for SteamOS/Linux.
-   This project is an installer/launcher for Decky Loader; it is not
    the Decky Loader project itself.

## ☕ Support

If you find this project useful, you can support its development:

::: {align="center"}
[![Buy Me a
Coffee](https://img.shields.io/badge/Support%20on-Ko--fi-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white)](https://ko-fi.com/delobo)
:::

------------------------------------------------------------------------

::: {align="center"}
**Made with ❤️ by DELOBO**
:::
