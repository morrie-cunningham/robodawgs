#!/usr/bin/env python3
"""
Program-vs-program comparison harvester -> compare-data.js (loaded by compare.html).

Compares the RoboDawgs with every other program that has played in the West
Michigan Mega League (called the Mega Showdown from 2026). A program is a set of
team-number bases (Jenison = 2140 for HS, 457 for MS, ...); every letter of each
base is swept, and each team's whole V5 history is pulled: events, awards and
match record, season by season.

The RoboDawgs side is not re-fetched: it is read from robodawgs-data.json (the
V5 teams only, since the Mega League is a V5 middle/high school league), so run
harvest.py first if that is stale.

Usage:
    python3 harvest_compare.py                # everything, ~20-30 min, rewrites compare-data.js
    python3 harvest_compare.py --only=20242   # just these bases (fast), merged into compare-data.js

Each run re-reads every Mega League roster and warns about any team-number base
that is not listed in PROGRAMS below, so a new program gets noticed.
For a new season, update SHOWDOWN_LEAGUE / SHOWDOWN_FINALS to that year's events.
"""

import json
import re
import sys
import time

import harvest as h

DAWGS = "Grandville RoboDawgs"

# program -> team-number bases (letters A-Z are swept automatically)
PROGRAMS = {
    "Jenison": ["2140", "457", "2141"],            # HS, Junior High, International Academy
    "Hudsonville": ["8031", "8860", "8153"],       # HS, Baldwin St MS, Riley St MS
    "Caledonia": ["98271", "97896", "97311"],      # HS, Duncan Lake MS, Kraft Meadows MS
    "Grand Rapids Christian": ["63600", "63633", "636"],   # 636 = Grand Rapids Junior Robotics, later 63600
    "Allendale": ["61187"],
    "Hudsonville Christian": ["32285"],
    "Unity Christian": ["36620"],
    "West Michigan Aviation Academy": ["3223"],
    "Robo-Tech Zone of Michiana": ["4911"],
    "Pewamo-Westphalia": ["8341"],
    "Plainwell": ["11591"],
    "Newaygo": ["69141"],
    "West Side Christian": ["46431"],
    "Immersioneering": ["20242"],                  # independent Grandville group, not RoboDawgs
    "Team 8626 (independent)": ["8626"],
}
BASE_PROGRAM = {b: p for p, bases in PROGRAMS.items() for b in bases}
DAWG_BASES = ["244", "248", "288", "216", "13000", "13002", "41000"]   # V5 bases from harvest.py

V5RC = 1                                     # RobotEvents program id
MEGA = re.compile(r"mega (league|showdown)", re.I)

# This season's league + finals: standings and podium shown on the page
SHOWDOWN_LEAGUE = 64723                      # RE-V5RC-26-4723
SHOWDOWN_FINALS = {65513: "High School", 65514: "Middle School"}


def base_of(number):
    return re.match(r"\d+", number).group()


def season_year(date):
    """Jul-Dec starts that year's season (same rule as the record book page)."""
    if not date:
        return None
    y, m = int(date[:4]), int(date[5:7])
    return y if m >= 7 else y - 1


def record(r):
    return {"rank": r.get("rank"), "w": r.get("wins") or 0, "l": r.get("losses") or 0,
            "t": r.get("ties") or 0}


class Builder:
    """Accumulates teams / deduped events / awards in the compact output shape."""

    def __init__(self, old=None, drop_bases=()):
        self.teams, self.events, self.awards, self._ev = [], [], [], {}
        if old:                                      # --only: keep everything except the bases being redone
            self.events = old["events"]
            self._ev = {(e[0], e[1]): i for i, e in enumerate(self.events)}
            remap = {}
            for i, t in enumerate(old["teams"]):
                if base_of(t["number"]) not in drop_bases:
                    remap[i] = len(self.teams)
                    self.teams.append(t)
            self.awards = [[remap[a[0]], a[1], a[2]] for a in old["awards"] if a[0] in remap]

    def event_idx(self, eid, name, date, level):
        key = (name or "", (date or "")[:10])
        if key not in self._ev:
            self._ev[key] = len(self.events)
            self.events.append([key[0], key[1], level or ""])
        return self._ev[key]

    def add_team(self, info, team_events, rankings, awards):
        """team_events: {eid: (name, date, level)}; rankings: [(eid, w, l, t)]; awards: [(title, eid, name)]"""
        if not team_events and not awards:
            return                                   # registered but never competed
        by = {}
        for name, date, level in team_events.values():
            y = season_year((date or "")[:10])
            if y is not None:
                by.setdefault(y, [0, 0, 0, 0])[0] += 1
        for eid, w, l, t in rankings:
            ev = team_events.get(eid)
            y = season_year((ev[1] or "")[:10]) if ev else None
            if y is not None:
                s = by.setdefault(y, [0, 0, 0, 0])
                s[1] += w; s[2] += l; s[3] += t
        idx = len(self.teams)
        self.teams.append(dict(info, by={str(y): v for y, v in sorted(by.items())}))
        for title, eid, name in awards:
            ev = team_events.get(eid) or (name, "", "")
            self.awards.append([idx, title, self.event_idx(eid, ev[0] or name, ev[1], ev[2])])


def main():
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    only = next((a.split("=", 1)[1].split(",") for a in sys.argv[1:] if a.startswith("--only=")), None)
    out_path = h.DESK / "compare-data.js"
    old = None
    if only:
        bad = [b for b in only if b not in BASE_PROGRAM]
        if bad:
            sys.exit(f"Not in PROGRAMS: {bad} (the RoboDawgs side comes from robodawgs-data.json; do a full run)")
        txt = out_path.read_text()
        old = json.loads(txt[txt.index("{"):txt.rindex(";")])
    book = json.loads((h.DESK / "robodawgs-data.json").read_text())
    book_events = {e["id"]: e for e in book["events"]}

    # ---- Mega League rosters: check that every base is assigned to a program ----
    mega = sorted((e for e in book["events"] if MEGA.search(e["name"])), key=lambda e: e["start"])
    print(f"{len(mega)} Mega League / Showdown events on record", flush=True)
    unknown = {}
    for e in ([] if only else mega):
        for t in h.api_get_all(f"/events/{e['id']}/teams"):
            b = base_of(t["number"])
            if b not in BASE_PROGRAM and b not in DAWG_BASES:
                unknown.setdefault(b, set()).add(f"{t['number']} {t.get('organization')} ({e['start'][:4]})")
    for b, who in sorted(unknown.items()):
        print(f"  !! base {b} is not in PROGRAMS: {sorted(who)[:4]}", flush=True)

    # ---- this season's standings and finals ----
    league_rank = {r["team"]["id"]: record(r)
                   for r in h.api_get_all(f"/events/{SHOWDOWN_LEAGUE}/divisions/1/rankings")}
    finals, finals_rank = [], {}
    for fid, grade in SHOWDOWN_FINALS.items():
        fev = h.api_get(f"/events/{fid}")
        f_awards = []
        for a in h.api_get_all(f"/events/{fid}/awards"):
            winners = [w["team"]["name"] for w in a.get("teamWinners") or [] if w.get("team")]
            if winners:
                f_awards.append({"title": a.get("title", ""), "teams": winners})
        finals.append({"grade": grade, "name": fev["name"], "start": (fev.get("start") or "")[:10], "awards": f_awards})
        for r in h.api_get_all(f"/events/{fid}/divisions/1/rankings"):
            finals_rank[r["team"]["id"]] = record(r)
    ev = h.api_get(f"/events/{SHOWDOWN_LEAGUE}")

    out = Builder(old, only or ())

    def info(tid, number, name, org, city, grade, program):
        return {"number": number, "name": name or "", "org": org or "", "city": city or "",
                "grade": grade or "", "program": program,
                "league": league_rank.get(tid), "finals": finals_rank.get(tid)}

    # ---- RoboDawgs: straight from the record book (V5 teams only) ----
    dawgs = [] if only else [t for t in book["teams"] if t.get("programId") == V5RC or t.get("program") == "V5RC"]
    for t in dawgs:
        tid = t["id"]
        tev = {eid: (book_events[eid]["name"], book_events[eid]["start"], book_events[eid]["level"])
               for eid in t.get("eventIds", []) if eid in book_events}
        ranks = [(r["eventId"], r.get("wins") or 0, r.get("losses") or 0, r.get("ties") or 0)
                 for r in book["rankings"] if r["teamId"] == tid]
        aws = [(a["title"], a["eventId"], a["eventName"]) for a in book["awards"] if a["teamId"] == tid]
        for _, eid, _ in aws:                       # award at an event missing from eventIds
            if eid not in tev and eid in book_events:
                be = book_events[eid]
                tev[eid] = (be["name"], be["start"], be["level"])
        out.add_team(info(tid, t["number"], t.get("name"), t.get("organization"),
                          (t.get("location") or {}).get("city") if isinstance(t.get("location"), dict) else t.get("city"),
                          t.get("grade"), DAWGS), tev, ranks, aws)
    if not only:
        print(f"RoboDawgs: {len(out.teams)} V5 teams from the record book\n", flush=True)

    # ---- every other program: sweep each base A-Z ----
    found = {}
    variants = [b + ch for b in (only or BASE_PROGRAM) for ch in [""] + list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")]
    for i in range(0, len(variants), 20):
        params = [("number[]", v) for v in variants[i:i + 20]] + [("program[]", V5RC)]
        for t in h.api_get_all("/teams", params):
            if base_of(t["number"]) in (only or BASE_PROGRAM):
                found[t["id"]] = t
    teams = sorted(found.values(), key=lambda t: (BASE_PROGRAM[base_of(t["number"])], t["number"]))
    print(f"{len(teams)} teams to fetch\n", flush=True)

    for n, t in enumerate(teams, 1):
        tid, program = t["id"], BASE_PROGRAM[base_of(t["number"])]
        print(f"[{n}/{len(teams)}] {t['number']}  {program}  <{t.get('organization')}>", flush=True)
        evts = h.api_get_all(f"/teams/{tid}/events")
        if not evts:
            continue
        tev = {e["id"]: (e["name"], e.get("start") or "", e.get("level") or "") for e in evts}
        ranks = [((r.get("event") or {}).get("id"), r.get("wins") or 0, r.get("losses") or 0, r.get("ties") or 0)
                 for r in h.api_get_all(f"/teams/{tid}/rankings")]
        aws = []
        for a in h.api_get_all(f"/teams/{tid}/awards"):
            eid = (a.get("event") or {}).get("id")
            if eid and eid not in tev:
                e = h.api_get(f"/events/{eid}")
                tev[eid] = (e["name"], e.get("start") or "", e.get("level") or "")
            aws.append((a.get("title", ""), eid, (a.get("event") or {}).get("name") or ""))
        loc = t.get("location") or {}
        out.add_team(info(tid, t["number"], t.get("team_name"), t.get("organization"),
                          loc.get("city"), t.get("grade"), program), tev, ranks, aws)

    payload = {
        "generatedAt": started,
        "programs": [{"name": DAWGS, "bases": DAWG_BASES}] +
                    [{"name": p, "bases": b} for p, b in PROGRAMS.items()],
        "megaSeasons": sorted({season_year(e["start"]) for e in mega}),
        "showdown": {"sku": ev["sku"], "name": ev["name"], "start": (ev.get("start") or "")[:10], "finals": finals},
        "teams": out.teams,
        "events": out.events,      # [name, date, level]
        "awards": out.awards,      # [team index, title, event index]
    }
    out_path.write_text(
        "// Auto-generated by harvest_compare.py — do not edit by hand\n"
        "window.COMPARE_DATA = " + json.dumps(payload, separators=(",", ":")) + ";\n"
    )
    print(f"\nDone. {len(out.teams)} teams, {len(out.awards)} awards, {len(out.events)} events. Wrote compare-data.js")


if __name__ == "__main__":
    main()
