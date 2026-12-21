"""
Signal or (or, EUR/USD, bitcoin) — lancé automatiquement par GitHub toutes les 15 minutes.
1. Récupère les bougies M5 et H1 de chaque marché sur Twelve Data (2 crédits par marché,
   clé dans le secret TWELVE_KEY). M15, M30, H4 et D1 sont recalculés à partir d'elles.
2. Calcule le score de chaque indicateur (bougies fermées seulement).
3. Applique la règle « V2 » sur H1 : score >= 60 + tendance haussière + ADX > 20 -> achat,
   score <= 40 + tendance baissière + ADX > 20 -> vente. Stop 1,5 ATR, objectif 3 ATR.
4. Tient un journal de trades FICTIFS (aucun ordre réel) pour mesurer la règle en direct.
5. Écrit signal/score.json, que la page signal/index.html affiche.
OUTIL D'APPRENTISSAGE : ce n'est pas un conseil d'investissement.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd

from moteur import indicateurs, signaux, score
from confiance import CONDITIONS, calculer

ICI = os.path.dirname(os.path.abspath(__file__))
FICHIER = os.path.join(ICI, "score.json")
SYMBOLE = "XAU/USD"
ACTIFS = {  # marché : (nom affiché, décimales, marché qui sert de confirmation, fermé le week-end)
    "XAU/USD": dict(nom="Or", dec=2, confirme="EUR/USD", forex=True),
    "EUR/USD": dict(nom="Euro / Dollar", dec=5, confirme="XAU/USD", forex=True),
    "BTC/USD": dict(nom="Bitcoin", dec=2, confirme=None, forex=False),
}
SL_ATR, TP_ATR, MAX_H = 1.5, 3.0, 48
DUREE = {"15min": timedelta(minutes=15), "1h": timedelta(hours=1)}

EXPLICATIONS = {
    "RSI 14": "Force des hausses face aux baisses sur 14 bougies. Au-dessus de 50 : les acheteurs dominent.",
    "MACD": "Écart entre une moyenne rapide et une lente. Positif et en hausse : l'élan est acheteur.",
    "ADX / DI": "L'ADX mesure la force de la tendance (au-dessus de 25 = nette), DI+ et DI- son sens.",
    "Stochastique": "Où se trouve le prix entre le plus bas et le plus haut des 14 dernières bougies.",
    "Bollinger %B": "Position du prix dans les bandes de Bollinger : 1 = bande haute, 0 = bande basse.",
    "EMA 20/50": "Moyenne courte au-dessus de la longue = tendance courte haussière.",
    "Tendance EMA200": "Prix au-dessus de la moyenne 200 = tendance de fond haussière.",
    "CCI 20": "Écart du prix à sa moyenne. Très positif = poussée acheteuse forte.",
    "Élan 10": "Combien le prix a bougé sur 10 bougies, mesuré en ATR.",
    "Structure 20": "Position du prix dans le canal des 20 dernières bougies (haut = +1, bas = -1).",
    "Tendance UT sup": "Le score moyen de l'unité de temps au-dessus (H1 pour le M15).",
}


def telecharger(intervalle, n, symbole=SYMBOLE):
    import requests
    cle = os.environ["TWELVE_KEY"]
    r = requests.get("https://api.twelvedata.com/time_series", timeout=30, params={
        "symbol": symbole, "interval": intervalle, "outputsize": n,
        "timezone": "UTC", "format": "JSON", "apikey": cle})
    data = r.json()
    if data.get("status") != "ok":
        sys.exit(f"Erreur Twelve Data : {data.get('message')}")
    df = pd.DataFrame(data["values"])
    df["datetime"] = pd.to_datetime(df["datetime"])
    for k in ("open", "high", "low", "close"):
        df[k] = df[k].astype(float)
    return df.sort_values("datetime").set_index("datetime")


# Les « couches cachées » du réseau : chaque indicateur appartient à une famille
FAMILLES = {
    "Tendance": ["EMA 20/50", "Tendance EMA200", "ADX / DI", "Tendance UT sup"],
    "Élan": ["RSI 14", "MACD", "Élan 10", "CCI 20"],
    "Position": ["Stochastique", "Bollinger %B", "Structure 20"],
}


def bougies_fermees(df, intervalle, maintenant):
    return df[df.index + DUREE[intervalle] <= maintenant]


def mettre_a_jour_journal(journal, h1):
    """Vérifie les trades fictifs ouverts avec les bougies H1 fermées."""
    for t in journal:
        if t["statut"] != "ouvert":
            continue
        apres = h1[h1.index > pd.Timestamp(t["date"])]
        s = t["sens"]
        for i, (d, b) in enumerate(apres.iterrows()):
            if (s == 1 and b.low <= t["sl"]) or (s == -1 and b.high >= t["sl"]):
                t.update(statut="perdu", sortie=t["sl"], fin=str(d)); break
            if (s == 1 and b.high >= t["tp"]) or (s == -1 and b.low <= t["tp"]):
                t.update(statut="gagné", sortie=t["tp"], fin=str(d)); break
            if i + 1 >= MAX_H:
                t.update(statut="expiré", sortie=float(b.close), fin=str(d)); break
        if t["statut"] != "ouvert":
            risque = abs(t["entree"] - t["sl"])
            t["R"] = round(s * (t["sortie"] - t["entree"]) / risque, 2)
    return journal


def regle_v2(ind, achat):
    i = ind.iloc[-1]
    haussier = i.close > i.EMA200 and i.EMA50 > i.EMA200
    baissier = i.close < i.EMA200 and i.EMA50 < i.EMA200
    a = float(achat.iloc[-1])
    if i.ADX14 > 20 and a >= 60 and haussier:
        return 1
    if i.ADX14 > 20 and a <= 40 and baissier:
        return -1
    return 0


def sessions(maintenant):
    h = maintenant.hour + maintenant.minute / 60
    ouvertes = {"Tokyo": 0 <= h < 9, "Londres": 8 <= h < 17, "New York": 13 <= h < 22}
    week_end = maintenant.weekday() == 5 or (maintenant.weekday() == 4 and h >= 22) or \
        (maintenant.weekday() == 6 and h < 22)
    return {k: (v and not week_end) for k, v in ouvertes.items()}, week_end


UTS = [  # (clé, durée d'une bougie, unité supérieure pour « Tendance UT sup »)
    ("m5", timedelta(minutes=5), "m15"), ("m15", timedelta(minutes=15), "h1"),
    ("m30", timedelta(minutes=30), "h1"), ("h1", timedelta(hours=1), None),
    ("h4", timedelta(hours=4), None), ("d1", timedelta(days=1), None)]
DUREES = {k: d for k, d, _ in UTS}


def regrouper(df, regle):
    return df.resample(regle).agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()


def preparer(m5, h1, maintenant):
    """Indicateurs et scores des 6 unités de temps, sur bougies fermées."""
    bruts = {"m5": m5, "m15": regrouper(m5, "15min"), "m30": regrouper(m5, "30min"), "h1": h1,
             "h4": regrouper(h1, "4h"), "d1": regrouper(h1, "1D")}
    df = {k: v[v.index + DUREES[k] <= maintenant] for k, v in bruts.items()}
    ind = {k: indicateurs(v) for k, v in df.items()}
    sig = {k: signaux(v) for k, v in ind.items()}
    achats, blocs = {}, {}
    for k, _, sup in UTS:
        if len(df[k]) < 30:
            continue
        s_sup = None
        if sup:
            s_sup = sig[sup].copy()
            s_sup.index = s_sup.index + DUREES[sup]
            s_sup = s_sup.reindex(sig[k].index, method="ffill")
        achat, s = score(sig[k], s_sup)
        i, der = ind[k], s.iloc[-1]
        fam = {f: round(float(der[[n for n in noms if n in der.index]].mean()), 2) for f, noms in FAMILLES.items()}
        achats[k] = achat
        blocs[k] = dict(achat=round(float(achat.iloc[-1]), 1), familles=fam, bougie=str(s.index[-1]),
                        rsi=round(float(i.RSI14.iloc[-1]), 1), adx=round(float(i.ADX14.iloc[-1]), 1),
                        atr=round(float(i.ATR14.iloc[-1]), 6),
                        indicateurs=[dict(nom=n, valeur=round(float(v), 2), aide=EXPLICATIONS.get(n, ""))
                                     for n, v in der.items()])
    return df, ind, achats, blocs


def analyser(sym, prep, prep_conf, ancien, maintenant):
    info = ACTIFS[sym]
    df, ind, achats, blocs = prep
    h1f, ind_h1, achat_h1 = df["h1"], ind["h1"], achats["h1"]

    def aligne(serie, cle):
        x = serie.copy()
        x.index = x.index + DUREES[cle]
        return x.reindex(h1f.index, method="ffill")

    conf = aligne(prep_conf[2]["h1"], "h1") if prep_conf else None
    d, pts, ok, v2, conds = calculer(ind_h1, achat_h1, aligne(achats["h4"], "h4"), aligne(achats["d1"], "d1"),
                                     conf, pd.Series(h1f.index.hour, index=h1f.index), info["confirme"])
    sens_now, pts_now, v2_now = int(d.iloc[-1]), int(pts.iloc[-1]), bool(v2.iloc[-1])
    a_h1, c_h1 = float(ind_h1.ATR14.iloc[-1]), float(ind_h1.close.iloc[-1])
    derniere, dec = str(h1f.index[-1]), info["dec"]

    def gerer(journal, accepte):
        journal = mettre_a_jour_journal(journal, h1f)
        deja = any(t["date"] == derniere for t in journal)
        ouvert = any(t["statut"] == "ouvert" for t in journal)
        if accepte and not deja and not ouvert:
            journal.append(dict(date=derniere, sens=sens_now, entree=round(c_h1, dec),
                                sl=round(c_h1 - sens_now * SL_ATR * a_h1, dec),
                                tp=round(c_h1 + sens_now * TP_ATR * a_h1, dec), statut="ouvert"))
        return journal[-500:]

    sens_txt = "ACHAT" if sens_now > 0 else "VENTE"
    m5f = df["m5"]
    il_y_a_24h = h1f.close[h1f.index <= h1f.index[-1] - timedelta(hours=24)]
    ref = float(il_y_a_24h.iloc[-1]) if len(il_y_a_24h) else float(h1f.close.iloc[0])
    prix = float(m5f.close.iloc[-1])
    return dict(
        symbole=sym, nom=info["nom"], dec=dec, prix=round(prix, dec),
        variation=round(100 * (prix - ref) / ref, 2), marche="ouvert",
        **blocs,
        confiance=dict(points=pts_now, sens=sens_txt,
                       decision_v2=sens_txt if v2_now else "REFUSÉ",
                       decision_80=sens_txt if (v2_now and pts_now >= 80) else "REFUSÉ",
                       conditions=[dict(texte=t, ok=bool(ok[k].iloc[-1]), points=p, v2=v) for k, t, p, v in conds]),
        regle=dict(nom="V2 : score H1 + tendance EMA200 + ADX > 20, stop 1,5 ATR, objectif 3 ATR",
                   signal=sens_txt if v2_now else "AUCUN"),
        journal=gerer(ancien.get("journal", []), v2_now),
        journal80=gerer(ancien.get("journal80", []), v2_now and pts_now >= 80))


def main(donnees=None, maintenant=None):
    """donnees : {symbole: (m5, h1)} pour un test hors ligne ; sinon téléchargement."""
    maintenant = maintenant or datetime.now(timezone.utc).replace(tzinfo=None)
    ancien = {}
    if os.path.exists(FICHIER):
        with open(FICHIER, encoding="utf-8") as f:
            ancien = json.load(f)
    anciens = ancien.get("actifs", {})
    if "XAU/USD" not in anciens and "journal" in ancien:  # ancienne version (or seulement)
        anciens["XAU/USD"] = dict(journal=ancien.get("journal", []), journal80=ancien.get("journal80", []))
    sess, week_end = sessions(maintenant)
    ouverts = [s for s, i in ACTIFS.items() if not (week_end and i["forex"])]
    if donnees is None:
        donnees = {s: (telecharger("5min", 2000, s), telecharger("1h", 5000, s)) for s in ouverts}
    preps = {s: preparer(m5, h1, maintenant) for s, (m5, h1) in donnees.items()}

    actifs = {}
    for s, info in ACTIFS.items():
        if s in preps:
            pc = preps.get(info["confirme"]) if info["confirme"] else None
            if info["confirme"] and pc is None:  # confirmation indisponible
                pc = None
            actifs[s] = analyser(s, preps[s], pc, anciens.get(s, {}), maintenant)
        elif s in anciens and "prix" in anciens[s]:
            actifs[s] = dict(anciens[s], marche="fermé (week-end)")
    sortie = dict(
        maj=maintenant.isoformat(timespec="minutes") + "Z", sessions=sess, week_end=week_end,
        ordre=[s for s in ACTIFS if s in actifs],
        composition={f: noms for f, noms in FAMILLES.items()}, actifs=actifs,
        avertissement="Outil d'apprentissage. Trades fictifs, aucun ordre réel. Pas un conseil d'investissement.")
    with open(FICHIER, "w", encoding="utf-8") as f:
        json.dump(sortie, f, ensure_ascii=False, indent=1)
    for s, a in actifs.items():
        if "confiance" in a:
            print(s, a["prix"], "| H1 achat", a["h1"]["achat"], "% | confiance", a["confiance"]["points"],
                  "|", a["confiance"]["decision_v2"])


if __name__ == "__main__":
    main()
