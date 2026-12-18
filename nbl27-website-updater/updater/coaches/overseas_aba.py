#!/usr/bin/env python3
"""ABA League 2 2019-20 - Marko Marinovic's Borac Čačak, 20-2 - every team's season totals for the Head coaches
drop-down, into overseas_teams.json next to overseas_realgm.py's and overseas_espn.py's league-seasons.

    python3 overseas_aba.py [--dry]

One-off. Source: the league's official box scores. Its match pages (druga.aba-liga.com/match/<number>/19/2/...) can't
be downloaded from a script here, so the season's 132 fixtures were read in a browser (18 Dec 2026) with the
standings and Borac's roster, and saved as aba/aba2_2019-20.json.gz: read (date), calendar, standingsUrl, rosterUrl,
standings (the table as shown), roster, games - per fixture url, season (19 = 2019-20), league (2), when (the page's
date, time and venue line), box = the box-score tables as shown (home players, both teams' totals, away players: the
players' tables kept for Borac's games only, with their play-by-play, pbp, for lineups_aba.py).

Per team: each game's line in the box score's totals table - points, 2- and 3-point and free-throw makes and
attempts, rebounds, assists, steals, blocks, turnovers and fouls, the players' rows summed (no team rebounds or team
turnovers, as RealGM's totals for the other ABA seasons) - for it (own) and against it (opp). Game minutes: 40, and 5 a
period of overtime, read from the box score's team minutes (200, 225, 250; one line of 205:27 is a 40-minute game).

Checked, or nothing is written: every totals line adds up (2 x 2-pointers + 3 x 3-pointers + free throws = points),
both teams' minutes give the same game length, and every club's games, wins, losses and points for and against
equal the league's standings (which give the names used here). One fixture was never played - Rogaška v Helios Suns
(match 127, "Match cancelled" when the season was stopped in March 2020) - so those two clubs have 21 games
('unplayed', which build.py allows for).
"""
import datetime, gzip, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC, OUT = os.path.join(HERE, "aba", "aba2_2019-20.json.gz"), os.path.join(HERE, "overseas_teams.json")
HEAD = ["", "Min", "Pts", "%", "M", "A", "%", "M", "A", "%", "M", "A", "%", "D", "O", "T", "Ass", "St", "To", "Fv", "Ag",
        "Cm", "Rv", "Paint", "2ndCh", "FstBr", "+/-", "Val"]
COL = {"pts": 2, "f2m": 4, "f2a": 5, "tpm": 7, "tpa": 8, "ftm": 10, "fta": 11, "dreb": 13, "oreb": 14, "ast": 16, "stl": 17,
       "tov": 18, "blk": 19, "pf": 21}
KEYS = ("pts", "fgm", "fga", "tpm", "tpa", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf")


def line(r):
    x = {k: int(r[i]) for k, i in COL.items()}
    assert 2 * x["f2m"] + 3 * x["tpm"] + x["ftm"] == x["pts"], r
    return {"pts": x["pts"], "fgm": x["f2m"] + x["tpm"], "fga": x["f2a"] + x["tpa"], "tpm": x["tpm"], "tpa": x["tpa"],
            "ftm": x["ftm"], "fta": x["fta"], "oreb": x["oreb"], "dreb": x["dreb"], "ast": x["ast"], "stl": x["stl"],
            "blk": x["blk"], "tov": x["tov"], "pf": x["pf"]}


def length(a, b):
    """Game minutes from both teams' minutes ('200:00', '225:00', '250:1'): the nearest 5-minute period, agreed."""
    per = []
    for r in (a, b):
        m, s = r[1].split(":")
        per.append(round((int(m) + int(s) / 60) / 25))
    assert per[0] == per[1] and per[0] >= 8, (a[:2], b[:2])
    return 5 * per[0]


def main():
    B = json.load(gzip.open(SRC, "rt", encoding="utf-8"))
    teams, played, cancelled = {}, 0, []
    for g in B["games"]:
        tab = g["box"][1] if len(g.get("box") or []) == 3 else []
        tot = [r for r in tab if len(r) > 3 and re.fullmatch(r"\d+:\d+", r[1] or "")]
        if not tot:
            assert "cancelled" in (g.get("when") or "").lower(), g["url"]
            cancelled.append(g["url"].split("/")[2])
            continue
        assert len(tot) == 2 and tab[1] == HEAD, g["url"]
        mins = length(*tot)
        played += 1
        for me, op in ((tot[0], tot[1]), (tot[1], tot[0])):
            t = teams.setdefault(me[0], {"games": 0, "gp": 0, "w": 0, "l": 0, "mins": 0, "own": dict.fromkeys(KEYS, 0),
                                         "opp": dict.fromkeys(KEYS, 0)})
            o, a = line(me), line(op)
            t["games"] += 1; t["gp"] += 1; t["mins"] += mins
            t["w" if o["pts"] > a["pts"] else "l"] += 1
            for k in KEYS:
                t["own"][k] += o[k]; t["opp"][k] += a[k]
    # the standings: GP W L, points for:against - one club for each line, or nothing is written
    table = {}
    for r in B["standings"][1:]:
        pf, pa = map(int, r[5].split(":"))
        table[(int(r[2]), int(r[3]), int(r[4]), pf, pa)] = r[1]
    mine = {(t["games"], t["w"], t["l"], t["own"]["pts"], t["opp"]["pts"]): n for n, t in teams.items()}
    if len(table) != len(B["standings"]) - 1 or set(table) != set(mine) or len(mine) != len(teams):
        sys.exit("the box scores don't reproduce the standings: " + json.dumps(sorted(set(mine) ^ set(table)), ensure_ascii=False))
    named = {table[k]: teams[n] for k, n in mine.items()}
    rs = max(t["games"] for t in named.values())
    unplayed = {n: rs - t["games"] for n, t in sorted(named.items()) if t["games"] < rs}
    entry = {"league": "ABA League 2", "short": "ABA League 2", "season": "2019-20", "source": "ABA League 2 box scores",
             "sourceUrl": B["calendar"], "built": datetime.date.today().isoformat(),
             "notes": [f"ABA League 2 2019-20: the league's official box scores, all {played} games",
                       "pace per 40 minutes",
                       "Rogaška v Helios Suns was never played: the season was stopped in March 2020 (COVID-19)"],
             "unplayed": unplayed, "teams": dict(sorted(named.items()))}
    assert played == 131 and cancelled == ["127"] and unplayed == {"Helios Suns": 1, "Rogaška": 1}, (played, cancelled, unplayed)
    for n, t in sorted(named.items(), key=lambda kv: (-kv[1]["w"], kv[0])):
        print(f"  {n}: {t['games']} games {t['w']}-{t['l']}, {t['own']['pts']}:{t['opp']['pts']}, {t['mins']} min")
    print(f"ABA League 2 2019-20: {played} games ({len(cancelled)} cancelled), {len(named)} clubs, unplayed {unplayed}")
    if "--dry" in sys.argv:
        return
    data = json.load(open(OUT, encoding="utf-8"))
    data["_about"] = ("Every team's season totals (own and opponents') for the overseas league-seasons the NBL27 head coaches "
                      "coached in full, for the Head coaches drop-down (build.py computes ratings, four factors, ranks and "
                      "league averages from them with the page's formulas). G League 2018-19 and 2025-26: overseas_espn.py, ESPN box "
                      "scores, regular season. ABA League 2 2019-20: overseas_aba.py, the league's own box scores (a regular season "
                      "only). Other league-seasons: overseas_realgm.py, RealGM totals copied into "
                      "coaches/realgm/ - every league game, playoffs included ('allGames'), for the international leagues; "
                      "the regular season for the G League / D-League. Each entry names its source.")
    old = [x for x in data["leagues"] if (x["league"], x["season"]) == (entry["league"], entry["season"])]
    if old and {**old[0], "built": None} == {**entry, "built": None}:
        entry["built"] = old[0]["built"]
    data["leagues"] = sorted([x for x in data["leagues"] if x not in old] + [entry], key=lambda x: (x["league"], x["season"]))
    json.dump(data, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    open(OUT, "a", encoding="utf-8").write("\n")
    print(f"-> {os.path.normpath(OUT)}")


if __name__ == "__main__":
    main()
