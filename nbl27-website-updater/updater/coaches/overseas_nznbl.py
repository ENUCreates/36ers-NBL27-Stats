#!/usr/bin/env python3
"""New Zealand NBL 2026 - Will Lopez's Hawke's Bay Hawks, 3-17 - every team's season totals for the Head coaches
drop-down, into overseas_teams.json next to overseas_realgm.py's, overseas_espn.py's and overseas_aba.py's.

    python3 overseas_nznbl.py [--dry]

One-off. Source: the league's official box scores (nznbl.basketball, competition 47827). The site can't be downloaded
from a script here, so all 110 regular-season games were read in a browser (2 Jan 2027) with the standings and the
league's team statistics, and saved as nznbl/league_2026.json.gz: per game date, teams, score, tot = each team's line in
the box score's totals row (totHead), reb = its players' defensive and offensive rebounds added up, sec = its players'
seconds added up.

Per team: points, 2- and 3-point and free-throw makes and attempts, assists, steals, blocks and turnovers (the team's
own included) as the totals rows give them, for it (own) and against it (opp). Rebounds are the players' only: the
totals row adds the team rebounds to them in some games and not in others. Game minutes: 40, and 5 a period of
overtime, read from the players' seconds (where the two teams' disagree - a scorer's slip - the one nearer a whole
number of periods). The league doesn't count fouls in its box scores.

Checked, or nothing is written: every totals line adds up, all 11 clubs' games, wins and losses equal the standings, and
the five clubs that played no finals equal the league's own season totals in every number above (points for and
against, shots, free throws, assists, steals, blocks, turnovers); the others, whose season totals include their finals,
can't exceed them.
"""
import datetime, gzip, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC, OUT = os.path.join(HERE, "nznbl", "league_2026.json.gz"), os.path.join(HERE, "overseas_teams.json")
NAME = {"Hawkes Bay Hawks": "Hawke's Bay Hawks"}         # the league's site writes it without the apostrophe
COL = {"pts": "Pts", "fgm": "FGM", "fga": "FGA", "tpm": "3PM", "tpa": "3PA", "ftm": "FTM", "fta": "FTA", "ast": "AST",
       "stl": "STL", "blk": "BLK", "tov": "TO"}
KEYS = ("pts", "fgm", "fga", "tpm", "tpa", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov")


def main():
    B = json.load(gzip.open(SRC, "rt", encoding="utf-8"))
    ix, teams, ot = {k: i for i, k in enumerate(B["totHead"])}, {}, 0
    for g in B["games"]:
        per = [s / 60 / 25 for s in g["sec"]]
        n = round(min(per, key=lambda x: abs(x - round(x))))
        assert n >= 8 and all(abs(x - n) < .65 for x in per), (g["date"], g["home"], per)
        ot += n > 8
        line = []
        for s in (0, 1):
            t = {k: int(v) for k, v in zip(B["totHead"], g["tot"][s]) if not k.endswith("%")}
            assert 2 * t["2PM"] + 3 * t["3PM"] + t["FTM"] == t["Pts"] == g["score"][s] and t["FGM"] == t["2PM"] + t["3PM"] \
                and t["FGA"] == t["2PA"] + t["3PA"], (g["date"], g["home"], s)
            line.append({**{k: t[c] for k, c in COL.items()}, "dreb": g["reb"][s][0], "oreb": g["reb"][s][1]})
        for s, name in ((0, g["home"]), (1, g["away"])):
            t = teams.setdefault(name, {"games": 0, "gp": 0, "w": 0, "l": 0, "mins": 0, "own": dict.fromkeys(KEYS, 0),
                                        "opp": dict.fromkeys(KEYS, 0)})
            t["games"] += 1; t["gp"] += 1; t["mins"] += 5 * n
            t["w" if g["score"][s] > g["score"][1 - s] else "l"] += 1
            for k in KEYS:
                t["own"][k] += line[s][k]; t["opp"][k] += line[1 - s][k]
    stand = {r[0]: tuple(r[1:]) for r in B["standings"]}
    if {n: (t["games"], t["w"], t["l"]) for n, t in teams.items()} != stand:
        sys.exit("the box scores don't reproduce the standings")
    same = 0
    for n, row in B["page"].items():
        p, t = dict(zip(B["pageHead"], row)), teams[n]
        mine = {c: t["own"][k] for k, c in COL.items()} | {"Agst": t["opp"]["pts"]}
        if p["GP"] == t["games"]:
            same += 1
            off = {c: (v, p[c]) for c, v in mine.items() if v != p[c]}
        else:
            off = {c: (v, p[c]) for c, v in mine.items() if v > p[c]}
        if off:
            sys.exit(f"{n}: the box scores don't agree with the league's season totals: {off}")
    assert len(B["games"]) == 110 and len(teams) == 11 and same == 5, (len(B["games"]), len(teams), same)
    named = dict(sorted((NAME.get(n, n), t) for n, t in teams.items()))
    entry = {"league": "NZNBL", "short": "NZNBL", "season": B["season"], "source": "NZNBL box scores", "sourceUrl": B["schedule"],
             "built": datetime.date.today().isoformat(),
             "notes": [f"NZNBL {B['season']}: the league's official box scores, all {len(B['games'])} regular-season games",
                       "pace per 40 minutes"],
             "teams": named}
    for n, t in sorted(named.items(), key=lambda kv: (-kv[1]["w"], kv[0])):
        print(f"  {n}: {t['games']} games {t['w']}-{t['l']}, {t['own']['pts']}:{t['opp']['pts']}, {t['mins']} min")
    print(f"NZNBL {B['season']}: {len(B['games'])} games ({ot} went to overtime), {len(named)} clubs; {same} clubs equal the league's own totals")
    if "--dry" in sys.argv:
        return
    data = json.load(open(OUT, encoding="utf-8"))
    about = ("ABA League 2 2019-20: overseas_aba.py, the league's own box scores (a regular season only). ",
             "ABA League 2 2019-20: overseas_aba.py, and New Zealand NBL 2026: overseas_nznbl.py, the leagues' own box scores "
             "(a regular season only). ")
    data["_about"] = data["_about"].replace(*about)
    assert "overseas_nznbl.py" in data["_about"]
    old = [x for x in data["leagues"] if (x["league"], x["season"]) == (entry["league"], entry["season"])]
    if old and {**old[0], "built": None} == {**entry, "built": None}:
        entry["built"] = old[0]["built"]
    data["leagues"] = sorted([x for x in data["leagues"] if x not in old] + [entry], key=lambda x: (x["league"], x["season"]))
    json.dump(data, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    open(OUT, "a", encoding="utf-8").write("\n")
    print(f"-> {os.path.normpath(OUT)}")


if __name__ == "__main__":
    main()
