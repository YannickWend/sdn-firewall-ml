#!/usr/bin/env bash
set -eu
BASE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"
echo "Telechargement du site..."
git clone --depth 1 https://github.com/startbootstrap/startbootstrap-agency.git "$TMP" >/dev/null 2>&1
rm -rf "$BASE/site"
cp -r "$TMP/dist" "$BASE/site"
cp "$TMP/LICENSE" "$BASE/site/LICENSE"
rm -rf "$TMP"
echo "Site installe dans $BASE/site :"
find "$BASE/site" -type f | wc -l | xargs echo "  fichiers :"
du -sh "$BASE/site" | cut -f1 | xargs echo "  taille  :"
