"""
Moteur de score « réseau » de Béni — version transparente.

Chaque indicateur donne un signal entre -1 (vente forte) et +1 (achat fort).
Le score final = moyenne des signaux (même poids pour tous, aucun réglage
« magique »), converti en pourcentage achat / vente.
Fonctionne sur des bougies OHLC (le Forex et l'or n'ont pas de vrai volume).
"""
import numpy as np
import pandas as pd


def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def rma(s, n):  # moyenne de Wilder (utilisée par RSI, ATR, ADX)
    return s.ewm(alpha=1 / n, adjust=False).mean()


def indicateurs(df):
    """df : colonnes open, high, low, close triées du plus ancien au plus récent."""
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    out = pd.DataFrame(index=df.index)

    # ATR 14 : la « taille normale » d'un mouvement, sert d'échelle
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = rma(tr, 14)
    out["ATR14"] = atr

    # RSI 14
    d = c.diff()
    rs = rma(d.clip(lower=0), 14) / rma((-d).clip(lower=0), 14)
    out["RSI14"] = 100 - 100 / (1 + rs)

    # MACD 12/26/9
    macd = ema(c, 12) - ema(c, 26)
    out["MACD_hist"] = macd - ema(macd, 9)

    # ADX 14 et DI+ / DI-
    up, dn = h.diff(), -l.diff()
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pdi = 100 * rma(pd.Series(pdm, index=df.index), 14) / atr
    mdi = 100 * rma(pd.Series(mdm, index=df.index), 14) / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
    out["ADX14"], out["DI+"], out["DI-"] = rma(dx, 14), pdi, mdi

    # Stochastique 14,3
    ll, hh = l.rolling(14).min(), h.rolling(14).max()
    out["Stoch_K"] = (100 * (c - ll) / (hh - ll)).rolling(3).mean()

    # Bollinger 20,2 -> %B
    m, sd = c.rolling(20).mean(), c.rolling(20).std()
    out["Bollinger_%B"] = (c - (m - 2 * sd)) / (4 * sd)

    # Moyennes mobiles
    out["EMA20"], out["EMA50"], out["EMA200"] = ema(c, 20), ema(c, 50), ema(c, 200)

    # CCI 20
    tp = (h + l + c) / 3
    mad = tp.rolling(20).apply(lambda x: np.abs(x - x.mean()).mean(), raw=True)
    out["CCI20"] = (tp - tp.rolling(20).mean()) / (0.015 * mad)

    # Élan sur 10 bougies, mesuré en ATR
    out["Elan10"] = (c - c.shift(10)) / atr

    # Structure : position du prix dans le canal des 20 dernières bougies
    hh20, ll20 = h.rolling(20).max(), l.rolling(20).min()
    out["Structure20"] = (c - (hh20 + ll20) / 2) / ((hh20 - ll20) / 2)

    out["close"] = c
    return out


def signaux(ind):
    """Transforme chaque indicateur en signal entre -1 et +1 (positif = achat)."""
    a = ind["ATR14"]
    s = pd.DataFrame(index=ind.index)
    s["RSI 14"] = ((ind["RSI14"] - 50) / 25).clip(-1, 1)
    s["MACD"] = np.tanh(ind["MACD_hist"] / (0.2 * a))
    s["ADX / DI"] = ((ind["DI+"] - ind["DI-"]) / (ind["DI+"] + ind["DI-"])) * (ind["ADX14"] / 25).clip(0, 1)
    s["Stochastique"] = ((ind["Stoch_K"] - 50) / 50).clip(-1, 1)
    s["Bollinger %B"] = ((ind["Bollinger_%B"] - 0.5) * 2).clip(-1, 1)
    s["EMA 20/50"] = np.tanh((ind["EMA20"] - ind["EMA50"]) / a)
    s["Tendance EMA200"] = np.tanh((ind["close"] - ind["EMA200"]) / (2 * a))
    s["CCI 20"] = (ind["CCI20"] / 150).clip(-1, 1)
    s["Élan 10"] = np.tanh(ind["Elan10"] / 2)
    s["Structure 20"] = ind["Structure20"].clip(-1, 1)
    return s


def score(sig, sig_sup=None):
    """sig_sup : signaux de l'unité de temps supérieure (ex. H1 pour du M15),
    déjà alignés sur les mêmes dates. Ajoute une colonne « Tendance UT sup »."""
    sig = sig.copy()
    if sig_sup is not None:
        sig["Tendance UT sup"] = sig_sup.mean(axis=1)
    moy = sig.mean(axis=1)
    achat = 50 + 50 * moy
    return achat, sig


def charger(path):
    df = pd.read_csv(path, sep=";", parse_dates=["datetime"]).sort_values("datetime")
    return df.set_index("datetime")
