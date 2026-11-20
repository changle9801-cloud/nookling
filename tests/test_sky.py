"""The light and the garden by the time of day and of year (web/sky.js), run in node where there is one."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

SKY = (Path(__file__).parent.parent / "src" / "nookling" / "web" / "sky.js").as_uri()
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs node")


def ask(body: str):
    run = f"console.log(JSON.stringify(await (async () => {{ {body} }})()));"
    script = f'import {{ lightAt, seasonAt, DAY }} from "{SKY}";\n{run}'
    done = subprocess.run([NODE, "--input-type=module"], input=script, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def light(when: str, south: bool = False):
    return ask(f'return lightAt(new Date("{when}"), {json.dumps(south)});')


def season(when: str, south: bool = False):
    return ask(f'return seasonAt(new Date("{when}"), {json.dumps(south)});')


def test_noon_is_the_full_day_and_midnight_is_dark_but_not_black():
    noon, midnight = light("2026-07-01T12:00"), light("2026-07-01T00:00")
    assert noon["night"] == 0 and noon["power"] == 2.3 and noon["up"]
    assert midnight["night"] == 1 and not midnight["up"]
    assert 0 < midnight["power"] < noon["power"] and midnight["fill"] >= 0.8  # the house can still be seen


def test_summer_evenings_are_light_and_winter_ones_dark_the_other_way_round_in_the_south():
    assert light("2026-06-21T19:00")["up"] and not light("2026-12-21T19:00")["up"]
    assert light("2026-12-21T19:00", south=True)["up"] and not light("2026-06-21T19:00", south=True)["up"]
    assert light("2026-12-21T18:00")["night"] > light("2026-06-21T18:00")["night"]


def test_the_light_never_jumps_through_the_day():
    steps = ask(
        """
        const out = [];
        let last = null;
        for (let m = 0; m < 1440; m += 5) {
          const l = lightAt(new Date(2026, 2, 21, 0, m));
          if (last) out.push(["power", "arc", "night"].map((k) => Math.abs(l[k] - last[k])));
          last = l;
        }
        return out;
        """
    )
    assert max(s[0] for s in steps) < 0.25 and max(s[1] for s in steps) < 0.1 and max(s[2] for s in steps) < 0.1


@pytest.mark.parametrize(
    "when, fall, bare, snow",
    [
        ("2026-01-15T12:00", "snow", True, True),
        ("2026-04-20T12:00", "petal", False, False),
        ("2026-07-10T12:00", None, False, False),
        ("2026-10-12T12:00", "leaf", False, False),
    ],
)
def test_the_year_goes_round(when, fall, bare, snow):
    s = season(when)
    assert s["fall"] == fall and (s["bare"] >= 0.95) == bare and (s["snow"] > 0.5) == snow
    assert all(c.startswith("#") and len(c) == 7 for c in [*s["leaves"], s["grass"], s["grassDark"]])


def test_the_south_has_the_other_season_and_the_turn_of_the_year_is_seamless():
    assert season("2026-01-15T12:00", south=True)["snow"] == 0 and season("2026-07-15T12:00", south=True)["snow"] > 0.5
    assert season("2026-12-31T12:00")["snow"] == season("2027-01-01T12:00")["snow"] == 1


def test_every_page_script_parses(tmp_path):
    """node --check does not catch a syntax error in a .js file that has imports: as .mjs, it does."""
    web = Path(__file__).parent.parent / "src" / "nookling" / "web"
    for js in web.glob("*.js"):
        copy = tmp_path / f"{js.stem}.mjs"
        copy.write_text(js.read_text(encoding="utf-8"), encoding="utf-8")
        done = subprocess.run([NODE, "--check", str(copy)], capture_output=True, text=True, encoding="utf-8")
        assert done.returncode == 0, f"{js.name}: {done.stderr}"


def test_home_clock_uses_server_time_and_zone_then_keeps_moving():
    module = (Path(__file__).parent.parent / "src" / "nookling" / "web" / "homeclock.js").as_uri()
    shown = ask(
        f"const {{ HomeClock }} = await import({json.dumps(module)});"
        """
        process.env.TZ = "America/Chicago";
        let elapsed = 0;
        Object.defineProperty(globalThis, "performance", { value: { now: () => elapsed } });
        const clock = new HomeClock();
        clock.set({ mode: "custom", timestamp: Date.parse("2030-05-08T15:30:00Z") / 1000,
          timezone: "Asia/Shanghai", utc_offset: 28800 });
        const first = clock.localInput();
        elapsed += 3600000;
        const later = clock.localInput();
        clock.set({ mode: "system", timestamp: Date.parse("2026-11-02T10:00:00Z") / 1000,
          timezone: null, utc_offset: -21600 });
        return [first, later, clock.localInput()];
        """
    )
    assert shown == ["2030-05-08T23:30", "2030-05-09T00:30", "2026-11-02T04:00"]


def test_dragging_time_serializes_writes_and_keeps_the_last_value():
    module = (Path(__file__).parent.parent / "src" / "nookling" / "web" / "homeclock.js").as_uri()
    result = ask(
        f"const {{ ClockUpdates }} = await import({json.dumps(module)});"
        """
        const calls = [], jobs = [], shown = [], errors = [];
        const updates = new ClockUpdates({ interval: 0,
          save: value => { calls.push(value); return new Promise((resolve, reject) => jobs.push({resolve, reject})); },
          settled: value => shown.push(value), failed: err => errors.push(err.message) });
        updates.put("12:00");
        updates.put("18:00");
        updates.put("23:59", true);
        const whileWaiting = [...calls];
        jobs[0].resolve("12:00");
        await new Promise(resolve => setImmediate(resolve));
        const beforeFinal = [...shown];
        jobs[1].resolve("23:59");
        await new Promise(resolve => setImmediate(resolve));
        updates.put("bad date", true);
        jobs[2].reject(new Error("invalid time"));
        await new Promise(resolve => setImmediate(resolve));
        updates.put("system", true);
        jobs[3].resolve("system");
        await new Promise(resolve => setImmediate(resolve));
        return {whileWaiting, beforeFinal, calls, shown, errors, pending: updates.pending};
        """
    )
    assert result == {
        "whileWaiting": ["12:00"],
        "beforeFinal": [],
        "calls": ["12:00", "23:59", "bad date", "system"],
        "shown": ["23:59", "system"],
        "errors": ["invalid time"],
        "pending": False,
    }
