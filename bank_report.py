"""bank_report.py — Image du bilan d'une journée de Bankroll IA, envoyée sur le canal Telegram Bankroll IA quand
TOUS les paris de la journée sont réglés (Wilson, 03/12/2026 : « quand tu finis de publier les résultats des matchs du
jour > tu ajoutes le graphique dans telegram »).

Quatre cadres, comme la carte « 📊 Analyse des paris » du site (bank_charts) : évolution du capital du défi, profit
par jour, performance par type, les paris du jour. matplotlib (installé par nba-live.yml) ; rien n'est envoyé
depuis un poste local (nba_live.telegram_photo ne part que du CI).
"""
from pathlib import Path

import bank_charts as BC

BG, CARD, TX, MU, ACC, LOSS, GRID = "#0d1513", "#16201d", "#e5e7eb", "#94a3b8", "#95e04a", "#ef4444", "#2a3632"
LABEL = {"foot": "Bankroll IA foot", "nba": "Bankroll IA basket", "nhl": "Bankroll IA hockey"}


def _eur(v, sign=True):
    return BC._eur(v, sign).replace(" ", " ")


def due(state, just=None):
    """Dernière journée dont tous les paris des défis sont réglés et dont l'image n'est pas encore partie ; just =
    paris réglés à l'instant : seule leur journée compte (l'image part au règlement du DERNIER pari du jour)."""
    bets = [b for b in state.get("bets") or [] if b.get("challenge") is not None and b.get("day")]
    days = sorted({b["day"] for b in (just if just is not None else bets) if b.get("day")})
    sent = set(state.get("chart_sent") or [])
    for d in reversed(days):
        bs = [b for b in bets if b["day"] == d]
        if any(b["status"] == "open" for b in bs) or d in sent: continue
        return d
    return None


def render(state, sp, day, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ch = state["challenges"][-1] if state.get("challenges") else {"n": 1, "start_eq": state.get("start", 100.0)}
    bets = [b for b in state["bets"] if b.get("challenge") is not None]
    wl = sorted((b for b in bets if b["status"] in ("won", "lost", "void")), key=lambda b: b.get("settled_at", ""))
    today = [b for b in bets if b.get("day") == day]
    tw = [b for b in today if b["status"] in ("won", "lost")]
    pnl_d = sum(b.get("pnl", 0.0) for b in today)

    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": TX, "axes.labelcolor": MU, "xtick.color": MU,
                         "ytick.color": MU, "axes.edgecolor": GRID})
    fig = plt.figure(figsize=(12, 8.2), dpi=110, facecolor=BG)
    gs = fig.add_gridspec(2, 2, left=0.135, right=0.97, top=0.85, bottom=0.07, hspace=0.42, wspace=0.22)
    fig.text(0.135, 0.94, f"{LABEL.get(sp, sp)} · bilan du {day[8:]}/{day[5:7]}", fontsize=20, fontweight="bold", color=TX)
    import foot_bankroll as FBK
    eq = FBK.equity(state)
    w = sum(b["status"] == "won" for b in tw)
    fig.text(0.135, 0.895, f"{w}-{len(tw) - w} ce jour · {_eur(pnl_d)} · capital {_eur(eq, False)} "
             f"(défi x2 n°{ch['n']}, départ {_eur(ch['start_eq'], False)})", fontsize=12.5,
             color=ACC if pnl_d >= 0 else LOSS)

    def box(ax, title):
        ax.set_facecolor(CARD)
        for s in ax.spines.values(): s.set_visible(False)
        ax.set_title(title, loc="left", fontsize=13, fontweight="bold", color=TX, pad=10)
        ax.grid(axis="y", color=GRID, linewidth=0.8); ax.set_axisbelow(True)

    # 1. capital
    ax = fig.add_subplot(gs[0, 0]); box(ax, "Évolution du capital")
    start = ch["start_eq"]
    pts = [start]
    for b in [b for b in wl if b.get("challenge") == ch["n"]]: pts.append(pts[-1] + b.get("pnl", 0.0))
    ax.axhline(start, color=MU, linestyle="--", linewidth=1)
    ax.plot(range(len(pts)), pts, color=ACC if pts[-1] >= start else LOSS, linewidth=2.6, marker="o", markersize=3.5)
    n0 = len(pts) - len([b for b in tw if b.get("challenge") == ch["n"]]) - 1
    if 0 <= n0 < len(pts) - 1:
        ax.axvspan(n0, len(pts) - 1, color=ACC if pnl_d >= 0 else LOSS, alpha=0.10)
    ax.set_xticks([]); ax.set_xlabel("paris réglés, dans l'ordre (zone colorée = ce jour)", fontsize=9.5)

    # 2. profit par jour
    ax = fig.add_subplot(gs[0, 1]); box(ax, "Profit / perte par jour")
    by = {}
    for b in wl: by[b.get("day") or b["placed_at"][:10]] = by.get(b.get("day") or b["placed_at"][:10], 0.0) + b.get("pnl", 0.0)
    ds = sorted(by)[-14:]
    vals = [by[d] for d in ds]
    cols = [(ACC if v >= 0 else LOSS) if d != day else (ACC if v >= 0 else LOSS) for d, v in zip(ds, vals)]
    bars = ax.bar(range(len(ds)), vals, color=cols, width=0.65)
    for i, d in enumerate(ds):
        if d == day: bars[i].set_edgecolor(TX); bars[i].set_linewidth(2)
    ax.axhline(0, color=MU, linewidth=1)
    ax.set_xticks(range(len(ds))); ax.set_xticklabels([f"{d[8:]}/{d[5:7]}" for d in ds], fontsize=9, rotation=0 if len(ds) <= 8 else 45)
    ax.set_ylabel("€")

    # 3. par type
    ax = fig.add_subplot(gs[1, 0]); box(ax, "Performance par type (depuis le début)")
    G = [(k, BC._agg(v)) for k, v in BC._group([b for b in wl if b["status"] != "void"], BC._type,
                                               ["Simple", "Props joueurs", "Buteur", "Passeur", "Combiné", "Gros combiné"])]
    G = list(reversed(G))
    ax.barh(range(len(G)), [a["pnl"] for _, a in G], color=[ACC if a["pnl"] >= 0 else LOSS for _, a in G], height=0.6)
    ax.axvline(0, color=MU, linewidth=1); ax.grid(axis="x", color=GRID); ax.grid(axis="y", visible=False)
    ax.set_yticks(range(len(G))); ax.set_yticklabels([f"{k}  {a['w']}-{a['l']}" for k, a in G], fontsize=10.5, color=TX)
    m = max([abs(a["pnl"]) for _, a in G] + [1])
    for i, (_, a) in enumerate(G):
        ax.text(max(a["pnl"], 0) + m * 0.03, i, f"{_eur(a['pnl'])}  ROI {BC._pct(a['roi'], True)}".replace(" ", " "),
                va="center", ha="left", fontsize=9.5, color=ACC if a["pnl"] >= 0 else LOSS)
    lo = min([a["pnl"] for _, a in G] + [0])
    ax.set_xlim(lo * 1.08 - m * 0.05, max([a["pnl"] for _, a in G] + [0]) + m * 1.05); ax.set_xlabel("€")

    # 4. paris du jour
    ax = fig.add_subplot(gs[1, 1]); ax.set_facecolor(CARD); ax.axis("off")
    ax.set_title("Les paris du jour", loc="left", fontsize=13, fontweight="bold", color=TX, pad=10)
    y = 0.95
    for b in today[:9]:
        ok = b["status"] == "won"; void = b["status"] == "void"
        mark, col = ("✔", ACC) if ok else ("↺", MU) if void else ("✘", LOSS)
        lab = " + ".join(l["stat"] for l in b["legs"])
        if len(lab) > 46: lab = lab[:45] + "…"
        ax.text(0.01, y, mark, color=col, fontsize=14, fontweight="bold", va="top", transform=ax.transAxes)
        ax.text(0.07, y, lab, color=TX, fontsize=10.5, va="top", transform=ax.transAxes)
        ax.text(0.07, y - 0.06, f"@ {b['odds']:.2f} · mise {_eur(b['stake'], False)} · {b.get('conf') or ''}".replace(".", ",", 1),
                color=MU, fontsize=9, va="top", transform=ax.transAxes)
        ax.text(0.99, y, _eur(b.get("pnl", 0.0)), color=col, fontsize=11, fontweight="bold", va="top", ha="right",
                transform=ax.transAxes)
        y -= 0.135
    if len(today) > 9:
        ax.text(0.07, y, f"… et {len(today) - 9} autre(s)", color=MU, fontsize=9.5, va="top", transform=ax.transAxes)
    fig.text(0.97, 0.015, "nadzhh.github.io/sports-picks · bankroll fictive (cotes DraftKings)", fontsize=8.5,
             color=MU, ha="right")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=BG)
    plt.close(fig)
    w = sum(b["status"] == "won" for b in tw)
    return (f"📊 <b>{LABEL.get(sp, sp)} · bilan du {day[8:]}/{day[5:7]}</b>\n{w}-{len(tw) - w} · {_eur(pnl_d)} · "
            f"capital {_eur(eq, False)}")
