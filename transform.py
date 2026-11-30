#!/usr/bin/env python3
"""
Transform FA scraper CSV into Google Sheet fixture import format.

Usage:
    python transform.py [--input PATH] [--output PATH] [--config PATH]

If --input is omitted the script fetches the CSV from source_csv_url in config.json.
"""

import argparse
import csv
import json
import re
import sys
import urllib.request
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent

# Match length (minutes) by age group: (min age, max age, minutes), first
# match wins. PNFC/match_length.py keeps an identical copy — keep in step.
MATCH_LENGTH_BY_AGE = [
    (7, 9, 40),
    (10, 11, 50),
    (12, 13, 60),
    (14, 15, 70),
    (16, 16, 80),
    (17, 99, 90),
]
# Groups with no "U<age>" in the name (adult/open-age) play the full 90.
MATCH_DURATION_MINS = 90
# Added to every match for half-time and added-on time.
MATCH_BUFFER_MINS = 10

OUTPUT_FIELDS = [
    "group_name",
    "date",
    "kick_off",
    "end_time",
    "meet_time_mins",
    "template",
    "opponent",
    "venue_name",
    "venue_address",
    "directions_url",
    "description",
    "rsvp_date",
    "send_date",
    "max_players",
    "auto_accept",
    "responses_admin_only",
    "comments_disabled",
    "banner_colour",
    "status",
    "banner_status",
    "event_id",
    "fixture_id",
    "review_flag",
    "review_detail",
    "fa_status",
]


def load_config(path: Path) -> dict:
    with open(path) as f:
        return json.load(f)


def fetch_csv(url: str) -> str:
    with urllib.request.urlopen(url) as resp:
        return resp.read().decode("utf-8")


def normalise_date(raw: str) -> str:
    """Accept DD/MM/YYYY and pass through; try common alternatives."""
    raw = raw.strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return raw  # return as-is if unrecognised


def normalise_time(raw: str) -> str:
    """Accept HH:MM or H:MM and return HH:MM (24hr)."""
    raw = raw.strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(raw, fmt).strftime("%H:%M")
        except ValueError:
            continue
    return raw


def match_length_for_group(group_name: str) -> int:
    """'PNFC U8 Boys (Grey)' -> 50 — MATCH_LENGTH_BY_AGE plus MATCH_BUFFER_MINS."""
    mins = MATCH_DURATION_MINS
    m = re.search(r"\bu\s?(\d{1,2})\b", group_name or "", re.IGNORECASE)
    if m:
        age = int(m.group(1))
        mins = next((n for lo, hi, n in MATCH_LENGTH_BY_AGE if lo <= age <= hi), MATCH_DURATION_MINS)
    return mins + MATCH_BUFFER_MINS


def compute_end_time(kick_off: str, duration_mins: int = MATCH_DURATION_MINS) -> str:
    """Add duration_mins onto a HH:MM kick-off time. Returns "" if kick_off isn't HH:MM."""
    try:
        start = datetime.strptime(kick_off.strip(), "%H:%M")
    except ValueError:
        return ""
    return (start + timedelta(minutes=duration_mins)).strftime("%H:%M")


def derive_template(home_away: str, competition: str, overrides: dict,
                    venue: str = "", home_venues: list | None = None) -> str:
    """Map home/away field and optionally competition keywords to template value.

    Cup games are ordinary home/away matches (no override), so they get FA's
    H/A like a league game. When FA gives neither, the venue decides: one of
    config's home_venues is home, any other named venue is away."""
    comp_lower = competition.lower()
    for keyword, tmpl in overrides.items():
        if keyword in comp_lower and tmpl is not None:
            return tmpl

    ha = home_away.strip().upper()
    if ha in ("H", "HOME"):
        return "home"
    if ha in ("A", "AWAY"):
        return "away"
    venue_lower = venue.strip().lower()
    if venue_lower:
        if any(h.lower() in venue_lower for h in (home_venues or [])):
            return "home"
        return "away"
    return home_away.strip().lower()


def cup_description(competition: str, template: str, opponent: str) -> str:
    """'Cup: Away match vs X' for a cup game, else "" (04_create_fixtures.py
    then uses the template's own "Away match vs X"). The PNFC app, vault notes
    and finance tell a cup game from a league one by "cup" in the Spond
    description, since matchInfo.type is only HOME/AWAY."""
    comp = competition.strip()
    if "cup" not in comp.lower() or template not in ("home", "away") or not opponent:
        return ""
    return f"{comp}: {template.capitalize()} match vs {opponent}"


# Identical copy of PNFC/venue_case.py's nice() (separate repo, like
# MATCH_LENGTH_BY_AGE): FA gives venues in capitals; show them readably.
VENUE_KEEP_UPPER = {"FC", "AFC", "JFC", "YFC", "CFC", "QKA", "YMCA", "CIC", "UK", "GB", "PE", "RAF", "MUGA", "3G", "4G"}
VENUE_SMALL = {"of", "the", "and", "at", "on", "in", "for", "to", "by"}
_VENUE_WORD = re.compile(r"[A-Za-z0-9']+")


def _venue_word(w: str, first: bool) -> str:
    if any(c.isdigit() for c in w) or w in VENUE_KEEP_UPPER:
        return w
    low = w.lower()
    if low in ("st", "mr", "dr"):
        return low.capitalize()
    if len(w) <= 3 and not re.search(r"[AEIOUY]", w):
        return w                      # vowel-less short word: initials, e.g. "PNF"
    if not first and low in VENUE_SMALL:
        return low
    return low[:1].upper() + low[1:]


def nice_venue(text: str) -> str:
    """'WERRINGTON LEISURE CENTRE' -> 'Werrington Leisure Centre'. Only an
    all-capitals string changes; anything with a lower-case letter is left."""
    if not isinstance(text, str) or not text or any(c.islower() for c in text) \
            or not any(c.isupper() for c in text):
        return text
    out, first, pos = [], True, 0
    for m in _VENUE_WORD.finditer(text):
        out.append(text[pos:m.start()])
        out.append(_venue_word(m.group(0), first))
        first = False
        pos = m.end()
    out.append(text[pos:])
    return "".join(out)


def normalise_team_name(name: str) -> str:
    """Lowercase and drop a standalone "FC" token, so e.g. "Peterborough
    Northside U10" matches a config key of "Peterborough Northside FC U10".
    The scraper's source data doesn't include "FC" for boys' teams even
    though that's the correct/canonical team name in config.json."""
    words = [w for w in name.split() if w.upper() != "FC"]
    return " ".join(words).lower()


def transform_row(row: dict, team_mapping: dict, defaults: dict, comp_overrides: dict,
                  home_venues: list | None = None) -> dict | None:
    team = row.get("team", "").strip()
    group_name = team_mapping.get(team)
    if group_name is None:
        # Try case-insensitive fallback
        team_lower = team.lower()
        for k, v in team_mapping.items():
            if k.lower() == team_lower:
                group_name = v
                break
    if group_name is None:
        # Try again ignoring a standalone "FC" token on either side
        team_normalised = normalise_team_name(team)
        for k, v in team_mapping.items():
            if normalise_team_name(k) == team_normalised:
                group_name = v
                break
    if group_name is None:
        print(f"WARNING: no group_name mapping for team '{team}' — row skipped", file=sys.stderr)
        return None

    template = derive_template(
        row.get("home_away", ""),
        row.get("competition", ""),
        comp_overrides,
        row.get("venue", ""),
        home_venues,
    )
    opponent = row.get("opponent", "").strip()

    kick_off = normalise_time(row.get("time", ""))

    return {
        "group_name": group_name,
        "date": normalise_date(row.get("date", "")),
        "kick_off": kick_off,
        "end_time": compute_end_time(kick_off, match_length_for_group(group_name)) or defaults["end_time"],
        "meet_time_mins": defaults["meet_time_mins"],
        "template": template,
        "opponent": opponent,
        "venue_name": nice_venue(row.get("venue", "").strip()),
        "venue_address": defaults["venue_address"],
        "directions_url": defaults["directions_url"],
        "description": cup_description(row.get("competition", ""), template, opponent) or defaults["description"],
        "rsvp_date": defaults["rsvp_date"],
        "send_date": defaults["send_date"],
        "max_players": defaults["max_players"],
        "auto_accept": defaults["auto_accept"],
        "responses_admin_only": defaults["responses_admin_only"],
        "comments_disabled": defaults["comments_disabled"],
        "banner_colour": defaults["banner_colour"],
        "status": "",
        "banner_status": "",
        "event_id": "",
        "fixture_id": row.get("fixture_id", "").strip(),
        "review_flag": "",
        "review_detail": "",
        # FA's own "Status / Notes" text (e.g. "Postponed") — a dedicated
        # column, deliberately separate from "status" above, which the
        # PNFC repo's scripts (04_create_fixtures.py, 05_delete_fixtures.py,
        # app.py's dashboard) all read as the Spond event lifecycle state
        # (CREATED/FAILED/DELETED/...). Overloading that field would make
        # a postponed fixture look like an unrecognised Spond status.
        "fa_status": row.get("status", "").strip(),
    }


def main():
    parser = argparse.ArgumentParser(description="Transform FA scraper CSV to fixture import format")
    parser.add_argument("--input", help="Path to input CSV (omit to fetch from URL in config)")
    parser.add_argument("--output", default="fixtures_import.csv", help="Output CSV path")
    parser.add_argument("--config", default=str(SCRIPT_DIR / "config.json"), help="Config JSON path")
    args = parser.parse_args()

    cfg = load_config(Path(args.config))
    team_mapping = cfg["team_mapping"]
    defaults = cfg["defaults"]
    comp_overrides = cfg.get("competition_template_overrides", {})
    home_venues = cfg.get("home_venues", [])

    if args.input:
        raw = Path(args.input).read_text(encoding="utf-8")
    else:
        url = cfg["source_csv_url"]
        print(f"Fetching CSV from {url}", file=sys.stderr)
        raw = fetch_csv(url)

    reader = csv.DictReader(StringIO(raw))
    rows = list(reader)
    print(f"Read {len(rows)} input rows", file=sys.stderr)

    out_rows = []
    for row in rows:
        transformed = transform_row(row, team_mapping, defaults, comp_overrides, home_venues)
        if transformed:
            out_rows.append(transformed)

    print(f"Writing {len(out_rows)} output rows to {args.output}", file=sys.stderr)

    with open(args.output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        writer.writerows(out_rows)

    print("Done.", file=sys.stderr)


if __name__ == "__main__":
    main()
