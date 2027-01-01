#!/usr/bin/env bash
# Выпуск релиза Slimhub. Запускается на компьютере разработчика, где лежит закрытый ключ; на GitHub его нет.
#   tools/release.sh --init-key   один раз: создать ключ и записать открытую часть в system/update/allowed_signers
#   tools/release.sh              выпустить версию из slimhub/__init__.py (нужны git, gh, ssh-keygen, python3, node)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

KEY="${SLIMHUB_RELEASE_KEY:-$HOME/.ssh/slimhub_release}"
SIGNERS=system/update/allowed_signers
die() { echo "Ошибка: $*" >&2; exit 1; }

if [ "${1:-}" = "--init-key" ]; then
  [ ! -e "$KEY" ] || die "ключ $KEY уже есть"
  mkdir -p "$(dirname "$KEY")"
  echo "Задайте пароль ключа (не оставляйте пустым):"
  ssh-keygen -t ed25519 -f "$KEY" -C slimhub-release
  echo "release@slimhub $(cut -d' ' -f1,2 "$KEY.pub")" >> "$SIGNERS"
  echo "Закоммитьте $SIGNERS и сделайте запасную копию $KEY вне этого компьютера."
  exit 0
fi

[ -f "$KEY" ] || die "нет ключа $KEY: tools/release.sh --init-key"
grep -qF "$(cut -d' ' -f2 "$KEY.pub")" "$SIGNERS" || die "ключ $KEY не записан в $SIGNERS"
[ "$(git branch --show-current)" = "main" ] || die "релиз делается из main"
[ -z "$(git status --porcelain)" ] || die "есть незакоммиченные изменения"
git fetch -q origin main
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || die "main расходится с origin/main"

V="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' slimhub/__init__.py)"
[[ "$V" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "версия в slimhub/__init__.py: $V"
! git ls-remote --exit-code --tags origin "v$V" >/dev/null || die "v$V уже выпущена: поднимите версию"
NOTES="$(awk -v v="$V" '$1=="##"{on=($2==v); next} on' CHANGELOG.md)"
[ -n "${NOTES//[$'\n ']/}" ] || die "в CHANGELOG.md нет раздела «## $V»"
! grep -q "^## $V .*не выпущена" CHANGELOG.md || die "в CHANGELOG.md замените «не выпущена» на дату и закоммитьте"

python3 -m pytest -q tests
for f in slimhub/web/*.js slimhub/web/app/*.js; do node --check "$f"; done
bash -n install.sh uninstall.sh install-vpn.sh system/install-options.sh

mkdir -p dist
A="dist/slimhub-$V.tar.gz"
git archive --format=tar.gz --prefix="slimhub-$V/" -o "$A" HEAD
rm -f "$A.sig"
ssh-keygen -Y sign -f "$KEY" -n slimhub-release "$A"
ssh-keygen -Y verify -f "$SIGNERS" -I release@slimhub -n slimhub-release -s "$A.sig" < "$A"

echo
printf '%s\n' "$NOTES"
read -r -p "Опубликовать v$V для всех? [y/N] " yes
[ "$yes" = "y" ] || die "отменено, на GitHub ничего не отправлено"
git tag -a "v$V" -m "Slimhub $V"
git push origin "v$V"
gh release create "v$V" "$A" "$A.sig" --verify-tag --title "Slimhub $V" --notes "$NOTES"
git push origin "v$V^{commit}:refs/heads/stable"
echo "Готово: v$V опубликована, stable перенесена."
