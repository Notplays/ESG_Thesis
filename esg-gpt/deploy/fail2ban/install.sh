#!/bin/sh
# Installs the edge scan jail (ADR 448). Run once on the VPS: sudo sh deploy/fail2ban/install.sh
set -eu
here=$(dirname "$0")
install -m 644 "$here/esg-gpt-edge-scan.filter.conf" /etc/fail2ban/filter.d/esg-gpt-edge-scan.conf
install -m 644 "$here/esg-gpt-edge-scan.jail.conf"   /etc/fail2ban/jail.d/esg-gpt-edge-scan.conf
install -m 644 "$here/esg-gpt-edge-scan.logrotate"   /etc/logrotate.d/esg-gpt-edge-scan
install -d -m 755 /var/log/esg-gpt-edge
touch /var/log/esg-gpt-edge/scan.log
fail2ban-client reload
fail2ban-client status esg-gpt-edge-scan
