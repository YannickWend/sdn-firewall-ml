#!/usr/bin/env bash
# =============================================================================
# demo.sh - Lance le laboratoire en ecran partage (tmux), pour les demonstrations.
#
#   ./scripts/demo.sh            (ou : make demo)
#
#   +----------------------------+--------------------------------+
#   |  Controleur Ryu            |  CLI Mininet                   |
#   |  (STP, routes, ARP...)     |  mininet> emp1 ping srv1       |
#   +----------------------------+--------------------------------+
#
# On voit en direct la reaction du controleur aux commandes tapees.
# Quitter Mininet (exit) ferme tout : Ryu est arrete et Mininet nettoye.
#
# Raccourcis tmux : Ctrl+b puis fleche = changer de panneau ;
#                   la souris fonctionne aussi (clic, defilement).
# =============================================================================
set -uo pipefail
# shellcheck source=scripts/commun.sh
source "$(dirname "$0")/commun.sh"

SESSION="sdn-demo"

command -v tmux >/dev/null || { erreur "tmux n'est pas installe : sudo apt install tmux (ou make install)"; exit 1; }
verifier_prerequis || exit 1

tmux kill-session -t "$SESSION" 2>/dev/null || true
arreter_ryu
sudo -v || exit 1
nettoyer_mininet          # avant Ryu : "mn -c" tue aussi les ryu-manager
if ryu_ecoute; then
    erreur "Le port $PORT_OPENFLOW est deja utilise : lancer d'abord make nettoyer"
    exit 1
fi

mkdir -p "$(dirname "$LOG_RYU")"

# Panneau de gauche : Ryu au premier plan (logs a l'ecran et dans le fichier)
CMD_RYU="cd '$RACINE' && export RESEAU_CONFIG='$CONFIG' && \
'$RYU' ${APPS[*]} 2>&1 | tee '$LOG_RYU'"

# Panneau de droite : Mininet ; a sa sortie, la session entiere est fermee
CMD_MININET="'$RACINE/scripts/lab.sh' --mininet-seul $*; \
sudo mn -c > /dev/null 2>&1; tmux kill-session -t '$SESSION'"

tmux new-session -d -s "$SESSION" -n labo "bash -c \"$CMD_RYU\""
# -l 60% (et non -p 60, refuse par tmux >= 3.4) ; -P -F recupere l'identifiant du panneau
PANNEAU_MININET=$(tmux split-window -h -t "$SESSION:labo" -l 60% -P -F '#{pane_id}' "bash -c \"$CMD_MININET\"")
tmux set-option -t "$SESSION" mouse on > /dev/null
tmux set-option -t "$SESSION" status-left " SDN " > /dev/null
tmux set-option -t "$SESSION" status-right " gauche: Ryu | droite: Mininet | exit pour quitter " > /dev/null
tmux set-option -t "$SESSION" status-right-length 60 > /dev/null
tmux select-pane -t "$PANNEAU_MININET"

if [ -t 1 ]; then
    tmux attach-session -t "$SESSION"
    ok "Demonstration terminee"
else
    echo "Session tmux '$SESSION' lancee en arriere-plan : tmux attach -t $SESSION"
fi
