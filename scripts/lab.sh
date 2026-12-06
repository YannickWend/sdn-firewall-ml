#!/usr/bin/env bash
# =============================================================================
# lab.sh - Lance le controleur Ryu et le reseau Mininet en une seule commande.
#
#   ./scripts/lab.sh                 (ou : make lab)
#   ./scripts/lab.sh --sans-nat      les options sont transmises a topologie.py
#
# Deroulement :
#   1. verifie que tout est installe
#   2. nettoie une eventuelle session Mininet precedente (avant Ryu :
#      "mn -c" tue aussi les ryu-manager en cours)
#   3. demarre Ryu en arriere-plan et attend qu'il ecoute (port 6653)
#   4. construit le reseau et ouvre la CLI Mininet
#   5. a la sortie (exit, Ctrl+D, Ctrl+C ou erreur) : arrete Ryu et nettoie
#
# Mode interne utilise par demo.sh :
#   ./scripts/lab.sh --mininet-seul  attend un Ryu deja lance, puis Mininet
# =============================================================================
set -uo pipefail
# shellcheck source=scripts/commun.sh
source "$(dirname "$0")/commun.sh"

MININET_SEUL=0
if [ "${1:-}" = "--mininet-seul" ]; then
    MININET_SEUL=1
    shift
fi

verifier_prerequis || exit 1

# Demande le mot de passe sudo maintenant, pas au milieu du lancement
sudo -v || exit 1

if [ $MININET_SEUL -eq 1 ]; then
    # (demo.sh a deja nettoye Mininet : surtout pas de "mn -c" ici, il tuerait Ryu)
    etape "Attente du controleur Ryu..."
    attendre_ryu 60 || { erreur "Ryu ne repond pas sur le port $PORT_OPENFLOW"; exit 1; }
    ok "Ryu pret"
else
    # Quoi qu'il arrive, on arrete Ryu et on nettoie en sortant
    nettoyage() {
        echo
        etape "Arret du laboratoire"
        arreter_ryu
        nettoyer_mininet
        ok "Termine"
    }
    trap nettoyage EXIT
    trap 'exit 130' INT TERM
    # Nettoyer AVANT de lancer Ryu : "mn -c" tue aussi les ryu-manager en cours
    nettoyer_mininet
    demarrer_ryu || exit 1
fi

etape "Construction du reseau ($CONFIG)"
echo "    Logs du controleur : tail -f $LOG_RYU"
sudo python3 "$TOPOLOGIE" --config "$CONFIG" "$@"
