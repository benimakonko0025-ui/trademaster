"""Score de confiance /100 : chaque condition remplie ajoute des points.
La règle V2 (testée) exige les conditions marquées « V2 ». Les autres sont des filtres en plus."""
import pandas as pd

CONDITIONS = [  # (clé, texte, points, fait partie de V2)
    ("direction", "Score H1 net (≥ 60 % ou ≤ 40 %)", 20, True),
    ("ema200", "Tendance de fond H1 dans le même sens (EMA 200)", 15, True),
    ("adx", "Tendance assez forte (ADX H1 > 20)", 10, True),
    ("h4", "Le H4 penche dans le même sens", 15, False),
    ("d1", "Le D1 penche dans le même sens", 10, False),
    ("volat", "Volatilité normale (ATR ni trop calme ni trop agité)", 10, False),
    ("heures", "Heures actives (Londres ou New York ouvert)", 10, False),
    ("dollar", "Confirmation par un marché lié", 10, False),
]


def calculer(ind_h1, achat_h1, achat_h4, achat_d1, achat_conf, heures_utc, nom_conf=None):
    """Séries alignées sur les bougies H1. achat_conf = score H1 du marché de confirmation (ou None).
    Renvoie (sens, points sur 100, table des conditions, règle V2 remplie, liste des conditions utilisées)."""
    d = (achat_h1 >= 50).map({True: 1, False: -1})
    i = ind_h1
    hauss = (i.close > i.EMA200) & (i.EMA50 > i.EMA200)
    baiss = (i.close < i.EMA200) & (i.EMA50 < i.EMA200)
    ratio = i.ATR14 / i.ATR14.rolling(100, min_periods=50).median()
    ok = pd.DataFrame(index=ind_h1.index)
    ok["direction"] = (achat_h1 - 50).abs() >= 10
    ok["ema200"] = ((d == 1) & hauss) | ((d == -1) & baiss)
    ok["adx"] = i.ADX14 > 20
    ok["h4"] = (achat_h4 - 50) * d > 0
    ok["d1"] = (achat_d1 - 50) * d > 0
    ok["volat"] = ratio.between(0.7, 1.8)
    ok["heures"] = pd.Series(heures_utc, index=ind_h1.index).between(7, 20)
    conds = []
    for k, t, p, v in CONDITIONS:
        if k == "dollar":
            if achat_conf is None:
                continue
            t = f"{nom_conf} confirme (même sens)"
            ok["dollar"] = (achat_conf - 50) * d > 0
        conds.append((k, t, p, v))
    ok = ok.fillna(False).astype(bool)
    total = sum(p for _, _, p, _ in conds)
    points = (sum(ok[k] * p for k, _, p, _ in conds) * 100 / total).round()
    v2 = ok["direction"] & ok["ema200"] & ok["adx"] & ((achat_h1 >= 60) | (achat_h1 <= 40))
    return d, points, ok, v2, conds
