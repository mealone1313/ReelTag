#!/bin/sh

app_dir="$HOME/.local/opt/reeltag"
log_file="$HOME/reeltag-launch.log"

unset QT_QPA_PLATFORM
cd "$app_dir" || exit 1

python3 "$app_dir/ReelTagQt.py" >>"$log_file" 2>&1
status=$?
if [ "$status" -ne 0 ]; then
  if command -v notify-send >/dev/null 2>&1; then
    notify-send "Reeltag Qt" \
      "Could not start. See $log_file for details." \
      --icon=dialog-error
  fi
fi
exit "$status"
