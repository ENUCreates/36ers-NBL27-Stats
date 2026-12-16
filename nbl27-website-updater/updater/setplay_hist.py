#!/usr/bin/env python3
"""The fixed half of the Projected ladder tab's "Finals-proof zone": every NBL regular season from 2015-16 to 2025-26,
each team's scoring against a set defence and its defence against a set offence, with each season's champion and
grand-final loser, in data/setplay_hist.json. One-off, like impact_hist.py: the page works NBL27 out itself from
data/events.json every time it loads. Run it again only to rebuild the history (for example when nblR republishes a
season).

    python3 setplay_hist.py            (set NBL_OFFICIAL_CACHE to reuse a download of the nblR files, and
                                        NBL_PBP_PKL to name a pickle of pbp/pbp.rds to skip reading it)

Reads the official NBL files republished by nblR (github.com/JaseZiv/nblr_data): the match list and team box scores
(coaches/build.py's games_by_season: the regular-season games and the finals) and the play-by-play pbp/pbp.rds.

1. Possessions. Every regular-season game's play-by-play, oldest first (lineups_hist.ordered), with nbl_events.py's
   rules, unchanged: a possession starts when a team gets the ball, and is classed by how the other team's last one
   ended - a steal, a dead-ball turnover, a defensive rebound, a made field goal or final free throw ("make"), or
   anything else ("other": a period start, a jump ball); a dead-ball team rebound between free throws changes
   nothing. A game is used only when both teams' points from its play-by-play equal the official final score.
2. Set possessions: those after a made shot, a dead-ball turnover or anything else (make + dto + other) - no
   possessions after a defensive rebound or a steal. Each team-season's points per 100 of its own set possessions
   (offence) and of its opponents' (defence, as league average minus it, so better is up), both against that season's
   league average.
3. Champion and grand-final loser: the two teams of each season's last finals game, the champion the one with more
   wins in their finals games that season (2019-20: Perth, 2-1 up when the series was called off).
4. The zone: every champion's offence, defence and offence + defence; the page draws the region at or above the
   lowest of each, so every champion is inside it.
"""
import datetime, json, os, pickle, sys, tempfile
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "coaches"))
import official            # noqa: E402
import lineups_hist as LH  # noqa: E402  (the play-by-play ordering, shared)
import build as B          # noqa: E402  (games_by_season: the official regular-season games and finals)
import rdsread             # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(ROOT, "data", "setplay_hist.json")
FIRST, LAST = "2015-16", "2025-26"
SET = ("make", "dto", "other")
tn = lambda n: official.TEAMNAME.get(n, n)
label = lambda s: "NBL" + str(int(s[:4]) + 1)[2:]


def per_no(a):
    """period number: 1-4, overtimes 5, 6, ... (as nbl_lineups.per_no)"""
    p = int(a["per"])
    return 4 + p if a.get("pt") == "overtime" else p


def ft_of(a):
    """'1of2' -> (1, 2)"""
    s = (a.get("sub") or "").lower().replace(" ", "")
    if "of" in s:
        x, y = s.split("of", 1)
        if x.isdigit() and y.isdigit():
            return int(x), int(y)
    return None


def steals(plays):
    """{turnover index: True} for each turnover a steal row belongs to: same period and clock, the other team, nearest
    first (nbl_events.links)"""
    out = set()
    for j, a in enumerate(plays):
        if a["type"] != "steal" or not a.get("pid"):
            continue
        near = sorted((k for k in range(max(0, j - 15), min(len(plays), j + 15)) if k != j), key=lambda k: (k > j, abs(k - j)))
        for k in near:
            b = plays[k]
            if (b["per"], b["pt"], b["clock"]) != (a["per"], a["pt"], a["clock"]):
                continue
            if b["type"] == "turnover" and b["team"] != a["team"] and k not in out:
                out.add(k); break
    return out


def classify(plays, home, away):
    """-> ({team: {start type: [possessions, points]}}, {team: points}): nbl_events.build's possession rules"""
    clubs, opp = (home, away), {home: away, away: home}
    stl = steals(plays)
    P = {c: {k: [0, 0] for k in ("steal", "dto", "dreb", "make", "other")} for c in clubs}
    pts = {c: 0 for c in clubs}
    state = {"pos": None}

    def close(p):
        if p:
            P[p["team"]][p["type"]][0] += 1; P[p["team"]][p["type"]][1] += p["pts"]

    def start(team, typ):
        close(state["pos"]); state["pos"] = {"team": team, "type": typ, "pts": 0}

    def act(team, last_term):
        p = state["pos"]
        if p is None or p["team"] != team:
            lt = last_term[opp[team]]
            start(team, lt if lt in ("steal", "dto", "make") else "other")

    for per in sorted({per_no(a) for a in plays} | {1, 2, 3, 4}):
        close(state["pos"]); state["pos"] = None
        last_term = {c: None for c in clubs}
        prev_ft_nonfinal = False
        for i, a in enumerate(plays):
            if per_no(a) != per:
                continue
            t, st, tm = a["type"], a["sub"], a["team"]
            if t == "substitution" or tm not in P:
                continue
            kind = None
            if t in ("2pt", "3pt"):
                kind = "fg"
            elif t == "freethrow":
                kind = "ft"
            elif t == "rebound" and st in ("offensive", "defensive"):
                kind = "oreb" if st == "offensive" else "dreb"
            elif t == "turnover":
                kind = "tov"
            if not kind:
                continue
            made = bool(a["ok"]) if kind in ("fg", "ft") else False
            p = state["pos"]
            if kind == "dreb":
                if p is None or p["team"] != tm:
                    start(tm, "dreb")
            elif kind == "oreb":
                if not (prev_ft_nonfinal and not a.get("pid")):     # a dead-ball team rebound between free throws
                    if p is None or p["team"] != tm:
                        act(tm, last_term)
            else:
                act(tm, last_term)
                if kind == "tov":
                    last_term[tm] = "steal" if i in stl else "dto"
                elif kind == "fg":
                    last_term[tm] = "make" if made else "miss"
                elif kind == "ft" and made:
                    f = ft_of(a)
                    if f and f[0] == f[1]:
                        last_term[tm] = "make"
            pv = (1 if kind == "ft" else 3 if t == "3pt" else 2) if made else 0
            if pv:
                pts[tm] += pv
                p = state["pos"]
                if p and p["team"] == tm:
                    p["pts"] += pv
            if kind == "ft":
                f = ft_of(a)
                prev_ft_nonfinal = bool(f and f[0] != f[1])
            else:
                prev_ft_nonfinal = False
    close(state["pos"])
    return P, pts


def plays_of(rows, home, away):
    """nblR play-by-play rows (oldest first) -> the play shape classify() reads. The newer feed logs team rebounds and
    team turnovers without a team: as lineups_hist.py, an offensive rebound goes to the side that missed the last shot,
    a defensive one to the other side, a turnover to the side with the ball."""
    other = lambda s: away if s == home else home if s == away else None
    out, miss, poss = [], None, None
    for r in rows:
        per = r["period"]
        if per != per or r["gt"] in (None, ""):
            continue
        at = str(r["action_type"] or "").lower()
        st = str(r["sub_type"] or "").lower().replace(" ", "")
        ok = r["success"] == r["success"] and bool(r["success"])
        side = tn(r["team_name"]) if r["team_name"] else None
        if side is None and at in ("rebound", "turnover"):
            side = (miss if st.startswith("off") else other(miss) if miss else None) if at == "rebound" else poss
        if at in ("2pt", "3pt", "freethrow") and side:
            if ok:
                poss, miss = other(side), None
            else:
                miss = side
        elif at == "rebound" and side and "deadball" not in st:
            poss = side
        elif at in ("steal", "jumpball") and side and (at == "steal" or st == "won"):
            poss = side
        elif at == "turnover" and side:
            poss = other(side)
        out.append({"per": int(per), "pt": str(r["period_type"] or "").lower(), "clock": str(r["gt"]), "type": at,
                    "sub": st, "ok": ok, "team": side,
                    "pid": LH.nkey(r["first_name"], r["family_name"]) if (r["first_name"] or r["family_name"]) else None})
    return out


def finals_result(fin, times, fscore):
    """the season's finals games -> (champion, grand-final loser): the two teams of the last game by tip-off time; the
    champion has more wins in their finals games. A game the match list has no score for (2017-18 grand final game 5,
    0-0 there) takes its score from its play-by-play."""
    gs = []
    for g in fin:
        sc = g["score"]
        if any(v is None for v in sc.values()) or not sum(sc.values()):
            sc = fscore.get(LH.sid(g["id"]))
        if sc and sum(sc.values()) and len(set(sc.values())) == 2:
            gs.append(dict(g, score=sc))
    if not gs:
        return None, None
    last = max(gs, key=lambda g: times.get(LH.sid(g["id"])) or "")
    a, b = last["home"], last["away"]
    w = Counter(max(g["score"], key=g["score"].get) for g in gs if {g["home"], g["away"]} == {a, b})
    if w[a] == w[b]:
        return None, None
    return (a, b) if w[a] > w[b] else (b, a)


def main():
    dest = os.environ.get("NBL_OFFICIAL_CACHE") or tempfile.mkdtemp()
    seasons, finals, _ = B.games_by_season(dest)
    if os.environ.get("NBL_PBP_PKL"):
        pbp = pickle.load(open(os.environ["NBL_PBP_PKL"], "rb"))
    else:
        pbp = rdsread.read_df(LH.download_pbp(dest))
    cols = ["match_id", "team_name", "period_type", "period", "gt", "action_type", "sub_type", "success", "first_name",
            "family_name", "action_number", "timestamp"]
    pbp = pbp[cols]
    want = {LH.sid(g["id"]): (s, g) for s, G in seasons.items() if FIRST <= s <= LAST for g in G}
    # finals: tip-off times from the match list (the play-by-play's own timestamps are blank before 2025-26), else the
    # play-by-play's first timestamp; and each finals game's points from its play-by-play, for a game the match list
    # has no score for
    import pyreadr
    rw = pyreadr.read_r(official.download(dest)["res"])[None]
    t_utc = {LH.sid(r["match_id"]): str(r["match_time_utc"]).replace("T", " ") for r in rw.to_dict("records")
             if r["match_time_utc"] == r["match_time_utc"] and r["match_time_utc"]}
    fin = {LH.sid(g["id"]): g for s, F in finals.items() if FIRST <= s <= LAST for g in F}
    times, fscore = {m: t_utc[m] for m in fin if m in t_utc}, {}
    fp = pbp[pbp["match_id"].map(LH.sid).isin(fin)]
    for mid, grp in fp.groupby(fp["match_id"].map(LH.sid), sort=False):
        g = fin[mid]
        rows = grp.astype(object).where(grp.notna(), None).to_dict("records")
        for r in rows:
            for k in ("period", "success", "action_number"):
                if r[k] is None:
                    r[k] = float("nan")
        if mid not in times:
            ts = [str(r["timestamp"]) for r in rows if r["timestamp"] not in (None, "", "nan")]
            times[mid] = min(ts).replace("T", " ") if ts else ""
        fscore[mid] = classify(plays_of(LH.ordered(rows), g["home"], g["away"]), g["home"], g["away"])[1]
    pbp = pbp[pbp["match_id"].map(LH.sid).isin(want)]
    T = defaultdict(lambda: defaultdict(lambda: {"on": 0, "op": 0, "dn": 0, "dp": 0, "g": 0}))
    used, total, bad = Counter(), Counter(s for s, _ in want.values()), defaultdict(Counter)
    for mid, grp in pbp.groupby(pbp["match_id"].map(LH.sid), sort=False):
        season, g = want[mid]
        rows = grp.astype(object).where(grp.notna(), None).to_dict("records")
        for r in rows:
            for k in ("period", "success", "action_number"):
                if r[k] is None:
                    r[k] = float("nan")
        home, away = g["home"], g["away"]
        P, pts = classify(plays_of(LH.ordered(rows), home, away), home, away)
        if any(pts[t] != g["score"][t] for t in (home, away)):
            bad[season]["points don't equal the final score"] += 1; continue
        used[season] += 1
        for t, o in ((home, away), (away, home)):
            x = T[season][t]
            x["g"] += 1
            x["on"] += sum(P[t][k][0] for k in SET); x["op"] += sum(P[t][k][1] for k in SET)
            x["dn"] += sum(P[o][k][0] for k in SET); x["dp"] += sum(P[o][k][1] for k in SET)
    out, champs = {}, []
    for s in sorted(T):
        lg = 100 * sum(x["op"] for x in T[s].values()) / sum(x["on"] for x in T[s].values())
        ch, ru = finals_result(finals.get(s, []), times, fscore)
        teams = {t: {"o": round(100 * x["op"] / x["on"] - lg, 2), "d": round(lg - 100 * x["dp"] / x["dn"], 2),
                     "on": x["on"], "dn": x["dn"], "g": x["g"]} for t, x in sorted(T[s].items())}
        out[s] = {"label": label(s), "lg": round(lg, 2), "games": used[s], "of": total[s], "champ": ch, "runnerUp": ru,
                  "left": dict(bad[s]), "teams": teams}
        if ch:
            champs.append(teams[ch])
    zone = {"o": min(c["o"] for c in champs), "d": min(c["d"] for c in champs), "net": min(c["o"] + c["d"] for c in champs)}
    doc = {"status": {
        "built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "source": "Official NBL match list, team box scores and play-by-play as republished by nblR (github.com/JaseZiv/nblr_data)",
        "rules": "Set possessions: after a made field goal or final free throw, a dead-ball turnover, or a period start or "
                 "jump ball; not after a defensive rebound or a steal (nbl_events.py's possession types). Points per 100 "
                 "set possessions v that season's league average; defence = league average minus opponents' points, so "
                 "better is up. Regular season only; a game counts only when its play-by-play points equal the final score.",
        "zone": "At or above every champion's lowest offence, lowest defence and lowest offence + defence"},
        "zone": {k: round(v, 2) for k, v in zone.items()}, "seasons": out}
    with open(OUT + ".tmp", "w") as f:
        json.dump(doc, f, separators=(",", ":"))
    os.replace(OUT + ".tmp", OUT)
    for s, v in out.items():
        c = v["teams"].get(v["champ"]) or {}
        print(f"{v['label']}: {v['games']} of {v['of']} games, league {v['lg']:.1f}; champion {v['champ']} "
              f"({c.get('o', 0):+.1f}, {c.get('d', 0):+.1f}); runner-up {v['runnerUp']}" + (f"; left out {v['left']}" if v["left"] else ""))
    print("zone:", doc["zone"])


if __name__ == "__main__":
    main()
