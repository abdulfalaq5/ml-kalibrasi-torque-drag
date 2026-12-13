#!/usr/bin/env bash
# Muat image hasil image_ekspor.sh di server kecil, tanpa build (jalankan dari folder proyek).
# Aman untuk data: skrip ini TIDAK menghentikan/mengganti container, TIDAK menyentuh volume
# (pgdata, uploads, models), dan mencadangkan database lebih dulu bila server sudah berisi data.
# Versi baru baru dipakai setelah Anda menjalankan perintah yang ditampilkan di akhir.
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE=${COMPOSE:-docker compose}
IN=image-docker
RILIS=tdml-app:rilis

[ -f .env ] || { echo "File .env tidak ada di $(pwd)"; exit 1; }
for f in app.tar.gz pendukung.tar.gz INFO.txt SHA256SUMS; do
  [ -f "$IN/$f" ] || { echo "File $IN/$f tidak ada. Jalankan make image-ekspor di mesin build dulu."; exit 1; }
done
project=$($COMPOSE config | sed -n 's/^name: //p')
app_image="$project-app"

echo "== 1. Cek checksum dan arsitektur"
(cd "$IN" && sha256sum -c SHA256SUMS)
cat "$IN/INFO.txt"
arsip=$(sed -n 's/^Arsitektur: //p' "$IN/INFO.txt")
server=$(docker version --format '{{.Server.Arch}}')
[ "$arsip" = "$server" ] || { echo "Image untuk $arsip, server ini $server. Dibatalkan."; exit 1; }

echo "== 2. Cadangkan database (bila ada)"
mkdir -p data/inbox data/processed data/rejected backups
ada_data=0
if docker volume inspect "${project}_pgdata" >/dev/null 2>&1; then
  ada_data=1
  if [ -z "$($COMPOSE ps -q --status running db)" ]; then
    echo "Volume database sudah ada tetapi db tidak berjalan, jadi tidak bisa dicadangkan."
    echo "Nyalakan db dulu: $COMPOSE up -d --wait db   lalu ulangi."
    exit 1
  fi
  cadangan="backups/sebelum-image-$(date +%Y%m%d-%H%M%S).sql.gz"
  # tulis ke .tmp dulu: dump yang gagal di tengah tidak boleh tampak seperti cadangan utuh
  $COMPOSE exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' | gzip > "$cadangan.tmp"
  mv "$cadangan.tmp" "$cadangan"
  echo "Cadangan: $cadangan ($(du -h "$cadangan" | cut -f1))"
else
  echo "Belum ada database di server ini."
fi

echo "== 3. Muat image"
if docker image inspect "$app_image" >/dev/null 2>&1; then
  docker tag "$app_image" "$app_image:sebelumnya"
fi
gunzip -c "$IN/app.tar.gz" | docker load
docker tag "$RILIS" "$app_image"
# image postgres/backup yang sudah ada tidak ditimpa, supaya container db tidak ikut diganti
for i in $($COMPOSE config --images | grep -vx "$app_image" | sort -u); do
  if ! docker image inspect "$i" >/dev/null 2>&1; then
    gunzip -c "$IN/pendukung.tar.gz" | docker load
    break
  fi
done

echo
echo "Selesai. Belum ada container yang diubah. Langkah berikutnya:"
if [ "$ada_data" = "0" ] && [ -f migrasi/db.dump ]; then
  echo "  make migrasi-impor                  (isi data dari server lama, tanpa build)"
else
  echo "  $COMPOSE up -d --no-build     (JANGAN make up: itu build ulang)"
fi
