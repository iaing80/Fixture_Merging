"""New FA rows leave the event settings blank, so PNFC's 04_create_fixtures.py
takes them from the sheet's Templates tab. A TRUE/FALSE written into the row
always beats the template, so a default here silently overrode it (every new
row arrived with responses_admin_only FALSE although every template said TRUE)."""
import json
from pathlib import Path

import transform

TEMPLATE_SETTINGS = ("meet_time_mins", "max_players", "auto_accept", "responses_admin_only", "comments_disabled")
CONFIG = json.loads((Path(__file__).parent / "config.json").read_text())


def test_config_leaves_template_settings_blank():
    for key in TEMPLATE_SETTINGS:
        assert CONFIG["defaults"][key] == "", key


def test_new_row_has_blank_template_settings():
    row = {"team": "Peterborough Northside FC U11", "date": "09/01/2027", "time": "10:30",
           "home_away": "H", "opponent": "Thorney U11 Yellows", "venue": "Werrington Leisure Centre",
           "competition": "League"}
    out = transform.transform_row(row, CONFIG["team_mapping"], CONFIG["defaults"],
                                  CONFIG["competition_template_overrides"], CONFIG["home_venues"])
    assert out["group_name"] == "PNFC U11 Boys"
    for key in TEMPLATE_SETTINGS:
        assert out[key] == "", key
