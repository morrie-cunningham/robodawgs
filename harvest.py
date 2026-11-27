#!/usr/bin/env python3
"""
RoboDawgs award/stats harvester.

Sweeps the RobotEvents (events.vex.com) API v2 for all Grandville RoboDawgs
teams (every letter variant of the base numbers below), keeps only teams whose
organization matches Grandville/RoboDawgs OR whose location is Grandville, MI,
then pulls awards, events, rankings and skills for each team.

Usage:
    python3 harvest.py                 # full harvest -> robodawgs-data.json + robodawgs-data.js
    python3 harvest.py --only=205,2060 # re-harvest just these base numbers, merge into existing data
    python3 harvest.py --current       # fast: only the current season of currently registered teams,
                                       # merged into existing data (what the weekly GitHub refresh runs)

Requires: ~/Desktop/.re_token containing your RobotEvents API bearer token.
Re-run after each competition weekend to refresh the data.
"""

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://events.vex.com/api/v2"
DESK = Path(__file__).resolve().parent
def _find_token():
    env = os.environ.get("RE_TOKEN", "").strip()  # used by the GitHub Actions weekly refresh
    if env:
        return env
    for p in (DESK / ".re_token", Path.home() / ".re_token", Path.home() / "Desktop" / ".re_token"):
        if p.exists():
            return p.read_text().strip()
    sys.exit("No RobotEvents token: set RE_TOKEN or add a .re_token file (next to harvest.py, in ~, or on ~/Desktop)")


TOKEN = _find_token()

# Base team numbers (letters are swept A-Z automatically, plus the bare number)
BASE_NUMBERS = [
    # High School (V5RC)
    "244", "248", "288",
    # Middle School (V5RC)
    "216", "13000", "13002", "41000",
    # Elementary (VIQRC)
    "2060", "201", "202", "203", "204", "205", "206", "207", "208",
    # VEX AI
    "1248",
]

ORG_PATTERN = re.compile(r"grandville|robodawg", re.I)


def is_grandville(t):
    """Org name mentions Grandville/RoboDawgs, or the team is located in Grandville, MI."""
    if ORG_PATTERN.search(t.get("organization") or ""):
        return True
    loc = t.get("location") or {}
    return (loc.get("city") or "").strip().lower() == "grandville" and \
           (loc.get("region") or "").strip().lower() == "michigan"

REQ_DELAY = 0.30  # seconds between requests (be nice to the API)


def api_get(path, params=None, retries=5):
    """GET one page from the API with retry/backoff."""
    qs = urllib.parse.urlencode(params or [], doseq=True)
    url = f"{API}{path}" + (f"?{qs}" if qs else "")
    for attempt in range(retries):
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/json",
            "User-Agent": "robodawgs-harvest/1.0",
        })
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
            time.sleep(REQ_DELAY)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                wait = 2 ** (attempt + 1)
                print(f"  HTTP {e.code} on {path}, retrying in {wait}s...", flush=True)
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError):
            wait = 2 ** (attempt + 1)
            print(f"  network error on {path}, retrying in {wait}s...", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"gave up on {url}")


def api_get_all(path, params=None):
    """Follow pagination, return concatenated data[]."""
    params = list(params or [])
    params.append(("per_page", 250))
    out, page = [], 1
    while True:
        data = api_get(path, params + [("page", page)])
        out.extend(data.get("data", []))
        meta = data.get("meta", {})
        if not meta.get("next_page_url"):
            break
        page += 1
    return out


def find_teams(bases=None):
    """Search every number+letter variant; keep Grandville teams only."""
    variants = []
    for base in (bases or BASE_NUMBERS):
        variants.append(base)
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            variants.append(base + ch)

    teams = {}
    BATCH = 20
    for i in range(0, len(variants), BATCH):
        chunk = variants[i:i + BATCH]
        params = [("number[]", v) for v in chunk]
        print(f"Searching teams {i + 1}-{i + len(chunk)} of {len(variants)}...", flush=True)
        for t in api_get_all("/teams", params):
            org = t.get("organization") or ""
            if is_grandville(t) and t["id"] not in teams:
                teams[t["id"]] = {
                    "id": t["id"],
                    "number": t["number"],
                    "name": t.get("team_name") or "",
                    "robot": t.get("robot_name") or "",
                    "organization": org,
                    "grade": t.get("grade") or "",
                    "program": (t.get("program") or {}).get("code") or "",
                    "programId": (t.get("program") or {}).get("id"),
                    "registered": t.get("registered", False),
                    "city": ((t.get("location") or {}).get("city")) or "",
                }
                print(f"  + {t['number']} ({org}) [{teams[t['id']]['program']}]", flush=True)
    return teams


def slim_event(e):
    return {
        "id": e["id"],
        "sku": e.get("sku", ""),
        "name": e.get("name", ""),
        "start": (e.get("start") or "")[:10],
        "seasonId": (e.get("season") or {}).get("id"),
        "season": (e.get("season") or {}).get("name") or "",
        "level": e.get("level") or "",
        "eventType": e.get("event_type") or "",
        "city": ((e.get("location") or {}).get("city")) or "",
        "region": ((e.get("location") or {}).get("region")) or "",
        "country": ((e.get("location") or {}).get("country")) or "",
    }


def merge_current(new, all_teams, season_ids, started):
    """Fold a current-season harvest into the existing dataset: history is kept as-is,
    current-season rows of the re-harvested teams are replaced, and team info
    (name, registered flag, new teams) is updated from the fresh team search."""
    existing_path = DESK / "robodawgs-data.json"
    if not existing_path.exists():
        sys.exit("--current needs an existing robodawgs-data.json; run a full harvest first")
    old = json.loads(existing_path.read_text())
    ev_map = {e["id"]: e for e in old["events"]}
    ev_map.update({e["id"]: e for e in new["events"]})
    fresh = {t["id"] for t in new["teams"]}   # teams whose current season was re-fetched

    def is_current(eid):
        return (ev_map.get(eid) or {}).get("seasonId") in season_ids

    def stale(r):  # an old row that the fresh harvest supersedes
        return r["teamId"] in fresh and (r.get("seasonId") in season_ids or is_current(r.get("eventId")))

    old_teams = {t["id"]: t for t in old["teams"]}
    teams = []
    for tid in list(old_teams) + [tid for tid in all_teams if tid not in old_teams]:
        prev = old_teams.get(tid, {})
        t = dict(prev)
        if tid in all_teams:
            if tid not in old_teams:
                print(f"  NEW TEAM: {all_teams[tid]['number']}", flush=True)
            t.update({k: v for k, v in all_teams[tid].items() if k != "eventIds"})
        event_ids = prev.get("eventIds", [])
        if tid in fresh:
            event_ids = [e for e in event_ids if not is_current(e)] + all_teams[tid].get("eventIds", [])
        t["eventIds"] = event_ids
        teams.append(t)

    merged = {
        "generatedAt": started,
        "teams": teams,
        "events": list(ev_map.values()),
    }
    for key in ("awards", "rankings", "skills"):
        merged[key] = [r for r in old[key] if not stale(r)] + new[key]
    print(f"Merged current season into existing data: {len(teams)} teams, "
          f"{len(merged['events'])} events, {len(merged['awards'])} awards")
    return merged


def main():
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    only = None
    current = "--current" in sys.argv[1:]
    for arg in sys.argv[1:]:
        if arg.startswith("--only"):
            only = arg.split("=", 1)[1].split(",") if "=" in arg else None
    if only:
        print(f"Supplemental harvest for base numbers: {only}\n", flush=True)
    teams = find_teams(only)
    print(f"\nFound {len(teams)} Grandville teams.", flush=True)

    all_teams = teams
    season_ids, season_params = set(), []
    if current:
        seasons = api_get_all("/seasons", [("active", "true")])
        season_ids = {s["id"] for s in seasons}
        season_params = [("season[]", sid) for sid in sorted(season_ids)]
        for s in seasons:
            print(f"  current season: {s['name']}", flush=True)
        # Only registered teams can have current-season results
        teams = {tid: t for tid, t in all_teams.items() if t["registered"]}
        print(f"{len(teams)} registered this season: "
              f"{', '.join(sorted(t['number'] for t in teams.values()))}", flush=True)
    print("Fetching per-team data...\n", flush=True)

    events = {}          # eventId -> event info (deduped)
    awards = []
    rankings = []
    skills = []

    for n, (tid, team) in enumerate(sorted(teams.items(), key=lambda kv: kv[1]["number"]), 1):
        print(f"[{n}/{len(teams)}] {team['number']} ({team['program']})", flush=True)

        evts = api_get_all(f"/teams/{tid}/events", season_params)
        for e in evts:
            events.setdefault(e["id"], slim_event(e))
        team["eventIds"] = [e["id"] for e in evts]
        if not evts:  # no events -> no awards, rankings or skills to fetch
            print("    0 events", flush=True)
            continue

        for a in api_get_all(f"/teams/{tid}/awards", season_params):
            awards.append({
                "teamId": tid,
                "teamNumber": team["number"],
                "title": a.get("title", ""),
                "eventId": (a.get("event") or {}).get("id"),
                "eventName": (a.get("event") or {}).get("name") or "",
                "qualifications": a.get("qualifications") or [],
            })

        for r in api_get_all(f"/teams/{tid}/rankings", season_params):
            rankings.append({
                "teamId": tid,
                "teamNumber": team["number"],
                "eventId": (r.get("event") or {}).get("id"),
                "rank": r.get("rank"),
                "wins": r.get("wins"), "losses": r.get("losses"), "ties": r.get("ties"),
                "wp": r.get("wp"), "ap": r.get("ap"), "sp": r.get("sp"),
                "high_score": r.get("high_score"),
            })

        for s in api_get_all(f"/teams/{tid}/skills", season_params):
            skills.append({
                "teamId": tid,
                "teamNumber": team["number"],
                "eventId": (s.get("event") or {}).get("id"),
                "seasonId": (s.get("season") or {}).get("id"),
                "type": s.get("type") or "",
                "score": s.get("score"),
                "rank": s.get("rank"),
            })

        aw = sum(1 for a in awards if a["teamId"] == tid)
        print(f"    {len(evts)} events, {aw} awards", flush=True)

    payload = {
        "generatedAt": started,
        "teams": list(teams.values()),
        "events": list(events.values()),
        "awards": awards,
        "rankings": rankings,
        "skills": skills,
    }

    if current:
        payload = merge_current(payload, all_teams, season_ids, started)
    elif only:
        # Merge into the existing dataset instead of replacing it
        existing_path = DESK / "robodawgs-data.json"
        if existing_path.exists():
            old = json.loads(existing_path.read_text())
            new_team_ids = {t["id"] for t in payload["teams"]}
            merged_teams = [t for t in old["teams"] if t["id"] not in new_team_ids] + payload["teams"]
            ev_map = {e["id"]: e for e in old["events"]}
            ev_map.update({e["id"]: e for e in payload["events"]})
            def keep(rows):  # drop old rows for re-harvested teams
                return [r for r in rows if r["teamId"] not in new_team_ids]
            payload = {
                "generatedAt": started,
                "teams": merged_teams,
                "events": list(ev_map.values()),
                "awards": keep(old["awards"]) + payload["awards"],
                "rankings": keep(old["rankings"]) + payload["rankings"],
                "skills": keep(old["skills"]) + payload["skills"],
            }
            print(f"Merged with existing data: now {len(payload['teams'])} teams total")

    (DESK / "robodawgs-data.json").write_text(json.dumps(payload, indent=1))
    (DESK / "robodawgs-data.js").write_text(
        "// Auto-generated by harvest.py — do not edit by hand\n"
        "window.ROBODAWGS_DATA = " + json.dumps(payload) + ";\n"
    )
    print(f"\nDone. {len(teams)} teams, {len(events)} events, {len(awards)} awards, "
          f"{len(rankings)} rankings, {len(skills)} skills runs.")
    print("Wrote robodawgs-data.json and robodawgs-data.js")


if __name__ == "__main__":
    main()
