#!/bin/bash
# Проверка мастера RAID на loop-устройствах: уровни 1, 5, 6, 10 — создание, перестройка после потери дисков, данные.
#
#   sudo bash tests/integration/raid-loop.sh            # все уровни
#   sudo bash tests/integration/raid-loop.sh 5 10       # только указанные
#
# Настоящие диски не нужны и не затрагиваются: «диски» — файлы по 1,5 ГБ (sparse) в /var/tmp/slimhub-rt, подключённые
# через losetup. Настоящие /etc/fstab и /etc/mdadm/mdadm.conf тоже не меняются (используются копии во временной папке),
# initramfs не обновляется. Останавливаются только массивы, собранные из loop-устройств. Нужны: mdadm, e2fsprogs, root.
# Свободного места нужно около 3 ГБ. Код возврата 0 — все проверки прошли.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
H="$HERE/../../slimhub/raidctl.py"
D=/var/tmp/slimhub-rt; MP=/mnt/slimhub-rt
LEVELS=("$@"); [ ${#LEVELS[@]} -eq 0 ] && LEVELS=(1 5 6 10)
declare -A NEED=([1]=2 [5]=3 [6]=4 [10]=4)          # дисков в массиве
declare -A LOSE=([1]=1 [5]=1 [6]=2 [10]=1)          # сколько дисков «ломаем» (больше нельзя потерять без потери данных)
export SLIMHUB_RAID_ALLOW_LOOP=1 SLIMHUB_RAID_MIN_BYTES=1000000000 SLIMHUB_RAID_FSTAB=$D/fstab SLIMHUB_RAID_MDADM_CONF=$D/mdadm.conf
export SLIMHUB_RAID_DOCKER_DROPIN=$D/docker.conf SLIMHUB_RAID_STATE=$D/state SLIMHUB_RAID_LIB=$D/lib SLIMHUB_RAID_SKIP_INITRAMFS=1
FAIL=0; PASS=0
ok()  { PASS=$((PASS+1)); echo "  ✓ $*"; }
bad() { FAIL=$((FAIL+1)); echo "  ✗ $*"; }
check() { local what=$1; shift; if "$@" >/dev/null 2>&1; then ok "$what"; else bad "$what"; [ -s $D/out.json ] && sed 's/^/      вывод помощника: /' $D/out.json | head -3; fi; }

[ "$(id -u)" -eq 0 ] || { echo "нужен root: sudo bash $0"; exit 2; }
command -v mdadm >/dev/null || { echo "нет mdadm"; exit 2; }

mds_of_loops() { for m in $(grep -o '^md[0-9]*' /proc/mdstat); do mdadm --detail /dev/$m 2>/dev/null | grep -q '/dev/loop' && echo $m; done; }
reset() {                                                # убрать всё, что создал тест
  umount $MP 2>/dev/null
  for m in $(mds_of_loops); do mdadm --stop /dev/$m >/dev/null 2>&1; done
  for f in $D/d*.img; do [ -e "$f" ] && for l in $(losetup -j "$f" -O NAME -n); do losetup -d "$l"; done; done
  rm -rf $D $MP
}
trap 'echo "[очистка]"; reset' EXIT
j() { python3 -I $H job | python3 -c "import sys,json;j=json.load(sys.stdin)['job'];print(j['state'] if j else 'none')"; }
jf() { python3 -I $H job | python3 -c "import sys,json;j=json.load(sys.stdin)['job'];print(j.get('$1'))"; }
wait_job() { local s; for i in $(seq 1 180); do s=$(j); [ "$s" != running ] && break; sleep 1; done; echo "$s"; }
wait_sync() { for i in $(seq 1 240); do grep -Eq 'resync|recovery|reshape' /proc/mdstat || return 0; sleep 1; done; return 1; }
md_state() { python3 -I $H scan | python3 -c "import sys,json;d=json.load(sys.stdin);a=[x for x in d['arrays'] if x['name']=='$1'][0];print(a['degraded'],a['active'],a['raid_disks'],a['level'])"; }

for L in "${LEVELS[@]}"; do
  N=${NEED[$L]:-0}; K=${LOSE[$L]:-0}
  [ "$N" -gt 0 ] || { echo "неизвестный уровень $L"; continue; }
  echo "================ RAID $L: $N дисков, теряем $K ================"
  reset; mkdir -p $D $MP/data; echo "данные-$L" > $MP/data/x.txt; echo 'UUID=root / ext4 defaults 0 1' > $D/fstab
  LO=(); for i in $(seq 1 $((N+K))); do truncate -s 1500M $D/d$i.img; LO+=($(basename "$(losetup -f --show $D/d$i.img)")); done
  MEMBERS=("${LO[@]:0:$N}"); SPARES=("${LO[@]:$N}")
  names=$(IFS=,; echo "${MEMBERS[*]}")

  python3 -I $H create --level $L --disks $names --mount $MP --owner-uid 1000 --no-docker-restart >$D/out.json
  check "помощник принял задачу" grep -q '"started": true' $D/out.json
  [ "$(wait_job)" = done ] && ok "создание завершено" || { bad "создание не завершилось: $(jf error)"; continue; }
  MD=$(jf result | python3 -c "import sys,ast;print(ast.literal_eval(sys.stdin.read())['array'])")
  CAP=$(jf result | python3 -c "import sys,ast;print(ast.literal_eval(sys.stdin.read())['capacity'])")
  read DEG ACT TOT LVL <<< "$(md_state $MD)"
  check "уровень массива: raid$L (ядро: $LVL)" test "$LVL" = "raid$L"
  check "дисков в массиве: $TOT" test "$TOT" = "$N"
  SIZE=$(blockdev --getsize64 /dev/$MD)
  check "объём $SIZE близок к расчётному $CAP (±8 %)" python3 -c "import sys;a,b=$SIZE,$CAP;sys.exit(0 if abs(a-b)<=0.08*b else 1)"
  check "массив подключён в $MP" findmnt -n $MP
  check "файл перенесён на массив" test "$(cat $MP/data/x.txt)" = "данные-$L"
  check "владелец 1000:1000" test "$(stat -c %u:%g $MP/data/x.txt)" = "1000:1000"
  check "lost+found принадлежит root" test "$(stat -c %u $MP/lost+found)" = "0"
  check "запись в fstab" grep -q " $MP ext4 defaults,nofail,x-systemd.device-timeout=120s 0 2" $D/fstab
  check "запись в mdadm.conf" grep -q "/dev/$MD" $D/mdadm.conf
  echo "  ждём первоначальную синхронизацию…"; wait_sync && ok "синхронизация закончилась" || bad "синхронизация не закончилась"

  echo "  --- теряем дисков: $K"
  for i in $(seq 0 $((K-1))); do
    mdadm /dev/$MD --fail /dev/${MEMBERS[$i]} >/dev/null 2>&1; sleep 2; mdadm /dev/$MD --remove /dev/${MEMBERS[$i]} >/dev/null 2>&1
  done
  read DEG ACT TOT LVL <<< "$(md_state $MD)"
  check "массив деградировал: $ACT из $TOT" test "$DEG" = "True"
  check "данные читаются при потере $K дисков" test "$(cat $MP/data/x.txt)" = "данные-$L"
  check "новый файл пишется в деградированный массив" bash -c "echo новое > $MP/data/y.txt && test \"\$(cat $MP/data/y.txt)\" = новое"
  : > $D/out.json
  check "мастер предлагает замену" bash -c "python3 -I $H scan | python3 -c \"import sys,json;d=json.load(sys.stdin);sys.exit(0 if any(r['array']=='$MD' for r in d['replace']) else 1)\""

  for sp in "${SPARES[@]}"; do
    echo "  --- добавляем $sp"
    python3 -I $H add --array $MD --disk $sp >$D/out.json
    check "добавление $sp принято" grep -q '"started": true' $D/out.json
    [ "$(wait_job)" = done ] && ok "добавление $sp завершено" || bad "добавление $sp: $(jf error)"
    wait_sync || bad "перестройка не закончилась"
  done
  read DEG ACT TOT LVL <<< "$(md_state $MD)"
  check "массив исправен: $ACT из $TOT" test "$DEG" = "False"
  check "данные целы после перестройки" test "$(cat $MP/data/x.txt)" = "данные-$L" -a "$(cat $MP/data/y.txt)" = "новое"
  check "файловая система без ошибок (fsck -n)" bash -c "umount $MP && e2fsck -fn /dev/$MD"
  mount -T $D/fstab $MP 2>/dev/null
  echo "  --- исправный массив не принимает диск"
  python3 -I $H add --array $MD --disk ${SPARES[0]:-${MEMBERS[0]}} | grep -q '"error"' && ok "добавление в исправный массив отклонено" || bad "добавление в исправный массив не отклонено"
done
echo
echo "ИТОГО: прошло $PASS, не прошло $FAIL"
[ "$FAIL" -eq 0 ]
