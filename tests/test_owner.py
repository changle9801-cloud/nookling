import pytest

from nookling import owner
from nookling.db import Database


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    yield d
    d.close()


@pytest.fixture
def now(monkeypatch):
    """A clock the test moves by hand."""
    t = [1_800_000_000.0]
    monkeypatch.setattr(owner, "clock", lambda: t[0])
    return t


def test_passwords_are_salted_hashes():
    a, b = owner.hash_password("门口的猫很可爱"), owner.hash_password("门口的猫很可爱")
    assert a != b and "门口的猫" not in a and a.startswith("scrypt$")
    assert owner.verify_password("门口的猫很可爱", a)
    assert not owner.verify_password("门口的狗很可爱", a)
    assert not owner.verify_password("anything", "not a hash")


def test_setting_up_happens_once(db):
    assert not owner.is_set_up(db) and owner.name(db) is None
    owner.set_up(db, "  小林 ", "a long password")
    assert owner.is_set_up(db) and owner.name(db) == "小林"
    assert owner.password_ok(db, "a long password")
    assert not owner.password_ok(db, "a long passwork")
    with pytest.raises(owner.OwnerError, match="已经设置过"):
        owner.set_up(db, "大阪", "another password")
    assert owner.name(db) == "小林"


@pytest.mark.parametrize(
    "name, password, problem",
    [
        ("", "a long password", "称呼"),
        ("小" * 21, "a long password", "称呼"),
        ("小林", "short", "至少 8 位"),
        ("小林", "x" * 201, "最多"),
    ],
)
def test_what_a_setup_needs(db, name, password, problem):
    with pytest.raises(owner.OwnerError, match=problem):
        owner.set_up(db, name, password)
    assert not owner.is_set_up(db)


def test_a_session_lasts_while_it_is_used(db, now):
    token = owner.start_session(db)
    assert owner.session_ok(db, token)
    assert not owner.session_ok(db, token + "x") and not owner.session_ok(db, None)
    for _ in range(3):  # used every 20 days: still signed in after 60
        now[0] += 20 * 86400
        assert owner.session_ok(db, token)
    now[0] += owner.SESSION_DAYS * 86400 + 1
    assert not owner.session_ok(db, token)


def test_only_a_hash_of_the_token_is_kept(db):
    token = owner.start_session(db)
    stored = db.all("SELECT token_hash FROM sessions")
    assert len(stored) == 1 and token not in stored[0]["token_hash"]


def test_long_unused_sessions_are_dropped(db, now):
    owner.start_session(db)
    now[0] += (owner.SESSION_DAYS + 1) * 86400
    owner.start_session(db)
    assert len(db.all("SELECT * FROM sessions")) == 1


def test_signing_out(db):
    a, b = owner.start_session(db), owner.start_session(db)
    owner.end_session(db, a)
    assert not owner.session_ok(db, a) and owner.session_ok(db, b)


def test_a_new_password_signs_everyone_out(db):
    with pytest.raises(owner.OwnerError, match="还没设置"):
        owner.reset_password(db, "a long password")
    owner.set_up(db, "小林", "a long password")
    token = owner.start_session(db)
    owner.reset_password(db, "another long one")
    assert owner.password_ok(db, "another long one") and not owner.password_ok(db, "a long password")
    assert not owner.session_ok(db, token)
