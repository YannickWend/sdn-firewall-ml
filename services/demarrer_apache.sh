#!/usr/bin/env bash
set -eu
IP="$1"; RACINE="$(cd "$2" && pwd)"
BASE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p /tmp/mp2_apache
sed -e "s|{IP}|$IP|g" -e "s|{RACINE}|$RACINE|g" "$BASE/apache_srv.conf" > /tmp/mp2_apache/apache.conf
# nettoyer une instance precedente (PID reste apres un arret brutal)
apache2 -d /tmp/mp2_apache -f /tmp/mp2_apache/apache.conf -k stop 2>/dev/null || true
rm -f /tmp/mp2_apache/apache.pid
sleep 0.5
apache2 -d /tmp/mp2_apache -f /tmp/mp2_apache/apache.conf -k start
echo "Apache demarre sur $IP:80 (racine : $RACINE)"
