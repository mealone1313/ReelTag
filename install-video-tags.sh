#!/usr/bin/env bash
set -euo pipefail

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
app_dir="$HOME/.local/opt/reeltag"
data_dir="${XDG_DATA_HOME:-$HOME/.local/share}"
desktop_dir="$data_dir/applications"
icon_dir="$data_dir/icons/hicolor/256x256/apps"
desktop_shortcut_dir="$HOME/Desktop"
if command -v xdg-user-dir >/dev/null 2>&1; then
  desktop_shortcut_dir=$(xdg-user-dir DESKTOP 2>/dev/null || true)
  if [[ -z "$desktop_shortcut_dir" ]]; then
    desktop_shortcut_dir="$HOME/Desktop"
  fi
fi
native_vlc_extension_installed=0
flatpak_vlc_extension_installed=0
qt_frontend_available=0
qt_python=""

install_vlc_extension() {
  local extension_dir="$1"
  local extension_source="$source_dir/integrations/vlc/ReelTags_vlc.lua"
  if [[ ! -f "$extension_source" ]]; then
    printf 'Missing VLC extension: %s\n' "$extension_source" >&2
    exit 1
  fi
  mkdir -p "$extension_dir"
  install -m 644 "$extension_source" "$extension_dir/reeltag.lua"
  rm -f "$extension_dir/reelag.lua" "$extension_dir/video_tags.lua"
}

show_missing_dependency_help() {
  if (( missing_tkinter )); then
    printf '%s\n' "The original Reeltag frontend needs Python 3 with Tkinter."
  fi
  if (( missing_ffmpeg )); then
    printf '%s\n' \
      "FFmpeg and ffprobe are optional and enable video previews and runtime summaries."
  fi
  case "$1" in
    apt)
      printf '%s\n' \
        "Install with: sudo apt install python3-tk ffmpeg"
      ;;
    dnf)
      printf '%s\n' \
        "Install with: sudo dnf install python3-tkinter ffmpeg-free"
      ;;
    zypper)
      printf '%s\n' \
        "Install with: sudo zypper install python3-tk ffmpeg"
      ;;
    pacman)
      printf '%s\n' \
        "Install with: sudo pacman -S tk ffmpeg"
      ;;
    *)
      printf '%s\n' \
        "Install the missing components above using your distribution's package manager."
      ;;
  esac
}

package_manager=""
if command -v apt-get >/dev/null 2>&1; then
  package_manager=apt
elif command -v dnf >/dev/null 2>&1; then
  package_manager=dnf
elif command -v zypper >/dev/null 2>&1; then
  package_manager=zypper
elif command -v pacman >/dev/null 2>&1; then
  package_manager=pacman
fi

missing_tkinter=0
if ! command -v python3 >/dev/null 2>&1 ||
  ! python3 -c 'import tkinter' >/dev/null 2>&1; then
  missing_tkinter=1
fi
missing_ffmpeg=0
if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  missing_ffmpeg=1
fi
if command -v python3 >/dev/null 2>&1 &&
  python3 -c 'import PySide6' >/dev/null 2>&1; then
  qt_frontend_available=1
  qt_python=$(python3 -c 'import sys; print(sys.executable)')
fi

if (( missing_tkinter || missing_ffmpeg )); then
  if [[ -n "$package_manager" ]]; then
    printf 'Missing dependencies:'
    (( missing_tkinter )) && printf ' Python 3 with Tkinter'
    (( missing_ffmpeg )) && printf ' FFmpeg/ffprobe (optional)'
    printf '\n'
    if [[ -t 0 ]]; then
      read -r -p "Install the missing packages using $package_manager? [Y/n] " response
      if [[ ! "$response" =~ ^[Nn] ]]; then
        case "$package_manager" in
          apt)
            packages=()
            (( missing_tkinter )) && packages+=(python3-tk)
            (( missing_ffmpeg )) && packages+=(ffmpeg)
            install_command=(apt-get install -y "${packages[@]}")
            ;;
          dnf)
            packages=()
            (( missing_tkinter )) && packages+=(python3-tkinter)
            (( missing_ffmpeg )) && packages+=(ffmpeg-free)
            install_command=(dnf install -y "${packages[@]}")
            ;;
          zypper)
            packages=()
            (( missing_tkinter )) && packages+=(python3-tk)
            (( missing_ffmpeg )) && packages+=(ffmpeg)
            install_command=(zypper --non-interactive install "${packages[@]}")
            ;;
          pacman)
            packages=()
            (( missing_tkinter )) && packages+=(tk)
            (( missing_ffmpeg )) && packages+=(ffmpeg)
            install_command=(pacman -S --needed --noconfirm "${packages[@]}")
            ;;
        esac
        if (( EUID == 0 )); then
          "${install_command[@]}"
        elif command -v sudo >/dev/null 2>&1; then
          sudo "${install_command[@]}"
        else
          show_missing_dependency_help "$package_manager"
          printf '%s\n' "No sudo command is available to install packages."
          exit 1
        fi
      fi
    else
      show_missing_dependency_help "$package_manager"
    fi
  else
    show_missing_dependency_help ""
  fi
fi

if (( missing_tkinter && !qt_frontend_available )); then
  printf '%s\n' "Tkinter or PySide6 is required but neither is installed."
  exit 1
fi

mkdir -p "$app_dir/assets" "$desktop_dir" "$icon_dir"
app_source="$source_dir/ReelTag.py"
if [[ ! -f "$app_source" ]]; then
  printf 'Missing application source: %s\n' "$app_source" >&2
  exit 1
fi
install -m 755 "$app_source" "$app_dir/ReelTag.py"
if (( !missing_tkinter )); then
  install -m 755 "$app_source" "$app_dir/reeltag.py"
fi
if (( qt_frontend_available )); then
  qt_app_source="$source_dir/ReelTagQt.py"
  if [[ ! -f "$qt_app_source" ]]; then
    printf 'Missing Qt application source: %s\n' "$qt_app_source" >&2
    exit 1
  fi
  install -m 755 "$qt_app_source" "$app_dir/ReelTagQt.py"
  install -m 755 "$source_dir/launch-reeltag-qt.sh" \
    "$app_dir/launch-reeltag-qt.sh"
  printf '%s\n' "$qt_python" >"$app_dir/python-executable"
  chmod 600 "$app_dir/python-executable"
  python3 -c \
    'import os, sys; print(os.pathsep.join(path for path in sys.path if path))' \
    >"$app_dir/python-path"
  chmod 600 "$app_dir/python-path"
fi
install -m 644 "$source_dir/assets/reeltag.png" "$app_dir/assets/reeltag.png"
install -m 644 "$source_dir/assets/reeltag.png" "$icon_dir/reeltag.png"

extension_dir="$data_dir/vlc/lua/extensions"
if command -v vlc >/dev/null 2>&1 || [[ -d "$extension_dir" ]]; then
  install_vlc_extension "$extension_dir"
  native_vlc_extension_installed=1
fi

extension_dir="$HOME/.var/app/org.videolan.VLC/data/vlc/lua/extensions"
if [[ -d "$extension_dir" ]] ||
  { command -v flatpak >/dev/null 2>&1 &&
    flatpak list --app --columns=application 2>/dev/null |
      grep -Fxq 'org.videolan.VLC'; }; then
  install_vlc_extension "$extension_dir"
  flatpak_vlc_extension_installed=1
fi

rm -f "$desktop_dir/reeltag.desktop"
if (( !missing_tkinter )); then
  cat >"$desktop_dir/reeltag.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Reeltag
Comment=Play videos in your chosen player and add searchable tags
Exec=python3 "$app_dir/reeltag.py"
Icon=$icon_dir/reeltag.png
Terminal=false
Categories=AudioVideo;Video;
StartupWMClass=Reeltag
EOF
  chmod 644 "$desktop_dir/reeltag.desktop"
fi
rm -f "$desktop_dir/reeltag-qt.desktop"
if (( qt_frontend_available )); then
  cat >"$desktop_dir/reeltag-qt.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Reeltag Qt
Comment=Organize local videos with searchable tags using PySide6
TryExec=$app_dir/launch-reeltag-qt.sh
Exec=$app_dir/launch-reeltag-qt.sh
Path=$app_dir
Icon=$icon_dir/reeltag.png
Terminal=false
Categories=AudioVideo;Video;
SingleMainWindow=true
StartupNotify=true
StartupWMClass=ReelTagQt
EOF
  chmod 644 "$desktop_dir/reeltag-qt.desktop"
  if [[ -d "$desktop_shortcut_dir" ]]; then
    install -m 755 "$desktop_dir/reeltag-qt.desktop" \
      "$desktop_shortcut_dir/Reeltag Qt.desktop"
    if command -v gio >/dev/null 2>&1; then
      gio set "$desktop_shortcut_dir/Reeltag Qt.desktop" \
        metadata::trusted true >/dev/null 2>&1 || true
    fi
  fi
fi
rm -f "$desktop_dir/reelag.desktop" "$desktop_dir/video-tags.desktop"

printf 'Installed. Search for "Reeltag" in your applications menu.\n'
if (( qt_frontend_available )); then
  printf '%s\n' 'Installed a separate "Reeltag Qt" launcher for the PySide6 frontend.'
  if [[ -f "$desktop_shortcut_dir/Reeltag Qt.desktop" ]]; then
    printf '%s\n' 'Installed the "Reeltag Qt" icon on the Desktop.'
  fi
else
  printf '%s\n' \
    'PySide6 was not found, so the Reeltag Qt launcher was not installed.' \
    'Install it with: python3 -m pip install -r requirements-qt.txt'
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  printf '%s\n' \
    'Video thumbnail previews need ffmpeg, which was not found.' \
    'On Fedora, install it with: sudo dnf install ffmpeg-free'
fi
if (( native_vlc_extension_installed )); then
  printf '%s\n' \
    'Installed the VLC extension for native VLC (including RPM packages). Restart VLC, then open Tools > Plugins and extensions > Extensions.' \
    'Keep Reeltag open while tagging; VLC sends tags over the local Reeltag bridge.'
fi
if (( flatpak_vlc_extension_installed )); then
  printf '%s\n' \
    'Installed the VLC extension for VLC Flatpak. Restart VLC, then open Tools > Plugins and extensions > Extensions.' \
    'Keep Reeltag open while tagging; VLC Flatpak needs network access to reach the local Reeltag bridge.'
fi
if (( !native_vlc_extension_installed && !flatpak_vlc_extension_installed )); then
  printf '%s\n' \
    'VLC was not detected, so its extension was not installed.' \
    'Install VLC and run this installer again to add the extension.'
fi
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$desktop_dir" >/dev/null 2>&1 || true
fi
