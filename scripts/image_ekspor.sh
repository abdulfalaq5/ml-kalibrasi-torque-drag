#!/usr/bin/env bash
# Build image di mesin yang kuat, lalu kemas untuk server kecil (mis. 1 CPU / 2 GB) yang gagal build.
# Hasil: folder image-docker/ berisi
#   app.tar.gz        image aplikasi (hanya kode + pustaka; TANPA data, model, atau .env)
#   pendukung.tar.gz  image postgres dan backup; hanya dimuat bila server belum punya
#   INFO.txt          commit, arsitektur, waktu build
#   SHA256SUMS        checksum untuk dicek setelah transfer
# Container yang sedang berjalan di mesin ini tidak dihentikan atau diganti.
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE=${COMPOSE:-docker compose}
OUT=image-docker
# nama netral di dalam arsip, supaya nama folder proyek di server boleh berbeda
RILIS=tdml-app:rilis

[ -f .env ] || { echo "File .env tidak ada di $(pwd)"; exit 1; }
project=$($COMPOSE config | sed -n 's/^name: //p')
app_image="$project-app"
pendukung=$($COMPOSE config --images | grep -vx "$app_image" | sort -u)

echo "== 1. Build image app"
$COMPOSE build app
docker tag "$app_image" "$RILIS"

echo "== 2. Kemas image (beberapa menit)"
mkdir -p "$OUT"
for i in $pendukung; do
  docker image inspect "$i" >/dev/null 2>&1 || docker pull "$i"
done
docker save "$RILIS" | gzip > "$OUT/app.tar.gz"
# shellcheck disable=SC2086
docker save $pendukung | gzip > "$OUT/pendukung.tar.gz"

echo "== 3. Info dan checksum"
{
  echo "Dibuat: $(date '+%Y-%m-%d %H:%M:%S %Z')"
  echo "Commit: $(git rev-parse --short HEAD 2>/dev/null || echo '-')$([ -z "$(git status --porcelain 2>/dev/null)" ] || echo ' + perubahan belum di-commit')"
  echo "Arsitektur: $(docker image inspect "$RILIS" --format '{{.Architecture}}')"
} > "$OUT/INFO.txt"
(cd "$OUT" && sha256sum app.tar.gz pendukung.tar.gz > SHA256SUMS)

cat "$OUT/INFO.txt"
du -h "$OUT"/*.tar.gz
echo
echo "Selesai. Pindahkan kode proyek terbaru dan folder $OUT/ ke server, lalu di sana: make image-impor"
