# Nookling · 小窝

[中文说明](README.zh-CN.md)

Nookling is an open-source, self-hosted home for a small family of AI companions. You write who each of them is, give each one a model to think with, and arrange a 3D house for them. Then they live there: they talk with you and with each other in the family chat, decide for themselves what to do with their day, keep memories and diaries, carry things on over days, look after a cat that wanders into the garden, read, draw, take photos, and tell you when something in the house is broken.

Nothing here is a task list. The cards you write are where they start; what they do with their days is up to them.

![Four members of the family on the living-room sofa, seen from above with the walls cut away](docs/images/hero.jpg)

> **Status:** early and moving fast. It runs every day on its author's computer, but expect rough edges, and back up your data folder before upgrading.

## What's in it

- **The family.** Each member has a card (who she is, how she talks, her interests, how she looks) and her own model connection. A model can draft a card from a few answers if you'd rather not write it.
- **Any model.** Any OpenAI-compatible API (DeepSeek, OpenAI, OpenRouter, Gemini, Grok…), Anthropic's API, or a local model through Ollama or LM Studio. The `cli` plugin can also run members through command-line agents such as Claude Code, Codex, Grok or opencode on a subscription you already have.
- **A house to live in.** Rooms, floors, doors, a garden, furniture they sit, lie, cook and work on. Arrange it in **布置 / Arrange**, bring in your own `.glb` furniture and character models (several at once, or a `.zip`), give each member a rigged model with shared actions, and save, export or import whole layouts.
- **Days of their own.** Each turn a member looks at where she is, what's around, what's on her mind and what she was in the middle of, and chooses: stay, talk to someone, use something, go out to the garden, read, write, draw, look something up. What she did, why, and how it went shows up in **动态 / Feed**.
- **Memory.** What happened, what she noticed, what she was told; kept, recalled when it matters, and allowed to fade. Diaries, notes, opinions she has stated, things she can't put down, and running jokes.
- **Things happening.** A stray cat that comes by and may stay if the family is kind to it; rain and snow; a game table; photos and pictures on the walls. Add them on the **事件 / Happenings** page.
- **The outside, if you want it.** A reading list (RSS), web browsing, Bilibili / YouTube / 小黑盒 (Xiaoheihe), and any MCP tool server, each placed on a piece of furniture and given to the members you choose. All of it can be switched off; offline is fine.
- **Costs in view.** Every model call is logged with its tokens and price; set a budget, run modes and a daily energy limit so they don't spend more than you want.
- **Plugins.** Add connection kinds, settings pages, things members can do, and recall engines. See [docs/plugins.md](docs/plugins.md) and the [examples](examples/).

The interface is in Chinese and English (**设置 / Settings → Language**). Members are written as "she" throughout the interface and prompts; that is a choice of this project, not a requirement on your cards.

**The home itself lives in Chinese.** What a member is told each turn, the rules she goes by, and the lines the home writes about what happened (the feed, the cat, default room names) are written in Chinese, so members will usually talk to each other in Chinese even with the interface in English. Some messages from the server, and the names of a few connection kinds and engines, are Chinese only as well. Prompts in other languages are not supported yet.

## A look inside

The pictures are of the author's own home, so what the family says in them is in Chinese.

| | |
|---|---|
| ![The family chat beside the house](docs/images/en-chat.jpg) The family chat, beside the house | ![The memory page](docs/images/en-memory.jpg) What they remember, and how it felt |
| ![A member's card](docs/images/en-card.jpg) A member's card: who she is, how she talks, her day, her model | ![The plugins page](docs/images/en-plugins.jpg) Plugins add what they can do |
| ![The house at night](docs/images/en-night.jpg) The home keeps its own clock: evening | ![The garden in snow](docs/images/en-snow.jpg) Snow, when you call for it |

## Quick start

Pick one.

### With Docker

You need [Docker](https://docs.docker.com/get-docker/) (Docker Desktop is fine).

```bash
git clone <repository URL> nookling
cd nookling
docker compose up -d
```

Open http://127.0.0.1:8790. The first visit is a setup wizard that asks for a 6-digit setup code; read it with:

```bash
docker compose logs nookling
```

Data lives in the Docker volume `nookling-data` and survives removing the container; `docker compose down -v` deletes it.

If port 8790 is already taken (say, by a home you run without Docker), change the left-hand number under `ports:` in `docker-compose.yml`, for example `"127.0.0.1:8791:8790"`, and open that port instead.

### Without Docker

You need [uv](https://docs.astral.sh/uv/). In the repository folder:

```bash
uv run nookling
```

uv installs Python 3.12+ and the dependencies, and the home opens at http://127.0.0.1:8790.

Data goes to `~/.nookling`. To keep it elsewhere, use `nookling --data-dir <folder>` (the folder must exist) or set `NOOKLING_HOME`.

On Windows, `scripts/start.ps1` runs the home in the background and `scripts/install-autostart.ps1` starts it when you log in; on other systems, run `uv run nookling` under your usual service manager.

## After the first visit

1. **Setup wizard:** your name and a password (used to open the home from other devices).
2. **Model connections:** add one under **设置 / Settings → 连接 / Connections** and press **Try it**. Fill in prices if you want costs worked out.
3. **Family:** add a member under **家人 / Family**. Not sure how to write a card? Open "answer a few questions and let a model draft it".
4. **Chat:** the 💬 button opens the family chat. `@name` calls on someone; who answers and who stays quiet is up to them, and "Who wanted to speak just now" shows why.
5. **Let them live:** under **设置 / Settings → Running**, choose how lively the home is and how much it may spend. They act on their own while the home is running.

### A starter pack

A new home begins with a small default house and simple stand-in figures. [examples/starter](examples/starter/) has the author's own layout, six rigged figure models and the actions they move with, and says how to bring them in (**Arrange → Layouts** and **Models → People / Actions**).

### Ollama from inside Docker

Inside the container `localhost` is the container. Use `http://host.docker.internal:11434/v1` as the connection's address (LM Studio: `:1234`).

### Platform tools and browsing

Add 小黑盒, Bilibili or YouTube under **扩展 / Extensions → 对外 / Outside**, then choose which piece of furniture carries each tool and who may use it. See [docs/platform-browsing.md](docs/platform-browsing.md) for logins and what each one supports.

## Optional programs

Talking with the family needs nothing beyond a model connection. Some parts use programs or files on the computer running the home; **设置 / Settings → 环境 / Environment** shows which are found and how to get the rest. The Docker image already has a browser and ffmpeg.

| What | Used for | Notes |
|---|---|---|
| Chrome, Edge or Chromium | Pictures: looking at rooms and people, selfies, the cat | Found in the usual places; otherwise set `PHONE_BROWSER` |
| ffmpeg | Watching videos (speech to text, frames) | On `PATH`, or set `FFMPEG` |
| SenseVoice speech model + `silero_vad.onnx` | Watching videos (speech to text) | Put them in `<data folder>/speech/` (`sensevoice/model.int8.onnx`, `sensevoice/tokens.txt`, `silero_vad.onnx`), or give the folder in Settings → Environment. [Where to get it](https://k2-fsa.github.io/sherpa/onnx/sense-voice/index.html) |
| uv | Outside tools: platforms, QR logins, MCP tool servers | [docs.astral.sh/uv](https://docs.astral.sh/uv/) |
| Claude Code / Codex / Grok / opencode | Members run through a command-line agent (`cli` plugin) | Installed and logged in on this computer |
| adb + an Android tablet | The tablet tool | **Experimental**: tuned to one tablet, tested on Windows only |
| Slay the Spire (Steam) | The Slay the Spire plugin | **Experimental**: Windows only |

The `hindsight` and `vectors` memory plugins talk to services you run yourself, and the Telegram bridge needs a bot token; all three are off until you turn them on.

## Using it from other devices

By default only this computer can open the home.

- **Docker:** change `"127.0.0.1:8790:8790"` in `docker-compose.yml` to `"8790:8790"`, then `docker compose up -d`.
- **Without Docker:** `nookling --host 0.0.0.0`.

Then open `http://<this computer's LAN address>:8790` on your phone.

This is plain HTTP: your password crosses the network unencrypted. Only do this on a network you trust; to reach it from outside, put HTTPS in front (for example a Caddy reverse proxy) or use something like Tailscale. While the home has not been set up, other devices must enter the setup code, so nobody can claim your home first.

## Forgot the password

On the computer running Nookling:

```bash
nookling --reset-password
```

With Docker:

```bash
docker compose exec nookling nookling --reset-password
```

Every device has to log in again afterwards.

## Data and backups

Everything a home has is in its data folder: `nookling.db` (one SQLite file), `backups/`, and folders for models, pictures and books. When an upgrade changes the database, the old one is backed up to `backups/` first. To back up yourself, stop Nookling and copy the whole folder.

API keys and platform logins are stored in the data folder unencrypted. Keep it private and don't upload it anywhere.

## Development

```bash
uv run pytest
uv run ruff check
uv run ruff format
```

Python 3.12+, FastAPI and SQLite on the server; plain JavaScript modules and three.js in the page, with no build step.

## License

Code: Apache-2.0 (see [LICENSE](LICENSE)).

Furniture models: [KayKit Furniture Bits](https://kaylousberg.com) by Kay Lousberg, CC0 (`src/nookling/web/models/kaykit/LICENSE.txt`); many kitchen, bathroom, living room, bedroom, garden and plant models from [Tiny Treats](https://tinytreats.itch.io) by Isa Lousberg, CC0 (`LICENSE.txt` in each folder under `src/nookling/web/models/tinytreats/`). The figure models and actions in [examples/starter](examples/starter/) are the author's, CC BY 4.0 (see the README there). 3D rendering by [three.js](https://threejs.org), MIT. The 小黑盒 tool server is adapted from [XIAOHEIHE_MCP](https://github.com/Insect-rippler/XIAOHEIHE_MCP), MIT.
