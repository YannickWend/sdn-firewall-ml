#!/usr/bin/env bash
# =============================================================================
# install.sh - Installe tout l'environnement du projet sur une VM Debian/Kali.
#
#   ./scripts/install.sh        (ou : make install)
#
# Le script est idempotent : on peut le relancer sans risque, chaque etape
# verifie d'abord si elle est deja faite.
#
# Etapes :
#   1. Paquets systeme (Mininet, Open vSwitch, outils de test)
#   2. Service Open vSwitch
#   3. Module noyau 8021q (VLAN), charge au demarrage
#   4. uv (gestionnaire d'environnements Python)
#   5. Environnement Python 3.9 + Ryu (avec le correctif setuptools)
#   6. Verification finale
# =============================================================================
set -euo pipefail
# shellcheck source=scripts/commun.sh
source "$(dirname "$0")/commun.sh"

PAQUETS=(
    mininet openvswitch-switch      # emulation reseau
    dnsmasq-base                    # serveur DNS de srv2
    dnsutils curl iperf3            # tests : dig, HTTP, debit
    tmux                            # ecran partage de make demo
    ethtool iproute2                # outils reseau
)

if [ "$(id -u)" -eq 0 ]; then
    erreur "Ne pas lancer ce script avec sudo : il demandera le mot de passe quand il le faut."
    exit 1
fi
command -v apt-get >/dev/null || { erreur "Ce script est prevu pour Debian/Kali/Ubuntu (apt)."; exit 1; }

# --- 1. Paquets systeme ------------------------------------------------------
etape "1/6 Paquets systeme"
manquants=()
for p in "${PAQUETS[@]}"; do
    dpkg -s "$p" >/dev/null 2>&1 || manquants+=("$p")
done
if [ ${#manquants[@]} -eq 0 ]; then
    ok "Deja installes"
else
    echo "    A installer : ${manquants[*]}"
    sudo apt-get update -qq
    sudo apt-get install -y -qq "${manquants[@]}"
    ok "Paquets installes"
fi

# --- 2. Service Open vSwitch -------------------------------------------------
etape "2/6 Service Open vSwitch"
if sudo ovs-vsctl show >/dev/null 2>&1; then
    ok "Open vSwitch fonctionne"
else
    if pidof systemd >/dev/null 2>&1; then
        sudo systemctl enable --now openvswitch-switch
    else
        sudo service openvswitch-switch start
    fi
    sudo ovs-vsctl show >/dev/null && ok "Open vSwitch demarre"
fi

# --- 3. Module VLAN ----------------------------------------------------------
etape "3/6 Module noyau 8021q (VLAN)"
if lsmod | grep -q '^8021q'; then
    ok "Deja charge"
elif sudo modprobe 8021q 2>/dev/null; then
    ok "Charge"
else
    alerte "Impossible de charger 8021q : les hotes tagues ne fonctionneront pas"
fi
if [ ! -f /etc/modules-load.d/sdn-vlan.conf ]; then
    echo 8021q | sudo tee /etc/modules-load.d/sdn-vlan.conf > /dev/null
    ok "Charge automatiquement au demarrage"
fi

# --- 4. uv -------------------------------------------------------------------
etape "4/6 uv (environnements Python)"
export PATH="$HOME/.local/bin:$PATH"
if command -v uv >/dev/null; then
    ok "uv $(uv --version | cut -d' ' -f2)"
else
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ok "uv installe"
fi

# --- 5. Environnement Python + Ryu --------------------------------------------
etape "5/6 Environnement Python $PYTHON_VERSION et Ryu ($VENV)"
if [ ! -x "$VENV/bin/python" ]; then
    uv venv "$VENV" -p "$PYTHON_VERSION" -q
    ok "Environnement cree"
fi
if ryu_fonctionne; then
    ok "Ryu deja installe et fonctionnel ($("$VENV/bin/python" --version))"
else
    uv pip install --python "$VENV/bin/python" -q pip
    # Correctif : Ryu 4.34 ne se construit pas avec setuptools recent
    "$VENV/bin/python" -m pip install -q "setuptools==67.6.1" wheel pbr
    "$VENV/bin/python" -m pip install -q --no-build-isolation -r "$RACINE/requirements.txt"
    ok "Ryu installe"
fi

# --- 6. Verification ---------------------------------------------------------
etape "6/6 Verification"
if ryu_fonctionne; then
    ok "$("$RYU" --version 2>&1)"
else
    erreur "ryu-manager ne demarre pas :"
    "$RYU" --version 2>&1 | tail -n 3 >&2
    erreur "Supprimer l'environnement ($VENV) puis relancer : make install"
    exit 1
fi
ok "Mininet $(mn --version 2>&1)"
python3 "$TOPOLOGIE" --config "$CONFIG" --verifier > /dev/null && ok "reseau.json valide"
python3 "$RACINE/control/config_reseau.py" > /dev/null && ok "config_reseau.py : tests reussis"

echo
echo "${VERT}Installation terminee.${RAZ} Commandes disponibles : make"
