#!/usr/bin/env bash
# Экранная клавиатура в настоящем sway без экрана (headless, программная отрисовка).
# Проверяет: появление в поле GTK4, набор пультом, «Назад», печать на физической клавиатуре,
# пароль, поле WebKitGTK (как в лаунчере, imfix.py).
#
#   sudo apt install sway grim gir1.2-gtk-3.0 gir1.2-gtk-4.0 gir1.2-gtklayershell-0.1 gir1.2-webkit-6.0
#   tests/integration/osk-sway.sh
#
# Запускать не внутри работающего sway: поднимает свой экземпляр во временном XDG_RUNTIME_DIR.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="${PYTHON:-/usr/bin/python3}"
H="$REPO/tests/integration/osk_helper.py"
WORK="$(mktemp -d)"
export XDG_RUNTIME_DIR="$WORK/run" HOME="$WORK/home" XDG_CONFIG_HOME="$WORK/home/.config"
export WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 GSK_RENDERER=cairo
mkdir -p "$XDG_RUNTIME_DIR" "$HOME" && chmod 700 "$XDG_RUNTIME_DIR"
unset WAYLAND_DISPLAY SWAYSOCK DISPLAY

PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done; if [ -n "${KEEP:-}" ]; then echo "файлы: $WORK"; else rm -rf "$WORK"; fi; }
trap cleanup EXIT

FAIL=0
ok()   { printf '  \033[32mOK\033[0m   %s\n' "$*"; }
bad()  { printf '  \033[31mFAIL\033[0m %s\n' "$*"; FAIL=1; }
keys() { "$PY" "$H" keys "$@"; sleep 0.4; }
shown() { grim "$WORK/s.png" && "$PY" "$H" visible "$WORK/s.png"; }
expect_shown()  { if shown; then ok "$1"; else bad "$1"; fi; }
expect_hidden() { if shown; then bad "$1"; else ok "$1"; fi; }
expect_text() { local got; got="$(grep '^TEXT' "$2" | tail -1 | cut -c6- || true)"; [ "$got" = "$1" ] && ok "текст «$1»" || bad "текст «$got», ожидался «$1»"; }

printf 'output HEADLESS-1 mode 1920x1080\ndefault_border none\n' > "$WORK/sway.conf"
sway -c "$WORK/sway.conf" > "$WORK/sway.log" 2>&1 & PIDS+=($!)
for _ in $(seq 50); do ls "$XDG_RUNTIME_DIR"/wayland-* >/dev/null 2>&1 && break; sleep 0.2; done
export WAYLAND_DISPLAY="$(basename "$(ls "$XDG_RUNTIME_DIR"/wayland-? | head -1)")"

PYTHONPATH="$REPO" "$PY" -P -m slimhub.osk -v > "$WORK/osk.log" 2>&1 & PIDS+=($!)
sleep 1.5

echo "== поле GTK4"
"$PY" "$H" entry > "$WORK/e.log" 2>/dev/null & E=$!; PIDS+=($E)
sleep 3
expect_shown "появилась при фокусе в поле"
keys enter enter right enter                  # OK → клавиши, «q», вправо, «w»
expect_text "qw" "$WORK/e.log"
keys back
expect_hidden "«Назад» прячет"
keys enter                                     # OK в том же поле — снова видна
expect_shown "OK открывает снова"
keys a                                         # буква с физической клавиатуры
expect_text "qwa" "$WORK/e.log"
expect_hidden "печать на клавиатуре прячет"
keys tab
expect_hidden "в следующем поле не появляется сама"
keys menu
expect_shown "Menu показывает"
keys back
kill "$E"; sleep 0.5

echo "== пароль"
"$PY" "$H" entry password > "$WORK/p.log" 2>/dev/null & E=$!; PIDS+=($E)
sleep 3
keys menu enter
expect_text "q" "$WORK/p.log"
grep -q "purpose=password" "$WORK/osk.log" && ok "тип поля «пароль»" || bad "тип поля «пароль» не получен"
kill "$E"; sleep 0.5

if "$PY" -c 'import gi; gi.require_version("WebKit", "6.0")' 2>/dev/null; then
  echo "== поле WebKitGTK (лаунчер)"
  # отдельный экземпляр клавиатуры: сбросить «недавно печатали на клавиатуре»
  kill "${PIDS[1]}"; sleep 0.5
  PYTHONPATH="$REPO" "$PY" -P -m slimhub.osk -v > "$WORK/osk2.log" 2>&1 & PIDS+=($!)
  sleep 1.5
  "$PY" "$H" webkit > "$WORK/w.log" 2>/dev/null & E=$!; PIDS+=($E)
  sleep 6
  expect_hidden "без поля в фокусе не появляется"
  keys tab
  expect_shown "появилась в поле WebKit"
  keys enter enter
  expect_text "q" "$WORK/w.log"
  kill "$E"; sleep 0.5

  echo "== запертое поле (inputgate.js): клавиатура только после OK"
  "$PY" "$H" gate > "$WORK/g.log" 2>/dev/null & E=$!; PIDS+=($E)
  sleep 6
  keys tab
  expect_hidden "при фокусе не появляется"
  keys enter
  expect_shown "появилась после OK"
  keys enter enter                              # OK → клавиши, ещё OK → «q» в конец значения
  expect_text "abq" "$WORK/g.log"
else
  echo "== WebKitGTK не установлен — проверка поля лаунчера пропущена"
fi

if [ "$FAIL" -ne 0 ]; then
  echo "--- журнал клавиатуры"; tail -30 "$WORK/osk.log"
  exit 1
fi
echo "Все проверки пройдены"
