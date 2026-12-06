# Makefile - Menu du projet "Firewall SDN dynamique"
#
# Le Makefile ne contient pas de logique : chaque commande appelle un script
# de scripts/, que l'on peut aussi lancer directement.
#
#   make            affiche ce menu
# =============================================================================

.DEFAULT_GOAL := aide
.PHONY: aide install verifier lab demo test test-rapide logs nettoyer

aide: ## Affiche ce menu
	@echo "Firewall SDN dynamique - commandes disponibles :"
	@echo
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-12s %s\n", $$1, $$2}'
	@echo

install: ## Installe tout (paquets, Open vSwitch, uv, Ryu) - une seule fois
	@./scripts/install.sh

verifier: ## Verifie la configuration et le code, sans rien lancer
	@python3 topology/topologie.py --config topology/reseau.json --verifier > /dev/null && echo " OK reseau.json valide"
	@RESEAU_CONFIG=topology/reseau.json python3 control/config_reseau.py > /dev/null && echo " OK config_reseau.py : tests reussis"
	@python3 -m py_compile control/*.py topology/*.py tests/*.py && echo " OK syntaxe Python"
	@for f in scripts/*.sh; do bash -n "$$f" || exit 1; done && echo " OK syntaxe des scripts"

lab: ## Lance Ryu + Mininet et ouvre la CLI (tout s'arrete a la sortie)
	@./scripts/lab.sh

demo: ## Ecran partage : logs Ryu a gauche, CLI Mininet a droite
	@./scripts/demo.sh

test: ## Tests automatiques complets (avec coupures de liens) + rapport
	@./scripts/test.sh

test-rapide: ## Tests sans coupure de liens ni Internet (~1 min)
	@./scripts/test.sh --sans-resilience --sans-internet

logs: ## Affiche les logs du controleur en direct
	@tail -f logs/ryu.log

nettoyer: ## Arrete Ryu et nettoie Mininet (en cas de probleme)
	@-tmux kill-session -t sdn-demo 2>/dev/null; true
	@-pkill -f "ryu-manager.*control/L2.py" 2>/dev/null; rm -f /tmp/ryu-sdn.pid; true
	@sudo mn -c > /dev/null 2>&1 && echo " OK Ryu arrete et Mininet nettoye"
