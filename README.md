# Adelaide 36ers — NBL27 Advanced Data

Team, player, shot-zone, lineup, rotation and player-card data for the NBL27 regular season.

- `index.html` — the site (served by GitHub Pages).
- `data/` — season data, rebuilt from scratch every morning (8:58am Australia/Sydney) and verified before it is published.
- `nbl27-website-updater/updater/` — the scripts that build `data/` (`rebuild.py` runs everything).

Sources
- ESPN box scores (site.api.espn.com) for every game: team and player stats. Its play-by-play is the fallback for a game where
  the NBL's doesn't add up.
- The NBL's own API (prod.rosetta.nbl.com.au): the official box scores, which every game is checked against (counting stats
  where ESPN differs are set to the official figure, and player names use the official spelling); the play-by-play behind the
  lineups, shots, rotations, clutch, assists and possession timing; the fixture and the squads.
- The league's injury list, as basketball.com.au publishes it.
- Player cards: official NBL27 roster profiles and headshots (NBL API), earlier NBL regular seasons from 2015-16 averaged
  from the league's official game lines (republished by the nblR project, github.com/JaseZiv/nblr_data), NBA and US college
  seasons, birthplace and college from ESPN.
