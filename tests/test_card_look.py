"""Her details, wishes and what they talk over shown as panels and cards, not lines of text (lively.md, 57)."""

import json
from pathlib import Path

import nookling

WEB = Path(nookling.__file__).parent / "web"


def test_her_details_are_panels_with_small_cards():
    page = (WEB / "family.js").read_text(encoding="utf-8")
    assert 'h("div", { class: "fam-panels fam-interests" }' in page
    for part in ("p-following", "p-tags", "p-cares", "p-skills"):
        assert f'panel("{part}"' in page, part
    assert 'class: "fam-panel p-changes fam-changes"' in page  # her own changes to her card: a panel that opens
    assert 'class: "fam-now"' in page  # what she is doing and means to: two short lines, not a paragraph
    assert "fam-following" not in page  # the old rows of text are gone


def test_wishes_and_what_they_talk_over_are_cards_coloured_by_where_they_stand():
    page = (WEB / "arrange.js").read_text(encoding="utf-8")
    assert "wish-card tone-" in page and "--who: ${w.color}" in page
    assert 'const DONE = { done: "done", stocked: "done", failed: "no", declined: "off" }' in page
    assert "wish-card talk tone-" in page
    # The pickers for something from storage or a book come only when that answer is pressed.
    assert 'class: "wish-more", hidden: true' in page and "showMore(" in page
    css = (WEB / "style.css").read_text(encoding="utf-8")
    for tone in ("waiting", "going", "done", "no", "off"):
        assert f"--tone-{tone}:" in css and f"--tone-{tone}-bg:" in css, tone
    assert ".wish-card::before" in css and ".fam-panel.p-cares" in css
    for lang in ("zh", "en"):
        words = json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        for key in ("family.now", "family.cares_closed", "arrange.wish_waiting", "arrange.wish_going",
                    "arrange.wish_from_storage", "arrange.talked_over_title"):  # fmt: skip
            assert words[key], (lang, key)
