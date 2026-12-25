"""Official NBL numbers, from the league's own box scores.

The nblR project (github.com/JaseZiv/nblr_data, by Jason Zivkovic) republishes the NBL's official match data as
GitHub release files, refreshed about once a week:
  box_player/box_player.rds       every player's official box-score line, every game since 2015-16 (NBL27 included)
  box_team/box_team.rds           official team totals (team rebounds and team turnovers included)
  match_results/results_wide.rds  match list: season, REGULAR / FINALS, status, tip-off time (UTC)
  csvs/nbl_player_bios.rds        official player profiles up to 2024-25: date of birth, height (cm), weight (kg), nationality
This module downloads them and provides:
  pair()       our ESPN player ids <-> the official players (same NBL27 game and team; same name, or a close spelling
               with an identical scoring line)
  compare()    our ESPN-built NBL27 box scores vs the official ones -> corrections (the league's figure wherever its box
               score is complete), and the official line of any player who was on the floor but isn't in our box score
  docs()       a game's documents from the official box score alone, for a game ESPN has no usable box score for
  history()    every player's earlier NBL regular seasons (per-game averages from the official game lines)
  bios()       official profile fields
Needs pyreadr (pip install pyreadr).

Usage (report only, changes nothing): python3 official.py <repo_root>
"""
import os, sys, json, re, subprocess, unicodedata, datetime, difflib, time, tempfile
from zoneinfo import ZoneInfo

SYD = ZoneInfo("Australia/Sydney")
REL = "https://github.com/JaseZiv/nblr_data/releases/download/"
FILES = {"box": "box_player/box_player.rds", "team": "box_team/box_team.rds",
         "res": "match_results/results_wide.rds", "bios": "csvs/nbl_player_bios.rds"}
TEAMNAME = {"NZ Breakers": "New Zealand Breakers", "The Hawks": "Illawarra Hawks"}   # official name -> this site's name
CUR = "2026-2027"
STAT = (("pts", "points"), ("fgm", "field_goals_made"), ("fga", "field_goals_attempted"), ("tpm", "three_pointers_made"),
        ("tpa", "three_pointers_attempted"), ("ftm", "free_throws_made"), ("fta", "free_throws_attempted"),
        ("oreb", "rebounds_offensive"), ("dreb", "rebounds_defensive"), ("ast", "assists"), ("stl", "steals"),
        ("blk", "blocks"), ("tov", "turnovers"), ("pf", "fouls_personal"))
SCORING = ("pts", "fgm", "fga", "tpm", "tpa", "ftm", "fta")
# The league's box score settles every figure in a game where it's complete (full()). Where it isn't, only these counts,
# which can't change the score, take its value when a player's points, shooting and +/- agree.
FIX = ("ast", "tov", "oreb", "dreb", "stl", "blk")
OURS = {f for f, _ in STAT} | {"pm"}
NICK = {"mitch": "mitchell", "matt": "matthew", "nick": "nicholas", "will": "william", "sam": "samuel", "tom": "thomas",
        "tommy": "thomas", "josh": "joshua", "chris": "christopher", "dan": "daniel", "danny": "daniel", "mike": "michael",
        "alex": "alexander", "ben": "benjamin", "jake": "jacob", "tim": "timothy", "zac": "zachary", "zach": "zachary",
        "nate": "nathan", "jon": "jonathan", "tony": "anthony", "andy": "andrew", "rob": "robert", "jim": "james",
        "jimmy": "james", "joe": "joseph", "dave": "david", "steve": "steven", "pat": "patrick", "lachie": "lachlan",
        "cam": "cameron", "fred": "frederick", "freddie": "frederick", "harry": "harrison", "jono": "jonathan"}
# earlier official names of players whose name changed in the official box scores: current name key -> earlier keys.
# Each one checked by hand against the player's other records before it was added.
ALIAS = {"izayahleafa": {"izayahmauriohooholeafa"}}   # 2020-21 South East Melbourne box scores: "Izayah Mauriohooho-Le Afa"
COUNTRY = {"AUSTRALIA": ("Australia", "AU"), "NEW ZEALAND": ("New Zealand", "NZ"), "UNITED STATES": ("United States", "US"),
           "UNITED STATES OF AMERICA": ("United States", "US"), "CANADA": ("Canada", "CA"), "SUDAN": ("Sudan", "SD"),
           "SOUTH SUDAN": ("South Sudan", "SS"), "FRANCE": ("France", "FR"), "CHINA": ("China", "CN"), "GERMANY": ("Germany", "DE"),
           "JAPAN": ("Japan", "JP"), "BRAZIL": ("Brazil", "BR"), "PHILIPPINES": ("Philippines", "PH"), "MEXICO": ("Mexico", "MX"),
           "SENEGAL": ("Senegal", "SN"), "SPAIN": ("Spain", "ES"), "TRINIDAD AND TOBAGO": ("Trinidad and Tobago", "TT"),
           "SWEDEN": ("Sweden", "SE"), "LITHUANIA": ("Lithuania", "LT"), "NIGERIA": ("Nigeria", "NG"), "INDIA": ("India", "IN"),
           "RUSSIAN FEDERATION": ("Russia", "RU"), "RUSSIA": ("Russia", "RU"), "SERBIA": ("Serbia", "RS"), "CROATIA": ("Croatia", "HR"),
           "GREECE": ("Greece", "GR"), "ITALY": ("Italy", "IT"), "TURKEY": ("Turkey", "TR"), "ISRAEL": ("Israel", "IL"),
           "LATVIA": ("Latvia", "LV"), "SLOVENIA": ("Slovenia", "SI"), "MONTENEGRO": ("Montenegro", "ME"), "CAMEROON": ("Cameroon", "CM"),
           "GHANA": ("Ghana", "GH"), "KENYA": ("Kenya", "KE"), "FIJI": ("Fiji", "FJ"), "SAMOA": ("Samoa", "WS"), "TONGA": ("Tonga", "TO"),
           "PAPUA NEW GUINEA": ("Papua New Guinea", "PG"), "UNITED KINGDOM": ("United Kingdom", "GB"), "GREAT BRITAIN": ("Great Britain", "GB"),
           "ENGLAND": ("England", "GB"), "IRELAND": ("Ireland", "IE"), "NETHERLANDS": ("Netherlands", "NL"), "BELGIUM": ("Belgium", "BE"),
           "PUERTO RICO": ("Puerto Rico", "PR"), "DOMINICAN REPUBLIC": ("Dominican Republic", "DO"), "JAMAICA": ("Jamaica", "JM"),
           "BAHAMAS": ("Bahamas", "BS"), "ARGENTINA": ("Argentina", "AR"), "VENEZUELA": ("Venezuela", "VE"), "SOUTH KOREA": ("South Korea", "KR"),
           "KOREA": ("South Korea", "KR"), "TAIWAN": ("Taiwan", "TW"), "CHINESE TAIPEI": ("Chinese Taipei", "TW"), "LEBANON": ("Lebanon", "LB"),
           "IRAN": ("Iran", "IR"), "JORDAN": ("Jordan", "JO"), "EGYPT": ("Egypt", "EG"), "SOUTH AFRICA": ("South Africa", "ZA"),
           "ETHIOPIA": ("Ethiopia", "ET"), "UGANDA": ("Uganda", "UG"), "CONGO": ("Congo", "CG"), "DR CONGO": ("DR Congo", "CD"),
           "MALI": ("Mali", "ML"), "ANGOLA": ("Angola", "AO"), "CZECH REPUBLIC": ("Czech Republic", "CZ"), "POLAND": ("Poland", "PL"),
           "UKRAINE": ("Ukraine", "UA"), "FINLAND": ("Finland", "FI"), "DENMARK": ("Denmark", "DK"), "NORWAY": ("Norway", "NO"),
           "SWITZERLAND": ("Switzerland", "CH"), "AUSTRIA": ("Austria", "AT"), "PORTUGAL": ("Portugal", "PT"), "BOSNIA AND HERZEGOVINA":
           ("Bosnia and Herzegovina", "BA"), "NORTH MACEDONIA": ("North Macedonia", "MK"), "GEORGIA": ("Georgia", "GE"),
           "HUNGARY": ("Hungary", "HU"), "ROMANIA": ("Romania", "RO"), "BULGARIA": ("Bulgaria", "BG"), "ESTONIA": ("Estonia", "EE")}


CC3 = {"AUS": ("Australia", "AU"), "NZL": ("New Zealand", "NZ"), "USA": ("United States", "US"), "CAN": ("Canada", "CA"),
       "BRA": ("Brazil", "BR"), "SUD": ("Sudan", "SD"), "SDN": ("Sudan", "SD"), "SSD": ("South Sudan", "SS"), "DEU": ("Germany", "DE"),
       "GER": ("Germany", "DE"), "SRB": ("Serbia", "RS"), "FRA": ("France", "FR"), "TRI": ("Trinidad and Tobago", "TT"),
       "TTO": ("Trinidad and Tobago", "TT"), "LTU": ("Lithuania", "LT"), "GBR": ("Great Britain", "GB"), "ENG": ("England", "GB"),
       "IRL": ("Ireland", "IE"), "ITA": ("Italy", "IT"), "ESP": ("Spain", "ES"), "GRE": ("Greece", "GR"), "GRC": ("Greece", "GR"),
       "TUR": ("Turkey", "TR"), "ISR": ("Israel", "IL"), "LAT": ("Latvia", "LV"), "LVA": ("Latvia", "LV"), "SLO": ("Slovenia", "SI"),
       "SVN": ("Slovenia", "SI"), "CRO": ("Croatia", "HR"), "HRV": ("Croatia", "HR"), "MNE": ("Montenegro", "ME"),
       "BIH": ("Bosnia and Herzegovina", "BA"), "MKD": ("North Macedonia", "MK"), "CZE": ("Czechia", "CZ"), "POL": ("Poland", "PL"),
       "UKR": ("Ukraine", "UA"), "RUS": ("Russia", "RU"), "FIN": ("Finland", "FI"), "SWE": ("Sweden", "SE"), "NOR": ("Norway", "NO"),
       "DEN": ("Denmark", "DK"), "DNK": ("Denmark", "DK"), "NED": ("Netherlands", "NL"), "NLD": ("Netherlands", "NL"),
       "BEL": ("Belgium", "BE"), "SUI": ("Switzerland", "CH"), "CHE": ("Switzerland", "CH"), "AUT": ("Austria", "AT"),
       "POR": ("Portugal", "PT"), "PRT": ("Portugal", "PT"), "ARG": ("Argentina", "AR"), "PUR": ("Puerto Rico", "PR"),
       "PRI": ("Puerto Rico", "PR"), "DOM": ("Dominican Republic", "DO"), "JAM": ("Jamaica", "JM"), "BAH": ("Bahamas", "BS"),
       "BHS": ("Bahamas", "BS"), "MEX": ("Mexico", "MX"), "VEN": ("Venezuela", "VE"), "CHN": ("China", "CN"), "JPN": ("Japan", "JP"),
       "KOR": ("South Korea", "KR"), "TPE": ("Chinese Taipei", "TW"), "TWN": ("Taiwan", "TW"), "PHI": ("Philippines", "PH"),
       "PHL": ("Philippines", "PH"), "LBN": ("Lebanon", "LB"), "LIB": ("Lebanon", "LB"), "IRI": ("Iran", "IR"), "IRN": ("Iran", "IR"),
       "JOR": ("Jordan", "JO"), "EGY": ("Egypt", "EG"), "NGR": ("Nigeria", "NG"), "NGA": ("Nigeria", "NG"), "SEN": ("Senegal", "SN"),
       "CMR": ("Cameroon", "CM"), "GHA": ("Ghana", "GH"), "KEN": ("Kenya", "KE"), "MLI": ("Mali", "ML"), "ANG": ("Angola", "AO"),
       "AGO": ("Angola", "AO"), "COD": ("DR Congo", "CD"), "CGO": ("Congo", "CG"), "COG": ("Congo", "CG"), "RSA": ("South Africa", "ZA"),
       "ZAF": ("South Africa", "ZA"), "ETH": ("Ethiopia", "ET"), "UGA": ("Uganda", "UG"), "FIJ": ("Fiji", "FJ"), "FJI": ("Fiji", "FJ"),
       "SAM": ("Samoa", "WS"), "WSM": ("Samoa", "WS"), "TGA": ("Tonga", "TO"), "TON": ("Tonga", "TO"), "PNG": ("Papua New Guinea", "PG"),
       "IND": ("India", "IN"), "CUB": ("Cuba", "CU"), "HAI": ("Haiti", "HT"), "HTI": ("Haiti", "HT"), "GEO": ("Georgia", "GE"),
       "HUN": ("Hungary", "HU"), "ROU": ("Romania", "RO"), "BUL": ("Bulgaria", "BG"), "BGR": ("Bulgaria", "BG"), "EST": ("Estonia", "EE"),
       "ISL": ("Iceland", "IS"), "SVK": ("Slovakia", "SK"), "BLR": ("Belarus", "BY"), "KAZ": ("Kazakhstan", "KZ"), "QAT": ("Qatar", "QA")}


POS = {"G": ("G", "Guard"), "F": ("F", "Forward"), "C": ("C", "Centre"), "GF": ("G-F", "Guard-Forward"), "G-F": ("G-F", "Guard-Forward"),
       "FC": ("F-C", "Forward-Centre"), "F-C": ("F-C", "Forward-Centre"), "PG": ("G", "Guard"), "SG": ("G", "Guard"),
       "SF": ("F", "Forward"), "PF": ("F", "Forward")}


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(jr|sr|ii|iii|iv)\b\.?", "", s)
    return re.sub(r"[^a-z]", "", s)


def nkey(first, family):
    return norm(f"{first} {family}")


def variants(first, family):
    """Name keys for the same person under a common short/long first name (Mitch <-> Mitchell)."""
    f = norm(first)
    out = set()
    for a, b in NICK.items():
        if f == a:
            out.add(norm(f"{b} {family}"))
        if f == b:
            out.add(norm(f"{a} {family}"))
    return out


def iv(v):
    try:
        return 0 if v is None or v != v else int(float(v))
    except Exception:
        return 0


def sv(v):
    return "" if v is None or (isinstance(v, float) and v != v) else str(v)


def secs(v):
    s = sv(v)
    if ":" in s:
        try:
            m, x = s.split(":")[:2]
            return int(m) * 60 + int(float(x))
        except Exception:
            return 0
    try:
        return int(round(float(s) * 60))
    except Exception:
        return 0


def season_label(s):
    m = re.fullmatch(r"(\d{4})-(\d{4})", sv(s))
    return f"{m.group(1)}-{m.group(2)[2:]}" if m else sv(s)


def download(dest):
    os.makedirs(dest, exist_ok=True)
    out = {}
    for k, path in FILES.items():
        fp = os.path.join(dest, os.path.basename(path))
        if os.path.exists(fp) and os.path.getsize(fp) > 1000:      # already fetched during this run
            out[k] = fp
            continue
        err = ""
        for i in range(3):
            r = subprocess.run(["curl", "-sSL", "--fail", "-m", "180", "-o", fp, REL + path], capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(fp) and os.path.getsize(fp) > 1000:
                break
            err = (r.stderr or "").strip()[:200]
            time.sleep(3 + 3 * i)
        else:
            raise RuntimeError(f"official data download failed ({path}): {err}")
        out[k] = fp
    return out


def load(dest=None):
    """All official data -> {'box','team','res','bios','roster','live','notes'} as lists of plain dicts.
    Earlier seasons and the 2015-25 profiles come from the nblR release files; the current season comes straight
    from the NBL's own API (same day) when it answers, otherwise from the nblR files (about a week behind)."""
    dest = dest or os.environ.get("NBL_OFFICIAL_CACHE") or tempfile.mkdtemp()
    out = {"box": [], "team": [], "res": [], "bios": [], "roster": [], "live": False, "notes": [], "pbp": {}}
    try:
        import pyreadr
        files = download(dest)
        for k, fp in files.items():
            out[k] = pyreadr.read_r(fp)[None].to_dict("records")
    except Exception as ex:
        out["notes"].append(f"nblR files unavailable: {ex}")
    try:
        res, box, team, roster, pbp = rosetta_current(os.path.join(dest, "rosetta"))
        out["res"] = [r for r in out["res"] if r["season"] != CUR] + res
        out["box"] = [r for r in out["box"] if r["season"] != CUR] + box
        out["team"] = [r for r in out["team"] if r["season"] != CUR] + team
        out["roster"], out["live"], out["pbp"] = roster, True, pbp
    except Exception as ex:
        out["notes"].append(f"NBL API unavailable, current season from the nblR files: {ex!r}")
    if not out["box"]:
        raise RuntimeError("; ".join(out["notes"]) or "no official data")
    return out


ROSETTA = "https://prod.rosetta.nbl.com.au/get/"
RHEAD = ["-H", "accept: */*", "-H", "origin: https://nbl.com.au", "-H", "referer: https://nbl.com.au/", "-A",
         "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"]
ROSETTA_YEAR = "2026"          # the NBL API names the 2026-27 season "2026"


def rget(path, dest=None, fresh=False):
    """GET a JSON document from the NBL's own API (prod.rosetta.nbl.com.au), with retries; cached in dest."""
    fp = os.path.join(dest, re.sub(r"[^A-Za-z0-9_.-]", "_", path) + ".json") if dest else None
    if fp and not fresh and os.path.exists(fp):
        return json.load(open(fp))
    err = ""
    for i in range(3):
        os.makedirs(dest, exist_ok=True) if dest else None
        r = subprocess.run(["curl", "-sS", "--compressed", "--fail", "-m", "60"] + RHEAD + [ROSETTA + path], capture_output=True, text=True)
        if r.returncode == 0:
            try:
                d = json.loads(r.stdout)
                if fp:
                    json.dump(d, open(fp, "w"))
                return d
            except Exception as ex:
                err = f"bad JSON: {ex}"
        else:
            err = (r.stderr or "").strip()[:200]
        time.sleep(2 + 3 * i)
    raise RuntimeError(f"NBL API {path}: {err}")


# left out of the kept play-by-play: possession markers. The clock's start/stop rows ('main') stay: a substitution
# keyed while the clock was still running takes effect when it stops, and the official minutes count it from there
PBP_SKIP = {"possession", "possessionArrow", "fixture"}


def rosetta_current(dest):
    """Current-season official data straight from the NBL's API, in the same row shapes as the nblR files:
    -> (res rows, box rows, team rows, roster profiles, play-by-play). Same-day, unlike the weekly nblR files.
    play-by-play: {match id: {'home', 'away', 'players', 'teams', 'plays', 'periods'}} for nbl_lineups.py, nbl_shots.py,
    nbl_events.py and nbl_periods.py - the plays in the feed's own order (game order), or in clock order where its copy of the
    game came jumbled ('jumbled', nbl_lineups.in_order), each {per, pt (period type), clock, type, sub,
    ok (made), team, pid, aid (the feed's action id), s1/s2 (the feed's running score)}, and for a shot its court
    position {x, y} (percent of the court's length and width)."""
    lst = rget(f"nbl/matches/in/season/{ROSETTA_YEAR}?limit=400", dest, fresh=True)["data"]
    res, box, team, pbp = [], [], [], {}
    for m in sorted(lst, key=lambda m: (m.get("start_time") or "", m["id"])):
        st, ty = sv(m.get("match_status")).lower(), sv(m.get("match_type")).lower()
        res.append({"season": CUR, "match_id": m["id"], "match_status": "COMPLETE" if st == "complete" else st.upper(),
                    "match_type": "REGULAR" if ty == "regular" else ty.upper(), "round_number": sv(m.get("round")),
                    "home_team_name": m["home_team"]["name"], "away_team_name": m["away_team"]["name"],
                    "match_time_utc": sv(m.get("start_time"))})
        if st != "complete" or ty != "regular":
            continue
        time.sleep(0.3)
        d = rget(f"match/{m['id']}/live/all", dest)["data"][0]
        if sv(d.get("match_status")).lower() != "complete":
            continue
        tn = {}
        for side in ("home_team", "away_team"):
            for t in (d.get(side) or {}, m.get(side) or {}):
                for k in ("id", "external_id"):
                    if t.get(k):
                        tn[t[k]] = t.get("name") or tn.get(t[k])
        tname = lambda t: (t.get("name") or tn.get(t.get("id")) or tn.get(t.get("external_id"))) if isinstance(t, dict) else tn.get(t)
        prow = [x for x in d.get("player_match_statistics") or [] if sv(x.get("period")) == "0"]
        prow += absent(prow, d)
        for x in prow:
            p = x.get("player") or {}
            box.append({"season": CUR, "match_id": m["id"], "team_name": tname(x.get("team")),
                        "first_name": p.get("first_name"), "family_name": p.get("last_name"), "player_id": p.get("id"),
                        "minutes": x.get("minutes"), "points": x.get("points"),
                        "field_goals_made": x.get("field_goals_made"), "field_goals_attempted": x.get("field_goals_attempted"),
                        "three_pointers_made": x.get("three_points_made"), "three_pointers_attempted": x.get("three_points_attempted"),
                        "free_throws_made": x.get("free_throws_made"), "free_throws_attempted": x.get("free_throws_attempted"),
                        "rebounds_offensive": x.get("offensive_rebounds"), "rebounds_defensive": x.get("defensive_rebounds"),
                        "rebounds_total": x.get("rebounds"), "assists": x.get("assists"), "steals": x.get("steals"),
                        "blocks": x.get("blocks"), "turnovers": x.get("turnovers"), "fouls_personal": x.get("personal_fouls"),
                        "fouls": x.get("fouls"),
                        "plus_minus": x.get("plus_minus"), "starter": 1 if x.get("starter") else 0,
                        "photo_t": p.get("external_player_image") or p.get("image")})
        for x in d.get("team_match_statistics") or []:
            if sv(x.get("period")) != "0":
                continue
            team.append({"season": CUR, "match_id": m["id"], "name": tname(x.get("team")), "score": x.get("points"),
                         "points": x.get("points"), "field_goals_made": x.get("field_goals_made"),
                         "field_goals_attempted": x.get("field_goals_attempted"), "three_pointers_made": x.get("three_points_made"),
                         "three_pointers_attempted": x.get("three_points_attempted"), "free_throws_made": x.get("free_throws_made"),
                         "free_throws_attempted": x.get("free_throws_attempted"), "rebounds_offensive": x.get("offensive_rebounds"),
                         "rebounds_defensive": x.get("defensive_rebounds"), "rebounds_total": x.get("rebounds"),
                         "assists": x.get("assists"), "steals": x.get("steals"), "blocks": x.get("blocks"),
                         "turnovers": x.get("turnovers"), "fouls_total": x.get("fouls")})
        site = lambda t: TEAMNAME.get(tname(t), tname(t)) if t else None
        num = lambda v: iv(v) if v not in (None, "") else None
        P = [{"pid": (x.get("player") or {}).get("id"), "team": site(x.get("team")), "starter": bool(x.get("starter")),
              "min": x.get("minutes_string") or x.get("minutes"), "pm": x.get("plus_minus"),
              "name": f"{sv((x.get('player') or {}).get('first_name'))} {sv((x.get('player') or {}).get('last_name'))}".strip(),
              **{k: num(x.get(f)) for k, f in (("pts", "points"), ("fgm", "field_goals_made"), ("fga", "field_goals_attempted"),
                                               ("tpm", "three_points_made"), ("tpa", "three_points_attempted"),
                                               ("ftm", "free_throws_made"), ("fta", "free_throws_attempted"),
                                               ("ast", "assists"), ("stl", "steals"), ("blk", "blocks"),
                                               ("tov", "turnovers"), ("oreb", "offensive_rebounds"),
                                               ("dreb", "defensive_rebounds"))}}
             for x in prow]
        T = [{"team": site(x.get("team")), "pts": num(x.get("points")), "fgm": num(x.get("field_goals_made")),
              "fga": num(x.get("field_goals_attempted")), "tpm": num(x.get("three_points_made")),
              "tpa": num(x.get("three_points_attempted")), "ftm": num(x.get("free_throws_made")),
              "fta": num(x.get("free_throws_attempted")), "oreb": num(x.get("offensive_rebounds")),
              "dreb": num(x.get("defensive_rebounds")), "tov": num(x.get("turnovers")), "ast": num(x.get("assists"))}
             for x in d.get("team_match_statistics") or [] if sv(x.get("period")) == "0"]
        # every team row, the full game's (period 0) and each period's (1-4, and overtime's), for nbl_periods.py
        Q = [{"per": sv(x.get("period")), "pt": sv(x.get("period_type")), "team": site(x.get("team")),
              **{k: num(x.get(f)) for k, f in (("pts", "points"), ("fgm", "field_goals_made"), ("fga", "field_goals_attempted"),
                                               ("tpm", "three_points_made"), ("tpa", "three_points_attempted"),
                                               ("ftm", "free_throws_made"), ("fta", "free_throws_attempted"),
                                               ("oreb", "offensive_rebounds"), ("dreb", "defensive_rebounds"),
                                               ("ast", "assists"), ("stl", "steals"), ("blk", "blocks"),
                                               ("tov", "turnovers"), ("pf", "personal_fouls"), ("fouls", "fouls"))}}
             for x in d.get("team_match_statistics") or []]
        A = []
        for a in d.get("play_by_play") or []:
            if a.get("action_type") in PBP_SKIP:
                continue
            pl = a.get("player") if isinstance(a.get("player"), dict) else {}
            row = {"per": a.get("period"), "pt": a.get("period_type"), "clock": a.get("clock"), "type": a.get("action_type"),
                   "sub": a.get("sub_type"), "ok": bool(a.get("success")), "pid": pl.get("id") or a.get("personId"),
                   "team": site(a.get("team")) or site(pl.get("team")), "aid": a.get("action_id"),
                   "s1": a.get("score_1"), "s2": a.get("score_2")}
            if a.get("action_type") in ("2pt", "3pt"):
                c = a.get("coordinates") or {}
                row["x"], row["y"] = c.get("x"), c.get("y")
            A.append(row)
        import nbl_lineups as NL
        A, jumbled = NL.in_order(A)
        pbp[m["id"]] = {"home": site(d.get("home_team") or m.get("home_team")), "away": site(d.get("away_team") or m.get("away_team")),
                        "players": P, "teams": T, "plays": A, "periods": Q, "jumbled": jumbled}
        if any(x.get("calc") for x in prow):
            got = NL.fill(pbp[m["id"]])
            for x in P + [r for r in box if r["match_id"] == m["id"]]:
                i, new = x.get("pid") or x.get("player_id"), "pid" in x
                if i in got and x.get("min" if new else "minutes") is None:
                    t_, pm_ = f"{got[i][0] // 60}:{got[i][0] % 60:02d}", got[i][1]
                    x.update({"min": t_, "pm": pm_} if new else {"minutes": t_, "plus_minus": pm_})
    roster = rget(f"nbl/players/in/season/{ROSETTA_YEAR}", dest, fresh=True)["data"]
    return res, box, team, roster, pbp


def absent(rows, d):
    """Players the feed's official list leaves out though they played (15 Nov 2026, New Zealand at Sydney: four of
    them), from its second set of player totals (calculated_player_statistics: the same counts, whose points and
    shooting equal the official list's in every other player line of NBL27). Taken only when they make the team's lines
    add up to the team's official row exactly. That set's minutes aren't reliable and it has no +/-, so both are left
    None here and read off the play-by-play where it adds up (nbl_lineups.fill)."""
    def oid(v):                                    # a player or team, given as an object or just its id
        return (v.get("external_id") or v.get("id")) if isinstance(v, dict) else v
    pid, tid = (lambda x: oid(x.get("player"))), (lambda x: oid(x.get("team")))
    f = ("points", "field_goals_made", "field_goals_attempted", "three_points_made", "three_points_attempted",
         "free_throws_made", "free_throws_attempted")
    have, out = {pid(x) for x in rows}, []
    tot = {tid(x): x for x in d.get("team_match_statistics") or [] if sv(x.get("period")) == "0"}
    more = [x for x in d.get("calculated_player_statistics") or [] if sv(x.get("period")) == "0" and isinstance(x.get("player"), dict)
            and pid(x) not in have]
    for t in sorted({tid(x) for x in more if tid(x) in tot}):
        new, old = [x for x in more if tid(x) == t], [x for x in rows if tid(x) == t]
        if all(sum(iv(x.get(k)) for x in old + new) == iv(tot[t].get(k)) for k in f) and any(iv(x.get(k)) for x in new for k in f):
            out += [{**x, "player": {**x["player"], "id": pid(x)}, "team": tot[t].get("team") or x.get("team"), "minutes": None, "minutes_string": None, "plus_minus": None,
                     "starter": False, "calc": True} for x in new]
    return out


def tip_syd(utc):
    s = sv(utc)[:19]
    try:
        return datetime.datetime.fromisoformat(s).replace(tzinfo=datetime.timezone.utc).astimezone(SYD)
    except Exception:
        return None


def nbl27_index(off):
    """(sydney date, frozenset(teams)) -> official match id, for completed NBL27 regular-season games with box scores."""
    have = {r["match_id"] for r in off["box"] if r["season"] == CUR}
    idx = {}
    for r in off["res"]:
        if r["season"] != CUR or sv(r["match_status"]) != "COMPLETE" or sv(r["match_type"]) != "REGULAR":
            continue
        if r["match_id"] not in have:
            continue
        t = tip_syd(r["match_time_utc"])
        if not t:
            continue
        teams = frozenset(TEAMNAME.get(x, x) for x in (sv(r["home_team_name"]), sv(r["away_team_name"])))
        idx[(t.strftime("%Y-%m-%d"), teams)] = r["match_id"]
    return idx


def _lines(off):
    by = {}
    for r in off["box"]:
        if r["season"] == CUR:
            by.setdefault(r["match_id"], {}).setdefault(TEAMNAME.get(sv(r["team_name"]), sv(r["team_name"])), []).append(r)
    return by


def _team_rows(off):
    by = {}
    for r in off["team"]:
        if r["season"] == CUR:
            by[(r["match_id"], TEAMNAME.get(sv(r["name"]), sv(r["name"])))] = r
    return by


def team_line(tr, rows):
    """Made baskets an official team row credits to the team rather than to a player (e.g. the ball tipped into a team's
    basket by an opponent): the team row's scoring minus its player lines, when that is made baskets only (no misses)
    and adds up (points = 2 x FGM + 3PM + FTM, and the team row's own points = 2 x FGM + 3PM + FTM) -> {field: value}.
    {} when there are none, or when the difference is anything else (then nothing is explained by it)."""
    tot = {f: iv(tr["score"] if f == "pts" else tr[c]) for f, c in STAT if f in SCORING}
    d = {f: tot[f] - sum(iv(r[c]) for r in rows) for f, c in STAT if f in SCORING}
    if not any(d.values()):
        return {}
    if (min(d.values()) >= 0 and d["fga"] == d["fgm"] and d["tpa"] == d["tpm"] and d["fta"] == d["ftm"] and d["tpm"] <= d["fgm"]
            and d["pts"] == 2 * d["fgm"] + d["tpm"] + d["ftm"] and tot["pts"] == 2 * tot["fgm"] + tot["tpm"] + tot["ftm"]):
        return d
    return {}


def team_lines(off):
    """(sydney date, frozenset(teams)) -> {team: team_line} for the NBL27 games whose official box score credits made
    baskets to a team rather than a player."""
    idx, lines, trows = nbl27_index(off), _lines(off), _team_rows(off)
    out = {}
    for k, mid in idx.items():
        for team in k[1]:
            tr, rows = trows.get((mid, team)), lines.get(mid, {}).get(team, [])
            if tr is not None and rows:
                d = team_line(tr, rows)
                if d:
                    out.setdefault(k, {})[team] = d
    return out


def _match_team(L, rows):
    """Pair our player lines (L) with official rows of the same team-game. Returns [(ours, official, how)], unpaired."""
    left = list(L)
    out, rest = [], []
    for r in rows:
        k = nkey(r["first_name"], r["family_name"])
        hit = [x for x in left if norm(x["name"]) == k]
        if len(hit) == 1:
            out.append((hit[0], r, "name")); left.remove(hit[0])
        else:
            rest.append(r)
    unpaired = []
    for r in rest:
        k = nkey(r["first_name"], r["family_name"])
        # the feed can cut a surname short ("Preston Le" for Preston Le Gassick): one name the start of the other, and
        # the same line
        cut = [x for x in left if min(len(k), len(norm(x["name"]))) >= 6 and (norm(x["name"]).startswith(k) or k.startswith(norm(x["name"])))
               and all(x.get(f, 0) == iv(r[c]) for f, c in STAT if f in SCORING) and abs(x.get("min", 0) * 60 - secs(r["minutes"])) <= 60]
        if len(cut) == 1 and secs(r["minutes"]) > 0:
            out.append((cut[0], r, "cut")); left.remove(cut[0])
            continue
        best, sc = None, 0
        for x in left:
            s = difflib.SequenceMatcher(None, norm(x["name"]), k).ratio()
            if s > sc:
                best, sc = x, s
        if best is not None and sc >= 0.8 and all(best.get(f, 0) == iv(r[c]) for f, c in STAT if f in SCORING) and secs(r["minutes"]) > 0:
            out.append((best, r, "spelling")); left.remove(best)
        else:
            unpaired.append(r)
    return out, unpaired, left


def full(off, mid, team, lines=None, trows=None):
    """One team's official box score, when it's complete: -> (its lines, {field: team total}), else (None, why).
    Complete = the team row adds up (points = 2 x FGM + 3PM + FTM, and equals the score) and the player lines, plus any
    basket the row credits to the team rather than a player (team_line), equal it in points and every shooting count.
    Fouls are every foul (personal, offensive, technical), as in a FIBA box score: a player's from the feed's "fouls"
    field (its "personal_fouls" leaves out offensive ones), the team's the sum of its players'."""
    lines, trows = lines or _lines(off), trows or _team_rows(off)
    rows, tr = lines.get(mid, {}).get(team, []), trows.get((mid, team))
    if not rows or tr is None:
        return None, "no official lines" if not rows else "no official team row"
    T = {f: iv(tr["score"] if f == "pts" else tr[c]) for f, c in STAT if f in SCORING}
    tl = team_line(tr, rows)
    off_by = [f for f, c in STAT if f in SCORING and T[f] != sum(iv(r[c]) for r in rows) + tl.get(f, 0)]
    if 2 * T["fgm"] + T["tpm"] + T["ftm"] != T["pts"] or off_by:
        return None, "official lines don't add up to the team row" + (f" ({', '.join(off_by)})" if off_by else "")
    T.update({"oreb": iv(tr["rebounds_offensive"]) + iv(tr.get("rebounds_team_offensive")),
              "dreb": iv(tr["rebounds_defensive"]) + iv(tr.get("rebounds_team_defensive")),
              "ast": iv(tr["assists"]), "stl": iv(tr["steals"]), "blk": iv(tr["blocks"]),
              "tov": iv(tr["turnovers"]) + iv(tr.get("turnovers_team"))})
    if all(pf_of(r) is not None for r in rows):
        T["pf"] = sum(pf_of(r) for r in rows)
    if iv(tr.get("rebounds_total")) and T["oreb"] + T["dreb"] != iv(tr["rebounds_total"]):
        return None, "official rebound split doesn't add up"
    return rows, T


def pf_of(r):
    """every foul on a player's official line (personal, offensive, technical); None when the row doesn't have them (the
    nblR files give only the count without offensive fouls)"""
    return iv(r["fouls"]) if r.get("fouls") not in (None, "") else None


def full_name(r):
    return f"{sv(r['first_name'])} {sv(r['family_name'])}".strip()


def official_line(r, i, name, pos):
    """one official row as a players.json line"""
    pf = pf_of(r)
    return {"id": i, "name": name, "pos": pos, "starter": bool(iv(r.get("starter"))), "min": round(secs(r["minutes"]) / 60, 4),
            **{f: ((iv(r[c]) if pf is None else pf) if f == "pf" else iv(r[c])) for f, c in STAT}, "pm": iv(r.get("plus_minus")), "src": "nbl"}


def positions(players):
    """{player id: the position in his latest box score that has one}"""
    out = {}
    for p in sorted(players, key=lambda d: d.get("date") or ""):
        for L in p.get("teams", {}).values():
            out.update({x["id"]: x["pos"] for x in L if x.get("pos") and x["pos"] != "NA"})
    return out


def compare(games, players, off):
    """This site's NBL27 box scores against the league's. games/players: games.json / players.json lists. -> dict:
      pairs        our player id -> {'name', 'first', 'family', 'pid'} (official spelling and id)
      verified     games whose official box score is complete for both teams, with the same final score, every line paired
      fix_players, fix_teams   figures that differ in those games: the official one is right (a scorer's correction
                   the league made after ESPN's box score, or ESPN's slip)
      fouls, secs  same, not listed as corrections: fouls (since December 2026 ESPN's leave out offensive fouls) and
                   minutes (ESPN gives whole minutes; the official box score has them to the second)
      add_players  players the official box score has on the floor whom ESPN's leaves out (a few seconds there show as
                   "-" minutes)
      score_off    games whose final score differs from a complete official box score (rebuild.py takes the official one)
      missing      games with no official box score; checked: the others; notes: anything left as it was, and why"""
    idx, lines, trows = nbl27_index(off), _lines(off), _team_rows(off)
    P = {p["espnId"]: p for p in players}
    res = {"pairs": {}, "verified": [], "fix_players": [], "fix_teams": [], "fouls": [], "add_players": [], "secs": [],
           "score_off": [], "notes": [], "checked": [], "missing": []}
    todo = []
    for g in games:
        eid = g["id"].replace("espn-", "")
        mid = idx.get((g["date"], frozenset((g["home"]["team"], g["away"]["team"]))))
        if not mid:
            res["missing"].append(eid); continue
        if eid not in P:
            continue
        res["checked"].append(eid)
        for T in (g["home"], g["away"]):
            team = T["team"]
            mm, unpaired, left = _match_team(P[eid]["teams"].get(team, []), lines.get(mid, {}).get(team, []))
            for x, r, how in mm:
                nm = x["name"] if how == "cut" and len(x["name"]) > len(full_name(r)) else full_name(r)
                first, _, fam = nm.partition(" ") if nm != full_name(r) else (sv(r["first_name"]).strip(), "", sv(r["family_name"]).strip())
                res["pairs"][x["id"]] = {"name": nm, "first": first, "family": fam, "pid": sv(r["player_id"])}
            todo.append((g, eid, mid, T, mm, [r for r in unpaired if secs(r["minutes"]) > 0], [x for x in left if x.get("min", 0) > 0]))
    espn_of = {v["pid"]: k for k, v in res["pairs"].items() if v.get("pid")}
    pos_of, good = positions(players), {}
    for g, eid, mid, T, mm, cand, extra in todo:
        team, L = T["team"], P[eid]["teams"].setdefault(T["team"], [])
        tag = f"{g['date']} {team}"
        rows, tot = full(off, mid, team, lines, trows)
        why = tot if rows is None else ""
        if not why and tot["pts"] != T["pts"]:
            why = f"official score {tot['pts']}, this site's {T['pts']}"
            res["score_off"].append(eid)
        if not why and extra:
            why = "ESPN has " + ", ".join(f"{x['name']} ({x.get('min')} min)" for x in extra) + ", the official box does not"
        add = []
        for r in cand:
            i = espn_of.get(sv(r["player_id"])) or f"nbl-{sv(r['player_id'])}"
            if any(x["id"] == i for x in L):
                why = why or f"{full_name(r)}: his ESPN id is already in that box score"
            add.append((r, official_line(r, i, full_name(r), pos_of.get(i, "NA"))))
        # players ESPN leaves out: with a complete official box score, or when they make our lines add up without it
        if add and (not why or (not extra and not any(x["id"] == a["id"] for x in L for _, a in add)
                                and all(sum(x.get(f, 0) for x in L) + sum(a[f] for _, a in add) == T.get(f) for f in SCORING))):
            for r, a in add:
                res["add_players"].append({"eid": eid, "date": g["date"], "team": team, "official": sv(r["minutes"]), "row": a})
        elif add:
            res["notes"].append(f"{tag}: official box has " + ", ".join(f"{a['name']} ({sv(r['minutes'])}, {a['pts']} pts)" for r, a in add)
                                + ", ESPN's box score does not - not added")
        # assists, steals or blocks where the league's player lines don't add up to its own team row and ours do: ours stay
        # (22 Dec 2026, New Zealand: the league's feed had Mojave King's two blocks in its team row and its
        # play-by-play, not on his line)
        orows, tr = lines.get(mid, {}).get(team, []), trows.get((mid, team))
        odd = {f: (sum(iv(r[c]) for r in orows), iv(tr[c])) for f, c in STAT if f in ("ast", "stl", "blk") and orows and tr is not None}
        odd = {f: v for f, v in odd.items() if v[0] != v[1] == sum(x.get(f, 0) for x in L)}
        for f, (a, b) in odd.items():
            res["notes"].append(f"{tag}: official player lines have {a} {f}, the official team row {b}: players' {f} not changed")
        for x, r, how in mm:
            if secs(r["minutes"]) > 0 and abs(x.get("min", 0) * 60 - secs(r["minutes"])) <= (60 if why else 1e9):
                res["secs"].append({"eid": eid, "team": team, "id": x["id"], "sec": secs(r["minutes"])})
            d = {f: (x.get(f, 0), v) for f, v in official_line(r, x["id"], "", "").items() if f in OURS and x.get(f, 0) != v and f not in odd
                 and not (f == "pm" and sv(r.get("plus_minus")) == "") and not (f == "pf" and pf_of(r) is None)}
            if why:                                # not complete: only the counts that can't change the score
                kept = [f for f in d if f not in FIX and f != "pf"]
                d = {} if kept else d
                if kept:
                    res["notes"].append(f"{tag} {x['name']}: official differs in {', '.join(kept)} (not changed)")
            for f, (ours, v) in d.items():
                res["fouls" if f == "pf" else "fix_players"].append({"eid": eid, "team": team, "id": x["id"], "name": x["name"],
                                                                     "field": f, "ours": ours, "official": v})
        if why:
            res["notes"].append(f"{tag}: {why} (team totals not changed)")
            good[eid] = False
            continue
        good.setdefault(eid, True)
        for f, v in tot.items():
            if T.get(f) != v:
                res["fouls" if f == "pf" else "fix_teams"].append({"eid": eid, "team": team, "field": f, "ours": T.get(f), "official": v})
    res["verified"] = sorted(e for e, ok in good.items() if ok)
    return res


def docs(off, eid, date, home, away, pairs, players):
    """A game's games.json row and players.json document from the official box score alone, for a game ESPN has no usable
    box score for (13 Dec 2026, Perth at South East Melbourne: ESPN has it as final with every line empty). Only when the
    official box score is complete for both teams -> (g, p, ""), else (None, None, why)."""
    mid = nbl27_index(off).get((date, frozenset((home, away))))
    if not mid:
        return None, None, "no official box score yet"
    m = (off.get("pbp") or {}).get(mid) or {}
    ot = len({sv(r["per"]) for r in m.get("periods") or [] if sv(r["per"]).isdigit() and int(r["per"]) > 4})
    espn_of, pos_of = {v["pid"]: k for k, v in pairs.items() if v.get("pid")}, positions(players)
    link = {"source": f"https://www.espn.com/nbl/game/_/gameId/{eid}", "src": "nbl"}        # its page; the numbers are the NBL's
    g = {"id": f"espn-{eid}", "date": date, **link}
    p = {"espnId": eid, "date": date, "home": home, "away": away, "teams": {}, **link}
    for side, team in (("away", away), ("home", home)):
        rows, tot = full(off, mid, team)
        if rows is None:
            return None, None, f"{team}: {tot}"
        on = [r for r in rows if secs(r["minutes"]) > 0]
        if not on or abs(sum(secs(r["minutes"]) for r in on) - 60 * (200 + 25 * ot)) > 30:
            return None, None, f"{team}: official minutes don't add up"
        if "pf" not in tot:
            return None, None, f"{team}: no official foul counts"
        g[side] = {"team": team, "min": 200 + 25 * ot, **{f: tot[f] for f, _ in STAT}}
        ids = [espn_of.get(sv(r["player_id"])) or f"nbl-{sv(r['player_id'])}" for r in on]
        p["teams"][team] = sorted((official_line(r, i, (pairs.get(i) or {}).get("name") or full_name(r), pos_of.get(i, "NA"))
                                   for r, i in zip(on, ids)), key=lambda x: (not x["starter"], -x["min"]))
    return g, p, ""


def apply(games, players, cmp):
    """Apply compare() corrections in place. Returns a list of human-readable change lines (fouls and seconds of minutes
    are applied but not listed)."""
    G = {g["id"].replace("espn-", ""): g for g in games}
    P = {p["espnId"]: p for p in players}
    side = lambda c: next(G[c["eid"]][s] for s in ("home", "away") if G[c["eid"]][s]["team"] == c["team"])
    out = []
    for c in cmp["fix_players"] + cmp["fouls"] + cmp["fix_teams"]:
        for x in ([x for x in P[c["eid"]]["teams"][c["team"]] if x["id"] == c["id"]] if "id" in c else [side(c)]):
            x[c["field"]] = c["official"]
        if c["field"] != "pf":
            who = f"{c['name']} ({c['team']})" if "id" in c else f"{c['team']} team"
            out.append(f"{G[c['eid']]['date']} {who} {c['field']} {c['ours']}->{c['official']}")
    for c in cmp["secs"]:
        for x in P[c["eid"]]["teams"][c["team"]]:
            if x["id"] == c["id"]:
                x["min"] = round(c["sec"] / 60, 4)
    for c in cmp["add_players"]:
        L, r = P[c["eid"]]["teams"].setdefault(c["team"], []), c["row"]
        if any(x["id"] == r["id"] for x in L):
            continue
        L.append(dict(r))
        out.append(f"{c['date']} {r['name']} ({c['team']}) added from the official box score: {c['official']}, {r['pts']} pts, "
                   f"{r['pm']:+d} (ESPN's box score leaves him out)")
    for eid in cmp["verified"]:                    # nothing left that doesn't add up
        P[eid].pop("mismatch", None)
    return out


def rename(cols, names):
    """Official spellings (names: espn id -> name) in every collection that stores player names."""
    n = 0
    for p in cols.get("players", []):
        for L in p.get("teams", {}).values():
            for x in L:
                if x.get("id") in names and x.get("name") != names[x["id"]]:
                    x["name"] = names[x["id"]]; n += 1
    for c in ("lineups", "events"):
        for d in cols.get(c, []):
            nm = d.get("names") or {}
            for i in list(nm):
                if i in names and nm[i] != names[i]:
                    nm[i] = names[i]; n += 1
    for d in cols.get("pshots", []):
        for t in (d.get("teams") or {}).values():
            for i, x in (t.get("p") or {}).items():
                if i in names and isinstance(x, dict) and x.get("n") != names[i]:
                    x["n"] = names[i]; n += 1
    return n


def _regular(off):
    reg = {}
    for r in off["res"]:
        if sv(r["match_type"]) == "REGULAR" and sv(r["match_status"]) == "COMPLETE":
            reg[r["match_id"]] = tip_syd(r["match_time_utc"])
    return reg


def history(off, want, before=CUR):
    """Earlier NBL regular seasons for the players in `want` ({espn id: (first, family)}).
    -> {espn id: [season rows]}, review notes. Per-game averages are computed from the official game lines; 'first' is
    the date of his first game that season; 'lateStart' marks a season he joined more than ten weeks after the opening
    game - a mid-season signing, so a club he played for abroad that season most likely came first (Cotton, Perth 2016-17,
    after Anadolu Efes). Players who join earlier than that and also play abroad in the same season go abroad after the
    NBL season (Magnay to Obradoiro in Feb 2023, King to Mykonos in Mar 2026), which is the page's default order."""
    reg = _regular(off)
    opening = {}                                    # each season's first regular-season game
    for r in off["res"]:
        if sv(r["match_type"]) == "REGULAR" and sv(r["match_status"]) == "COMPLETE":
            t, s = tip_syd(r["match_time_utc"]), sv(r["season"])
            if t and (s not in opening or t < opening[s]):
                opening[s] = t
    keys = {}
    for pid, (first, fam) in want.items():
        keys.setdefault(nkey(first, fam), set()).add(pid)
    alt = {}
    for pid, (first, fam) in want.items():
        for v in variants(first, fam) | ALIAS.get(nkey(first, fam), set()):
            alt.setdefault(v, set()).add(pid)
    agg = {}
    for r in off["box"]:
        s = sv(r["season"])
        if s >= before or r["match_id"] not in reg:
            continue
        k = nkey(r["first_name"], r["family_name"])
        if k not in keys and k not in alt:
            continue
        t = secs(r["minutes"])
        if t <= 0:
            continue
        team = TEAMNAME.get(sv(r["team_name"]), sv(r["team_name"]))
        a = agg.setdefault((k, s, team), {"gp": 0, "gs": 0, "sec": 0, "first": None, "name": f"{sv(r['first_name'])} {sv(r['family_name'])}",
                                          **{f: 0 for f, _ in STAT}, "reb": 0})
        a["gp"] += 1; a["gs"] += 1 if iv(r.get("starter")) == 1 else 0; a["sec"] += t
        for f, c in STAT:
            a[f] += iv(r[c])
        a["reb"] += iv(r.get("rebounds_total"))
        tip = reg[r["match_id"]]
        if tip and (a["first"] is None or tip < a["first"]):
            a["first"] = tip
    out, notes = {}, []
    exact_seasons = {}
    for (k, s, team) in agg:
        exact_seasons.setdefault(k, set()).add(s)
    for (k, s, team), a in sorted(agg.items(), key=lambda kv: (kv[0][1], kv[1]["first"].isoformat() if kv[1]["first"] else "", kv[0][2], kv[0][0])):
        if k in keys:
            pids = keys[k]
        else:
            pids = {p for p in alt[k] if s not in exact_seasons.get(nkey(*want[p]), set())}
            for p in pids:
                notes.append(f"{want[p][0]} {want[p][1]}: {season_label(s)} {team} linked under the official name '{a['name']}'")
        gp = a["gp"]
        pg = lambda v: round(v / gp, 2)
        frac = lambda m, n: round(m / n, 4) if n else None
        if a["reb"] and a["reb"] != a["oreb"] + a["dreb"]:
            notes.append(f"{a['name']} {season_label(s)} {team}: rebounds {a['reb']} != {a['oreb']}+{a['dreb']} in the official lines")
        row = {"season": season_label(s), "team": team, "league": "NBL", "country": "NZ" if team == "New Zealand Breakers" else "AU",
               "gp": gp, "gs": a["gs"], "mpg": round(a["sec"] / 60 / gp, 2), "pts": pg(a["pts"]), "reb": pg(a["oreb"] + a["dreb"]),
               "oreb": pg(a["oreb"]), "dreb": pg(a["dreb"]), "ast": pg(a["ast"]), "stl": pg(a["stl"]), "blk": pg(a["blk"]),
               "tov": pg(a["tov"]), "fgm": pg(a["fgm"]), "fga": pg(a["fga"]), "fgp": frac(a["fgm"], a["fga"]),
               "tpm": pg(a["tpm"]), "tpa": pg(a["tpa"]), "tpp": frac(a["tpm"], a["tpa"]), "ftm": pg(a["ftm"]), "fta": pg(a["fta"]),
               "ftp": frac(a["ftm"], a["fta"]), "src": "NBL",
               "first": a["first"].date().isoformat() if a["first"] else None,     # his first game that season (Sydney date)
               **({"lateStart": True} if a["first"] and s in opening and (a["first"] - opening[s]).days > 70 else {}),
               "tot": {"sec": a["sec"], **{f: a[f] for f in ("pts", "fgm", "fga", "tpm", "tpa", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov")}}}
        for p in sorted(pids):
            out.setdefault(p, []).append(row)
    return out, notes


def photos(off):
    """Official NBL27 headshot URL per official player id: the NBL27 roster record, else his latest NBL27 game."""
    tip = {r["match_id"]: sv(r["match_time_utc"]) for r in off["res"] if r["season"] == CUR}
    out = {}
    for r in sorted((r for r in off["box"] if r["season"] == CUR), key=lambda r: (tip.get(r["match_id"], ""), sv(r["match_id"]))):
        u = sv(r.get("photo_t")) or sv(r.get("photo_s"))
        if u.startswith("https://"):
            out[sv(r["player_id"])] = u
    for x in off.get("roster") or []:
        p = x.get("player") or {}
        u = sv(p.get("external_player_image")) or sv(p.get("image"))
        if p.get("external_id") and u.startswith("https://"):
            out[p["external_id"]] = u
    return out


def bios(off, want, pids=None):
    """Official profile for each wanted player (want: {espn id: (first, family)}; pids: {espn id: official id}):
    the NBL27 roster record (matched by official id) first, gaps filled from his latest 2015-25 official profile
    (matched by name). -> {espn id: {...}}, {espn id: {(season, team): date of birth}} for homonym checks."""
    roster = {}
    for x in off.get("roster") or []:
        p = x.get("player") or {}
        if p.get("external_id"):
            roster[p["external_id"]] = (x, p)
    by = {}
    for r in off.get("bios") or []:
        by.setdefault(nkey(r["firstName"], r["familyName"]), []).append(r)
    out, dobs = {}, {}
    for pid, (first, fam) in want.items():
        d = {}
        rr = roster.get((pids or {}).get(pid))
        if rr:
            x, p = rr
            d["season"] = season_label(CUR)
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", sv(p.get("date_of_birth"))[:10]):
                d["dob"] = sv(p.get("date_of_birth"))[:10]
            if 150 <= iv(p.get("height")) <= 240:
                d["heightCm"] = iv(p.get("height"))
            if 50 <= iv(p.get("weight")) <= 180:
                d["weightKg"] = iv(p.get("weight"))
            cc = sv(p.get("nationality_code")).strip().upper()
            if cc:
                d["nationality"], d["nationalityCode"] = CC3.get(cc, (cc, ""))
            j = sv(x.get("jersey_number")) or sv(p.get("latest_jersey_number"))
            if j:
                d["jersey"] = j
            pos = (sv(x.get("playing_position")) or sv(p.get("latest_playing_position"))).upper()
            if pos in POS:
                d["pos"], d["posName"] = POS[pos]
        rows = by.get(nkey(first, fam), [])
        if rows:
            dobs[pid] = {(sv(r["season"]), TEAMNAME.get(sv(r["teamName"]), sv(r["teamName"]))): sv(r["dob"])[:10] for r in rows}
            r = max(rows, key=lambda r: sv(r["season"]))
            d.setdefault("season", season_label(r["season"]))
            if "dob" not in d and re.fullmatch(r"\d{4}-\d{2}-\d{2}", sv(r["dob"])[:10]):
                d["dob"] = sv(r["dob"])[:10]
            if "heightCm" not in d and 150 <= iv(r["height"]) <= 240:
                d["heightCm"] = iv(r["height"])
            # (weight is taken only from the current roster: an old profile's weight can be years out of date)
            nat = sv(r["nationality"]).strip().upper()
            if "nationality" not in d and nat:
                d["nationality"], d["nationalityCode"] = COUNTRY.get(nat, (nat.title(), ""))
        if len(d) > 1:
            out[pid] = d
    return out, dobs


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    off = load()
    games = json.load(open(os.path.join(root, "data", "games.json")))
    players = json.load(open(os.path.join(root, "data", "players.json")))
    cmp = compare(games, players, off)
    print(json.dumps({"checked": len(cmp["checked"]), "missing": cmp["missing"], "paired": len(cmp["pairs"]),
                      "fix_players": cmp["fix_players"], "fix_teams": cmp["fix_teams"], "notes": cmp["notes"]}, indent=1))


if __name__ == "__main__":
    main()
