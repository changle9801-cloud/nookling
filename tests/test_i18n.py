"""The page's words in more than one language (pages.md, 6)."""

import json
import re
from pathlib import Path

WORDS = Path(__file__).parent.parent / "src" / "nookling" / "web" / "i18n"
WEB = WORDS.parent


def words(lang: str) -> dict:
    return json.loads((WORDS / f"{lang}.json").read_text(encoding="utf-8"))


def test_every_language_has_the_same_words_with_the_same_blanks():
    zh = words("zh")
    for path in WORDS.glob("*.json"):
        other = json.loads(path.read_text(encoding="utf-8"))
        assert set(other) == set(zh), path.name
        for key, said in other.items():
            assert set(re.findall(r"\{(\w+)\}", said)) == set(re.findall(r"\{(\w+)\}", zh[key])), (path.name, key)


def test_every_word_the_pages_ask_for_is_there():
    asked = set()
    for js in WEB.glob("*.js"):
        # Keys are "area.what": a bare t("key") in a comment is not one.
        asked |= set(re.findall(r"""\bt\(\s*["'`](\w+\.[\w.]+)["'`]""", js.read_text(encoding="utf-8")))
    assert asked and asked <= set(words("zh")), asked - set(words("zh"))


def test_every_built_in_kind_of_furniture_has_a_name_in_every_language():
    from nookling import catalog

    for lang in ("zh", "en"):
        said = words(lang)
        assert all(f"kind.{kid}" in said for kid in catalog.KINDS), lang
    assert all(words("zh")[f"kind.{kid}"] == k["name"] for kid, k in catalog.KINDS.items())


def hides_hint(code: str) -> bool:
    """Whether a page that imports the ⓘ helper also has something of its own called ``hint``."""
    if not re.search(r"import \{[^}]*\bhint\b[^}]*\} from", code):
        return False
    body = re.sub(r"^import .*$", "", code, flags=re.M)
    return bool(re.search(r"\b(?:const|let|var) hint\b|[(,\[] *hint *(?:[,)\]]|=>)", body))


def test_no_page_hides_the_hint_helper_under_a_name_of_its_own():
    """A local ``hint`` over the imported one only fails once that page is opened."""
    assert hides_hint('import { h, hint } from "/static/ui.js";\nconst hint = 1;\n')
    assert hides_hint('import { h, hint } from "/static/ui.js";\nfor (const [a, hint] of x) {}\n')
    assert not hides_hint('import { h, hint } from "/static/ui.js";\nh("p", {}, hint(t("a.b")));\n')
    assert not hides_hint('import { h } from "/static/ui.js";\nconst hint = 1;\n')
    for js in WEB.glob("*.js"):
        assert not hides_hint(js.read_text(encoding="utf-8")), js.name
