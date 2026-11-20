"""Events the owner adds (lively.md, 73): nothing happens in a home that nobody added it to; weather falls the once
it was added for, and by itself only where the owner said so; a cat, once added with one of the models kept ahead
of time, comes and goes by its own rules until it is sent away."""

import random

import pytest
from fastapi.testclient import TestClient
from test_avatars import glb

from nookling import budget, connections, homeclock, ledger, members, owner, photos, plugins, things
from nookling.app import create_app
from nookling.db import Database
from nookling.house import House
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catmodels, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
HOUR, DAY = 3600.0, 86400.0


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    plugins.switch(db, "happenings", True)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    house.wander(a["id"], "stand", "living")
    yield db, house, a, clock, house.room(new["id"]), tmp_path
    db.close()


def cards(db, house, clock):
    return {c["id"]: c for c in happenings.view(db, house, clock())["happenings"]}


def said(db, hid):
    return [row["what"] for row in store.read(db, store.LOG, []) if row["id"] == hid]


def test_in_a_home_nobody_added_anything_to_nothing_happens(home):
    db, house, a, clock, _, _ = home
    for _ in range(40):  # ten days of the home's clock
        clock.t += 6 * HOUR
        assert happenings.step(db, house, clock()) is False
    assert all(store.state(db, hid) == {} for hid in happenings.ALL)  # nothing was even set to come
    shown = cards(db, house, clock)
    assert [c["shows"] for c in shown.values()] == [False, False] and "cat" not in shown  # no cat, no card
    assert happenings.told(db, house, a["id"], clock()) == [] and happenings.drawn(db, clock()) is None
    assert happenings.view(db, house, clock())["sky"] == "" and store.read(db, store.LOG, []) == []


def test_rain_added_falls_for_as_long_as_was_asked_this_once_and_does_not_come_back(home):
    db, house, a, clock, _, _ = home
    assert happenings.add(db, house, "rain", clock(), minutes=30) == "下雨了"
    st = store.state(db, "rain")
    assert st["on"] == {"since": clock(), "until": clock() + 30 * 60}
    rain = cards(db, house, clock)["rain"]
    assert (rain["on"], rain["going"], rain["shows"], rain["weather"]) == (False, True, True, True)
    assert rain["now"] == "正在下雨，大约还有 30 分钟。" and rain["facts"] == ["有过 1 回"]
    assert happenings.view(db, house, clock())["sky"] == "rain"
    assert happenings.told(db, house, a["id"], clock())[1] == "- 外面在下雨，雨点打在窗上。"
    with pytest.raises(ValueError, match="现在就正在下雨"):
        happenings.add(db, house, "rain", clock(), minutes=30)
    clock.t += 31 * 60
    assert happenings.step(db, house, clock()) is True  # though it does not come by itself, it is moved on to its end
    assert said(db, "rain") == ["下雨了", "雨停了"] and store.state(db, "rain")["on"] is None
    after = happenings.told(db, house, a["id"], clock())[1]
    assert after.startswith("- 雨停了有一会儿了")  # what it left is still told
    assert cards(db, house, clock)["rain"]["shows"] is False  # its card is gone from the page
    for _ in range(60):  # fifteen days: it was for that once
        clock.t += 6 * HOUR
        assert happenings.step(db, house, clock()) is False
    assert said(db, "rain") == ["下雨了", "雨停了"]
    # How long is kept within reason, whatever is asked.
    happenings.add(db, house, "rain", clock(), minutes=100000)
    assert store.state(db, "rain")["on"]["until"] == clock() + 360 * 60
    happenings.stop(db, house, "rain", clock())
    happenings.add(db, house, "rain", clock(), minutes="soon")
    assert store.state(db, "rain")["on"]["until"] == clock() + 60 * 60


def test_ticked_it_also_comes_by_itself_from_then_on_and_stopping_one_leaves_that_as_it_was(home):
    db, house, _, clock, _, _ = home
    happenings.add(db, house, "rain", clock(), minutes=60, auto=True)
    rain = cards(db, house, clock)["rain"]
    assert (rain["on"], rain["going"], rain["shows"]) == (True, True, True)
    happenings.stop(db, house, "rain", clock() + 600)  # 让它停: this one ends, and nothing else
    st = store.state(db, "rain")
    assert st["on"] is None and st["last"]["until"] == clock() + 600 and said(db, "rain") == ["下雨了", "雨停了"]
    rain = cards(db, house, clock)["rain"]
    assert (rain["on"], rain["going"], rain["shows"]) == (True, False, True)
    assert rain["facts"][1].startswith("下回大概：")
    clock.t = st["next"] + 1
    assert happenings.step(db, house, clock()) is True and said(db, "rain")[-1] == "下雨了"  # by itself, days later
    happenings.switch(db, "rain", False, house, clock())  # the switch off: it stops, and comes no more by itself
    assert store.state(db, "rain")["on"] is None and cards(db, house, clock)["rain"]["shows"] is False
    happenings.stop(db, house, "rain", clock())  # nothing falling: nothing to stop, nothing said
    assert said(db, "rain") == ["下雨了", "雨停了", "下雨了", "雨停了"]


def test_snow_added_while_it_rains_takes_the_sky_and_whatever_the_month(home):
    db, house, _, clock, _, _ = home
    clock.t += 150 * DAY  # June
    happenings.add(db, house, "rain", clock(), minutes=120)
    assert happenings.add(db, house, "snow", clock() + 60, minutes=30) == "下雪了"
    assert store.state(db, "rain")["on"] is None and said(db, "rain") == ["下雨了", "雨停了"]
    assert happenings.view(db, house, clock() + 60)["sky"] == "snow"
    with pytest.raises(KeyError):
        happenings.add(db, house, "meteor", clock())
    plugins.switch(db, "happenings", False)
    with pytest.raises(ValueError, match="这个扩展还没有打开"):
        happenings.add(db, house, "rain", clock() + 7200)


def test_the_cats_models_are_kept_ahead_of_time(home):
    db, _, _, _, _, data_dir = home
    with pytest.raises(Exception, match="这不是 .glb 文件"):
        catmodels.add(db, data_dir, b"not a model", "x.glb")
    made = glb(clips=("sit_idle", "eat", "hunt"))
    red = catmodels.add(db, data_dir, made, "  cat_red.glb ", " 橘色的虎斑猫。 ")
    assert (red["name"], red["look"]) == ("cat_red.glb", "橘色的虎斑猫")
    assert red["clips"] == {"sit": "sit_idle", "eat": "eat"}
    assert catmodels.path(data_dir, red["id"]).is_file() and len(red["id"]) == 10
    assert catmodels.add(db, data_dir, made, "again.glb") == red  # the same file: one
    grey = catmodels.add(db, data_dir, glb(clips=("walk",)), "cat_grey.glb")
    assert catmodels.view(db) == [
        {"id": red["id"], "name": "cat_red.glb", "look": "橘色的虎斑猫", "does": ["坐", "吃"],
         "own": ["sit_idle", "eat", "hunt"], "clips": {"sit": "sit_idle", "eat": "eat"}},
        {"id": grey["id"], "name": "cat_grey.glb", "look": "", "does": ["走"],
         "own": ["walk"], "clips": {"walk": "walk"}},
    ]  # fmt: skip
    # Every action in its file, each to be seen played (lively.md, 106), with what the home has a cat do with it.
    uses = catmodels.uses_view()
    assert uses["sit_idle"] == ["坐"] and uses["sit_down"] == ["坐下"] and uses["stand_meow"] == ["叫"]
    assert "hunt" not in uses  # in the file, not used: the page says so
    assert all(words for words in uses.values())
    assert catmodels.set_look(db, grey["id"], "灰色的虎斑猫，  尾巴尖是白的")["look"] == "灰色的虎斑猫， 尾巴尖是白的"
    with pytest.raises(catmodels.BadCat, match="没有这只猫的模型"):
        catmodels.set_look(db, "nosuchmodel", "x")
    with pytest.raises(catmodels.BadCat, match="正用着这个模型"):
        catmodels.remove(db, data_dir, red["id"], in_use=True)
    catmodels.remove(db, data_dir, red["id"])
    assert not catmodels.path(data_dir, red["id"]).exists() and [m["id"] for m in catmodels.all_(db)] == [grey["id"]]
    for i in range(catmodels.MOST - 1):
        catmodels.add(db, data_dir, glb(clips=(f"c{i}",)), f"{i}.glb")
    with pytest.raises(catmodels.BadCat, match="最多放 12 只"):
        catmodels.add(db, data_dir, glb(clips=("one_too_many",)), "more.glb")


def test_a_cat_added_with_its_model_comes_now_and_then_by_itself_until_it_is_sent_away(home):
    db, house, a, clock, garden, data_dir = home
    red = catmodels.add(db, data_dir, glb(clips=("sit_idle",)), "cat_red.glb", "橘色的虎斑猫")
    with pytest.raises(ValueError, match="没有这只猫的模型"):
        happenings.add(db, house, "cat", clock(), model="nosuchmodel")
    assert happenings.add(db, house, "cat", clock(), model=red["id"]).startswith("一只猫来到了花园，在")
    st = store.state(db, "cat")
    assert (st["model"], st["look"], st["visits"]) == (red["id"], "橘色的虎斑猫", 1)
    assert st["there"]["room"] == garden["id"]
    card = cards(db, house, clock)["cat"]
    assert (card["on"], card["going"], card["shows"], card["weather"]) == (True, True, True, False)
    assert happenings.drawn(db, clock())["v"] == red["id"]
    # Added again while it is here: another cat, a card of its own, nothing of the first one's.
    happenings.add(db, house, "cat", clock(), model=red["id"], text="又来了一只橘猫")
    (other,) = [cid for cid in store.cats(db) if cid != "cat"]
    assert other.startswith("cat-") and store.state(db, other)["title"] == "又来了一只橘猫"
    assert store.state(db, other)["visits"] == 1 and store.state(db, "cat")["visits"] == 1
    happenings.dismiss(db, house, clock(), cid=other)
    clock.t = st["there"]["until"] + 1
    assert happenings.step(db, house, clock()) is True  # it goes by itself...
    back = store.state(db, "cat")["next"]
    assert store.state(db, "cat")["there"] is None and back > clock()
    clock.t = max(back, NOW + 2 * DAY + 4 * HOUR)  # ...and by day, some days on, is back by itself
    while store.state(db, "cat")["there"] is None and clock.t < NOW + 12 * DAY:
        clock.t += HOUR
        happenings.step(db, house, clock())
    assert store.state(db, "cat")["there"] and store.state(db, "cat")["visits"] == 2
    house.wander(a["id"], "stand", garden["id"])
    assert happenings.told(db, house, a["id"], clock())  # she has seen it: the home keeps that of it
    assert a["id"] in store.state(db, "cat")["known"]
    happenings.dismiss(db, house, clock())
    assert store.state(db, "cat") == {} and said(db, "cat")[-1] == "那只猫不再来了"
    assert "cat" not in cards(db, house, clock) and happenings.drawn(db, clock()) is None  # no card, nothing drawn
    assert happenings.told(db, house, a["id"], clock()) == []
    # Added again, with the look written by hand: a cat nobody here has met.
    happenings.add(db, house, "cat", clock(), model=red["id"], look=" 一只没见过的橘猫 ")
    again = store.state(db, "cat")
    assert (again["look"], again["visits"], again.get("known", {})) == ("一只没见过的橘猫", 1, {})


def test_a_cat_cannot_be_added_where_there_is_no_garden_and_may_be_added_without_a_model(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    plugins.switch(db, "happenings", True)
    house = House(db, rng=random.Random(1))
    with pytest.raises(ValueError, match="家里还没有花园"):
        happenings.add(db, house, "cat", NOW)
    assert not store.switched_on(db, "cat")
    new = house.add_room("", [8, 6], [40, 0])
    house.dress_room(new["id"], {"purpose": "garden"})
    happenings.add(db, house, "cat", NOW)
    st = store.state(db, "cat")
    assert "model" not in st and st["look"] in cat.LOOKS and happenings.drawn(db, NOW) is None  # in words only
    db.close()


def test_a_home_from_before_keeps_what_it_had(tmp_path):
    db = Database.open(tmp_path)
    plugins.switch(db, "happenings", True)
    happenings.settle(db, tmp_path)  # a new home: nothing is switched on for it
    assert not any(store.switched_on(db, hid) for hid in happenings.ALL)
    db.close()

    old = tmp_path / "old"
    old.mkdir()
    db = Database.open(old)
    plugins.switch(db, "happenings", True)
    # As a home from before: the cat has been, with the one model it had; snow had been switched off by hand.
    had = {"v": "abc", "name": "cat_red.glb", "clips": {}}
    was = {"look": "橘白相间的小花猫", "visits": 2, "known": {"m-1": NOW}, "model": had}
    store.keep(db, "cat", was)
    store.switch(db, "snow", False)
    (old / "happenings").mkdir()
    (old / "happenings" / "cat.glb").write_bytes(glb(clips=("sit_idle",)))
    happenings.settle(db, old)
    assert [store.switched_on(db, hid) for hid in ("cat", "rain", "snow")] == [True, True, False]
    (model,) = catmodels.all_(db)
    assert (model["name"], model["look"], model["clips"]) == ("cat_red.glb", "橘白相间的小花猫", {"sit": "sit_idle"})
    st = store.state(db, "cat")
    assert st["model"] == model["id"] and st["visits"] == 2 and st["known"] == {"m-1": NOW}
    assert catmodels.path(old, model["id"]).is_file() and not (old / "happenings" / "cat.glb").exists()
    store.switch(db, "rain", False)
    happenings.settle(db, old)  # once: what the owner switched since is theirs
    assert not store.switched_on(db, "rain") and len(catmodels.all_(db)) == 1
    db.close()


def test_the_owners_page_adds_events_stops_them_and_keeps_the_cats_models(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    off = client.post("/api/happenings", json={"kind": "rain"}).json()
    assert off["detail"] == "「家里会发生的事」这个扩展还没有打开"
    plugins.switch(db, "happenings", True)
    shown = client.get("/api/happenings").json()
    assert [c["shows"] for c in shown["happenings"]] == [False, False] and shown["models"] == []
    assert shown["minutes"] == [5, 360]
    assert client.post("/api/happenings", json={"kind": "meteor"}).status_code == 404
    rain = client.post("/api/happenings", json={"kind": "rain", "minutes": 30, "auto": True}).json()
    card = next(c for c in rain["happenings"] if c["id"] == "rain")
    assert rain["sky"] == "rain" and (card["on"], card["going"], card["shows"]) == (True, True, True)
    assert client.post("/api/happenings", json={"kind": "rain"}).json()["detail"] == "现在就正在下雨"
    stopped = client.post("/api/happenings/rain/stop").json()
    card = next(c for c in stopped["happenings"] if c["id"] == "rain")
    assert stopped["sky"] == "" and (card["on"], card["going"], card["shows"]) == (True, False, True)
    assert client.post("/api/happenings/meteor/stop").status_code == 404
    # The cats' models: "cats" is the library, not a happening of that name.
    made = glb(clips=("sit_idle",))
    put = client.post("/api/happenings/cats?name=cat_red.glb&look=橘色的虎斑猫", content=made).json()
    mid = put["added"]
    assert put["models"] == [{"id": mid, "name": "cat_red.glb", "look": "橘色的虎斑猫", "does": ["坐"],
                              "own": ["sit_idle"], "clips": {"sit": "sit_idle"}}]  # fmt: skip
    assert put["action_uses"]["sit_idle"] == ["坐"]
    assert client.patch(f"/api/happenings/cats/{mid}", json={"look": "橘猫"}).json()["models"][0]["look"] == "橘猫"
    assert client.patch("/api/happenings/cats/nosuchmodel", json={"look": "x"}).status_code == 404
    assert client.get(f"/api/happenings/cats/{mid}/file").content[:4] == b"glTF"
    assert client.get("/api/happenings/cats/nosuchmodel/file").status_code == 404
    no_garden = client.post("/api/happenings", json={"kind": "cat", "model": mid})
    assert no_garden.status_code == 400 and no_garden.json()["detail"].startswith("家里还没有花园")
    drawn = client.post("/api/house/rooms", json={"purpose": "garden", "unnamed": True, "size": [8, 6], "at": [40, 0]})
    assert drawn.status_code == 200
    of = client.get("/api/house").json()["purposes"]["of"]
    garden = next(rid for rid, purpose in of.items() if purpose == "garden")
    came = client.post("/api/happenings", json={"kind": "cat", "model": mid, "look": "一只橘猫"})
    card = came.json()["happenings"][0]
    assert (card["on"], card["going"], card["look"], card["model"]["id"]) == (True, True, "一只橘猫", mid)
    assert came.json()["cat"]["there"]["room"] == garden
    in_use = client.delete(f"/api/happenings/cats/{mid}")
    assert in_use.status_code == 400 and "正用着这个模型" in in_use.json()["detail"]
    gone = client.delete("/api/happenings/cat").json()
    assert "cat" not in [c["id"] for c in gone["happenings"]] and gone["cat"] is None and gone["cats"] == []
    assert gone["log"][0]["what"] == "那只猫不再来了"
    assert client.delete(f"/api/happenings/cats/{mid}").json()["models"] == []
    assert client.delete(f"/api/happenings/cats/{mid}").status_code == 404
    db.close()


def test_the_hidden_browser_may_fetch_any_of_the_cats_models_and_nothing_else_of_the_page(tmp_path):
    photos.start(tmp_path, 8790)
    key = photos.key(tmp_path)
    assert photos.may(tmp_path, key, "GET", "/api/happenings/cats/0123456789/file")
    assert not photos.may(tmp_path, key, "DELETE", "/api/happenings/cats/0123456789")
    assert not photos.may(tmp_path, key, "POST", "/api/happenings/cats")
    assert not photos.may(tmp_path, key, "GET", "/api/happenings")
