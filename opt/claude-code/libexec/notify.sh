#!/usr/bin/env -S -- bash

set -Eeu -o pipefail
shopt -s dotglob nullglob extglob globstar

SOCK=~/.local/opt/deepslop/var/claude.notify.sock

if [[ -t 0 ]]; then
  mkdir -p -- "${SOCK%/*}"
  RECUR=1 exec -- socat UNIX-LISTEN:"$SOCK",unlink-early,fork EXEC:"$0"
fi

JSON="$(tee)"
ID="$(jq -e --raw-output '.session_id' <<< "$JSON")"
DISPATCH=(~/.local/libexec/notify/dispatch.sh --id "$ID")

if [[ ${RECUR:-} == 1 ]]; then
  jq . <<< "$JSON" >&2
else
  : "${XDG_CONFIG_HOME:=$HOME/.config}"

  "$XDG_CONFIG_HOME/tmux/libexec/taint-inactive.sh"

  if [[ -n ${TMUX_PANE:-} ]]; then
    STATUS="$(tmux display-message -t "$TMUX_PANE" -p '#{session_active}#{window_active}')"
    if [[ $STATUS == 11 ]]; then
      exec -- "${DISPATCH[@]}" '' ''
    fi
  fi

  if [[ -n ${SSH_CONNECTION:-} ]]; then
    if [[ -S $SOCK ]]; then
      exec -- socat - "UNIX-CONNECT:$SOCK" <<< "$JSON"
    fi
    exit
  fi
fi

TITLE="$(jq -e --raw-output '.title' <<< "$JSON")"
MESSAGE="$(jq -e --raw-output '.message' <<< "$JSON")"
exec -- "${DISPATCH[@]}" "$TITLE" "$MESSAGE"
