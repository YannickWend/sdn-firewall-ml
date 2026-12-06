#!/usr/bin/env python3
"""
test_reseau.py - Tests automatiques de l'infrastructure SDN.

Les tests ne sont pas ecrits a la main : ils sont GENERES a partir de
topology/reseau.json. Ajouter un hote, un VLAN ou un lien dans le JSON
suffit pour qu'il soit teste.

Familles de tests :
  1. Passerelles   : chaque hote joint sa passerelle (ttl 64)
  2. Intra-VLAN    : les hotes d'un meme VLAN se joignent (commutation L2)
  3. Inter-VLAN    : un representant par VLAN joint tous les autres (ttl 63 = route)
  4. Services      : serveur web (HTTP) et DNS declares dans le JSON
  5. Internet      : sortie par nat0
  6. Resilience    : chaque lien redondant est coupe, le temps de bascule est
                     mesure, puis le lien est retabli. Les liens sans redondance
                     (points uniques de defaillance) sont signales.

Prerequis : le controleur Ryu doit tourner (make test s'en charge).

Utilisation :
    sudo python3 tests/test_reseau.py
    sudo python3 tests/test_reseau.py --sans-internet --sans-resilience
"""

import argparse
import datetime
import itertools
import os
import sys
import time

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RACINE, 'topology'))

import topologie  # noqa: E402

PING_PASSERELLE_TTL = 64
PING_ROUTE_TTL = 63


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------

class Resultats(object):
    def __init__(self):
        self.lignes = []          # (famille, nom, ok, detail)

    def ajouter(self, famille, nom, ok, detail=''):
        self.lignes.append((famille, nom, ok, detail))
        print('  %s %-46s %s' % ('OK   ' if ok else 'ECHEC', nom, detail))

    @property
    def nb_ok(self):
        return sum(1 for l in self.lignes if l[2])


def ping(hote, ip, nombre=3):
    """Retourne (succes, ttl)."""
    sortie = hote.cmd('ping -c %d -W 1 -i 0.3 %s' % (nombre, ip))
    recus = 0
    for ligne in sortie.splitlines():
        if 'received' in ligne:
            recus = int(ligne.split(',')[1].split()[0])
    ttl = None
    if 'ttl=' in sortie:
        ttl = int(sortie.split('ttl=')[-1].split()[0])
    return recus > 0, ttl


def representants(cfg):
    """Premier hote de chaque VLAN : {vlan: nom}."""
    rep = {}
    for nom, h in cfg['hotes'].items():
        rep.setdefault(int(h['vlan']), nom)
    return dict(sorted(rep.items()))


def tous_joignent_leur_passerelle(net, cfg, reps):
    for vid, nom in reps.items():
        ok, _ = ping(net.get(nom), cfg['vlans'][str(vid)]['passerelle'], nombre=1)
        if not ok:
            return False
    return True


def attendre(condition, delai_max, pas=1.0):
    """Attend que condition() soit vraie ; retourne le temps ecoule ou None."""
    debut = time.time()
    while time.time() - debut < delai_max:
        if condition():
            return time.time() - debut
        time.sleep(pas)
    return None


def attendre_stable(condition, delai_max, confirmations=3):
    """Attend que condition() soit vraie plusieurs fois de suite (STP stabilise)."""
    debut = time.time()
    suite = 0
    while time.time() - debut < delai_max:
        suite = suite + 1 if condition() else 0
        if suite >= confirmations:
            return time.time() - debut
        time.sleep(1)
    return None


def duree_convergence_max(cfg):
    stp = cfg.get('stp', {})
    fwd, age = stp.get('fwd_delay', 15), stp.get('max_age', 20)
    return age + 2 * fwd + 30          # marge pour le changement de topologie


def liens_redondants(cfg):
    """Separe les liens entre switches en (redondants, critiques).

    Un lien est redondant si, une fois retire, tous les switches restent
    connectes. Sinon c'est un point unique de defaillance."""
    liens = cfg['liens']
    switches = set(cfg['switches'])

    def connexe(sans):
        voisins = {s: set() for s in switches}
        for i, l in enumerate(liens):
            if i != sans:
                voisins[l['a']].add(l['b'])
                voisins[l['b']].add(l['a'])
        vus, a_voir = set(), [next(iter(switches))]
        while a_voir:
            s = a_voir.pop()
            if s not in vus:
                vus.add(s)
                a_voir.extend(voisins[s] - vus)
        return vus == switches

    redondants, critiques = [], []
    for i, l in enumerate(liens):
        (redondants if connexe(i) else critiques).append(l)
    return redondants, critiques


def nom_lien(l):
    agg = ' [%s]' % l['agregation'] if l.get('agregation') else ''
    return '%s:%s <-> %s:%s%s' % (l['a'], l['port_a'], l['b'], l['port_b'], agg)


# ---------------------------------------------------------------------------
# Familles de tests
# ---------------------------------------------------------------------------

def tester_passerelles(net, cfg, res):
    print('\n[1] Passerelles')
    for nom, h in cfg['hotes'].items():
        gw = cfg['vlans'][str(h['vlan'])]['passerelle']
        ok, ttl = ping(net.get(nom), gw)
        res.ajouter('Passerelles', '%s -> %s' % (nom, gw),
                    ok and ttl == PING_PASSERELLE_TTL, 'ttl=%s' % ttl)


def tester_intra_vlan(net, cfg, res):
    print('\n[2] Intra-VLAN (commutation L2)')
    par_vlan = {}
    for nom, h in cfg['hotes'].items():
        par_vlan.setdefault(int(h['vlan']), []).append(nom)
    for vid, noms in sorted(par_vlan.items()):
        for a, b in zip(noms, noms[1:]):
            ok, ttl = ping(net.get(a), cfg['hotes'][b]['ip'])
            res.ajouter('Intra-VLAN', 'VLAN %s : %s -> %s' % (vid, a, b),
                        ok and ttl == 64, 'ttl=%s' % ttl)


def tester_inter_vlan(net, cfg, res, reps):
    print('\n[3] Inter-VLAN (routage par S-Coeur)')
    for (va, a), (vb, b) in itertools.permutations(reps.items(), 2):
        ok, ttl = ping(net.get(a), cfg['hotes'][b]['ip'], nombre=2)
        res.ajouter('Inter-VLAN', 'VLAN %s -> %s : %s -> %s' % (va, vb, a, b),
                    ok and ttl == PING_ROUTE_TTL, 'ttl=%s' % ttl)


def tester_services(net, cfg, res, reps, internet):
    print('\n[4] Services')
    for nom, h in cfg['hotes'].items():
        service = h.get('service')
        if not service:
            continue
        # client : representant d'un autre VLAN
        client = next(n for v, n in reps.items() if v != int(h['vlan']))
        c = net.get(client)
        if service == 'web':
            code = c.cmd('curl --noproxy "*" -s -m 5 -o /dev/null -w "%%{http_code}" http://%s/'
                         % h['ip']).strip()
            res.ajouter('Services', 'HTTP %s (%s) depuis %s' % (nom, h['ip'], client),
                        code == '200', 'code=%s' % code)
        elif service == 'dns':
            if not internet:
                continue
            if not c.cmd('which dig').strip():
                res.ajouter('Services', 'DNS %s' % nom, False, 'dig absent (dnsutils)')
                continue
            rep = c.cmd('dig +short +time=3 +tries=1 @%s google.com' % h['ip']).strip()
            ok = any(l.count('.') == 3 for l in rep.splitlines())
            res.ajouter('Services', 'DNS %s (%s) depuis %s' % (nom, h['ip'], client),
                        ok, rep.splitlines()[0] if ok else 'pas de reponse')


def tester_internet(net, cfg, res, reps):
    print('\n[5] Internet (via nat0)')
    if not cfg.get('nat', {}).get('active'):
        print('  (NAT desactive dans la configuration)')
        return
    for vid, nom in reps.items():
        ok, ttl = ping(net.get(nom), '8.8.8.8', nombre=2)
        res.ajouter('Internet', 'VLAN %s : %s -> 8.8.8.8' % (vid, nom), ok, 'ttl=%s' % ttl)


def tester_resilience(net, cfg, res, reps):
    print('\n[6] Resilience (coupure des liens redondants)')
    redondants, critiques = liens_redondants(cfg)
    for l in critiques:
        print('  ATTENTION : %s est un point unique de defaillance' % nom_lien(l))
    delai = duree_convergence_max(cfg)
    stp = cfg.get('stp', {})
    for l in redondants:
        changer_etat_lien(net, l, 'down')
        time.sleep(1)
        duree = attendre(lambda: tous_joignent_leur_passerelle(net, cfg, reps), delai)
        ok = duree is not None
        res.ajouter('Resilience', 'Coupure %s' % nom_lien(l), ok,
                    'bascule en %.0f s' % duree if ok else 'pas de reprise en %d s' % delai)
        # retablissement : STP peut recalculer, on attend un etat stable
        changer_etat_lien(net, l, 'up')
        time.sleep(2 * stp.get('hello_time', 2) + 1)
        attendre_stable(lambda: tous_joignent_leur_passerelle(net, cfg, reps), delai)


def changer_etat_lien(net, l, etat):
    """Coupe ou retablit un lien. On agit directement sur les interfaces des
    deux switches : configLinkStatus de Mininet ne sait pas choisir entre
    deux liens paralleles (cas de po1)."""
    for sw, port in ((l['a'], l['port_a']), (l['b'], l['port_b'])):
        net.get(sw).cmd('ip link set dev %s-eth%d %s' % (sw, port, etat))


# ---------------------------------------------------------------------------
# Rapport
# ---------------------------------------------------------------------------

def ecrire_rapport(res, chemin, convergence, cfg, options):
    total = len(res.lignes)
    lignes = ['# Rapport de tests automatiques',
              '',
              '- Date : %s' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
              '- Configuration : `%s`' % options.config,
              '- Convergence STP initiale : %s' % ('%.0f s' % convergence if convergence else 'echec'),
              '- Temporisations STP : %s' % cfg.get('stp', 'standard'),
              '- **Resultat : %d / %d tests reussis**' % (res.nb_ok, total),
              '',
              '| Famille | Test | Resultat | Detail |',
              '|---|---|:---:|---|']
    for famille, nom, ok, detail in res.lignes:
        lignes.append('| %s | %s | %s | %s |' % (famille, nom, '✅' if ok else '❌', detail))
    redondants, critiques = liens_redondants(cfg)
    if critiques:
        lignes += ['', '## Points uniques de defaillance', '']
        lignes += ['- `%s`' % nom_lien(l) for l in critiques]
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lignes) + '\n')


# ---------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description='Tests automatiques du reseau SDN')
    p.add_argument('--config', default=os.environ.get('RESEAU_CONFIG',
                   os.path.join(RACINE, 'topology', 'reseau.json')))
    p.add_argument('--sans-internet', action='store_true',
                   help='ne pas tester Internet ni le DNS externe')
    p.add_argument('--sans-resilience', action='store_true',
                   help='ne pas couper les liens')
    p.add_argument('--rapport', default=None, help='chemin du rapport Markdown')
    options = p.parse_args()

    if os.geteuid() != 0:
        sys.exit('A lancer avec sudo (Mininet a besoin des droits root).')

    cfg = topologie.charger_config(options.config)
    erreurs = topologie.verifier_config(cfg)
    if erreurs:
        sys.exit('Configuration invalide :\n  - ' + '\n  - '.join(erreurs))

    from mininet.log import setLogLevel
    setLogLevel('warning')
    internet = not options.sans_internet
    reps = representants(cfg)
    res = Resultats()

    print('Construction du reseau (%d switches, %d hotes)...'
          % (len(cfg['switches']), len(cfg['hotes'])))
    net = topologie.construire_reseau(cfg, avec_nat=internet)
    convergence = None
    try:
        topologie.demarrer_services(net, cfg)
        delai = duree_convergence_max(cfg)
        print('Attente de la convergence STP (max %d s)...' % delai)
        convergence = attendre_stable(lambda: tous_joignent_leur_passerelle(net, cfg, reps),
                                      delai)
        if convergence is None:
            print('Le reseau n\'a pas converge : Ryu est-il lance ? (make test le fait)')
        else:
            print('Reseau operationnel apres %.0f s' % convergence)

        tester_passerelles(net, cfg, res)
        tester_intra_vlan(net, cfg, res)
        tester_inter_vlan(net, cfg, res, reps)
        tester_services(net, cfg, res, reps, internet)
        if internet:
            tester_internet(net, cfg, res, reps)
        if not options.sans_resilience:
            tester_resilience(net, cfg, res, reps)
    finally:
        topologie.arreter_services(net, cfg)
        net.stop()

    chemin = options.rapport or os.path.join(
        RACINE, 'tests', 'rapports',
        'rapport_%s.md' % datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    ecrire_rapport(res, chemin, convergence, cfg, options)
    print('\n=== %d / %d tests reussis ===' % (res.nb_ok, len(res.lignes)))
    print('Rapport : %s' % chemin)
    sys.exit(0 if res.nb_ok == len(res.lignes) else 1)


if __name__ == '__main__':
    main()
