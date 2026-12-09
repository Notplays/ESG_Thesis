#!/bin/sh
# Renovação do certificado (ADR 436): tenta de 12 em 12 h; o certbot só renova
# a menos de 30 dias do fim. O edge recarrega também de 12 em 12 h.
trap exit TERM
while :; do
    certbot renew --webroot -w /var/www/certbot --quiet
    sleep 12h &
    wait $!
done
