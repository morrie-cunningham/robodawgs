#!/usr/bin/env python3
"""
Mega Showdown comparison harvester -> compare-data.js (loaded by compare.html).

Takes every team entered in the West Michigan Mega Showdown league and pulls
its all-time RobotEvents history (events, awards, match record), plus the
Showdown league standings and the two Finals Invitationals' results.

Usage:
    python3 harvest_compare.py        # ~5 min, rewrites compare-data.js

Uses the same RobotEvents token as harvest.py. For next season's Showdown,
update the three event ids below (find them on robotevents.com; the id is not
the SKU - harvest.py's api_get_all("/events", [("sku[]", "RE-V5RC-..")]) returns it).
"""

import json
import re
import time

import harvest as h

LEAGUE_EVENT = 64723                         # RE-V5RC-26-4723, league play Oct-Nov 2026
FINALS = {65513: "High School", 65514: "Middle School"}   # Finals Invitationals

# Schools that feed the same program are counted together
PROGRAM_ALIASES = {"Duncan Lake": "Caledonia"}   # Duncan Lake MS is Caledonia's middle school


def program_of(team):
    """Collapse 'JENISON HIGH SCHOOL' / 'JENISON JUNIOR HIGH SCHOOL' etc. into one program name."""
    if h.is_grandville(team):
        return "Grandville RoboDawgs"
    s = (team.get("organization") or "").strip()
    s = re.sub(r"\s*-\s*.*$", "", s) if re.search(r"\s-\s", s) else s        # "Hudsonville Robotics - HS"
    s = re.sub(r"\b(junior high|middle high|high|middle)\s+school\b", "", s, flags=re.I)
    s = re.sub(r"\b(school|robotics)\b", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" -")
    s = s.title().replace(" Of ", " of ")
    return PROGRAM_ALIASES.get(s, s) or "Independent"


def record(r):
    return {"rank": r.get("rank"), "w": r.get("wins") or 0, "l": r.get("losses") or 0,
            "t": r.get("ties") or 0, "wp": r.get("wp"), "high": r.get("high_score")}


def main():
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    ev = h.api_get(f"/events/{LEAGUE_EVENT}")
    print(ev["name"], flush=True)
    raw_teams = h.api_get_all(f"/events/{LEAGUE_EVENT}/teams")
    print(f"{len(raw_teams)} teams entered\n", flush=True)

    league_rank = {r["team"]["id"]: record(r)
                   for r in h.api_get_all(f"/events/{LEAGUE_EVENT}/divisions/1/rankings")}

    finals, finals_rank, finals_skills = [], {}, {}
    for fid, grade in FINALS.items():
        fev = h.api_get(f"/events/{fid}")
        f_awards = []
        for a in h.api_get_all(f"/events/{fid}/awards"):
            winners = [w["team"]["name"] for w in a.get("teamWinners") or [] if w.get("team")]
            if winners:
                f_awards.append({"title": a.get("title", ""), "teams": winners})
        finals.append({"id": fid, "grade": grade, "name": fev["name"],
                       "start": (fev.get("start") or "")[:10], "awards": f_awards})
        for r in h.api_get_all(f"/events/{fid}/divisions/1/rankings"):
            finals_rank[r["team"]["id"]] = dict(record(r), eventId=fid)
        for s in h.api_get_all(f"/events/{fid}/skills"):
            tid = s["team"]["id"]
            best = finals_skills.setdefault(tid, {})
            best[s["type"]] = max(best.get(s["type"], 0), s.get("score") or 0)

    teams, awards = [], []
    for n, t in enumerate(sorted(raw_teams, key=lambda t: t["number"]), 1):
        tid = t["id"]
        print(f"[{n}/{len(raw_teams)}] {t['number']}", flush=True)
        evts = {e["id"]: e for e in h.api_get_all(f"/teams/{tid}/events")}
        w = l = ties = 0
        for r in h.api_get_all(f"/teams/{tid}/rankings"):
            w += r.get("wins") or 0
            l += r.get("losses") or 0
            ties += r.get("ties") or 0
        for a in h.api_get_all(f"/teams/{tid}/awards"):
            eid = (a.get("event") or {}).get("id")
            e = evts.get(eid)
            if e is None and eid:                     # award at an event missing from the team's list
                e = evts[eid] = h.api_get(f"/events/{eid}")
            e = e or {}
            awards.append({
                "team": t["number"],
                "title": a.get("title", ""),
                "event": (a.get("event") or {}).get("name") or "",
                "date": (e.get("start") or "")[:10],
                "level": e.get("level") or "",
                "quals": a.get("qualifications") or [],
            })
        starts = sorted((e.get("start") or "")[:10] for e in evts.values() if e.get("start"))
        loc = t.get("location") or {}
        sk = finals_skills.get(tid)
        teams.append({
            "number": t["number"],
            "name": t.get("team_name") or "",
            "org": t.get("organization") or "",
            "program": program_of(t),
            "city": loc.get("city") or "",
            "grade": t.get("grade") or "",
            "events": len(evts),
            "firstEvent": starts[0] if starts else "",
            "w": w, "l": l, "t": ties,
            "league": league_rank.get(tid),
            "finals": finals_rank.get(tid),
            "finalsSkills": (sk.get("driver", 0) + sk.get("programming", 0)) if sk else None,
        })

    payload = {
        "generatedAt": started,
        "event": {"id": ev["id"], "sku": ev["sku"], "name": ev["name"],
                  "start": (ev.get("start") or "")[:10], "end": (ev.get("end") or "")[:10],
                  "city": (ev.get("location") or {}).get("city") or ""},
        "finals": finals,
        "teams": teams,
        "awards": awards,
    }
    (h.DESK / "compare-data.js").write_text(
        "// Auto-generated by harvest_compare.py — do not edit by hand\n"
        "window.COMPARE_DATA = " + json.dumps(payload, separators=(",", ":")) + ";\n"
    )
    print(f"\nDone. {len(teams)} teams, {len(awards)} career awards. Wrote compare-data.js")


if __name__ == "__main__":
    main()
