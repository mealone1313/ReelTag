#!/bin/sh

app_dir="$HOME/.local/opt/reeltag"
log_file="$HOME/reeltag-launch.log"
python_executable=""
python_path=""

unset QT_QPA_PLATFORM
cd "$app_dir" || exit 1

if [ -r "$app_dir/python-executable" ]; then
  IFS= read -r python_executable <"$app_dir/python-executable"
fi
if [ -r "$app_dir/python-path" ]; then
  IFS= read -r python_path <"$app_dir/python-path"
fi
if [ -z "$python_executable" ] || [ ! -x "$python_executable" ]; then
  python_executable=$(command -v python3 2>/dev/null || true)
fi
if [ -n "$python_path" ]; then
  PYTHONPATH=$python_path
  export PYTHONPATH
fi

: >"$log_file"
if [ -z "$python_executable" ]; then
  printf '%s\n' "Python 3 was not found. Re-run install-video-tags.sh." >>"$log_file"
  status=1
else
  "$python_executable" "$app_dir/ReelTagQt.py" >>"$log_file" 2>&1
  status=$?
fi
if [ "$status" -ne 0 ]; then
  if command -v notify-send >/dev/null 2>&1; then
    notify-send "Reeltag Qt" \
      "Could not start. See $log_file for details." \
      --icon=dialog-error
  fi
fi
exit "$status"
