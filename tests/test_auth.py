import pytest
from fastapi.testclient import TestClient

from nookling import owner
from nookling.app import COOKIE, create_app
from nookling.db import Database

CODE = "123456"
HERE = ("127.0.0.1", 50000)  # this machine
AWAY = ("192.168.1.20", 50000)  # another device on the network


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    yield d
    d.close()


@pytest.fixture
def client(db):
    def make(where=HERE):
        return TestClient(create_app(db, CODE), client=where)

    return make


def set_up(c, **extra):
    return c.post("/api/setup", json={"name": "小林", "password": "a long password", **extra})


def test_a_new_home_shows_the_wizard(client):
    assert client().get("/api/session").json() == {
        "set_up": False,
        "signed_in": False,
        "owner": None,
        "code_needed": False,
    }
    assert client(AWAY).get("/api/session").json()["code_needed"] is True


def test_setting_up_on_this_machine_signs_in(client, db):
    c = client()
    r = set_up(c)
    assert r.status_code == 200 and r.json()["owner"] == "小林"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie
    assert c.get("/api/home").json()["owner"] == "小林"
    assert set_up(client()).status_code == 409  # only once
    assert owner.name(db) == "小林"


def test_setting_up_from_another_device_needs_the_code(client, db):
    c = client(AWAY)
    assert set_up(c).status_code == 403
    assert set_up(c, code="654321").status_code == 403
    assert not owner.is_set_up(db)
    assert set_up(c, code=f" {CODE} ").status_code == 200


def test_too_many_wrong_codes_wait(client):
    c = client(AWAY)
    for _ in range(5):
        assert set_up(c, code="000000").status_code == 403
    assert set_up(c, code=CODE).status_code == 429


def test_a_bad_setup_says_why(client):
    r = client().post("/api/setup", json={"name": "小林", "password": "short"})
    assert r.status_code == 400 and "至少 8 位" in r.json()["detail"]


def test_everything_else_needs_signing_in(client):
    c = client()
    set_up(c)
    stranger = client(AWAY)
    assert stranger.get("/api/home").status_code == 401
    assert stranger.get("/api/session").json() == {
        "set_up": True,
        "signed_in": False,
        "owner": None,
        "code_needed": False,
    }
    # what a browser needs before signing in stays open
    assert stranger.get("/api/health").status_code == 200
    assert stranger.get("/").status_code == 200 and stranger.get("/static/app.js").status_code == 200


def test_signing_in_and_out(client):
    set_up(client())
    c = client(AWAY)
    assert c.post("/api/login", json={"password": "wrong password"}).status_code == 401
    r = c.post("/api/login", json={"password": "a long password"})
    assert r.status_code == 200 and r.json()["signed_in"] is True
    assert c.get("/api/home").status_code == 200
    c.post("/api/logout")
    assert c.get("/api/home").status_code == 401
    assert not any(k.startswith(COOKIE) for k in c.cookies)


def test_signing_out_ends_that_session_only(client):
    a, b = client(), client(AWAY)
    set_up(a)
    b.post("/api/login", json={"password": "a long password"})
    name = next(k for k in b.cookies if k.startswith(COOKIE))  # each home has its own (see app.COOKIE)
    token = b.cookies[name]
    b.post("/api/logout")
    assert a.get("/api/home").status_code == 200
    b.cookies.set(name, token)  # an old cookie kept somewhere does not work any more
    assert b.get("/api/home").status_code == 401


def test_too_many_wrong_passwords_wait(client):
    set_up(client())
    c = client(AWAY)
    for _ in range(5):
        assert c.post("/api/login", json={"password": "wrong password"}).status_code == 401
    assert c.post("/api/login", json={"password": "a long password"}).status_code == 429
    # another device is not held up by it
    assert client(("192.168.1.21", 50000)).post("/api/login", json={"password": "a long password"}).status_code == 200


def test_the_wait_ends(client, monkeypatch):
    t = [1_800_000_000.0]
    monkeypatch.setattr(owner, "clock", lambda: t[0])
    set_up(client())
    c = client(AWAY)
    for _ in range(5):
        c.post("/api/login", json={"password": "wrong password"})
    t[0] += 601
    assert c.post("/api/login", json={"password": "a long password"}).status_code == 200


def test_signing_in_before_setting_up(client):
    assert client().post("/api/login", json={"password": "a long password"}).status_code == 409


def test_cookies_are_secure_over_https(db):
    c = TestClient(create_app(db, CODE), base_url="https://home.test", client=HERE)
    assert "Secure" in set_up(c).headers["set-cookie"]


def test_two_homes_on_one_computer_keep_their_own_sign_in(tmp_path):
    names = []
    for folder in ("one", "two"):
        (tmp_path / folder).mkdir()
        db = Database.open(tmp_path / folder)
        owner.set_up(db, "小林", "a long password")
        c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
        c.post("/api/login", json={"password": "a long password"})
        names.append(next(k for k in c.cookies if k.startswith(COOKIE)))
        db.close()
    assert names[0] != names[1]  # both at localhost, which a browser does not tell apart by port
