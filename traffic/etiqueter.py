#!/usr/bin/env python3
"""
etiqueter.py - Re-etiquetage du dataset pour la detection d'anomalie (MP2).

Le moniteur (control/moniteur.py) ecrit ~/dataset/flows.csv avec, pour chaque
flux, son IP source et son horodatage. Le generateur (trafic/generer.py) ecrit
~/dataset/journal_attaques.csv : (debut, fin, ip_attaquant, type).

Ce script croise les deux : un flux est "attaque" (avec son type) s'il vient de
l'IP d'un attaquant pendant une fenetre d'attaque ; sinon il est "normal".
L'etiquetage est donc fait PAR SOURCE, ce qui permet au trafic normal et aux
attaques de tourner en meme temps sans se melanger.

Sorties (dans ~/dataset/) :
  - dataset_etiquete.csv : toutes les lignes, avec colonnes 'classe' et 'type'
  - train_normal.csv     : uniquement le trafic normal (pour ENTRAINER
                           le detecteur d'anomalie)
  - test.csv             : normal + attaques (pour EVALUER la detection)

Les features restent celles du moniteur ; on ajoute seulement 'classe'/'type'.

Usage :
  python3 trafic/etiqueter.py
  python3 trafic/etiqueter.py --flows ~/dataset/flows.csv --marge 3
"""
import argparse
import csv
import datetime as dt
import os

DOSSIER = os.path.expanduser("~/dataset")


def lire_horodatage(s):
    return dt.datetime.strptime(s.strip(), "%Y-%m-%d %H:%M:%S")


def charger_journal(chemin):
    fenetres = []
    if not os.path.exists(chemin):
        print("!! Journal introuvable (%s) : tout sera etiquete 'normal'" % chemin)
        return fenetres
    with open(chemin) as f:
        for r in csv.DictReader(f):
            fenetres.append((lire_horodatage(r["debut"]), lire_horodatage(r["fin"]),
                             r["ip_attaquant"].strip(), r["type"].strip()))
    print("Journal : %d fenetres d'attaque" % len(fenetres))
    return fenetres


def classer(ip_src, ts, fenetres, marge):
    """Retourne (classe, type) pour un flux."""
    t = lire_horodatage(ts)
    for debut, fin, ip, type_att in fenetres:
        if ip_src == ip and (debut - dt.timedelta(seconds=marge)) <= t <= (fin + dt.timedelta(seconds=marge)):
            return "attaque", type_att
    return "normal", "normal"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--flows", default=os.path.join(DOSSIER, "flows.csv"))
    ap.add_argument("--journal", default=os.path.join(DOSSIER, "journal_attaques.csv"))
    ap.add_argument("--marge", type=int, default=3,
                    help="secondes de tolerance autour des fenetres d'attaque")
    args = ap.parse_args()

    if not os.path.exists(args.flows):
        raise SystemExit("flows.csv introuvable : %s" % args.flows)
    fenetres = charger_journal(args.journal)

    with open(args.flows) as f:
        lignes = list(csv.DictReader(f))
    if not lignes:
        raise SystemExit("flows.csv est vide.")

    champs = list(lignes[0].keys()) + ["classe", "type"]
    stats = {"normal": 0, "attaque": 0}
    par_type = {}
    for r in lignes:
        classe, type_att = classer(r.get("ipv4_src", ""), r.get("timestamp", ""),
                                   fenetres, args.marge)
        r["classe"], r["type"] = classe, type_att
        stats[classe] += 1
        par_type[type_att] = par_type.get(type_att, 0) + 1

    os.makedirs(DOSSIER, exist_ok=True)
    chemin_etq = os.path.join(DOSSIER, "dataset_etiquete.csv")
    chemin_train = os.path.join(DOSSIER, "train_normal.csv")
    chemin_test = os.path.join(DOSSIER, "test.csv")

    def ecrire(chemin, rows):
        with open(chemin, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=champs)
            w.writeheader()
            w.writerows(rows)

    ecrire(chemin_etq, lignes)
    ecrire(chemin_train, [r for r in lignes if r["classe"] == "normal"])
    ecrire(chemin_test, lignes)

    print("\n=== Resultat ===")
    print("Total flux        : %d" % len(lignes))
    print("  normal          : %d" % stats["normal"])
    print("  attaque         : %d" % stats["attaque"])
    print("Par type :")
    for t, n in sorted(par_type.items(), key=lambda x: -x[1]):
        print("  %-12s %d" % (t, n))
    print("\nFichiers ecrits :")
    print("  %s   (toutes les lignes etiquetees)" % chemin_etq)
    print("  %s   (entrainement : normal uniquement)" % chemin_train)
    print("  %s             (evaluation : normal + attaques)" % chemin_test)
    if stats["attaque"] == 0 and fenetres:
        print("\n!! Aucun flux attaque etiquete : verifier que les IP du journal "
              "correspondent aux sources dans flows.csv, ou augmenter --marge.")


if __name__ == "__main__":
    main()
