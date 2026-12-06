#!/usr/bin/env python3
"""
generer.py - Generateur de trafic realiste par hote + attaques (MP2).

Principe : CHAQUE hote lance son propre profil de comportement, selon son role,
et tous tournent EN MEME TEMPS (un thread par hote). Le trafic est donc melange
et realiste, contrairement a une generation "par phases".

  - Clients normaux  : emp1, emp2 (employes), tel1, tel2 (voix), inv1 (invite)
  - Attaquants       : att1 (externe), inv2 (invite malveillant interne)
                       -> trafic normal + attaques periodiques
  - Serveurs         : srv1 (web Apache + iperf + ssh), srv2 (DNS)

Les attaques sont consignees dans un JOURNAL (debut, fin, ip_attaquant, type).
L'etiquetage se fait ensuite PAR SOURCE avec trafic/etiqueter.py : un flux est
"attaque" s'il vient de l'attaquant pendant la fenetre, "normal" sinon. Normal
et attaques peuvent donc tourner en meme temps sans fausser les etiquettes.

La MESURE est faite par control/moniteur.py (cote Ryu, inchange). Ce script ne
mesure rien : il genere seulement le trafic.

Reseau construit AVEC NAT (les invites touchent aussi l'Internet reel).

Usage :
  Terminal 1 : cd control && ryu-manager L2.py L3.py moniteur.py
  Terminal 2 : sudo python3 trafic/generer.py --duree 20        # minutes
               sudo python3 trafic/generer.py --duree 2 --sans-attaques   # test court
"""
import argparse
import importlib.util
import os
import random
import sys
import threading
import time

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVICES = os.path.join(RACINE, "services")
LABEL_FILE = "/tmp/mp2_label"
SSH_KEY = "/tmp/mp2_ssh/id_mp2"
JOURNAL = os.path.expanduser("~/dataset/journal_attaques.csv")
SSH_OPTS = ("-i %s -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null "
            "-o BatchMode=yes -o ConnectTimeout=3 -o LogLevel=ERROR" % SSH_KEY)
EXCLUS = {"test1"}             # hotes qui ne generent pas de trafic


def info(msg):
    print(msg, flush=True)


def maintenant():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# Chargement de la topologie de l'equipe
# ---------------------------------------------------------------------------

def charger_topologie(dossier):
    chemin = os.path.join(dossier, "topologie.py")
    spec = importlib.util.spec_from_file_location("topologie_equipe", chemin)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cfg = mod.charger_config(os.path.join(dossier, "reseau.json"))
    erreurs = mod.verifier_config(cfg)
    if erreurs:
        sys.exit("reseau.json invalide :\n  - " + "\n  - ".join(erreurs))
    return mod, cfg


def attendre_convergence(net, clients, ip_cible, delai=120):
    info("*** Attente de la convergence STP (max %d s)" % delai)
    debut = time.time()
    while time.time() - debut < delai:
        ok = sum(1 for c in clients
                 if "1 received" in c.cmd("ping -c 1 -W 1 %s" % ip_cible))
        if ok == len(clients):
            info("*** Reseau pret apres %d s" % (time.time() - debut))
            return True
        time.sleep(2)
    info("!!! Le reseau n'a pas totalement converge, on continue quand meme")
    return False


def desactiver_offload(net):
    """Sinon les interfaces regroupent les paquets (>1500 o) et faussent les mesures."""
    for node in net.hosts + net.switches:
        noms = set()
        for intf in node.intfList():
            if intf.name != "lo":
                noms.add(intf.name)
                noms.add(intf.name.split(".")[0])
        for n in noms:
            node.cmd("ethtool -K %s tso off gso off gro off tx off >/dev/null 2>&1" % n)


# ---------------------------------------------------------------------------
# Serveurs
# ---------------------------------------------------------------------------

def demarrer_serveurs(net, nom_web, nom_dns, ip_web, ip_dns):
    web, dns = net.get(nom_web), net.get(nom_dns)
    info("*** Serveurs : web=%s (%s, Apache), dns=%s (%s)" % (nom_web, ip_web, nom_dns, ip_dns))
    # Serveur web : Apache + le vrai site (services/site)
    web.cmd("chmod o+x %s %s %s 2>/dev/null"
            % (os.path.dirname(RACINE), RACINE, SERVICES))
    web.cmd("bash %s/demarrer_apache.sh %s %s/site > /tmp/gen-web.log 2>&1"
            % (SERVICES, ip_web, SERVICES))
    # iperf TCP (5001) et UDP (5002)
    web.cmd("iperf -s -D > /dev/null 2>&1")
    web.cmd("iperf -s -u -p 5002 -D > /dev/null 2>&1")
    # SSH avec une cle dediee
    web.cmd("mkdir -p /tmp/mp2_ssh && chmod 700 /tmp/mp2_ssh && "
            "[ -f %s ] || ssh-keygen -q -t ed25519 -N '' -f %s" % (SSH_KEY, SSH_KEY))
    web.cmd("cp %s.pub /tmp/mp2_ssh/authorized_keys && chmod 600 /tmp/mp2_ssh/authorized_keys"
            % SSH_KEY)
    web.cmd("mkdir -p /run/sshd && /usr/sbin/sshd -o PidFile=/tmp/mp2_sshd.pid "
            "-o AuthorizedKeysFile=/tmp/mp2_ssh/authorized_keys "
            "-o PermitRootLogin=prohibit-password -o PasswordAuthentication=no "
            "-o ListenAddress=%s" % ip_web)
    # DNS : dnsmasq, resout mp2.local en local et transmet le reste a 8.8.8.8
    dns.cmd("dnsmasq --conf-file=/dev/null --no-resolv --no-hosts "
            "--address=/mp2.local/%s --server=8.8.8.8 --listen-address=%s "
            "--bind-interfaces --pid-file=/tmp/mp2_dnsmasq.pid" % (ip_web, ip_dns))
    time.sleep(2)


def arreter_serveurs(net, nom_web, nom_dns):
    web, dns = net.get(nom_web), net.get(nom_dns)
    web.cmd("bash %s/arreter_apache.sh 2>/dev/null" % SERVICES)
    web.cmd("pkill -f 'iperf -s'; kill $(cat /tmp/mp2_sshd.pid) 2>/dev/null")
    dns.cmd("kill $(cat /tmp/mp2_dnsmasq.pid) 2>/dev/null")


# ---------------------------------------------------------------------------
# Actions de trafic NORMAL (chaque fonction prend le noeud client)
# ---------------------------------------------------------------------------

class Actions:
    """Regroupe les actions, parametrees par les adresses lues dans reseau.json."""

    # URLs reelles du site Apache (tailles variees)
    URLS = ["", "css/styles.css", "js/scripts.js", "assets/img/header-bg.jpg",
            "assets/img/map-image.png", "assets/img/team/1.jpg",
            "assets/img/portfolio/3.jpg", "assets/img/about/2.jpg"]
    SITES_EXT = ["http://1.1.1.1", "http://example.com", "http://google.com"]
    NOMS_EXT = ["google.com", "cloudflare.com", "wikipedia.org", "github.com"]

    def __init__(self, ip_web, ip_dns, cibles_ping, avec_internet):
        self.ip_web = ip_web
        self.ip_dns = ip_dns
        self.cibles_ping = cibles_ping
        self.avec_internet = avec_internet

    def http(self, c):
        # 80% vers le serveur interne, 20% vers l'exterieur (si NAT)
        if self.avec_internet and random.random() < 0.2:
            url = random.choice(self.SITES_EXT)
        else:
            url = "http://%s/%s" % (self.ip_web, random.choice(self.URLS))
        c.cmd("curl -s -o /dev/null --max-time 8 %s" % url)

    def dns(self, c):
        for _ in range(random.randint(1, 4)):
            if self.avec_internet and random.random() < 0.5:
                nom = random.choice(self.NOMS_EXT)
            else:
                nom = "host%d.mp2.local" % random.randint(1, 9999)
            c.cmd("dig @%s +short +time=2 +tries=1 %s" % (self.ip_dns, nom))

    def icmp(self, c):
        dst = random.choice([t for t in self.cibles_ping if t != c.IP()])
        c.cmd("ping -c %d -i 0.2 -s %d %s"
              % (random.randint(3, 12), random.choice([56, 512, 1000]), dst))

    def ssh(self, c):
        cmds = ["ls -la /etc", "uname -a; uptime", "cat /etc/os-release",
                "ps aux | head -20", "df -h", "cat /tmp/mp2_www/index.html 2>/dev/null"]
        c.cmd("ssh %s root@%s '%s' > /dev/null 2>&1"
              % (SSH_OPTS, self.ip_web, random.choice(cmds)))

    def iperf_tcp(self, c):
        c.cmd("iperf -c %s -t %d > /dev/null 2>&1" % (self.ip_web, random.randint(2, 6)))

    def voip(self, c):
        # Appel VoIP : UDP a faible debit constant (type codec), quelques secondes
        c.cmd("iperf -c %s -u -p 5002 -b 64k -l 160 -t %d > /dev/null 2>&1"
              % (self.ip_web, random.randint(3, 8)))


# Profils : action -> poids (frequence relative), par role
PROFILS = {
    "employe": {"http": 5, "dns": 3, "ssh": 2, "iperf_tcp": 1, "icmp": 1},
    "voix":    {"voip": 6, "dns": 1, "icmp": 1},
    "invite":  {"http": 5, "dns": 3, "icmp": 1},
    "attaquant_ext": {"http": 3, "icmp": 1},          # trafic normal entre deux attaques
    "attaquant_int": {"http": 3, "dns": 2, "icmp": 1},
}


# ---------------------------------------------------------------------------
# Attaques (chaque fonction bloque le temps de l'attaque)
# ---------------------------------------------------------------------------

class Attaques:
    def __init__(self, ip_web, ip_dns):
        self.ip_web = ip_web
        self.ip_dns = ip_dns

    def syn_flood(self, c):
        duree = random.choice([10, 15])
        taux = random.choice(["--flood", "-i u2000", "-i u10000"])  # plein / moyen / lent
        # -k -s : port source fixe -> UN seul flux (sinon 1 flux par paquet)
        c.cmd("timeout %d hping3 -S -p 80 -k -s 50001 %s %s >/dev/null 2>&1" % (duree, taux, self.ip_web))

    def udp_flood(self, c):
        duree = random.choice([10, 15])
        taux = random.choice(["--flood", "-i u5000"])
        c.cmd("timeout %d hping3 --udp -p 53 -k -s 50002 %s %s >/dev/null 2>&1" % (duree, taux, self.ip_dns))

    def icmp_flood(self, c):
        c.cmd("timeout 12 hping3 --icmp --flood %s >/dev/null 2>&1" % self.ip_web)

    def scan(self, c):
        c.cmd("nmap -sS -T4 -p 1-1000 %s >/dev/null 2>&1" % self.ip_web)

    def slowloris(self, c):
        if c.cmd("which slowhttptest").strip():
            c.cmd("timeout 25 slowhttptest -c 400 -H -i 10 -r 50 -u http://%s/ "
                  ">/dev/null 2>&1" % self.ip_web)
        else:
            self.syn_flood(c)     # repli si slowhttptest absent


ATTAQUES_EXT = ["syn_flood", "icmp_flood", "scan", "slowloris"]
ATTAQUES_INT = ["syn_flood", "udp_flood", "scan"]


# ---------------------------------------------------------------------------
# Boucles (un thread par hote)
# ---------------------------------------------------------------------------

def tirer(profil):
    noms = list(profil)
    poids = [profil[n] for n in noms]
    return random.choices(noms, weights=poids, k=1)[0]


def boucle_client(node, role, actions, stop):
    profil = PROFILS[role]
    while not stop.is_set():
        nom = tirer(profil)
        getattr(actions, nom)(node)
        stop.wait(random.uniform(0.2, 2.0))


def boucle_attaquant(node, ip, role, actions, attaques, noms_attaques,
                     stop, journal, verrou, intervalle):
    prochaine = time.time() + random.uniform(intervalle * 0.4, intervalle)
    profil = PROFILS[role]
    while not stop.is_set():
        if time.time() >= prochaine:
            nom = random.choice(noms_attaques)
            debut = maintenant()
            info("*** [%s] ATTAQUE %s depuis %s" % (debut[11:], nom, ip))
            getattr(attaques, nom)(node)
            fin = maintenant()
            with verrou:
                journal.append((debut, fin, ip, nom))
            prochaine = time.time() + random.uniform(intervalle * 0.4, intervalle)
        else:
            getattr(actions, tirer(profil))(node)
            stop.wait(random.uniform(0.3, 1.5))


def ecrire_journal(journal):
    os.makedirs(os.path.dirname(JOURNAL), exist_ok=True)
    with open(JOURNAL, "w") as f:
        f.write("debut,fin,ip_attaquant,type\n")
        for ligne in journal:
            f.write(",".join(ligne) + "\n")
    info("*** Journal des attaques : %s (%d attaques)" % (JOURNAL, len(journal)))


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Generateur de trafic realiste MP2")
    ap.add_argument("--duree", type=int, default=20, help="duree en minutes")
    ap.add_argument("--topo", default=os.path.join(RACINE, "topology"))
    ap.add_argument("--sans-attaques", action="store_true", help="trafic normal seulement")
    ap.add_argument("--sans-internet", action="store_true", help="pas de NAT (interne seulement)")
    ap.add_argument("--intervalle", type=int, default=50,
                    help="secondes moyennes entre deux attaques d'un attaquant")
    args = ap.parse_args()
    if os.geteuid() != 0:
        sys.exit("A lancer avec sudo.")

    mod, cfg = charger_topologie(args.topo)
    hotes = cfg["hotes"]
    avec_internet = not args.sans_internet
    nom_web = next(n for n, h in hotes.items() if h.get("service") == "web")
    nom_dns = next(n for n, h in hotes.items() if h.get("service") == "dns")
    ip_web, ip_dns = hotes[nom_web]["ip"], hotes[nom_dns]["ip"]
    cibles_ping = [h["ip"] for n, h in hotes.items() if n not in EXCLUS]

    # Role de chaque hote d'apres son VLAN
    def role_de(nom, h):
        if nom in ("att1",) or h["vlan"] == 99:
            return "attaquant_ext"
        if nom == "inv2":
            return "attaquant_int"
        return {20: "voix", 30: "invite", 40: "employe"}.get(h["vlan"], "employe")

    from mininet.log import setLogLevel
    setLogLevel("info")
    with open(LABEL_FILE, "w") as f:
        f.write("trafic")          # le moniteur enregistre une valeur ; l'etiquetage se fait ensuite
    net = mod.construire_reseau(cfg, avec_nat=avec_internet)

    actions = Actions(ip_web, ip_dns, cibles_ping, avec_internet)
    attaques = Attaques(ip_web, ip_dns)
    journal, verrou, stop = [], threading.Lock(), threading.Event()
    threads = []
    try:
        clients = [net.get(n) for n, h in hotes.items()
                   if not h.get("service") and n not in EXCLUS]
        attendre_convergence(net, clients, ip_web)
        desactiver_offload(net)
        demarrer_serveurs(net, nom_web, nom_dns, ip_web, ip_dns)

        for nom, h in hotes.items():
            if h.get("service") or nom in EXCLUS:
                continue
            node = net.get(nom)
            role = role_de(nom, h)
            if role in ("attaquant_ext", "attaquant_int") and not args.sans_attaques:
                noms_att = ATTAQUES_EXT if role == "attaquant_ext" else ATTAQUES_INT
                t = threading.Thread(target=boucle_attaquant, args=(
                    node, h["ip"], role, actions, attaques, noms_att,
                    stop, journal, verrou, args.intervalle), daemon=True)
            else:
                t = threading.Thread(target=boucle_client,
                                     args=(node, role, actions, stop), daemon=True)
            t.start()
            threads.append(t)
            info("*** %s (%s) demarre" % (nom, role))

        info("*** Generation en cours pendant %d min (Ctrl+C pour arreter)" % args.duree)
        stop.wait(args.duree * 60)
    except KeyboardInterrupt:
        info("\n*** Interruption")
    finally:
        stop.set()
        time.sleep(3)             # laisser les actions en cours se terminer
        if not args.sans_attaques:
            ecrire_journal(journal)
        arreter_serveurs(net, nom_web, nom_dns)
        net.stop()
        info("*** Termine. Dataset mesure : ~/dataset/flows.csv ; journal : %s" % JOURNAL)


if __name__ == "__main__":
    main()
