# Nookling · 小窝

[English](README.md)

一个开源、自己部署的「AI 伙伴的家」。你写下每位家人是谁，给她们各接一个模型，再布置一个 3D 的家。然后她们就住在里面：在家里的群聊里和你、和彼此说话，自己决定一天做什么，记得发生过的事、写日记，把几天里放不下的事接着做下去，照顾跑进花园的猫，读书、画画、拍照，家里有东西坏了也会来报修。

这里没有任务清单。你写的角色卡只是她们的起点，日子怎么过由她们自己。

![四位家人坐在客厅的沙发上，从上方看进去，朝着镜头的墙是矮的](docs/images/hero.jpg)

> **现状**：还很早，也变得很快。作者自己的电脑上每天都在跑，但难免有毛糙的地方；升级前请先备份数据目录。

## 有什么

- **家人**：每位有自己的角色卡（是谁、怎么说话、喜欢什么、长什么样）和自己的模型连接。不想自己写，回答几个问题让模型起草也行。
- **什么模型都行**：任意兼容 OpenAI 接口的 API（DeepSeek、OpenAI、OpenRouter、Gemini、Grok……）、Anthropic 的 API，或者本机的 Ollama、LM Studio。`cli` 插件还能用你已有的订阅，通过 Claude Code、Codex、Grok、opencode 这类命令行工具来跑。
- **一个能住的家**：房间、楼层、门、花园，能坐、能躺、能做饭、能干活的家具。在「布置」里摆；可以导入自己的 `.glb` 家具和人物模型（一次多个，或者一个 `.zip`），给每位家人配一个绑好骨骼的模型、共用一套动作；整套布局可以存几套、导出、导入。
- **自己的日子**：每一轮，她看看自己在哪、身边有什么、心里想着什么、手上做到哪了，再自己选：待着、找谁说话、用个东西、去花园、读书、写点什么、画画、查点东西。做了什么、为什么、做得怎么样，都在「动态」里。
- **记忆**：发生的事、注意到的、听说的，都记着，用得上的时候想起来，久了会淡。还有日记、笔记、说过的看法、放不下的事，和家里的梗。
- **家里会发生的事**：一只野猫来了，家里人待它好，它也许就住下了；下雨、下雪；游戏桌；照片和墙上的画。在「事件」页加。
- **外面的世界，要的话**：阅读清单（RSS）、逛网页、Bilibili / YouTube / 小黑盒，以及任意 MCP 工具，每样放在一件家具上，再选给哪几位用。都可以关掉，断网也没事。
- **花了多少看得见**：每次调用模型都记下用量和价钱；可以设预算、运行模式和每天的精力，免得花超。
- **插件**：可以加连接种类、设置页、家人能做的事、回忆方式。见 [docs/plugins.zh-CN.md](docs/plugins.zh-CN.md) 和 [examples](examples/)。

界面有中文和英文（「设置 → 语言」）。界面和提示词里都用「她」称呼家人，这是这个项目的选择，不要求你的角色卡这样写。

**家里本身是说中文的。**每一轮告诉家人的事、她们照着的规矩、家里记下的事（动态、猫、房间的默认名字），都是中文写的。所以就算界面切成英文，家人之间一般也还是说中文。服务器的一部分提示、几种连接和引擎的名字也只有中文。提示词暂时还不支持换成别的语言。

## 看一眼

这些图都来自作者自己的家。

| | |
|---|---|
| ![群聊里请她自拍](docs/images/zh-chat.jpg) 在群里请她拍张自拍，她拍好发了回来 | ![记忆页](docs/images/zh-memory.jpg) 她们记得的事，和当时的感觉 |
| ![角色卡](docs/images/zh-card.jpg) 角色卡：是谁、怎么说话、作息、用哪个模型 | ![动态](docs/images/zh-feed.jpg) 「动态」：做了什么、为什么 |
| ![给多肉浇水](docs/images/zh-plant.jpg) 花要浇水才会开 | ![夜里的家](docs/images/zh-night.jpg) 小窝有自己的时间：夜里 |

## 快速开始

两种方式选一种。

### 用 Docker

需要 [Docker](https://docs.docker.com/get-docker/)（Docker Desktop 就行）。

```bash
git clone <仓库地址> nookling
cd nookling
docker compose up -d
```

打开 http://127.0.0.1:8790 。第一次打开是设置向导，它会要一个 6 位的设置码，用这条命令看：

```bash
docker compose logs nookling
```

数据在 Docker 的数据卷 `nookling-data` 里，删掉容器也不会丢；`docker compose down -v` 才会连数据一起删。

8790 端口已经被占了的话（比如你还用别的方式跑着一个小窝），把 `docker-compose.yml` 里 `ports:` 下面左边那个数字改掉，比如 `"127.0.0.1:8791:8790"`，再打开那个端口。

### 不用 Docker

需要 [uv](https://docs.astral.sh/uv/)。在仓库目录里：

```bash
uv run nookling
```

它会自己装好 Python 3.12+ 和依赖，然后在 http://127.0.0.1:8790 打开。

数据放在 `~/.nookling`。想放别处：`nookling --data-dir 某个文件夹`（文件夹要先建好），或者设环境变量 `NOOKLING_HOME`。

Windows 上，`scripts/start.ps1` 可以让它在后台跑，`scripts/install-autostart.ps1` 让它开机登录时自己启动；别的系统用你习惯的服务管理方式跑 `uv run nookling` 就行。

## 第一次打开之后

1. **设置向导**：你的称呼和密码（在别的设备上打开要用这个密码）。
2. **模型连接**：在「设置 → 连接」里加一个，点「试一下」确认能通。价格填上，就会帮你算钱。
3. **家人**：在「家人」里添一位。不知道角色卡怎么写，就展开「回答几个问题，让模型起草」。
4. **聊天**：点 💬 按钮打开家里的群聊。@名字 可以点名；谁接话、谁不说，由她们自己决定，「刚才谁想说话」里能看到为什么。
5. **让她们过日子**：在「设置 → 运行」里选家里有多热闹、最多花多少。小窝开着的时候，她们就自己活动。

### 入门包

新的小窝一开始是一套不大的默认房子和简单的小人。[examples/starter](examples/starter/README.zh-CN.md) 里有作者自己家的布局、六个绑好骨骼的人物模型和她们用的动作，也写了怎么导入（「布置 → 布局」和「模型管理 → 人物 / 动作」）。

### Docker 里连本机的 Ollama

容器里的 `localhost` 是容器自己。连接地址填 `http://host.docker.internal:11434/v1`（LM Studio 是 `:1234`）。

### 平台工具和闲逛

在「扩展 → 对外」添加小黑盒、Bilibili 或 YouTube，再选每个工具放在哪件家具上、给谁用。登录方式和各自支持什么，见 [平台工具与闲逛](docs/platform-browsing.zh-CN.md)。

## 可选的程序

和家人说话，只要一个模型连接就够了。有些功能要用到运行小窝那台电脑上的程序或文件；「设置 → 环境」里能看到哪些找到了、缺的怎么装。Docker 镜像里已经带了浏览器和 ffmpeg。

| 是什么 | 拿来做什么 | 说明 |
|---|---|---|
| Chrome、Edge 或 Chromium | 拍照：看房间、看样子、自拍、看猫 | 装在常见位置就能找到；不然设环境变量 `PHONE_BROWSER` |
| ffmpeg | 看视频（声音转文字、抽帧） | 放进 `PATH`，或设 `FFMPEG` |
| SenseVoice 语音模型和 `silero_vad.onnx` | 看视频（声音转文字） | 放进 `<数据目录>/speech/`（`sensevoice/model.int8.onnx`、`sensevoice/tokens.txt`、`silero_vad.onnx`），或者在「设置 → 环境」里填所在的文件夹。[去哪儿下载](https://k2-fsa.github.io/sherpa/onnx/sense-voice/index.html) |
| uv | 外面的工具：平台、扫码登录、MCP 工具 | [docs.astral.sh/uv](https://docs.astral.sh/uv/) |
| Claude Code / Codex / Grok / opencode | 用命令行工具跑家人（`cli` 插件） | 在这台电脑上装好并登录 |
| adb 和一台安卓平板 | 平板工具 | **实验性**：按一台平板调的，只在 Windows 上试过 |
| 杀戮尖塔（Steam 版） | 杀戮尖塔插件 | **实验性**：只支持 Windows |

`hindsight`、`vectors` 两个记忆插件要连你自己跑的服务，Telegram 桥要一个机器人 token；这三个默认都关着，打开才用。

## 在别的设备上用

默认只有这台电脑能打开。

- **Docker**：把 `docker-compose.yml` 里的 `"127.0.0.1:8790:8790"` 改成 `"8790:8790"`，再 `docker compose up -d`。
- **不用 Docker**：`nookling --host 0.0.0.0`。

然后在手机上打开 `http://这台电脑的局域网地址:8790`。

注意：这样是明文 HTTP，密码在网络上不加密。只在信得过的网络里这样用；要从外面访问，前面加一层 HTTPS（比如 Caddy 反向代理），或者用 Tailscale 这类组网工具。家里还没设置过时，从别的设备打开要输设置码，免得别人抢先认领你的家。

## 忘了密码

在运行 Nookling 的电脑上：

```bash
nookling --reset-password
```

用 Docker 的话：

```bash
docker compose exec nookling nookling --reset-password
```

设好新密码后，所有设备都要重新登录。

## 数据和备份

一个家的全部东西都在数据目录里：`nookling.db`（一个 SQLite 文件）、`backups/`，还有放模型、图片、书的文件夹。升级时如果数据库结构要变，会先把旧库备份到 `backups/`。自己备份：停掉 Nookling，复制整个数据目录。

API key 和平台登录信息存在数据目录里，没有另外加密：请保护好它，别传到网上。

## 开发

```bash
uv run pytest
uv run ruff check
uv run ruff format
```

服务器是 Python 3.12+、FastAPI 和 SQLite；页面是普通的 JavaScript 模块加 three.js，不用打包。

## 许可证

代码：Apache-2.0（见 [LICENSE](LICENSE)）。

家具模型：[KayKit Furniture Bits](https://kaylousberg.com)，Kay Lousberg 做的，CC0（`src/nookling/web/models/kaykit/LICENSE.txt`）；厨房、浴室、客厅、卧室、花园里的许多家具和绿植：[Tiny Treats](https://tinytreats.itch.io)，Isa Lousberg 做的，CC0（`src/nookling/web/models/tinytreats/` 各文件夹里的 `LICENSE.txt`）。[examples/starter](examples/starter/README.zh-CN.md) 里的人物模型和动作是作者的，CC BY 4.0（见那里的说明）。3D 画面用的是 [three.js](https://threejs.org)，MIT。小黑盒工具改自 [XIAOHEIHE_MCP](https://github.com/Insect-rippler/XIAOHEIHE_MCP)，MIT。
