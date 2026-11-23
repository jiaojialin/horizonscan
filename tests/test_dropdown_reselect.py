"""Re-picking the option a single-choice dropdown already shows closes its menu (Dash 4 fires no change for it)."""
from __future__ import annotations

from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "src/horizonscan/web/assets/dropdown_reselect.js"


def test_the_script_ships_with_the_app_and_closes_only_single_choice_menus():
    from horizonscan.web.app import create_app

    app = create_app(start_scheduler=False)
    assert Path(app.config.assets_folder) == SCRIPT.parent  # Dash serves every .js in the assets folder
    js = SCRIPT.read_text(encoding="utf-8")
    assert ".dash-dropdown-option" in js and 'input[type="radio"]' in js  # checkboxes (multi) are left alone
    assert "input.checked" in js and "'Escape'" in js  # only the already-chosen option, closed the menu's own way
