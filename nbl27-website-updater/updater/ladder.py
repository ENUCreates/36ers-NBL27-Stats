#!/usr/bin/env python3
"""Projected NBL27 final ladder -> data/ladder.json (the website's Projected ladder tab).

Built only from this site's own data (games, players, Player cards) and the NBL's own fixture (prod.rosetta.nbl.com.au,
the same API official.py reads). Deterministic: a fixed random seed, so the same data gives the same ladder.

  1. Team strength = point margin per game, adjusted for opponent and home court, with shooting luck taken out:
     - each team-game's expected 3-pointers and free throws come from the shooters who took them: every player's
       true 3P% / FT% is estimated from this season plus his past seasons on the Player cards (all leagues, older
       seasons count less, capped so a long career can't outweigh what he is doing now), plus the defence's small
       effect on 3P% allowed and the team's own shot-quality effect, each shrunk by how much they really vary;
     - luck = actual - expected (a made three is worth 2.6 points over a miss, which can be rebounded; a free
       throw 0.95); it is taken out of each game's margin before the ratings are fitted.
  2. Ratings: a Bayesian fit of those adjusted margins (team strength ~ N(0, tau^2), tau weighted by the data and a
     prior from typical NBL seasons), so a team's rating is pulled toward average by how few games it has played.
  3. The home edge for future games comes from the actual margins (shooting at home is part of playing at home).
     It is one number for the league, not one per team: over 1,399 NBL home games (2015-16 to 2025-26) the spread
     of true home advantage between clubs is too small to measure (best estimate under half a point a game; any
     one club's or one season's own figure is noise), so team-by-team figures would make the tips worse. What does
     change it is WHERE the game is (venue_edge): a game in a building that is another club's home (a neutral-venue
     round, or a derby in the arena both clubs call home) has no home edge. The 67 such games in those seasons were
     predicted better with none (margin error 5% lower; the listed home team did 1.9 points worse than with one).
  4. The rest of the season (every regular-season game in the NBL's fixture that is not yet in data/games.json) is
     played out SIMS times, each with team strengths drawn from their uncertainty and game margins ~ N(expected, sd).
     One exception: a game the NBL's fixture has as complete, with its final score, before its box score reaches
     data/games.json (ESPN hasn't published the box score, or a check held it) is not simulated: its result counts with
     the NBL's own score (status "nblResults"; the game's "scoreFrom": "nbl"). The team strengths use box scores only,
     so they take the game in when its box score arrives.
     A game the NBL has called off without a result ("postponed": true, the page's label) is still to be played: it
     stays in the simulation, isn't the current round's, and has who's available worked out as for a game after all
     the others until the NBL gives it a new date.
     Ladder order in each run: wins, then wins between the tied teams, then points difference in those games, then
     overall points difference.
  5. Projected record = the average wins, rounded so the ladder still adds up (largest remainder).
  6. Availability: for each game to come, both teams' strengths are adjusted for who is out or back compared with
     the games they were built on (availability.py: the injury list, calibrated on 1,458 past NBL games).
  7. Impact ratings: 40% of each expected margin to come is what the players expected to play say, 60% the team
     strengths above (W_IMP). A side's expected line-up is every player's rating on the Impact tab (data/impact.json,
     points per 100 possessions) weighted by his chance of playing and his expected minutes (availability.lineup_rating);
     the gap between the two line-ups, turned into points a game (K_IMP), plus the home edge is the ratings' own margin.
     Tested on 979 games of the eight seasons 2018-19 to 2025-26, 25 Dec 2026, everything refitted each week on earlier
     games only, both teams with 3+ games played, who took part known but not for how long: 617 winners right against 612
     for the team strengths alone (the home side won 541), log loss 0.6340 against 0.6359, better in five of the eight
     seasons. The gain is small enough to be luck (0.0019 a game, 95% range -0.0020 to +0.0058); shares from 30% to 50%
     did about the same, and the ratings alone picked more winners (624) but with worse chances (0.6386). Where the two
     picked the same winner (839 games) it won 65% of the time; where they didn't (124), the ratings' pick won 68.
     Without data/impact.json, or with too few rated players, a tip is the team strengths alone.
  8. Round by round: every game still to play gets a tip (chance the home team wins and expected margin, from the
     same model). When a game has been played, it keeps the last tip made before it; games played before tips were
     kept get a back-tested tip (the model fitted on only the games before that date). Tips are never re-done later.

Usage: python3 ladder.py <repo_root>        writes data/ladder.json (exit 0), or exits 1 and leaves the old file
"""
import collections, datetime, json, math, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
import official as O  # noqa: E402
import availability as AV  # noqa: E402

SYD = datetime.timezone(datetime.timedelta(hours=11))   # dates as the site uses them (NBL27 runs in AEDT)
SIMS, SEED = 100000, 27
W3, WFT = 2.6, 0.95                     # points per make above expectation: three (vs a miss), free throw
TAU3D, TAUCTX = 0.008, 0.010            # true spread between teams: 3P% allowed (defence), own shot quality
K3, KFT = 140, 30                       # league-average pseudo-attempts in each player's estimate
CAP3, CAPFT = 500, 200                  # most (weighted) past attempts a player's history counts as
DECAY = 0.85                            # weight of a past season per year back
TAU_PRIOR, TAU_LOGSD = 4.25, 0.35       # spread of true team strength in a typical NBL season (pts per game)
HCA_MU, HCA_SD = 2.5, 1.5               # prior for the home edge (pts)
W_IMP, K_IMP = 0.4, 0.8                 # the Impact ratings' share of a game's expected margin; points a game per point per 100
IMP_SINCE = "2026-12-25"                # the first tips made with them
TAUS = np.arange(1.5, 9.01, 0.25)
CALLED_OFF = {"cancelled", "canceled", "postponed", "abandoned"}     # the NBL API's match_status for a game not played


def load(root, name):
    return json.load(open(os.path.join(root, "data", name + ".json")))


def fixture():
    """Every NBL27 regular-season match from the NBL's API: [{home, away, date (Sydney), status, round, start}]."""
    lst = O.rget(f"nbl/matches/in/season/{O.ROSETTA_YEAR}?limit=400", tempfile.mkdtemp(), fresh=True)["data"]
    out = []
    for m in lst:
        if O.sv(m.get("match_type")).lower() != "regular":
            continue
        start = O.sv(m.get("start_time"))
        d = datetime.datetime.fromisoformat(start[:19]).replace(tzinfo=datetime.timezone.utc).astimezone(SYD)
        rnd = O.sv(m.get("round"))
        r = {"id": str(m.get("id")), "home": O.TEAMNAME.get(m["home_team"]["name"], m["home_team"]["name"]),
             "away": O.TEAMNAME.get(m["away_team"]["name"], m["away_team"]["name"]),
             "date": d.strftime("%Y-%m-%d"), "start": start, "status": O.sv(m.get("match_status")).lower(),
             "round": int(rnd) if rnd.isdigit() else None, "venue": O.sv((m.get("venue") or {}).get("name"))}
        hs, as_ = O.sv(m.get("home_score")), O.sv(m.get("away_score"))
        if r["status"] == "complete" and hs.isdigit() and as_.isdigit() and hs != as_:
            r["nblScore"] = [int(hs), int(as_)]          # the NBL's own final score (home, away)
        r["postponed"] = r["status"] in CALLED_OFF       # called off, no result: to be played on a date to come
        out.append(r)
    return sorted(drop_replaced(out), key=lambda r: r["start"])


def drop_replaced(fx):
    """The fixture without a postponed game the NBL has put back in as a new match (a new date on the same match simply
    isn't postponed any more): both clubs already have a full season of other games."""
    n = collections.Counter(t for r in fx if not r["postponed"] for t in (r["home"], r["away"]))
    full = max(n.values(), default=0)
    return [r for r in fx if not r["postponed"] or min(n[r["home"]], n[r["away"]]) < full]


def started(r, now_utc):
    """a fixture game that is under way or over by the NBL's fixture, or whose tip-off time has passed"""
    st = r.get("status") or ""
    return st in ("complete", "in_progress") or (st in ("", "scheduled") and (r.get("start") or "9") <= now_utc)


def venue_edge(fx):
    """Share of the home edge each fixture game gets, {fixture id: 1.0 or 0.0}: 0 where the venue is the main home
    venue of the away club (a derby in a shared arena, or the listed home team playing in the visitors' building)
    or of a third club (a neutral-venue round); 1 everywhere else, a club's other home venues included."""
    cnt = collections.defaultdict(collections.Counter)
    for r in fx:
        if r["venue"] and r["venue"] != "TBC":
            cnt[r["home"]][r["venue"]] += 1
    main = {t: c.most_common(1)[0][0] for t, c in cnt.items()}
    owners = collections.defaultdict(set)
    for t, v in main.items():
        owners[v].add(t)
    out = {}
    for r in fx:
        own = owners.get(r["venue"], set())
        out[r["id"]] = 0.0 if r["away"] in own or (own and r["home"] not in own) else 1.0
    return out


def career(b):
    """Weighted past-season makes/attempts from a Player card (NBL seasons, ESPN NBA/college, other leagues)."""
    c = collections.Counter()
    for h in (b.get("historyNBL") or []) + (b.get("history") or []) + (b.get("historyExtra") or []):
        try:
            yr = int(str(h.get("season"))[:4])
        except ValueError:
            continue
        w = DECAY ** max(0, 2026 - yr)
        tot = h.get("tot")
        for k in ("tpm", "tpa", "ftm", "fta"):
            v = tot.get(k) if tot else (h.get(k) or 0) * (h.get("gp") or 0)
            c[k] += w * (v or 0)
    return c


def rate(games, players, bios, TEAMS, edge=None):
    """Team ratings from these games only: posterior (mixture over tau) of each team's strength, the home edge and
    the game-to-game noise, plus the shooting-luck figures shown on the page. edge: {game id: share of the home
    edge that game had (venue_edge)}, 1 where not given."""
    ix = {t: i for i, t in enumerate(TEAMS)}
    N = len(TEAMS)
    # ---- shooting: league rates, player estimates, expected makes per team-game ----
    S = lambda k: sum(g[s][k] for g in games for s in ("home", "away"))
    lg3 = S("tpm") / S("tpa") if games else 0.345
    lgft = S("ftm") / S("fta") if games else 0.74
    s3m, s3a, sfm, sfa = (collections.Counter() for _ in range(4))
    for d in players:
        for Lp in d["teams"].values():
            for x in Lp:
                s3m[x["id"]] += x["tpm"]; s3a[x["id"]] += x["tpa"]; sfm[x["id"]] += x["ftm"]; sfa[x["id"]] += x["fta"]
    p3, pft = {}, {}
    for pid in s3a:
        c = career(bios.get(pid) or {})
        f3 = min(1.0, CAP3 / c["tpa"]) if c["tpa"] else 0
        fft = min(1.0, CAPFT / c["fta"]) if c["fta"] else 0
        p3[pid] = (f3 * c["tpm"] + s3m[pid] + K3 * lg3) / (f3 * c["tpa"] + s3a[pid] + K3)
        pft[pid] = (fft * c["ftm"] + sfm[pid] + KFT * lgft) / (fft * c["fta"] + sfa[pid] + KFT)
    Pg = {d["espnId"]: d for d in players}
    e0, ef = {}, {}
    for g in games:
        d = Pg[g["id"].replace("espn-", "")]
        for s in ("home", "away"):
            Lp = d["teams"][g[s]["team"]]
            e0[(g["id"], s)] = sum(x["tpa"] * p3[x["id"]] for x in Lp)
            ef[(g["id"], s)] = sum(x["fta"] * pft[x["id"]] for x in Lp)
    cal3 = S("tpm") / sum(e0.values()) if e0 else 1.0
    calft = S("ftm") / sum(ef.values()) if ef else 1.0
    k_of = lambda a, tau: tau ** 2 / (tau ** 2 + lg3 * (1 - lg3) / a) if a else 0.0
    dm, de, da, om, oe, oa = (collections.Counter() for _ in range(6))
    for g in games:
        for s, o in (("home", "away"), ("away", "home")):
            t, u = g[s]["team"], g[o]["team"]
            dm[u] += g[s]["tpm"]; de[u] += cal3 * e0[(g["id"], s)]; da[u] += g[s]["tpa"]
            om[t] += g[s]["tpm"]; oe[t] += cal3 * e0[(g["id"], s)]; oa[t] += g[s]["tpa"]
    def3 = {t: k_of(da[t], TAU3D) * (dm[t] - de[t]) / da[t] if da[t] else 0.0 for t in TEAMS}
    ctx3 = {t: k_of(oa[t], TAUCTX) * (om[t] - oe[t]) / oa[t] if oa[t] else 0.0 for t in TEAMS}

    rows, luck_t, gp_t = [], collections.Counter(), collections.Counter()
    shoot = {t: collections.Counter() for t in TEAMS}
    for g in games:
        luck = {}
        for s, o in (("home", "away"), ("away", "home")):
            t, u = g[s]["team"], g[o]["team"]
            x3 = cal3 * e0[(g["id"], s)] + g[s]["tpa"] * (def3[u] + ctx3[t])
            xft = calft * ef[(g["id"], s)]
            luck[s] = W3 * (g[s]["tpm"] - x3) + WFT * (g[s]["ftm"] - xft)
            shoot[t]["tpm"] += g[s]["tpm"]; shoot[t]["tpa"] += g[s]["tpa"]; shoot[t]["x3"] += x3
            shoot[u]["otpm"] += g[s]["tpm"]; shoot[u]["otpa"] += g[s]["tpa"]; shoot[u]["ox3"] += x3
            shoot[t]["ftm"] += g[s]["ftm"]; shoot[t]["fta"] += g[s]["fta"]; shoot[t]["xft"] += xft
            shoot[u]["oftm"] += g[s]["ftm"]; shoot[u]["ofta"] += g[s]["fta"]; shoot[u]["oxft"] += xft
        h, a = g["home"]["team"], g["away"]["team"]
        luck_t[h] += luck["home"] - luck["away"]; luck_t[a] += luck["away"] - luck["home"]
        gp_t[h] += 1; gp_t[a] += 1
        m = g["home"]["pts"] - g["away"]["pts"]
        rows.append((ix[h], ix[a], m, m - luck["home"] + luck["away"], (edge or {}).get(g["id"], 1.0)))

    # ---- ratings ----
    G = len(rows)
    X = np.zeros((max(G, 1), N + 1))
    for k, (h, a, *_r) in enumerate(rows):
        X[k, h] = 1; X[k, a] = -1; X[k, N] = _r[-1]
    y_raw = np.array([r[2] for r in rows] or [0.0], float)
    y_adj = np.array([r[3] for r in rows] or [0.0], float)
    if not G:
        X[:] = 0

    def post(y, tau, sig):
        P0 = np.diag([1 / tau ** 2] * N + [1 / HCA_SD ** 2])
        m0 = np.array([0.0] * N + [HCA_MU])
        C = np.linalg.inv(X.T @ X / sig ** 2 + P0)
        return C @ (X.T @ y / sig ** 2 + P0 @ m0), C

    def ll(y, tau, sig):
        Sg = X @ np.diag([tau ** 2] * N + [HCA_SD ** 2]) @ X.T + sig ** 2 * np.eye(X.shape[0])
        d = y - X @ np.array([0.0] * N + [HCA_MU])
        return -0.5 * (np.linalg.slogdet(Sg)[1] + d @ np.linalg.solve(Sg, d))

    # game-to-game noise of the adjusted and the actual margins (fitted jointly with the spread of strength)
    sig_adj = max(((t, s) for t in TAUS for s in np.arange(5, 16.01, 0.25)), key=lambda z: ll(y_adj, *z))[1] if G >= 20 else 8.0
    sig_raw = max(((t, s) for t in TAUS for s in np.arange(8, 18.01, 0.25)), key=lambda z: ll(y_raw, *z))[1] if G >= 20 else 13.0
    lp = np.array([ll(y_adj, t, sig_adj) - 0.5 * ((math.log(t) - math.log(TAU_PRIOR)) / TAU_LOGSD) ** 2 - math.log(t) for t in TAUS])
    wt = np.exp(lp - lp.max()); wt /= wt.sum()
    POST = [post(y_adj, t, sig_adj) for t in TAUS]
    mu = sum(w * p[0] for w, p in zip(wt, POST))
    tau_m = float((wt * TAUS).sum())
    mr, Cr = post(y_raw, tau_m, sig_raw)
    hca, hca_sd = float(mr[N]), float(math.sqrt(Cr[N, N]))
    return {"ix": ix, "N": N, "mu": mu, "POST": POST, "wt": wt, "hca": hca, "hca_sd": hca_sd, "sig_raw": float(sig_raw),
            "sig_adj": float(sig_adj), "tau_m": tau_m, "luck_t": luck_t, "gp_t": gp_t, "shoot": shoot, "lg3": lg3, "lgft": lgft}


def predict(M, home, away, extra=0.0, f=1.0):
    """Chance the home team wins and its expected margin: the posterior mixture of (home - away strength + home edge
    * f, the venue's share of it + extra, the availability adjustment) plus the game-to-game noise, worked out exactly
    (the season simulation draws from the same model)."""
    i, j = M["ix"][home], M["ix"][away]
    p = m = 0.0
    for w, (mk, Ck) in zip(M["wt"], M["POST"]):
        d = mk[i] - mk[j] + f * M["hca"] + extra
        v = Ck[i, i] + Ck[j, j] - 2 * Ck[i, j] + (f * M["hca_sd"]) ** 2 + M["sig_raw"] ** 2
        p += w * 0.5 * (1 + math.erf(d / math.sqrt(2 * v)))
        m += w * d
    return p, m


def with_impact(M, home, away, extra, f, lh, la):
    """The Impact ratings' say in one game. lh, la: the two expected line-ups' ratings per 100 possessions (home, away).
    -> (points to add to the team strengths' expected margin, that margin, the ratings' own margin)"""
    team = predict(M, home, away, extra, f)[1]
    ratings = K_IMP * (lh - la) + f * M["hca"]
    return W_IMP * (ratings - team), team, ratings


def impact_ratings(root):
    """{player id: his NBL27 rating, points per 100 possessions} from data/impact.json, and the date it runs through"""
    fp = os.path.join(root, "data", "impact.json")
    if not os.path.exists(fp):
        return None, None
    d = json.load(open(fp))
    P = (d["seasons"].get("2026-27") or {}).get("players") or []
    return {p["e"]: p["o"] + p["d"] for p in P if p.get("e")} or None, d["status"].get("through")


def build(games, players, bios, fx, prev=None, injuries=None, roster=None, impact=None):
    TEAMS = sorted({t for r in fx for t in (r["home"], r["away"])})
    ix = {t: i for i, t in enumerate(TEAMS)}
    N = len(TEAMS)
    # each played game is one fixture match: same home and away teams, the nearest date (within 2 days)
    day = lambda s: datetime.date.fromisoformat(s)
    match_of = {}                               # fixture index -> the game in games.json
    for g in sorted(games, key=lambda g: g["date"]):
        c = [k for k, r in enumerate(fx) if k not in match_of and r["home"] == g["home"]["team"] and r["away"] == g["away"]["team"]
             and abs((day(r["date"]) - day(g["date"])).days) <= 2]
        if not c:
            raise RuntimeError(f"{g['date']} {g['away']['team']} at {g['home']['team']} is not in the NBL's fixture")
        match_of[min(c, key=lambda k: abs((day(fx[k]["date"]) - day(g["date"])).days))] = g
    sched = [r for k, r in enumerate(fx) if k not in match_of]
    late = [r for r in sched if r["status"] == "complete"]
    # finished by the NBL's fixture, with its final score, but not in this site's box scores yet (ESPN hasn't
    # published the box score, or a check held the game): the result counts on the ladder with the NBL's own score
    # and the game isn't simulated; the team strengths use box scores only, so they add it when its box score arrives
    res = [r for r in late if r.get("nblScore")]
    res_ids = {r["id"] for r in res}
    sched = [r for r in sched if r["id"] not in res_ids]
    late = [r for r in late if r["id"] not in res_ids]          # finished, no result to count: still simulated
    total_games = len(fx)

    VE = venue_edge(fx)
    edge = {g["id"]: VE[fx[k]["id"]] for k, g in match_of.items()}       # played games: game id -> share of the edge
    M = rate(games, players, bios, TEAMS, edge)
    mu, POST, wt, hca, hca_sd, sig_raw, sig_adj, tau_m = (M[k] for k in ("mu", "POST", "wt", "hca", "hca_sd", "sig_raw", "sig_adj", "tau_m"))
    luck_t, gp_t, shoot, lg3, lgft = (M[k] for k in ("luck_t", "gp_t", "shoot", "lg3", "lgft"))

    # ---- current records ----
    W, L, PF, PA, GP = (collections.Counter() for _ in range(5))
    known = collections.defaultdict(lambda: [0, 0.0])
    close = collections.defaultdict(lambda: [0, 0])
    for h, a, hp, ap in ([(g["home"]["team"], g["away"]["team"], g["home"]["pts"], g["away"]["pts"]) for g in games]
                         + [(r["home"], r["away"], *r["nblScore"]) for r in res]):
        PF[h] += hp; PA[h] += ap; PF[a] += ap; PA[a] += hp; GP[h] += 1; GP[a] += 1
        (W if hp > ap else L)[h] += 1; (W if ap > hp else L)[a] += 1
        i, j = ix[h], ix[a]
        known[(i, j)][0] += hp > ap; known[(j, i)][0] += ap > hp
        known[(i, j)][1] += hp - ap; known[(j, i)][1] += ap - hp
        if abs(hp - ap) <= 5:
            close[h][0 if hp > ap else 1] += 1; close[a][0 if ap > hp else 1] += 1

    # ---- simulate ----
    rng = np.random.default_rng(SEED)
    ti = rng.choice(len(TAUS), size=SIMS, p=wt)
    R = np.zeros((SIMS, N + 1))
    for k in range(len(TAUS)):
        sel = np.where(ti == k)[0]
        if len(sel):
            R[sel] = rng.multivariate_normal(POST[k][0], POST[k][1], size=len(sel))
    R[:, N] = rng.normal(hca, hca_sd, size=SIMS)
    # who's available for each game to come (availability.py): points added to each side's strength
    V, _lg40 = AV.values(games, players, roster)
    tdates = collections.defaultdict(list)
    for g in games:
        for s in ("home", "away"):
            tdates[g[s]["team"]].append(g["date"])
    # a postponed game has no date yet: worked out as for a game after all the others (and never as the next one)
    sched.sort(key=lambda r: r.get("postponed", False))
    end = {"date": max(r["date"] for r in fx), "round": max(r["round"] or 0 for r in fx)}
    ratings, through = impact or (None, None)
    ADJ = AV.adjust(V, injuries, [{**r, **end} if r.get("postponed") else r for r in sched], tdates, ratings)
    # the Impact ratings' share of each expected margin (0 where a line-up can't be rated)
    IMP = [with_impact(M, r["home"], r["away"], a["h"][0] - a["a"][0], VE[r["id"]], a["h"][2]["r"], a["a"][2]["r"])
           if a["h"][2] and a["a"][2] else None for r, a in zip(sched, ADJ)]
    adjd = np.array([a["h"][0] - a["a"][0] + (i[0] if i else 0.0) for a, i in zip(ADJ, IMP)], float)
    sh = np.array([ix[r["home"]] for r in sched], int); sa = np.array([ix[r["away"]] for r in sched], int)
    wins = np.tile(np.array([W[t] for t in TEAMS], float), (SIMS, 1))
    pdiff = np.tile(np.array([PF[t] - PA[t] for t in TEAMS], float), (SIMS, 1))
    marg = np.zeros((SIMS, 0))
    if len(sched):
        vf = np.array([VE[r["id"]] for r in sched], float)
        marg = R[:, sh] - R[:, sa] + R[:, [N]] * vf + adjd + rng.normal(0, sig_raw, size=(SIMS, len(sched)))
        marg = np.where(np.abs(marg) < 0.5, np.where(marg >= 0, 0.5, -0.5), marg)     # no draws
        hw = marg > 0
        for k in range(len(sched)):
            wins[:, sh[k]] += hw[:, k]; wins[:, sa[k]] += ~hw[:, k]
            pdiff[:, sh[k]] += marg[:, k]; pdiff[:, sa[k]] -= marg[:, k]
    pairs_k = collections.defaultdict(list)
    for k in range(len(sched)):
        pairs_k[(sh[k], sa[k])].append(k)
    pos = np.zeros((SIMS, N), int)
    for s in range(SIMS):
        w = wins[s]
        order = sorted(range(N), key=lambda i: -w[i])
        out, k0 = [], 0
        while k0 < N:
            grp = [i for i in order if w[i] == w[order[k0]]]
            if len(grp) > 1:
                def tie(i):
                    hw_, hd = 0, 0.0
                    for j in grp:
                        if j == i:
                            continue
                        hw_ += known[(i, j)][0]; hd += known[(i, j)][1]
                        for k in pairs_k.get((i, j), ()):
                            hw_ += marg[s, k] > 0; hd += marg[s, k]
                        for k in pairs_k.get((j, i), ()):
                            hw_ += marg[s, k] < 0; hd -= marg[s, k]
                    return (-hw_, -hd, -pdiff[s, i])
                grp.sort(key=tie)
            out += grp; k0 += len(grp)
        for p, i in enumerate(out):
            pos[s, i] = p + 1

    # ---- summary ----
    games_per = {t: sum(1 for r in fx if t in (r["home"], r["away"])) for t in TEAMS}
    mw = wins.mean(0)
    fl = np.floor(mw + 1e-9).astype(int)
    need = int(total_games - fl.sum())
    for i in np.argsort(-(mw - fl), kind="stable")[:max(0, need)]:
        fl[i] += 1
    poss = [0.5 * sum(g[s]["fga"] - g[s]["oreb"] + g[s]["tov"] + 0.44 * g[s]["fta"] for s in ("home", "away")) for g in games]
    pace = float(np.mean(poss)) if poss else 80.0
    rank = sorted(range(N), key=lambda i: (-fl[i], -mw[i]))
    rem_opp = {t: float(np.mean([mu[ix[r["away"]]] if r["home"] == t else mu[ix[r["home"]]] for r in sched if t in (r["home"], r["away"])]))
               if any(t in (r["home"], r["away"]) for r in sched) else None for t in TEAMS}
    hard = sorted([t for t in TEAMS if rem_opp[t] is not None], key=lambda t: -rem_opp[t])
    r3 = lambda v: round(float(v), 3)
    teams = []
    for p, i in enumerate(rank):
        t = TEAMS[i]
        lo, hi = np.percentile(wins[:, i], [10, 90])
        sc = shoot[t]
        left = [r for r in sched if t in (r["home"], r["away"])]
        teams.append({
            "team": t, "pos": p + 1, "now": [W[t], L[t]], "proj": [int(fl[i]), games_per[t] - int(fl[i])],
            "expW": round(float(mw[i]), 2), "range": [int(round(lo)), int(round(hi))],
            "top2": r3((pos[:, i] <= 2).mean()), "top6": r3((pos[:, i] <= 6).mean()),
            "posProb": [r3(v) for v in np.bincount(pos[:, i], minlength=N + 1)[1:] / SIMS],
            "avgPos": round(float(pos[:, i].mean()), 2),
            "rating": round(float(mu[i]), 2), "net100": round(float(100 * mu[i] / pace), 1),
            "margin": round((PF[t] - PA[t]) / GP[t], 1) if GP[t] else None,
            "luck": round(luck_t[t] / gp_t[t], 2) if gp_t[t] else None,
            "shoot": {"tp": r3(sc["tpm"] / sc["tpa"]) if sc["tpa"] else None, "xtp": r3(sc["x3"] / sc["tpa"]) if sc["tpa"] else None,
                      "otp": r3(sc["otpm"] / sc["otpa"]) if sc["otpa"] else None, "oxtp": r3(sc["ox3"] / sc["otpa"]) if sc["otpa"] else None,
                      "ft": r3(sc["ftm"] / sc["fta"]) if sc["fta"] else None, "xft": r3(sc["xft"] / sc["fta"]) if sc["fta"] else None,
                      "oft": r3(sc["oftm"] / sc["ofta"]) if sc["ofta"] else None, "oxft": r3(sc["oxft"] / sc["ofta"]) if sc["ofta"] else None},
            "close": close[t], "left": len(left), "leftHome": sum(r["home"] == t for r in left),
            "runHome": round(rem_opp[t], 2) if rem_opp[t] is not None else None,
            "runHomeRank": hard.index(t) + 1 if t in hard else None,
        })
    status = {
        "computedAt": datetime.datetime.now(SYD).isoformat(timespec="seconds"),
        "lastGame": max([g["date"] for g in games] + [r["date"] for r in res], default=None),
        "gamesPlayed": len(games) + len(res), "gamesLeft": len(sched), "totalGames": total_games,
        "finishedNotInData": [f"{r['date']} {r['away']} at {r['home']}" for r in late],
        "nblResults": [f"{r['date']} {r['away']} at {r['home']} {r['nblScore'][1]}-{r['nblScore'][0]}" for r in res],
        "sims": SIMS, "seed": SEED, "homeEdge": round(hca, 2), "homeEdgeSd": round(hca_sd, 2),
        "gameSd": float(sig_raw), "adjGameSd": float(sig_adj), "tau": round(tau_m, 2), "pace": round(pace, 1),
        "lg3": r3(lg3), "lgft": r3(lgft),
        "source": "This site's box scores and Player cards; the remaining fixture, and the final score of any finished game "
                  "whose box score isn't in this site's data yet, from the NBL's own API (prod.rosetta.nbl.com.au)",
        "method": ["Team strength = point margin per game adjusted for opponent and home court, with shooting luck taken out",
                   "Shooting luck = 3s and free throws made minus expected: every shooter's estimated true 3P% / FT% "
                   "(this season plus his past seasons on the Player cards), the defence's small effect on 3P% allowed "
                   "and the team's own shot-quality effect",
                   "Ratings pulled toward average by how few games each team has played",
                   f"The {len(sched)} remaining games played out {SIMS:,} times; projected record = average wins, "
                   "rounded so the ladder adds up",
                   "Results: this site's box scores; a game the NBL has as finished before its box score is in this "
                   "site's data counts with the NBL's own final score (its box score joins the team strengths when it arrives)",
                   "Home edge: one figure for the league (clubs' true home advantages differ by too little to measure), "
                   "and none where the game is in another club's home building: a neutral-venue round or a shared-arena derby",
                   "Ladder ties: wins, then wins between the tied teams, then points difference in those games, then overall",
                   "Availability: each game to come adjusts both teams for who is out or back compared with the games "
                   "their strength is built on (availability.py, calibrated on 1,458 NBL games 2015-26)",
                   f"Impact ratings: {W_IMP:.0%} of each expected margin comes from the Impact ratings of the players "
                   "expected to play, weighted by their minutes; the rest from the team strengths"],
        "impact": {"share": W_IMP, "k": K_IMP, "through": through, "since": IMP_SINCE, "games": sum(i is not None for i in IMP)},
    }
    # ---- round by round: a tip for every game still to play; for every game played, the tip made before it ----
    # A game played since the last run keeps the last tip made before it (that run's prediction, from data that did
    # not include the game). A game played before tips were kept gets a back-tested tip: the same model fitted on
    # only the games played before that game's date. Tips of played games are never recomputed, and neither is the
    # tip of a game that has tipped off but isn't in this site's data yet (tipAt: when that tip was made).
    adj_of = {r["id"]: (a, i) for r, a, i in zip(sched, ADJ, IMP)}
    prev_g = {x["id"]: x for x in ((prev or {}).get("games") or []) if x.get("id")}
    prev_at = ((prev or {}).get("status") or {}).get("computedAt")
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    out_games, need_bt = [], collections.defaultdict(list)
    for k, r in enumerate(fx):
        e = {"id": r["id"], "round": r["round"], "start": r["start"], "date": r["date"], "venue": r["venue"],
             "home": r["home"], "away": r["away"]}
        if VE[r["id"]] != 1.0:
            e["edge"] = VE[r["id"]]             # share of the home edge at this venue (left out where it is all of it)
        g = match_of.get(k)
        pg = prev_g.get(r["id"])
        if r.get("postponed") and not g:
            e["postponed"] = True
        if g or r["id"] in res_ids:
            if g:
                e["hs"], e["as"] = g["home"]["pts"], g["away"]["pts"]
            else:                               # the NBL's final score; the box score isn't in this site's data yet
                (e["hs"], e["as"]), e["scoreFrom"] = r["nblScore"], "nbl"
            if pg and pg.get("hs") is None and pg.get("pHome") is not None:
                e["tip"] = {"p": pg["pHome"], "m": pg["margin"], "at": pg.get("tipAt") or prev_at, "src": "live"}
                if pg.get("imp"):               # made with the Impact ratings: the two margins it was mixed from
                    e["tip"]["imp"] = [pg["imp"]["team"], pg["imp"]["ratings"]]
            elif pg and pg.get("tip"):
                e["tip"] = dict(pg["tip"])
            else:
                need_bt[g["date"] if g else r["date"]].append(e)
        elif pg and pg.get("hs") is None and pg.get("pHome") is not None and started(r, now_utc):
            # under way, or over but not in this site's data yet (it settles first, or a check held it): the tip
            # made before tip-off stands, with who's available as it was then - never a tip made after tip-off
            e["pHome"], e["margin"] = pg["pHome"], pg["margin"]
            for x in ("avail", "imp"):
                if pg.get(x) is not None:
                    e[x] = pg[x]
            e["tipAt"] = pg.get("tipAt") or prev_at
        else:
            a, i = adj_of.get(r["id"]) or ({"h": (0.0, [], None), "a": (0.0, [], None)}, None)
            pr, mg = predict(M, r["home"], r["away"], a["h"][0] - a["a"][0] + (i[0] if i else 0.0), VE[r["id"]])
            e["pHome"], e["margin"] = round(float(pr), 4), round(float(mg), 2)
            e["avail"] = {"h": a["h"][0], "a": a["a"][0], "hp": a["h"][1], "ap": a["a"][1]}
            if i:
                e["imp"] = {"share": W_IMP, "team": round(float(i[1]), 2), "ratings": round(float(i[2]), 2),
                            "h": round(K_IMP * a["h"][2]["r"], 2), "a": round(K_IMP * a["a"][2]["r"], 2),
                            "hp": a["h"][2]["top"], "ap": a["a"][2]["top"]}
        out_games.append(e)
    for d, lst in sorted(need_bt.items()):
        Md = rate([g for g in games if g["date"] < d], [x for x in players if x["date"] < d], bios, TEAMS, edge)
        for e in lst:
            pr, mg = predict(Md, e["home"], e["away"], 0.0, VE[e["id"]])
            e["tip"] = {"p": round(float(pr), 4), "m": round(float(mg), 2), "at": d, "src": "backtest",
                        "games": sum(1 for g in games if g["date"] < d)}
    rec = {"live": [0, 0], "backtest": [0, 0], "impact": [0, 0]}     # impact: the live tips made with the Impact ratings
    for e in out_games:
        t = e.get("tip")
        if t and e.get("hs") is not None:
            t["ok"] = bool((t["p"] >= 0.5) == (e["hs"] > e["as"]))
            for x in [t["src"]] + (["impact"] if t.get("imp") else []):
                rec[x][0] += int(t["ok"]); rec[x][1] += 1
    status["tips"] = rec
    status["injuries"] = {"listRead": ((injuries or {}).get("status") or {}).get("listRead"), "bGS": AV.B_GS, "bRepl": AV.B_REPL,
                          "k": AV.K, "since": "2026-11-08"}
    status["currentRound"] = next((e["round"] for e in out_games if e.get("hs") is None and not e.get("postponed")), None)
    return {"status": status, "teams": teams, "games": out_games}


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    try:
        fp = os.path.join(root, "data", "ladder.json")
        prev = json.load(open(fp)) if os.path.exists(fp) else None
        fi = os.path.join(root, "data", "injuries.json")
        injuries = json.load(open(fi)) if os.path.exists(fi) else None
        fr = os.path.join(root, "data", "roster.json")          # the NBL's current squads (saved by the daily update)
        roster = json.load(open(fr)) if os.path.exists(fr) else None
        doc = build(load(root, "games"), load(root, "players"), {b["id"]: b for b in load(root, "bios")}, fixture(), prev, injuries, roster,
                    impact_ratings(root))
    except Exception as ex:
        print("ladder: not rebuilt, previous projection kept:", repr(ex))
        sys.exit(1)
    out = os.path.join(root, "data", "ladder.json")          # write a copy, then swap it in (never half a file)
    with open(out + ".tmp", "w") as f:
        json.dump(doc, f, separators=(",", ":"))
    os.replace(out + ".tmp", out)
    st = doc["status"]
    tp = st["tips"]
    print(f"ladder: {st['gamesPlayed']} games played, {st['gamesLeft']} simulated {SIMS:,} times; home edge "
          f"{st['homeEdge']:+.2f}; " + ", ".join(f"{t['pos']}. {t['team']} {t['proj'][0]}-{t['proj'][1]}" for t in doc["teams"])
          + f"; tips right: live {tp['live'][0]}/{tp['live'][1]} (with the Impact ratings {tp['impact'][0]}/{tp['impact'][1]}), "
          f"back-tested {tp['backtest'][0]}/{tp['backtest'][1]}; Impact ratings in {st['impact']['games']} of {st['gamesLeft']} games to come"
          + "".join(f"; postponed, no new date yet: {e['away']} at {e['home']} ({e['date']})" for e in doc["games"] if e.get("postponed")))


if __name__ == "__main__":
    main()
