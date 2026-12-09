#!/usr/bin/env bash
# Emissão do certificado (ADR 436), para $DOMAIN e app.$DOMAIN (ADR 437);
# --expand acrescenta nomes a um certificado que já exista. Precisa de DOMAIN e LETSENCRYPT_EMAIL
# no .env, dos registos A (@ e app) a apontar para a VPS e das portas 80/443 abertas.
#   deploy/tls.sh            emite o certificado real
#   deploy/tls.sh --staging  ensaio (--dry-run, servidor de testes): não guarda nada, por isso
#                            não deixa um certificado de teste a bloquear o real
set -euo pipefail
cd "$(dirname "$0")/.."
DOMAIN=$(grep -E '^DOMAIN=' .env | cut -d= -f2-)
EMAIL=$(grep -E '^LETSENCRYPT_EMAIL=' .env | cut -d= -f2-)
: "${DOMAIN:?DOMAIN em falta no .env}"
: "${EMAIL:?LETSENCRYPT_EMAIL em falta no .env}"
extra=()
if [[ "${1:-}" == "--staging" ]]; then extra=(--dry-run); fi

export COMPOSE_PROFILES=edge
docker compose up -d edge
docker compose run --rm --entrypoint certbot certbot certonly --webroot \
  -w /var/www/certbot -d "$DOMAIN" -d "app.$DOMAIN" --expand --email "$EMAIL" \
  --agree-tos --no-eff-email --non-interactive "${extra[@]}"
if [[ ${#extra[@]} -gt 0 ]]; then echo "Ensaio passou; corre deploy/tls.sh para o real."; exit 0; fi
docker compose restart edge
docker compose up -d certbot
echo "Pronto: https://$DOMAIN/health/ready"
