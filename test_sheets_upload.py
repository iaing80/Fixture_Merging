"""Tests for how sheets_upload.py keeps CHANGED review flags.

The first run that sees a change copies FA's new values into the sheet and
flags the row CHANGED. On the next run the sheet already matches FA, so a
plain diff finds nothing. The flag must survive that until
17_apply_changes.py (in PNFC) has pushed the change to Spond and cleared it.
"""
import sheets_upload as su


def _existing(**fields):
    row = {"_sheet_row": 5, "fixture_id": "31289190", "group_name": "PNFC U9 Boys",
           "date": "16/01/2027", "kick_off": "10:30", "venue_name": "Werrington Leisure Centre",
           "opponent": "GD FC U9 Black", "template": "home", "event_id": "EVT",
           "review_flag": "", "review_detail": "", "fa_status": "", "description": "",
           "end_time": "11:20"}
    row.update(fields)
    return row


def _incoming(**fields):
    row = {k: v for k, v in _existing().items()
           if k not in ("_sheet_row", "review_flag", "review_detail", "event_id")}
    row.update(fields)
    return row


def _run(monkeypatch, tmp_path, existing_rows, input_rows):
    """Run main() against fake sheet rows; return the cell updates it wrote."""
    import csv
    path = tmp_path / "in.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(input_rows[0].keys()))
        w.writeheader()
        w.writerows(input_rows)

    written = []
    for name in ("ensure_fa_status_column", "ensure_review_flag_highlighting",
                 "ensure_change_log_tab", "ensure_date_column_format",
                 "append_change_log", "append_rows"):
        monkeypatch.setattr(su, name, lambda *a, **k: None)
    monkeypatch.setattr(su, "get_service", lambda: None)
    monkeypatch.setattr(su, "convert_text_dates", lambda s: 0)
    monkeypatch.setattr(su, "get_existing_rows", lambda s: existing_rows)
    monkeypatch.setattr(su, "batch_write_cells", lambda s, cells: written.extend(cells))
    monkeypatch.setattr("sys.argv", ["sheets_upload.py", "--input", str(path),
                                     "--notify-summary", str(tmp_path / "n.json")])
    su.main()
    return {(r, field): v for r, field, v in written}


DETAIL = "opponent: 'F.O.X FC U9' → 'GD FC U9 Black'"


def test_changed_flag_survives_the_next_run(monkeypatch, tmp_path):
    # Sheet already synced to FA by the previous run, Spond not yet updated.
    existing = _existing(review_flag="CHANGED", review_detail=DETAIL)
    cells = _run(monkeypatch, tmp_path, [existing], [_incoming()])
    assert (5, "review_flag") not in cells
    assert (5, "review_detail") not in cells


def test_other_stale_flags_are_still_cleared(monkeypatch, tmp_path):
    existing = _existing(review_flag="CANCELLED?", review_detail="Not in today's scrape")
    cells = _run(monkeypatch, tmp_path, [existing], [_incoming()])
    assert cells[(5, "review_flag")] == ""
    assert cells[(5, "review_detail")] == ""


def test_second_change_keeps_the_pending_one(monkeypatch, tmp_path):
    existing = _existing(review_flag="CHANGED", review_detail=DETAIL)
    cells = _run(monkeypatch, tmp_path, [existing], [_incoming(kick_off="12:30", end_time="13:20")])
    assert cells[(5, "review_flag")] == "CHANGED"
    assert cells[(5, "review_detail")] == DETAIL + "; kick_off: '10:30' → '12:30'"


def test_same_field_changing_again_keeps_the_original_old_value(monkeypatch, tmp_path):
    existing = _existing(review_flag="CHANGED", review_detail=DETAIL)
    cells = _run(monkeypatch, tmp_path, [existing], [_incoming(opponent="Eunice FC U9")])
    assert cells[(5, "review_detail")] == "opponent: 'F.O.X FC U9' → 'Eunice FC U9'"


def test_change_reverted_before_apply_clears_the_flag(monkeypatch, tmp_path):
    # FA went FOX -> GD FC and back to FOX before anyone applied: Spond still
    # has FOX, so there is nothing left to push.
    existing = _existing(review_flag="CHANGED", review_detail=DETAIL)
    cells = _run(monkeypatch, tmp_path, [existing], [_incoming(opponent="F.O.X FC U9")])
    assert cells[(5, "opponent")] == "F.O.X FC U9"
    assert cells[(5, "review_flag")] == ""
    assert cells[(5, "review_detail")] == ""


def test_first_change_still_flags(monkeypatch, tmp_path):
    existing = _existing(opponent="F.O.X FC U9")
    cells = _run(monkeypatch, tmp_path, [existing], [_incoming()])
    assert cells[(5, "review_flag")] == "CHANGED"
    assert cells[(5, "review_detail")] == DETAIL
