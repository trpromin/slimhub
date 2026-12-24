#!/usr/bin/env bash
# Проверка помощника сетевых папок (slimhub/sharesctl.py) на настоящей Samba: smbd на порту 10445 с настройкой,
# паролями и папками во временном каталоге; вход клиентом smbclient. Системные /etc/samba и службы не трогаются,
# временные учётные записи удаляются.   sudo bash tests/integration/shares-samba.sh
# Нужны root и пакеты samba, samba-vfs-modules, smbclient.
set -uo pipefail

[ "$(id -u)" -eq 0 ] || { echo "запустите через sudo" >&2; exit 2; }
for c in smbd smbclient smbpasswd testparm smbstatus; do command -v "$c" >/dev/null || { echo "нет программы $c" >&2; exit 2; }; done
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
T="$(mktemp -d /tmp/slimhub-smb.XXXXXX)"
chmod 755 "$T"
U1=shtest-anna U2=shtest-max OWNER_NEW=""
PORT=10445
FAILED=0

cleanup() {
  [ -f "$T/smb/smbd.pid" ] && kill "$(cat "$T/smb/smbd.pid")" 2>/dev/null
  sleep 1
  userdel "$U1" 2>/dev/null; userdel "$U2" 2>/dev/null
  [ -n "$OWNER_NEW" ] && userdel "$OWNER_NEW" 2>/dev/null
  rm -rf "$T"
}
trap cleanup EXIT

OWNER="$(getent passwd 1000 | cut -d: -f1)"
if [ -z "$OWNER" ]; then OWNER=shtest-owner; useradd -u 1000 -M "$OWNER" || exit 2; OWNER_NEW=$OWNER; fi

mkdir -p "$T/media/data/images/immich" "$T/media/data/movies" "$T/disks" "$T/smb"/{private,state,cache,lock,pid,rpc,avahi}
echo photo > "$T/media/data/images/immich/photo.jpg"
echo secret > "$T/outside.txt"
chown -R 1000:1000 "$T/media"

export SLIMHUB_SHARES_MEDIA="$T/media" SLIMHUB_SHARES_ROOTS="$T/disks" SLIMHUB_SHARES_STATE="$T/state" \
       SLIMHUB_SHARES_RUN="$T/run" SLIMHUB_SHARES_SMBCONF="$T/smb/smb.conf" SLIMHUB_SHARES_AVAHI="$T/smb/avahi/x.service" \
       SLIMHUB_SHARES_SYSTEMD="$T/no-systemd"
export SLIMHUB_SHARES_EXTRA="   smb ports = $PORT
   private dir = $T/smb/private
   state directory = $T/smb/state
   cache directory = $T/smb/cache
   lock directory = $T/smb/lock
   pid directory = $T/smb/pid
   ncalrpc dir = $T/smb/rpc"

# refused ОЖИДАЕМОЕ действие json — помощник отказал с этим ответом (код возврата при отказе ненулевой)
refused() { local want=$1; shift; local out; out="$(helper "$@")"; grep -q "$want" <<<"$out"; }
helper() { python3 "$REPO/slimhub/sharesctl.py" "$1" <<<"${2:-{\}}"; }
ok()   { printf '  ok    %s\n' "$1"; }
bad()  { printf '  FAIL  %s\n' "$1"; FAILED=1; }
# smb ПОЛЬЗОВАТЕЛЬ ПАРОЛЬ РАЗДЕЛ КОМАНДА [параметры smbclient…]
smb()  { local u=$1 p=$2 s=$3 c=$4; shift 4; smbclient "//127.0.0.1/$s" -p "$PORT" -s /dev/null -U "$u%$p" -c "$c" "$@" 2>&1; }
yes_() { local t=$1; shift; if out="$(smb "$@")" && ! grep -q NT_STATUS <<<"$out"; then ok "$t"; else bad "$t: $(head -2 <<<"$out")"; fi; }
no_()  { local t=$1; shift; if out="$(smb "$@")" && ! grep -q NT_STATUS <<<"$out"; then bad "$t (а должно быть запрещено)"; else ok "$t"; fi; }
json() { python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$@"; }

P1='maple-orbit-harbor-12' P2='violin copper "meadow" 34'
echo "== первая настройка"
helper setup "{\"user\":\"$U1\",\"pass\":\"$P1\",\"presets\":[{\"id\":\"share\",\"name\":\"Общая папка\"},{\"id\":\"movies\",\"name\":\"Фильмы\"},{\"id\":\"photo\",\"name\":\"Фото и видео (Immich)\"}]}" >/dev/null
for _ in $(seq 50); do [ "$(json "$T/run/job.json" 'd["state"]' 2>/dev/null)" != running ] && break; sleep 0.2; done
[ "$(json "$T/run/job.json" 'd["state"]')" = done ] && ok "настройка завершена" || { bad "настройка: $(cat "$T/run/job.json")"; exit 1; }
testparm -s "$T/smb/smb.conf" >/dev/null 2>&1 && ok "testparm принимает конфигурацию" || bad "testparm"
grep -q "$P1" "$T/state/state.json" "$T/smb/smb.conf" && bad "пароль попал в файлы" || ok "пароля нет в state.json и smb.conf"
smbd -s "$T/smb/smb.conf" -D || { bad "smbd не запустился"; exit 1; }
sleep 3
cat "$T/smb/pid/smbd.pid" > "$T/smb/smbd.pid" 2>/dev/null

echo hello > "$T/hello.txt"
echo "== вход и права"
yes_ "копирование в общую папку"        $U1 "$P1" "Общая папка" "put $T/hello.txt hello.txt"
[ "$(stat -c %u "$T/media/share/hello.txt" 2>/dev/null)" = 1000 ] && ok "файл принадлежит владельцу медиатеки" || bad "владелец файла"
yes_ "фильмы открываются"               $U1 "$P1" "Фильмы" "ls"
yes_ "фото читаются"                    $U1 "$P1" "Фото и видео (Immich)" "get photo.jpg $T/got.jpg"
no_  "фото нельзя изменить"             $U1 "$P1" "Фото и видео (Immich)" "put $T/hello.txt new.jpg"
no_  "фото нельзя удалить"              $U1 "$P1" "Фото и видео (Immich)" "del photo.jpg"
no_  "неверный пароль"                  $U1 "wrong-password" "Общая папка" "ls"
no_  "без пароля"                       "" "" "Общая папка" "ls" -N
no_  "SMB 2 по умолчанию отключён"      $U1 "$P1" "Общая папка" "ls" --option='client max protocol=SMB2_10'
ln -s "$T/outside.txt" "$T/media/share/link.txt"
no_  "ссылка не выводит за пределы папки" $U1 "$P1" "Общая папка" "get link.txt $T/leak.txt"

echo "== корзина"
yes_ "удаление по сети"                 $U1 "$P1" "Общая папка" "del hello.txt"
[ -f "$T/media/share/.recycle/$U1/hello.txt" ] && ok "удалённое лежит в корзине" || bad "корзины нет: $(find "$T/media/share" | head)"
helper clean >/dev/null; [ -f "$T/media/share/.recycle/$U1/hello.txt" ] && ok "свежее из корзины не удаляется" || bad "очистка удалила свежее"
touch -d '40 days ago' "$T/media/share/.recycle/$U1/hello.txt"
helper clean >/dev/null; [ ! -e "$T/media/share/.recycle/$U1/hello.txt" ] && ok "старше 30 дней удаляется" || bad "очистка"

echo "== второй пользователь"
helper user-save "$(python3 -c 'import json,sys;print(json.dumps({"name":sys.argv[1],"pass":sys.argv[2]}))' $U2 "$P2")" | grep -q '"ok": true' && ok "добавлен" || bad "user-save"
no_  "новый пользователь не видит папок" $U2 "$P2" "Фильмы" "ls"
ID=$(json "$T/state/state.json" '[s["id"] for s in d["shares"] if s["name"]=="Фильмы"][0]')
helper share-save "{\"id\":\"$ID\",\"name\":\"Кино\",\"trash\":true,\"access\":{\"$U1\":\"rw\",\"$U2\":\"ro\"}}" | grep -q '"ok": true' && ok "права и новое название" || bad "share-save"
sleep 2
yes_ "просмотр открыт"                  $U2 "$P2" "Кино" "ls"
no_  "изменять нельзя"                  $U2 "$P2" "Кино" "put $T/hello.txt x.txt"
yes_ "первый по-прежнему изменяет"      $U1 "$P1" "Кино" "put $T/hello.txt x.txt"
no_  "старое название пропало"          $U1 "$P1" "Фильмы" "ls"
helper share-save "{\"id\":\"$ID\",\"name\":\"Кино\",\"trash\":true,\"access\":{\"$U1\":\"no\",\"$U2\":\"no\"}}" >/dev/null
sleep 2
no_  "папка без прав закрыта для всех"  $U1 "$P1" "Кино" "ls"

echo "== новая папка на диске"
mkdir -p "$T/disks/usb"; chown 1000:1000 "$T/disks/usb"
NEW=$(helper mkdir "{\"path\":\"$T/disks/usb\",\"name\":\"Архив 2026\"}")
grep -q '"ok": true' <<<"$NEW" && ok "создана" || bad "mkdir: $NEW"
helper share-save "{\"name\":\"Архив\",\"path\":\"$T/disks/usb/Архив 2026\",\"trash\":false,\"access\":{\"$U1\":\"rw\",\"$U2\":\"no\"}}" | grep -q '"ok": true' && ok "открыта" || bad "share-save"
sleep 2
yes_ "запись в неё"                     $U1 "$P1" "Архив" "put $T/hello.txt a.txt"
for bad_path in "$T/media" "$T/media/data" "$T/disks" "/etc" "$T/media/data/../.." ; do
  refused "\"ok\": false" share-save "{\"name\":\"нельзя\",\"path\":\"$bad_path\",\"access\":{}}" && ok "нельзя открыть ${bad_path#$T/}" || bad "открылось: $bad_path"
done

echo "== подключённые"
( smbclient "//127.0.0.1/Архив" -p "$PORT" -s /dev/null -U "$U1%$P1" < <(sleep 6; echo quit) >/dev/null 2>&1 ) &
sleep 2
ST="$(helper status)"
grep -q "\"user\": \"$U1\"" <<<"$ST" && ok "виден подключённый клиент" || bad "status: $ST"
wait

echo "== шифрование и старые устройства"
helper opts '{"smb2":true}' >/dev/null; sleep 2
yes_ "SMB 2 после включения"            $U1 "$P1" "Архив" "ls" --option='client max protocol=SMB2_10'
helper opts '{"smb2":false,"encrypt":true}' >/dev/null; sleep 2
yes_ "с шифрованием"                    $U1 "$P1" "Архив" "ls" --option='client smb encrypt=required'
( smbclient "//127.0.0.1/Архив" -p "$PORT" -s /dev/null -U "$U1%$P1" < <(sleep 6; echo quit) >/dev/null 2>&1 ) &
sleep 2
smbstatus -s "$T/smb/smb.conf" --json 2>/dev/null | python3 -c 'import json,sys; s=json.load(sys.stdin)["sessions"].values(); sys.exit(not (s and all(x["encryption"]["cipher"] for x in s)))' \
  && ok "сеанс зашифрован" || bad "сеанс без шифрования"
wait
no_  "без поддержки SMB 3 не войти"     $U1 "$P1" "Архив" "ls" --option='client max protocol=SMB2_10'
helper opts '{"encrypt":false}' >/dev/null; sleep 2

echo "== удаление пользователя"
helper user-del "{\"name\":\"$U2\"}" | grep -q '"ok": true' && ok "удалён" || bad "user-del"
sleep 2
no_  "удалённый не входит"              $U2 "$P2" "Архив" "ls"
getent passwd "$U2" >/dev/null && bad "учётная запись осталась" || ok "созданная учётная запись убрана"
refused last_user user-del "{\"name\":\"$U1\"}" && ok "последнего удалить нельзя" || bad "last_user"
refused user_taken user-save '{"name":"root","pass":"12345678"}' && ok "root занять нельзя" || bad "root"
refused user_taken user-save '{"name":"daemon","pass":"12345678"}' && ok "служебную запись занять нельзя" || bad "daemon"

[ "$FAILED" -eq 0 ] && echo "Всё прошло." || echo "Есть ошибки."
exit "$FAILED"
