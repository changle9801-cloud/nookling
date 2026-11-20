"""A book in parts: a folder of files, a novel's chapters or a collection's stories, read one after another
(lively.md, 61)."""

import asyncio
import json
from pathlib import Path

import pytest
from test_volumes import NOW, FakeLife, home, put_book  # noqa: F401 - home is a fixture

import nookling
from nookling.plugins import books
from nookling.plugins.books import volumes

WEB = Path(nookling.__file__).parent / "web"
STORY = "{name}的故事开头。" * 300 + "\n" + "{name}的故事后来。" * 300


def collection(data, folder="狂想天外"):
    """Three stories, put in out of order and numbered the way people number files: 2 before 10."""
    put_book(data, f"{folder}/10_来自湖底的恐怖.md", "# 湖底\n" + STORY.format(name="湖"))
    put_book(data, f"{folder}/2_外来之物.md", STORY.format(name="外"))
    put_book(data, f"{folder}/01 寻找者.txt", STORY.format(name="寻"))


def test_a_folder_is_one_book_its_files_parts_in_the_order_of_their_names(home):  # noqa: F811
    db, house, a, b, c, clock, data = home
    collection(data)
    put_book(data, "1984.txt", "老大哥在看着你。" * 400)  # a number that is the name stays
    found = volumes.scan(db, NOW)
    assert [f["title"] for f in found] == ["1984", "狂想天外"]
    book = found[1]
    assert book["folder"] is True and found[0]["folder"] is False and found[0]["parts"][0]["id"] == found[0]["id"]
    # In the order of their names, 2 before 10; a "# heading" on the first line names a part, else its file does.
    assert [p["title"] for p in book["parts"]] == ["寻找者", "外来之物", "湖底"]
    assert book["sittings"] == sum(p["sittings"] for p in book["parts"]) and book["sittings"] >= 6
    line = volumes.line(db, a)
    assert f"[{book['id']}]《狂想天外》（还没翻开，3 篇共 {book['sittings']} 段）" in line and "一篇接一篇读" in line


def test_she_reads_part_after_part_and_never_across_two(home):  # noqa: F811
    db, house, a, b, c, clock, data = home
    collection(data)
    (book,) = volumes.scan(db, NOW)
    first, second, _ = book["parts"]
    life = FakeLife(db, house, {"text": "有人在找什么", "share": "", "felt": ""})
    summary, ref = asyncio.run(volumes.read(life, a, {"volume": book["id"]}))
    assert summary == f"读了《狂想天外》第 1 篇《寻找者》第 1 段（这一篇共 {first['sittings']} 段）"
    assert ref == f"book:{book['id']}" and life.doing == ["📖 在读《狂想天外》·寻找者"]
    prompt = life.prompts[0]
    assert "拿了《狂想天外》第 1 篇《寻找者》" in prompt and "全书 3 篇，这是第 1 篇" in prompt
    assert "寻的故事开头" in prompt and "外的故事" not in prompt
    # Her mark is on the part; the menu says where she is.
    assert volumes.marks(db, a["id"])[first["id"]]["at"] == 1
    assert "你读到第 1 篇《寻找者》第 1 段，全书 3 篇" in volumes.line(db, a)
    for _ in range(first["sittings"] - 1):
        summary, _ = asyncio.run(volumes.read(life, a, {"volume": "狂想天外"}))
    assert summary.endswith("，这一篇读完了")
    assert "下一篇是第 2 篇《外来之物》，全书 3 篇" in volumes.line(db, a)
    # The next sitting is the start of the next part, with what she said of the last one.
    life.wrote = {"text": "外面来的东西"}
    asyncio.run(volumes.read(life, a, {"volume": "外来之物"}))  # a part's name finds its book
    prompt = life.prompts[-1]
    assert "第 2 篇《外来之物》" in prompt and "这回从头读起，这一篇" in prompt and "寻的故事" not in prompt
    assert "你前面读到的，是你自己当时记下的：有人在找什么" in prompt
    # To the end of the book.
    while not volumes.where(book, volumes.marks(db, a["id"]))["done"]:
        summary, _ = asyncio.run(volumes.read(life, a, {"volume": book["id"]}))
    assert summary.endswith("，整本读完了") and volumes.line(db, a) is None
    with pytest.raises(ValueError, match="已经读完了"):
        asyncio.run(volumes.read(life, a, {"volume": book["id"]}))
    # The page: the book, its parts, and who is how far in each.
    seen = next(x for x in c.get("/api/books").json()["books"] if x["folder"])
    assert seen["readers"][a["id"]] == {"at": book["sittings"], "done": True, "part": None, "in_part": 0}
    assert [p["title"] for p in seen["parts"]] == ["寻找者", "外来之物", "湖底"]
    assert all(p["readers"][a["id"]]["done"] for p in seen["parts"]) and "file" not in seen["parts"][0]


def test_a_part_put_in_later_moves_nobodys_place_and_is_told(home):  # noqa: F811
    db, house, a, b, c, clock, data = home
    collection(data)
    (book,) = volumes.scan(db, NOW)
    asyncio.run(volumes.read(FakeLife(db, house, {"text": "读了"}), a, {"volume": book["id"]}))
    told = books.told(db, house, b["id"], NOW + 60)
    assert f"- 书架上新到了一本书《狂想天外》（小林放的，3 篇共 {book['sittings']} 段；想读选 book）" in told
    # A new story goes in at the front: her place in 寻找者 stays where it was, and she hears of it.
    put_book(data, "狂想天外/00_序.md", "序言。" * 500)
    later = NOW + 3600
    (now_book,) = volumes.scan(db, later)
    assert [p["title"] for p in now_book["parts"]][:2] == ["序", "寻找者"]
    assert volumes.where(now_book, volumes.marks(db, a["id"]))["read"] == 1
    assert any("《狂想天外》里新添了一篇《序》" in line for line in books.told(db, house, a["id"], later))
    # She goes on in order: the new one first, since it comes first and she has not read it.
    assert "下一篇是第 1 篇《序》" in volumes.line(db, a)


def test_the_page_shows_a_book_in_parts():
    panel = (WEB / "arrange.js").read_text(encoding="utf-8")
    assert 'h("details", { class: "book-parts" }' in panel and "book.parts.map((part)" in panel
    for lang in ("zh", "en"):
        words = json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        assert words["books.parts"] and words["books.read_to_part"] and words["books.next_part"]
