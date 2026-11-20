# Writing plugins

English · [中文](plugins.zh-CN.md)

A plugin is Python code that runs inside Nookling and adds something to the home: a new kind of model connection, a bridge from the family chat to another app (like Telegram), something members see before they speak, a look at their answer before it goes out (to add a sticker, say), things members can do, things that change by themselves, or another way of doing one step of the home's work.

**Be clear about this first:** a plugin can read everything in the home and can reach the network. Nookling does not check whether someone else's plugin is safe, so a plugin it finds is off by default, and the owner confirms twice before turning it on. If you write one, say plainly in its description what it does.

If all you want is to give members another **tool** (weather, reading a page…), write an MCP server instead: it runs outside Nookling and can only do what its tools say. Add it under **扩展 / Extensions → 对外 / Outside → Add a tool**.

## Where it goes

Either:

1. **A folder** in the data directory's `extensions/`:

   ```
   extensions/
     plugin-hello/
       plugin.py        contains PLUGIN
       nookling.json    optional: {"kind": "plugin", "name": "hello", "title": "…", "about": "…"}
   ```

   Nookling only reads `nookling.json` to show the name and description; `plugin.py` runs only once the owner turns it on. A plugin's `name` is lowercase letters, digits and underscores, starting with a letter, and must not be one of the built-in plugins (`cli`, `telegram`, `stickers`, `spire`, `drawing`, `vectors`, `helpers`, `plants`, `notebook`, `hindsight`, `frames`, `books`, `hearth`, `happenings`, `games`). Without `nookling.json` the folder name is used (`-` becomes `_`). `nookling.json` may also give a `"tagline"` (one line for its card) and `"i18n": {"en": {"title": …, "about": …, "tagline": …}}` for an interface in another language.

2. **A Python package** installed into the Python Nookling runs with (`uv pip install …`), declaring an entry point in its `pyproject.toml`:

   ```toml
   [project.entry-points."nookling.plugins"]
   hello = "hello_plugin:PLUGIN"
   ```

Example: [`examples/plugin-hello`](../examples/plugin-hello). Copy the folder into `extensions/` to try it.

## What goes in PLUGIN

`PLUGIN` is a `nookling.plugins.Plugin`:

| Field | What it is |
| --- | --- |
| `name` | Its name, as above |
| `title`, `about`, `tagline` | The name, description and one-line summary shown in **Extensions → Plugins** (no `tagline`: the first sentence of `about`) |
| `i18n` | `title`, `about`, `tagline` in other languages: `{"en": {"title": …}}` |
| `kinds` | New kinds of model connection: `{"id": Kind(label, adapter, hint, model_hint, command)}`. The `adapter` has `complete(...)` and `list_models(conn)`; see `nookling/plugins/cli`. Optional: `options`/`form` (its own settings), `risky=True` (its program's own tools can't be made sure to be off, so the owner confirms), `subscription=True` (paid by subscription, not per token) |
| `bridge` | Connects the family chat to somewhere else: `bridge(home) -> object` with `async run()` (runs until cancelled), `heard(event)` (every message in the family chat, who is thinking), `changed()` (settings changed), `status() -> dict`. `home` has `db`, `chat`, `house`, `data_dir`, `tell`. See `nookling/plugins/telegram` |
| `settings` | Its own settings: `view(db) -> dict`, `change(db, body) -> dict` (on bad input `raise ValueError("words for the owner")`). Without a page of its own, **Settings** makes an input for each item `view` returns: text, number, switch; anything else is edited as JSON |
| `chat` | A hand in the family chat: `prompt(db, member) -> str` (extra words she sees before answering; empty for none), `reply(db, member, text) -> (text, [more messages])` (look at her answer, change it, or send more after it, each `{"text", "image"}`) |
| `activities` | Things a member can choose to do: `{"word": Activity(label, line, run)}`; see `nookling/plugins/spire`, `nookling/plugins/drawing`. `line` returning `None` keeps it off her menu; `records="note"` records and shows it as the home's own action of that name |
| `turn` | When it is her turn with no other reason, have her do one thing straight away instead of deciding: `turn(db, member, now) -> {"word", "trigger", "details"}`, or `None` to let her decide. See `nookling/plugins/notebook` |
| `engines` | Another way of doing one step (see **Engines** below): `{"id": Engine(kind, label, about, run, where)}` |
| `things` | Things that change by themselves, living on a kind of furniture: `{"id": Thing(label, on, start, grow, say, look, acts)}`. `grow(state, since, now)` uses rules only, no model; each such piece in the home has its own state, brought up to date from the time passed (`nookling/things.py`). What she does to it goes in `activities`; what the owner can do on the page goes in `acts`. See `nookling/plugins/plants` |

A plugin keeps its own data in the `home` table under the key `plugin.<name>`, and its files under `data_dir / "plugins" / <name>`.

Text a plugin gives to members (menu lines, what it tells them) is best written in Chinese, like the rest of what the home tells them.

## On and off

- Turn it on in **Extensions → Plugins**; someone else's asks twice. Once on, its code is loaded, its connection kinds and chat part work at once, and its bridge starts.
- Off: nothing it brought has any effect and its bridge stops. Its code stays loaded; to remove it completely, delete the folder or uninstall the package and restart Nookling.
- After changing a plugin's code, restart Nookling.
- If loading fails, **Plugins** shows where, and it stays off. Errors while running (say `prompt` raises) only go to the log and don't affect the family chat.

## Engines

Some steps of the home can be done another way. When a plugin brings an engine, the owner picks which one to use in **Extensions → Engines**; the default is the home's own.

| `kind` | When it is used | `run` | What it returns |
| --- | --- | --- | --- |
| `recall` | When a member speaks or decides, picking the memories that come to mind | `run(db, member_id, about, memories)`, may be async (to ask an embedding model, say) | Ids from `memories`, best first |
| `brush` | Drawing a picture | `async run(db, prompt, *, member, by_owner)` | The path of one image (png, jpg, webp) |
| `read` | A member reading an article from the reading list | `async run(url)` | `{"title", "text", "url", "read"}`, `text` at least 80 characters |
| `look` | The owner posting an image in the Telegram group | `async run(db, image, prompt, *, member)` | A few sentences on what is in it |

- **It only helps.** The home checks what comes back (ids must be among the memories it was given, an image must really be an image…). If it fails or returns something wrong, the home's own way is used that time, the reason is kept (visible in **Engines**), and the owner is told in the chat at most once an hour.
- **Memories stay in the home.** `recall` only gets what she can remember (her own and the family's, already filtered by scope). An engine with no storage of its own uses that snapshot directly; one that keeps an index or a graph is kept in step through `sync` below. Pinned memories are always included anyway.
- **Say where the data goes.** `where` is shown in **Engines**: say it stays on this computer, or where it is uploaded. Text starting with `本机`, `local` or `this computer` is shown green. It may also be `where(db)`, worked out from the settings.
- An `id` must be unique across all plugins; it is what the owner picks.

Example: [`examples/engine-recent`](../examples/engine-recent), a `recall` engine that only brings back the latest few things.

### Memory engines with state

A memory plugin still uses `Engine(kind="recall", ...)` and may also provide:

```python
async def sync(db, member_id, memories, *, namespace="live"):
    # Build or update the index from the full snapshot she may currently remember, and delete
    # documents that were withdrawn or changed. Raise while unfinished or failing: the home falls
    # back to its own recall this time.
    ...

async def recall(db, member_id, about, memories, *, namespace="live"):
    # Hybrid search, graph walks and ranking may happen inside the plugin.
    # Return ids from the original memories; keep an exact mapping back to them.
    ...

PLUGIN = Plugin(
    name="my_memory", title="My memory", about="What it does", settings=Settings,
    engines={"my_memory": Engine(
        "recall", "My memory", "How it finds what happened", recall,
        where=where, sync=sync, status=status,
    )},
)
```

- With `sync`, the core runs syncs and queries for the same home, engine, member and namespace one at a time; both `sync` and `run` take `namespace`. Existing vector and stateless engines need no change.
- `namespace="live"` is for real decisions, `"replay"` for the replay page. Keep them in separate index spaces: never let a replay's subset of history overwrite the live index.
- The memories, facts and sources a plugin is given are what its index can always be rebuilt from. Switching engines or turning the plugin off neither moves nor deletes the home's memories; when chosen again, it catches up from the new snapshot. Before returning results the core checks again what is visible now, so something deleted or made private while waiting on the network is not handed back.
- `status(db)` is a local diagnostic: a settings page may show index counts, running jobs and errors. Never return keys.
- While the plugin is off or its service is unreachable, no sync requests are sent, so copies the service already holds don't vanish by themselves; the next sync withdraws what is no longer allowed. To stop using a service for good, clear its memory store with the service's own delete calls.
- A plugin may build graphs or summaries in its own service. What reaches a member is still the home's original text with its source; generated conclusions are not written into her memories or character. Don't pass inference off as something she lived.

The first engine with state is `src/nookling/plugins/hindsight/`: give the service address in **Extensions → Plugins → Hindsight**, then choose Hindsight under **Extensions → Engines → Recall**. Several memory plugins may be on, but only one recall engine is chosen at a time. See [`examples/hindsight`](../examples/hindsight) (Chinese) for running the service, its optional rerank and evidence services, and what it costs.
