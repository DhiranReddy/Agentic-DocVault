from app.main import location_hint


def test_location_hint_from_file_caption():
    assert location_hint("save this in Taxes/2026") == "Taxes/2026"
    assert location_hint("folder: Identity/2026") == "Identity/2026"
    assert location_hint("electricity bill") == ""
