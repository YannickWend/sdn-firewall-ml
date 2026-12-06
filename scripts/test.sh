#!/usr/bin/env bash
# =============================================================================
# test.sh - Lance Ryu puis les tests automatiques, et arrete tout a la fin.
#
#   ./scripts/test.sh                                   (ou : make test)
#   ./scripts/test.sh --sans-resilience --sans-internet (ou : make test-rapide)
#
# Les options sont transmises a tests/test_reseau.py. Le code de retour est 0
# si tous les tests passent, 1 sinon (utilisable dans un autre script).
# =============================================================================
set -uo pipefail
# shellcheck source=scripts/commun.sh
source "$(dirname "$0")/commun.sh"

verifier_prerequis || exit 1
sudo -v || exit 1

nettoyage() {
    arreter_ryu
    nettoyer_mininet
}
trap nettoyage EXIT
trap 'exit 130' INT TERM

nettoyer_mininet          # avant Ryu : "mn -c" tue aussi les ryu-manager
demarrer_ryu || exit 1
sudo python3 "$RACINE/tests/test_reseau.py" --config "$CONFIG" "$@"
