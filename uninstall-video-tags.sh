#!/usr/bin/env bash
set -euo pipefail

if [[ $# -gt 1 || ( $# -eq 1 && "$1" != "--help" ) ]]; then
  printf 'Usage: %s [--help]\n' "${0##*/}" >&2
  exit 2
fi
if [[ $# -eq 1 ]]; then
  cat <<'EOF'
Remove the ReelTag Linux user installation without deleting library data.

This command removes only known ReelTag application, launcher, desktop, icon,
and VLC extension files. The ReelTag database, backups, settings, portable
packages, and unrelated files are always preserved.
EOF
  exit 0
fi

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

path_has_symlinked_directory() {
  local path="$1"
  while [[ "$path" != "/" && "$path" != "." ]]; do
    if [[ -L "$path" ]]; then
      return 0
    fi
    local parent="${path%/*}"
    if [[ "$parent" == "$path" || -z "$parent" ]]; then
      break
    fi
    path="$parent"
  done
  return 1
}

remove_owned_file() {
  local owner_directory="$1"
  local file="$2"
  if path_has_symlinked_directory "$owner_directory"; then
    printf 'Skipped owned path below symlinked directory: %s\n' "$file"
    return
  fi
  if [[ -f "$file" || -L "$file" ]]; then
    rm -f -- "$file"
    printf 'Removed ReelTag application artifact: %s\n' "$file"
  fi
}

remove_owned_directory_contents() {
  local owner_directory="$1"
  shift
  local relative_path
  if path_has_symlinked_directory "$owner_directory"; then
    printf 'Skipped application directory because it is a symlink: %s\n' \
      "$owner_directory"
    return
  fi
  for relative_path in "$@"; do
    remove_owned_file "$owner_directory" "$owner_directory/$relative_path"
  done
}

remove_owned_directory_contents \
  "$app_dir" \
  "ReelTag.py" \
  "ReelTagQt.py" \
  "reeltag_core.py" \
  "launch-reeltag.sh" \
  "launch-reeltag-qt.sh" \
  "python-executable" \
  "python-path" \
  "reeltag.py" \
  "uninstall-video-tags.sh"
remove_owned_file "$app_dir/assets" "$app_dir/assets/ReelTag.png"
remove_owned_file "$app_dir/assets" "$app_dir/assets/reeltag.png"

if [[ -d "$app_dir/__pycache__" ]] &&
  ! path_has_symlinked_directory "$app_dir/__pycache__"; then
  rm -f -- \
    "$app_dir"/__pycache__/ReelTag.*.pyc \
    "$app_dir"/__pycache__/ReelTagQt.*.pyc \
    "$app_dir"/__pycache__/reeltag_core.*.pyc
  rmdir "$app_dir/__pycache__" 2>/dev/null || true
fi
remove_owned_file "$HOME" "$HOME/reeltag-launch.log"

remove_owned_file "$desktop_dir" "$desktop_dir/reeltag.desktop"
remove_owned_file "$desktop_dir" "$desktop_dir/ReelTag.desktop"
remove_owned_file "$desktop_dir" "$desktop_dir/reeltag-qt.desktop"
remove_owned_file "$desktop_dir" "$desktop_dir/reelag.desktop"
remove_owned_file "$desktop_dir" "$desktop_dir/video-tags.desktop"
remove_owned_file "$icon_dir" "$icon_dir/ReelTag.png"
remove_owned_file "$icon_dir" "$icon_dir/reeltag.png"
remove_owned_file "$desktop_shortcut_dir" "$desktop_shortcut_dir/ReelTag.desktop"
remove_owned_file "$desktop_shortcut_dir" "$desktop_shortcut_dir/ReelTag Qt.desktop"
remove_owned_file "$desktop_shortcut_dir" "$desktop_shortcut_dir/Reeltag.desktop"
remove_owned_file "$desktop_shortcut_dir" "$desktop_shortcut_dir/Reeltag Qt.desktop"

native_extension_dir="$data_dir/vlc/lua/extensions"
flatpak_extension_dir="$HOME/.var/app/org.videolan.VLC/data/vlc/lua/extensions"
for extension_dir in "$native_extension_dir" "$flatpak_extension_dir"; do
  remove_owned_file "$extension_dir" "$extension_dir/ReelTag.lua"
  remove_owned_file "$extension_dir" "$extension_dir/reeltag.lua"
  remove_owned_file "$extension_dir" "$extension_dir/reelag.lua"
  remove_owned_file "$extension_dir" "$extension_dir/video_tags.lua"
done

if [[ -d "$app_dir" ]] && ! path_has_symlinked_directory "$app_dir"; then
  rmdir "$app_dir/assets" 2>/dev/null || true
  rmdir "$app_dir" 2>/dev/null || true
fi

if command -v update-desktop-database >/dev/null 2>&1 &&
  [[ -d "$desktop_dir" ]] &&
  ! path_has_symlinked_directory "$desktop_dir"; then
  update-desktop-database "$desktop_dir" >/dev/null 2>&1 || true
fi

printf 'ReelTag Linux user application artifacts removed.\n'
printf 'Preserved user library, tags, database, backups, and preferences at: %s\n' \
  "$data_dir/reeltag"
if [[ -n "${REELTAG_DATA_DIR:-}" &&
  "$REELTAG_DATA_DIR" != "$data_dir/reeltag" ]]; then
  printf 'Preserved configured REELTAG_DATA_DIR data at: %s\n' \
    "$REELTAG_DATA_DIR"
fi
printf 'Preserved portable ReelTagData/ReeltagData directories and all unrelated files.\n'
