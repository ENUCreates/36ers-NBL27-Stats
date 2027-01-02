#!/usr/bin/env python3
"""Lineups for the Head coaches tab's New Zealand NBL season - Will Lopez's Hawke's Bay Hawks 2026 - into
data/coachlineups.json next to the other leagues' (lineups_hist.py, lineups_gleague.py, lineups_bleague.py,
lineups_bbl.py, lineups_lnb.py, lineups_aba.py); each script replaces only its own seasons.

    python3 lineups_nznbl.py <repo_root> [--dry]

One-off. Source: the league's own match pages (nznbl.basketball, competition 47827), which carry each game's official
box score and play-by-play. The site can't be downloaded from a script here, so the club's 20 regular-season games were
read in a browser (2 Jan 2027) and saved as coaches/nznbl/hawks_2026.json.gz: per game date, teams, score, box = the two
box scores as shown (boxHead), tot = their totals rows, pbp = the play-by-play in the page's order
([side 0 home / 1 away / null, period, seconds left, text, score or null]). One game has no play-by-play there (13 June
v Franklin Bulls, an overtime win: its page never loads), so it can't be used.

Who is on the floor: the first period's play-by-play shows the starters (anyone who does something, or is taken off,
before being brought on), then every "Substitution in" / "Substitution out", which also records the changes made between
periods. Some entries were typed in late and sit after later ones: they go back to their own clock time, a live-ball
play ahead of the changes made at the stoppage. Those typed in after "Game end" are in the official box score in some
games and not in others, so the box score decides: they are left out only where it is reproduced without them and not
with them. Each stretch of game clock goes to the five on the floor, and every shot (a bare "made", or no action at all,
is a put-back: made or missed), free throw, rebound (players' only, as the box score's player rows count them) and
turnover (the team's own included) goes to the five on the floor for it (f) or against it (a).

A game counts only if the result reproduces the official box score: five on the floor for the club all game, both
teams' points equal to the final score, every one of the club's players' minutes within 30 seconds and plus-minus equal
to the box score's, and both teams' shots, free throws, players' rebounds and turnovers equal to it too. The others are
listed and left out ("ok": false; "np": no play-by-play to use), as on the NBL seasons.

Game time: 10-minute quarters, 5-minute overtimes.
"""
import bisect, collections, gzip, json, os, re, sys, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "nznbl", "hawks_2026.json.gz")
K = ("pts", "fga", "fgm", "tpa", "tpm", "fta", "ftm", "oreb", "dreb", "tov")
SITE, COACH, LEAGUE, DKEY = "Hawkes Bay Hawks", "will-lopez", "NZNBL", "2026|Hawke's Bay Hawks"
NOTE = ("the league's own play-by-play (nznbl.basketball match pages), which records every substitution, checked game by "
        "game against its official box scores (both teams' points, shots, free throws, rebounds and turnovers, and each of "
        "the club's players' minutes and +/-). Regular season only")
SHOT = re.compile(r"^([23])pt .+?( made)?$")


def secs(t):
    m, s = t.split(":")
    return int(m) * 60 + int(s)


def parts(text):
    """'22, Keanu Rasmussen, 2pt lay up made' -> ('22', 'Keanu Rasmussen', '2pt lay up made'); number 0 isn't shown;
    'Chase Jeter,' (no action) is a missed put-back; a team's entry has neither number nor name."""
    m = re.match(r"^(\d+), (.*)$", text)
    num, rest = (m.group(1), m.group(2)) if m else (None, text)
    if rest.endswith(","):
        return num, rest[:-1].strip(), ""
    p = rest.split(", ")
    if len(p) == 1:
        return (num, rest, "") if num else (None, None, rest)
    return num, ", ".join(p[:-1]), p[-1]


def in_order(ev):
    """One period's entries in game order: those typed in late (off the longest run of falling clocks) go back to
    their own time."""
    tails, idx, prev = [], [], [-1] * len(ev)
    for i, e in enumerate(ev):
        j = bisect.bisect_right(tails, -e[2])
        if j == len(tails):
            tails.append(-e[2]); idx.append(i)
        else:
            tails[j] = -e[2]; idx[j] = i
        prev[i] = idx[j - 1] if j else -1
    keep, k = set(), idx[-1] if idx else -1
    while k != -1:
        keep.add(k); k = prev[k]
    out = [e for i, e in enumerate(ev) if i in keep]
    for e in (e for i, e in enumerate(ev) if i not in keep):
        a = next((i for i, x in enumerate(out) if x[2] <= e[2]), len(out))
        b = a
        while b < len(out) and out[b][2] == e[2]:
            b += 1
        if not parts(e[3])[2].startswith(("Substitution", "Free throw")):
            b = next((i for i in range(a, b) if parts(out[i][3])[2].startswith("Substitution")), b)
        out.insert(b, e)
    return out, len(ev) - len(keep)


def game(g):
    """-> units {five numbers: [sec, f, a]}, why it can't be used or None, {number: name}, entries typed in late"""
    if not g["pbp"]:
        return {}, "no play-by-play on the league's site", {}, 0
    end = next(i for i, e in enumerate(g["pbp"]) if e[3] == "Game end")
    every = play(g, [e for e in g["pbp"] if e[1]])
    if every[1] and any(e[1] for e in g["pbp"][end:]):
        before = play(g, [e for e in g["pbp"][:end] if e[1]])
        if not before[1]:
            return before
    return every


def play(g, ev):
    me = 0 if g["home"] == SITE else 1
    box = {r[0]: {"name": r[1], "sec": secs(r[2]), "pm": int(r[23])} for r in g["box"][me]}
    periods, late = [], 0
    for q in range(1, max(e[1] for e in ev) + 1):
        x, n = in_order([e for e in ev if e[1] == q])
        periods.append((600 if q <= 4 else 300, x)); late += n
    names = {}
    for e in ev:
        if e[0] == me:
            num, name, _ = parts(e[3])
            if name:
                if num not in box or names.setdefault(num, name) != name or name.split()[-1] not in box[num]["name"]:
                    return {}, f"{num} {name} isn't who the box score has", {}, late
    came, start = set(), []
    for e in periods[0][1]:
        num, name, act = parts(e[3])
        if e[0] == me and name:
            if act == "Substitution in":
                came.add(num)
            elif num not in came and num not in start:
                start.append(num)
    if len(start) != 5:
        return {}, f"{len(start)} starters in the first period", {}, late
    on, units, why = set(start), {}, []
    onsec, pm, pts = collections.Counter(), collections.Counter(), [0, 0]
    Z = lambda: dict.fromkeys(K, 0)
    unit = lambda: units.setdefault(tuple(sorted(on, key=int)), [0.0, Z(), Z()])
    for pi, (length, evs) in enumerate(periods):
        clock = length
        for side, _, c, text, _ in evs + [[None, 0, 0, "", None]]:
            d = clock - min(c, clock)
            if d > 0:
                if len(on) != 5 and not why:
                    why.append(f"{len(on)} on the floor in period {pi + 1} with {clock:.0f}s left")
                for p in on:
                    onsec[p] += d
                unit()[0] += d
                clock -= d
            if side is None:
                continue
            num, name, act = parts(text)
            if act.startswith("Substitution"):
                if side == me:
                    (on.add if act.endswith("in") else on.discard)(num)
                continue
            u, made = unit()[1 if side == me else 2], 0
            m = SHOT.match(act)
            if m or (name and act in ("", "made")):
                three, ok = bool(m and m.group(1) == "3"), act.endswith("made")
                u["fga"] += 1; u["fgm"] += ok
                if three:
                    u["tpa"] += 1; u["tpm"] += ok
                made = (3 if three else 2) * ok
            elif act.startswith("Free throw"):
                made = int(act.endswith("made"))
                u["fta"] += 1; u["ftm"] += made
            elif act == "Offensive rebound" and name:
                u["oreb"] += 1
            elif act == "Defensive rebound" and name:
                u["dreb"] += 1
            elif act.startswith("Turnover"):
                u["tov"] += 1
            if made:
                u["pts"] += made; pts[side] += made
                for p in on:
                    pm[p] += made if side == me else -made
    if pts != g["score"]:
        why.append(f"points {pts} vs final score {g['score']}")
    off = [f"{x['name']} {onsec[p] - x['sec']:+.0f}s" for p, x in box.items() if abs(onsec[p] - x["sec"]) > 30]
    if off:
        why.append("minutes off: " + ", ".join(off[:4]))
    off = [f"{x['name']} {pm[p]:+d} vs {x['pm']:+d}" for p, x in box.items() if (onsec[p] or x["sec"]) and pm[p] != x["pm"]]
    if off:
        why.append("plus-minus off: " + ", ".join(off[:4]))
    for i, s in ((1, me), (2, 1 - me)):
        t, rows = g["tot"][s], g["box"][s]
        want = {"pts": t[0], "fgm": t[4], "fga": t[5], "tpm": t[7], "tpa": t[8], "ftm": t[10], "fta": t[11], "tov": t[19],
                "dreb": sum(int(r[17]) for r in rows), "oreb": sum(int(r[18]) for r in rows)}
        got = {k: sum(u[i][k] for u in units.values()) for k in K}
        off = [f"{k} {got[k]} vs {want[k]}" for k in K if got[k] != int(want[k])]
        if off:
            why.append(f"{'its' if i == 1 else 'the opponent' + chr(39) + 's'} box score: " + ", ".join(off))
    return units, "; ".join(why) or None, names, late


def main(root):
    nk = lambda n: re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode().lower())
    bios = json.load(open(os.path.join(root, "data", "bios.json"), encoding="utf-8"))
    espn = {nk(b["name"]): str(b["id"]) for b in bios if b.get("id")}
    raw = json.load(gzip.open(SRC, "rt", encoding="utf-8"))["games"]
    games, tot, byname, late = [], {}, {}, 0
    for g in sorted(raw, key=lambda g: (g["date"], g["time"])):
        units, why, names, n = game(g)
        home = g["home"] == SITE
        gi = len(games)
        games.append({"id": g["date"], "date": g["date"], "opp": g["away"] if home else g["home"], "home": home, "ok": not why})
        if not g["pbp"]:
            games[-1]["np"] = 1                  # the page says so, apart from games that don't reconcile
        if why:
            print(f"  {g['date']} v {games[-1]['opp']}: left out ({why})")
            continue
        late += n
        for five, (sec, fo, ag) in units.items():
            k5 = tuple(sorted(nk(names[p]) for p in five))
            byname.update({nk(names[p]): names[p] for p in five})
            t = tot.setdefault(k5, [0.0, dict.fromkeys(K, 0), dict.fromkeys(K, 0), []])
            t[0] += sec
            for k in K:
                t[1][k] += fo[k]; t[2][k] += ag[k]
            t[3].append(gi)
    ids = sorted(byname, key=lambda p: byname[p])
    ix = {p: i for i, p in enumerate(ids)}
    players = [[byname[p], espn.get(p), None] for p in ids]
    units = [[sorted(ix[p] for p in five), round(sec, 1), [fo[k] for k in K], [ag[k] for k in K], gl]
             for five, (sec, fo, ag, gl) in sorted(tot.items(), key=lambda kv: -kv[1][0]) if sec > 0 or any(fo.values()) or any(ag.values())]
    used = sum(x["ok"] for x in games)
    fo, ag = ({k: sum(u[j][i] for u in units) for i, k in enumerate(K)} for j in (2, 3))
    print(f"2026 Hawke's Bay Hawks ({LEAGUE}): {used} of {len(games)} games used, {late} late entries put back, {len(units)} fives, "
          f"{len(players)} players ({sum(1 for p in players if p[1])} with an NBL27 photo), {sum(u[1] for u in units) / 60:.0f} min; "
          f"for {fo['pts']} pts {fo['fgm']}/{fo['fga']} FG {fo['tpm']}/{fo['tpa']} 3P {fo['ftm']}/{fo['fta']} FT {fo['oreb']}+{fo['dreb']} reb "
          f"{fo['tov']} tov; against {ag['pts']} pts {ag['fgm']}/{ag['fga']} FG {ag['oreb']}+{ag['dreb']} reb {ag['tov']} tov")
    if "--dry" in sys.argv:
        return
    fp = os.path.join(root, "data", "coachlineups.json")
    D = json.load(open(fp, encoding="utf-8"))
    D["seasons"] = {k: v for k, v in D["seasons"].items() if v.get("coach") != COACH}
    D["seasons"][DKEY] = {"coach": COACH, "league": LEAGUE, "src": f"{LEAGUE} play-by-play", "note": NOTE, "games": games,
                          "players": players, "units": units}
    json.dump(D, open(fp + ".tmp", "w", encoding="utf-8"), separators=(",", ":"), ensure_ascii=False)
    os.replace(fp + ".tmp", fp)


if __name__ == "__main__":
    main(sys.argv[1])
