#!/bin/sh
# Corre no arranque do nginx (docker-entrypoint.d). Liga o 443 só se o
# certificado já existe; e recarrega o nginx de 12 em 12 h para apanhar as
# renovações do certbot.
set -eu
: "${DOMAIN:?DOMAIN is required}"
alvo=/etc/nginx/conf.d/https.conf
if [ -f "/etc/letsencrypt/live/${DOMAIN}/fullchain.pem" ]; then
    envsubst '${DOMAIN}' < /etc/nginx/edge/https.conf.template > "$alvo"
    echo "edge: HTTPS ligado para ${DOMAIN}"
else
    rm -f "$alvo"
    echo "edge: sem certificado para ${DOMAIN}, só HTTP (corre deploy/tls.sh)"
fi
( while sleep 12h; do nginx -s reload; done ) &
