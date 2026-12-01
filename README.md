# RoboDawgs Record Book

All-time awards & competition stats for Grandville RoboDawgs robotics,
harvested from the RobotEvents API.

## Files
- `index.html` — the record book page (static, no backend)
- `robodawgs-data.js` — the dataset the page loads
- `robodawgs-data.json` — same data, used by `harvest.py` for merges
- `harvest.py` — data collector

## Unlisted program comparison (`/compare`)
- `compare.html` — RoboDawgs vs. the other West Michigan V5 programs: awards,
  championships, head-to-head, with High School / Middle School tabs and a
  season picker. V5 teams only, for every program. Nothing links to it and it
  is marked `noindex`; you reach it only by typing `vex.robodawgs.org/compare`
  (optionally `?level=ms&season=2024`). The repo is public, so it is unlisted,
  not secret.
- The page asks for a password before it loads or shows anything, and remembers
  it on that device. The check is `PASS_HASH` (SHA-256 of the password) near the
  bottom of `compare.html`; to change it: `printf 'newpass' | shasum -a 256`.
  It is a courtesy lock for casual visitors, not real security.
- `compare-data.js` — its dataset, written by `python3 harvest_compare.py`
  (~20-30 min, same token). Not part of the weekly refresh; re-run it by hand
  after `harvest.py`, since the RoboDawgs side is read from `robodawgs-data.json`.
- A program is a list of team-number bases (`PROGRAMS` at the top of the
  script, e.g. Jenison = 2140, 457, 2141). The Mega League rosters are used only
  as the source of teams: the script warns when one contains a base that is not
  listed.

## Automatic weekly refresh
`.github/workflows/refresh-data.yml` runs `harvest.py` every Monday morning and
pushes the data files if anything changed. It reads the RobotEvents token from
the `RE_TOKEN` repository secret. To refresh right away, run it by hand:
Actions tab -> "Weekly data refresh" -> Run workflow (or `gh workflow run refresh-data.yml`).

New teams are picked up automatically as long as they are a letter of one of
the `BASE_NUMBERS` in `harvest.py`; add any brand-new base number there.

## Updating by hand
```
python3 harvest.py                  # full refresh (~30 min)
python3 harvest.py --only=244,288   # just these base numbers, merged (fast)
git add robodawgs-data.* && git commit -m "data refresh" && git push
```
Needs the RobotEvents API token in a `.re_token` file (next to harvest.py, in
`~`, or on `~/Desktop`) or in the `RE_TOKEN` environment variable.
The token is git-ignored — never commit it.
