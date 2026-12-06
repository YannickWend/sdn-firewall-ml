#!/usr/bin/env bash
# shellcheck disable=SC2034  # variables utilisees par les scripts qui chargent ce fichier
# =============================================================================
# commun.sh - Variables et fonctions partagees par tous les scripts.
# Ce fichier n'est pas lance directement : les autres scripts le chargent avec
#     source "$(dirname "$0")/commun.sh"
#
# Tout est modifiable par variable d'environnement, par exemple :
#     VENV=~/autre_env ./scripts/lab.sh
# =============================================================================

# Dossier racine du projet (le dossier qui contient scripts/)
RACINE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

VENV="${VENV:-$RACINE/.env}"                          # environnement Python (uv)
# Ryu 4.34 + eventlet 0.30.2 : Python 3.9 (aucune version d'eventlet ne
# fonctionne avec Ryu 4.34 sous Python 3.10 sans modification)
PYTHON_VERSION="${PYTHON_VERSION:-3.9}"
RYU="$VENV/bin/ryu-manager"
CONFIG="${RESEAU_CONFIG:-$RACINE/topology/reseau.json}"
TOPOLOGIE="$RACINE/topology/topologie.py"
APPS=("$RACINE/control/L2.py" "$RACINE/control/L3.py")  # applications Ryu
PORT_OPENFLOW=6653
LOG_RYU="${LOG_RYU:-$RACINE/logs/ryu.log}"   # pas dans /tmp : "mn -c" efface /tmp/*.log
PID_RYU="/tmp/ryu-sdn.pid"

export RESEAU_CONFIG="$CONFIG"    # lu par config_reseau.py (dans Ryu)

# --- Affichage ---------------------------------------------------------------
if [ -t 1 ]; then
    VERT=$'\e[32m'; ROUGE=$'\e[31m'; JAUNE=$'\e[33m'; BLEU=$'\e[34m'; RAZ=$'\e[0m'
else
    VERT=''; ROUGE=''; JAUNE=''; BLEU=''; RAZ=''
fi
etape()  { echo "${BLEU}==>${RAZ} $*"; }
ok()     { echo "${VERT} OK${RAZ} $*"; }
alerte() { echo "${JAUNE} !!${RAZ} $*"; }
erreur() { echo "${ROUGE}ERREUR${RAZ} $*" >&2; }

# --- Verifications -----------------------------------------------------------
verifier_prerequis() {
    local manque=0
    [ -x "$RYU" ]      || { erreur "Ryu introuvable ($RYU). Lancer : make install"; manque=1; }
    [ -f "$CONFIG" ]   || { erreur "Configuration introuvable : $CONFIG"; manque=1; }
    command -v mn >/dev/null || { erreur "Mininet n'est pas installe. Lancer : make install"; manque=1; }
    for app in "${APPS[@]}"; do
        [ -f "$app" ] || { erreur "Application Ryu introuvable : $app"; manque=1; }
    done
    return $manque
}

ryu_fonctionne() {
    [ -x "$RYU" ] && "$RYU" --version > /dev/null 2>&1
}

ryu_ecoute() {
    ss -ltn 2>/dev/null | grep -q ":$PORT_OPENFLOW "
}

# --- Controleur Ryu ----------------------------------------------------------
demarrer_ryu() {
    arreter_ryu
    if ryu_ecoute; then
        erreur "Le port $PORT_OPENFLOW est deja utilise (un autre Ryu tourne ?)."
        erreur "Arreter l'autre controleur ou lancer : make nettoyer"
        return 1
    fi
    mkdir -p "$(dirname "$LOG_RYU")"
    etape "Demarrage de Ryu (logs : $LOG_RYU)"
    # exec : le sous-shell devient ryu-manager, donc $! est bien le PID de Ryu
    ( cd "$RACINE" || exit 1; exec nohup "$RYU" "${APPS[@]}" > "$LOG_RYU" 2>&1 ) &
    echo $! > "$PID_RYU"
    attendre_ryu 30 || { erreur "Ryu n'a pas demarre. Fin du log :"; tail -n 20 "$LOG_RYU" >&2; return 1; }
    ok "Ryu ecoute sur le port $PORT_OPENFLOW"
}

attendre_ryu() {
    local delai="${1:-20}"
    for _ in $(seq 1 "$delai"); do
        ryu_ecoute && return 0
        sleep 1
    done
    return 1
}

arreter_ryu() {
    if [ -f "$PID_RYU" ]; then
        local pid
        pid="$(cat "$PID_RYU")"
        if kill "$pid" 2>/dev/null; then
            # attendre la liberation du port
            for _ in $(seq 1 10); do ryu_ecoute || break; sleep 0.5; done
            ok "Ryu arrete"
        fi
        rm -f "$PID_RYU"
    fi
}

# --- Mininet -----------------------------------------------------------------
# Attention : "mn -c" arrete aussi tous les ryu-manager en cours.
# Toujours l'appeler AVANT demarrer_ryu, jamais apres.
nettoyer_mininet() {
    sudo mn -c > /dev/null 2>&1 || true
}
