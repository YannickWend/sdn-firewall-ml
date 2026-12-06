# SDN & Firewall Dynamique

Réseau SDN (Mininet + Ryu/OpenFlow 1.3) avec pare-feu dynamique piloté
par détection d'anomalies (Machine Learning).


## Architecture

- **Topologie hiérarchique** : cœur (L3) → distribution → accès
- **VLAN** : 20 (Voix), 30 (Invités), 40 (Employés), 50 (Serveurs), 99 (Admin)
- **Pipeline OpenFlow 3 tables** : Sécurité → Mesure → Acheminement
- **Serveur web Apache** sur srv1 (VLAN 50)

## Prérequis

- Kali Linux (ou Ubuntu) avec Mininet 2.3
- Python 3.9
- Open vSwitch

## Installation

```bash
git clone https://github.com/YannickWend/SDN.git
cd SDN
make install        # installe Ryu, eventlet et dépendances
```

## Utilisation

```bash
# Lancer la démo complète (Ryu + Mininet + Apache)
make demo

# Ou séparément :
make controleur     # démarre le contrôleur Ryu
make topologie      # démarre la topologie Mininet

# Générer du trafic réaliste + attaques (dataset)
cd traffic
sudo python3 generer.py
python3 etiqueter.py

# Tests
make test
```

## Structure du dépôt

```
topology/    topologie Mininet
control/     applications Ryu (L2, L3, moniteur, firewall)
traffic/     génération de trafic et étiquetage du dataset
services/    serveur web Apache
scripts/     scripts d'installation et utilitaires
tests/       tests automatisés
Makefile     commandes principales
```
