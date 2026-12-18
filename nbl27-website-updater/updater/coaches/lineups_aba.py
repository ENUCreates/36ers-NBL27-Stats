#!/usr/bin/env python3
"""Lineups for the Head coaches tab's ABA League seasons - Marko Marinovic's Borac Čačak 2020-21 and 2021-22, and
2019-20 in the ABA League 2 - into
data/coachlineups.json next to the other leagues' (lineups_hist.py, lineups_gleague.py, lineups_bleague.py,
lineups_bbl.py, lineups_lnb.py); each script replaces only its own seasons.

    python3 lineups_aba.py <repo_root> [--dry]

One-off. Source: the league's own match pages (aba-liga.com/match/<number>/<season>/1/...), which carry each game's
official box score and play-by-play. The site can't be downloaded from a script here, so the club's regular-season
pages were read in a browser (18 Dec 2026) and saved as coaches/aba/borac.json.gz (players' full names from the
club's roster pages, aba/borac_rosters.json): per game url, season (20 =
2020-21, 21 = 2021-22), when (the page's date, time and venue line), box = the box-score tables as shown (home
players, both teams' totals, away players; ' *' after a name marks a starter), pbp = per period the rows as shown,
latest first: [home text, clock, score, away text]. The ABA League 2's 2019-20 games (druga.aba-liga.com/match/<number>/
19/2/..., same pages) are in aba/aba2_2019-20.json.gz - the whole league's, for overseas_aba.py; Borac's with their
play-by-play - and that season's roster in borac_rosters.json under 19.

Who is on the floor: the box score's starters, then every substitution in the play-by-play ("substitution (in)" /
"substitution (out)"), which also records the changes made between periods. The 2021-22 box scores mark only four of
the club's starters (the play-by-play's fifth "in starting lineup" row has no name), so the first period shows the
fifth: anyone who does something, or is taken off, before being brought on started. Each stretch of game clock goes to the
five on the floor, and every shot, free throw, rebound (players' only, as the box score's player rows count them) and
turnover (the team's own included: "(24sec)", "(8sec)", "(5sec)", "(3sec)", "(outofbounds)", "(other)") goes to the
five on the floor for it (f) or against it (a).

The substitutions are not always entered at the moment they happened (before the free throws they came between, or a
few seconds before a basket when they were really made at the stoppage after it). Where the plus-minus does not come
out, a substitution may be taken just after a score listed within 10 seconds after it, or just before one within 10
seconds before it - one such move at a time, or two where no single one helps (as lineups_lnb.py does).

A game counts only if the result reproduces the official box score: five on the floor for the club all game, both
teams' points equal to the final score, and every one of the club's players' minutes within 30 seconds and plus-minus
equal to the box score's. The others are listed and left out ("ok": false), as on the NBL seasons. Games that were
never played (2020-21: the two against Koper Primorska, disqualified in December 2020 and scored 20-0 forfeits) have
no box score or play-by-play and aren't listed, as they aren't in the season's numbers either.

Game time: 10-minute quarters, 5-minute overtimes.
"""
import collections, datetime, gzip, itertools, json, os, re, sys, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
K = ("pts", "fga", "fgm", "tpa", "tpm", "fta", "ftm", "oreb", "dreb", "tov")
CLUB, COACH = "Borac Čačak", "marko-marinovic"
# file, the site's season number, season, league, the drop-down's key (the club's season; with the league when it
# played in two that season - build.py's 'key')
RUNS = [("borac.json.gz", 20, "2020-21", "ABA League", "2020-21|Borac Čačak"),
        ("borac.json.gz", 21, "2021-22", "ABA League", "2021-22|Borac Čačak"),
        ("aba2_2019-20.json.gz", 19, "2019-20", "ABA League 2", "2019-20|Borac Čačak|ABA League 2")]
NOTE = ("the league's own play-by-play (aba-liga.com match pages), which records every substitution, checked game by "
        "game against its official box scores (both teams' points and each of the club's players' minutes and +/-). "
        "Regular season only")
# the drop-down's other Borac season: no play-by-play was found for the Serbian League's 2019-20 games
NONE = {"2019-20|Borac Čačak|KLS": "no play-by-play was found for the Serbian League's 2019-20 games"}
ACT = re.compile(r"^(?:(\d+)\s+)?(.*?)\s*\b(missed|made|rebound|assist|steal|turnover|foul|block|substitution|"
                 r"in starting lineup|jumpball)\b(.*)$")
SHOT = re.compile(r"^(made|missed) ([23]) points\b")
FT = re.compile(r"^(made|missed) free throw\b")
TEAM_TOV = re.compile(r"^\((?:\d+sec|outofbounds|other)\)$")


def key(n):
    """A name as the box score and the play-by-play both give it: 'Đoković I.', 'ĐOKOVIĆ I.' -> 'OKOVIC I'."""
    n = unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z ]", " ", n).split())


def secs(t):
    m = re.fullmatch(r"(\d+):(\d+)", (t or "").strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def title(n):
    return " ".join(w if any(c.islower() for c in w) else w.capitalize() for w in n.split())


def game(g):
    """-> (side of the club 0 home / 1 away, units {five: [sec, f, a]}, why not usable or None, {player: name},
    final score [home, away])"""
    head = g["pbp"][0]["rows"][0] if g.get("pbp") and g["pbp"][0]["rows"] else None
    if not head or len(g.get("box") or []) != 3:
        return None, {}, "no box score or play-by-play (not played)", {}, None
    me = 0 if "borac" in head[0].lower() else 1 if "borac" in head[3].lower() else None
    if me is None:
        return None, {}, "the club isn't in the play-by-play header", {}, None
    tot = [r for r in g["box"][1] if len(r) > 3 and re.fullmatch(r"\d+:\d+", r[1] or "")]
    final = [int(tot[0][2]), int(tot[1][2])]
    box = {}
    for r in g["box"][0 if me == 0 else 2]:
        if len(r) < 4 or not (r[0] or "").strip().isdigit() or secs(r[2]) is None:
            continue
        nm = r[1].strip()
        box[key(nm.rstrip(" *"))] = {"name": title(nm.rstrip(" *").strip()), "num": r[0].strip(), "s5": nm.endswith("*"),
                                     "sec": secs(r[2]), "pm": int(r[-2]) if len(r) > 20 and re.fullmatch(r"-?\d+", r[-2].strip()) else None}
    start = {p for p, x in box.items() if x["s5"]}
    bynum = {x["num"]: p for p, x in box.items()}

    def who(num, name):
        k = key(name)
        if k in box:
            return k
        if num and num in bynum:
            return bynum[num]
        c = [p for p in box if p.startswith(k + " ") or k.startswith(p + " ") or (k and p.split()[0] == k.split()[0] and p[-1:] == k[-1:])]
        return c[0] if len(c) == 1 else None
    periods, unknown = [], []
    for pane in g["pbp"]:
        rows = [r for r in pane["rows"] if len(r) == 4 and r[1] != "Minute | Score"]
        if not rows:
            continue
        L = 600 if int(pane["id"][1:]) <= 4 else 300
        ev, clock = [], L
        for r in reversed(rows):
            s = 0 if r[0] else 1 if r[3] else None
            t = secs(r[1])
            if t is not None:
                clock = min(t, L)
            if s is None:
                continue
            text = (r[0] or r[3]).strip()
            m = ACT.match(text)
            if not m:
                ev.append((s, clock, "team " + text, None))
                continue
            num, name, act, rest = m.groups()
            what = (act + rest).strip()
            if what == "in starting lineup":
                continue
            p = who(num, name) if s == me and name else None
            if s == me and name and p is None and what.startswith("substitution"):
                unknown.append(name)
            ev.append((s, clock, what, p if s == me else (name or None)))
        periods.append((L, ev))
    if unknown:
        return me, {}, "players in the play-by-play missing from the box score: " + ", ".join(sorted(set(unknown))[:4]), {}, final
    # 2021-22 box scores mark four of the club's starters (the play-by-play's fifth "in starting lineup" row has no
    # name): the first period shows who else started - anyone who does something, or is taken off, before being
    # brought on
    if len(start) < 5 and periods:
        came = set()
        for s, c, what, p in periods[0][1]:
            if s != me or not p:
                continue
            if what == "substitution (in)":
                came.add(p)
            elif p not in came:
                start.add(p)
    if len(start) != 5:
        return me, {}, f"{len(start)} starters (box score and first period)", {}, final

    def run(late=None):
        on, units = set(start), {}
        onsec, pm, pts = collections.Counter(), collections.Counter(), collections.Counter()
        bad = []
        Z = lambda: dict.fromkeys(K, 0)
        unit = lambda: units.setdefault(tuple(sorted(on)), [0, Z(), Z()])
        for pi, (L, ev) in enumerate(periods):
            mv = {a: b for (p, a), b in (late or {}).items() if p == pi}
            if mv:
                after, before = collections.defaultdict(list), collections.defaultdict(list)
                for a, b in mv.items():
                    (after if b > a else before)[b].append(ev[a])
                out = []
                for k_, e in enumerate(ev):
                    out += before[k_]
                    if k_ not in mv:
                        out.append(e)
                    out += after[k_]
                ev = out
            clock = L
            for s, c, what, p in ev + [(0, 0, "end", None)]:
                c = min(c, clock)
                d = clock - c
                if d > 0:
                    if len(on) != 5 and not bad:
                        bad.append(f"{len(on)} on the floor in period {pi + 1} with {clock}s left")
                    for x in on:
                        onsec[x] += d
                    unit()[0] += d
                    clock = c
                if what.startswith("substitution"):
                    if s == me and p:
                        (on.add if what.endswith("(in)") else on.discard)(p)
                    continue
                u = unit()[1 if s == me else 2]
                made = 0
                m = SHOT.match(what)
                if m:
                    ok, three = m.group(1) == "made", m.group(2) == "3"
                    u["fga"] += 1; u["fgm"] += ok
                    if three:
                        u["tpa"] += 1; u["tpm"] += ok
                    made = ok * (3 if three else 2)
                elif FT.match(what):
                    ok = what.startswith("made")
                    u["fta"] += 1; u["ftm"] += ok
                    made = ok
                elif what == "rebound (offensive)" and p:
                    u["oreb"] += 1
                elif what == "rebound (defensive)" and p:
                    u["dreb"] += 1
                elif what.startswith("turnover") or (what.startswith("team ") and TEAM_TOV.match(what[5:])):
                    u["tov"] += 1
                if made:
                    u["pts"] += made
                    pts[s] += made
                    for x in on:
                        pm[x] += made if s == me else -made
        return units, onsec, pm, pts, bad

    best = run()
    pmbad = lambda r: sum(abs(r[2][p] - x["pm"]) for p, x in box.items() if x["pm"] is not None and (r[1][p] or x["sec"]))
    minok = lambda r: max(abs(r[1][p] - x["sec"]) for p, x in box.items()) <= 30
    if not best[4] and pmbad(best):
        cands = {}
        for pi, (L, ev) in enumerate(periods):
            for a, e in enumerate(ev):
                if e[0] != me or not e[2].startswith("substitution"):
                    continue
                c = []
                for b in range(a + 1, len(ev)):
                    if ev[b][1] < e[1] - 10:
                        break
                    if ev[b][2].startswith("made"):
                        c.append(b)
                for b in range(a - 1, -1, -1):
                    if ev[b][1] > e[1] + 10:
                        break
                    if ev[b][2].startswith("made"):
                        c.append(b)
                if c:
                    cands[(pi, a)] = c
        cur, late, improved = pmbad(best), {}, True
        while improved and cur:
            improved = False
            for gk, c in cands.items():
                for b in c + [None]:
                    trial = dict(late)
                    trial.pop(gk, None)
                    if b is not None:
                        trial[gk] = b
                    r = run(trial)
                    if not r[4] and pmbad(r) < cur and minok(r):
                        cur, late, best, improved = pmbad(r), trial, r, True
            if cur and not improved:
                flat = [(gk, b) for gk, c in cands.items() for b in c if late.get(gk) != b]
                if len(flat) <= 90:
                    for (g1, b1), (g2, b2) in itertools.combinations(flat, 2):
                        if g1 == g2:
                            continue
                        trial = dict(late); trial[g1] = b1; trial[g2] = b2
                        r = run(trial)
                        if not r[4] and pmbad(r) < cur and minok(r):
                            cur, late, best, improved = pmbad(r), trial, r, True
                            break
    units, onsec, pm, pts, bad = best
    why = list(bad)
    for s in (0, 1):
        if pts[s] != final[s]:
            why.append(f"points {pts[s]} vs final score {final[s]} ({'home' if s == 0 else 'away'})")
    off = [(x["name"], onsec[p] - x["sec"]) for p, x in box.items() if abs(onsec[p] - x["sec"]) > 30]
    if off:
        why.append("minutes off: " + ", ".join(f"{n} {d:+d}s" for n, d in off[:4]))
    wrong = [(x["name"], pm[p], x["pm"]) for p, x in box.items() if x["pm"] is not None and (onsec[p] or x["sec"]) and pm[p] != x["pm"]]
    if wrong:
        why.append("plus-minus off: " + ", ".join(f"{n} {a:+d} vs {b:+d}" for n, a, b in wrong[:4]))
    return me, units, ("; ".join(why) or None), {p: x["name"] for p, x in box.items()}, final


def full_names(season):
    """The club's roster for a season (aba/borac_rosters.json) as {box-score key: name to show}: 'Hunter Jelaun Hale'
    is 'Hale H.' in the box score and shows as 'Hunter Hale'; 'Đorđe Ćurčić M.' is 'Ćurčić M. Đ.' and stays whole."""
    R = json.load(open(os.path.join(HERE, "aba", "borac_rosters.json"), encoding="utf-8")).get(str(season), [])
    out = {}
    for n in R:
        p = n.split()
        if len(p) >= 3 and p[-1].endswith("."):
            out[key(f"{p[-2]} {p[-1]} {p[0][0]}.")] = n
        elif len(p) >= 2:
            out[key(f"{p[-1]} {p[0][0]}.")] = f"{p[0]} {p[-1]}"
    return out


def when(g):
    m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", g.get("when") or "")
    return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat() if m else ""


def main(root):
    nk = lambda n: re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode().lower())
    bios = json.load(open(os.path.join(root, "data", "bios.json")))
    espn = {nk(b["name"]): str(b["id"]) for b in bios if b.get("id")}
    fp = os.path.join(root, "data", "coachlineups.json")
    D = json.load(open(fp))
    # this script's seasons are all of his: replace them all (a key that changed goes)
    D["seasons"] = {k: v for k, v in D["seasons"].items() if v.get("coach") != COACH}
    for file, sz, season, league, dkey in RUNS:
        raw = json.load(gzip.open(os.path.join(HERE, "aba", file), "rt", encoding="utf-8"))
        if isinstance(raw, dict):      # the whole league's games: Borac's
            raw = [g for g in raw["games"] if g.get("pbp") is not None and any("borac" in (r[0] or "").lower() for r in g["box"][1][2:])]
        L = sorted((g for g in raw if g["season"] == sz), key=lambda g: (when(g), g["url"]))
        games, tot, byname, notplayed = [], {}, {}, 0
        full = full_names(sz)
        for g in L:
            me, units, why, nm, final = game(g)
            nm = {p: full.get(p, n) for p, n in nm.items()}
            if me is None and final is None:
                notplayed += 1
                continue
            head = g["pbp"][0]["rows"][0]
            opp = head[3] if me == 0 else head[0]
            gi = len(games)
            games.append({"id": g["url"].split("/")[2], "date": when(g), "opp": opp, "home": me == 0, "ok": not why})
            if why:
                print(f"  {season} {when(g)} v {opp}: left out ({why})")
                continue
            for five, (sec, fo, ag) in units.items():
                if len(five) != 5:
                    continue
                k5 = tuple(sorted(nk(nm[p]) for p in five))
                for p in five:
                    byname[nk(nm[p])] = nm[p]
                t = tot.setdefault(k5, [0, dict.fromkeys(K, 0), dict.fromkeys(K, 0), []])
                t[0] += sec
                for k in K:
                    t[1][k] += fo[k]; t[2][k] += ag[k]
                t[3].append(gi)
        ids = sorted({p for five in tot for p in five}, key=lambda p: byname[p])
        ix = {p: i for i, p in enumerate(ids)}
        players = [[byname[p], espn.get(p), None] for p in ids]
        units = [[sorted(ix[p] for p in five), float(sec), [fo[k] for k in K], [ag[k] for k in K], gl]
                 for five, (sec, fo, ag, gl) in sorted(tot.items(), key=lambda kv: -kv[1][0]) if sec > 0 or any(fo.values()) or any(ag.values())]
        D["seasons"][dkey] = {"coach": COACH, "league": league, "src": f"{league} play-by-play", "note": NOTE, "games": games, "players": players, "units": units}
        used = sum(1 for x in games if x["ok"])
        fo = {k: sum(u[2][i] for u in units) for i, k in enumerate(K)}
        ag = {k: sum(u[3][i] for u in units) for i, k in enumerate(K)}
        print(f"{season} {CLUB} ({league}): {used} of {len(games)} games used ({notplayed} not played), {len(units)} fives, {len(players)} players, "
              f"{sum(u[1] for u in units) / 60:.0f} min; for {fo['pts']} pts {fo['fgm']}/{fo['fga']} FG {fo['tpm']}/{fo['tpa']} 3P "
              f"{fo['ftm']}/{fo['fta']} FT {fo['oreb']}+{fo['dreb']} reb {fo['tov']} tov; against {ag['pts']} pts {ag['fgm']}/{ag['fga']} FG "
              f"{ag['oreb']}+{ag['dreb']} reb {ag['tov']} tov")
    for k, why in NONE.items():
        D["seasons"][k] = {"coach": COACH, "league": "Basketball League of Serbia", "none": why}
    if "--dry" not in sys.argv:
        tmp = fp + ".tmp"
        json.dump(D, open(tmp, "w"), separators=(",", ":"), ensure_ascii=False)
        os.replace(tmp, fp)


if __name__ == "__main__":
    main(sys.argv[1])
