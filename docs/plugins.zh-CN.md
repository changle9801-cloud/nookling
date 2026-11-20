# 怎么写插件

[English](plugins.md) · 中文

插件是在小窝里面运行的 Python 代码，能给家里加东西：新的模型连接方式、把家里的群聊接到别的应用（像 Telegram）、在家人说话前给她们看点东西、看一眼她们的回答再发点别的（像表情包）、家人能做的事、会自己变的东西、换掉家里某一步的做法。

**先说清楚**：插件能读家里所有的数据、能联网。小窝不会替你检查别人写的插件安不安全，所以发现了别人写的插件，默认关着，开之前要主人确认两次。写插件的人也请在说明里写清楚它会做什么。

如果只是想让家人多一个**工具**（查天气、读网页……），写一个 MCP 服务更好：它在小窝外面跑，只能做它的小工具说的事，在「扩展 → 对外 → 加一个工具」里加。

## 放在哪

两种都行：

1. **一个文件夹**，放进数据目录的 `extensions/` 里：

   ```
   extensions/
     plugin-hello/
       plugin.py        里面有 PLUGIN
       nookling.json    可选：{"kind": "plugin", "name": "hello", "title": "每日一句", "about": "……"}
   ```

   小窝只读 `nookling.json` 来显示名字和说明；`plugin.py` 要等主人开了才会运行。插件的名字（`name`）只能用小写字母、数字和下划线，字母开头，不能和自带的插件重名（`cli`、`telegram`、`stickers`、`spire`、`drawing`、`vectors`、`helpers`、`plants`、`notebook`、`hindsight`、`frames`、`books`、`hearth`、`happenings`、`games`）；没写 `nookling.json` 就用文件夹的名字（`-` 换成 `_`）。`nookling.json` 里还可以写 `"tagline"`（卡片上的一句话）和 `"i18n": {"en": {"title": …, "about": …, "tagline": …}}`，界面是英文时用。

2. **一个 Python 包**，装在小窝用的那个 Python 里（`uv pip install ……`），在它的 `pyproject.toml` 里声明入口：

   ```toml
   [project.entry-points."nookling.plugins"]
   hello = "hello_plugin:PLUGIN"
   ```

例子：仓库里的 [`examples/plugin-hello`](../examples/plugin-hello)，把这个文件夹复制到 `extensions/` 里就能试。

## PLUGIN 里有什么

`PLUGIN` 是一个 `nookling.plugins.Plugin`：

| 字段 | 是什么 |
| --- | --- |
| `name` | 名字，和上面说的一样 |
| `title`、`about`、`tagline` | 在「扩展 → 插件」里显示的名字、说明和卡片上的一句话（`tagline` 不写就用 `about` 的第一句） |
| `i18n` | 别的语言的 `title`、`about`、`tagline`：`{"en": {"title": …}}` |
| `kinds` | 新的模型连接方式：`{"id": Kind(label, adapter, hint, model_hint, command)}`，`adapter` 要有 `complete(...)` 和 `list_models(conn)`，照 `nookling/plugins/cli` 写。还可以给 `options`/`form`（自己的设置项）、`risky=True`（它的程序自带的工具没法确定关掉了，主人要确认）、`subscription=True`（按订阅付费，不按用量算钱） |
| `bridge` | 把家里的群聊接到别的地方：`bridge(home) -> 对象`，对象有 `async run()`（一直跑到被取消）、`heard(event)`（家里群聊的每条消息、谁在想）、`changed()`（设置改了）、`status() -> dict`。`home` 里有 `db`、`chat`、`house`、`data_dir`、`tell`。照 `nookling/plugins/telegram` 写 |
| `settings` | 自己的设置：`view(db) -> dict`、`change(db, body) -> dict`（不对就 `raise ValueError("给主人看的话")`）。没有自己的页面时，「设置」里会按 `view` 返回的每一项做一个输入框：字符串、数字、开关，别的东西当 JSON 改 |
| `chat` | 在群聊里出一份力：`prompt(db, member) -> str`（她回答前多看到的话，空字符串就是没有）、`reply(db, member, text) -> (text, [更多消息])`（看一眼她的回答，可以改，也可以在后面再发几条，每条 `{"text", "image"}`） |
| `activities` | 家人自己能选着做的事：`{"词": Activity(label, line, run)}`，照 `nookling/plugins/spire`、`nookling/plugins/drawing` 写。`line` 返回 `None` 就不在她的菜单里；`records="note"` 表示记录和显示都算家里自己的这件事 |
| `turn` | 轮到她、又没有别的由头时（「该她了」），让她直接做一件事，不用想：`turn(db, member, now) -> {"word", "trigger", "details"}`，或者 `None` 让她自己决定。照 `nookling/plugins/notebook` 写 |
| `engines` | 家里某一步换一种做法（见下面「引擎」）：`{"id": Engine(kind, label, about, run, where)}` |
| `things` | 会自己变的东西，长在某种家具上：`{"id": Thing(label, on, start, grow, say, look, acts)}`。`grow(state, since, now)` 只用规则，不用模型；家里每件这种家具一份，按过去的时间算到现在（`nookling/things.py`）。她对它做的事写成 `activities`，主人在页面上能做的写在 `acts`。照 `nookling/plugins/plants` 写 |

插件自己的东西存在 `home` 表里，键用 `plugin.<名字>`；文件放在 `data_dir / "plugins" / <名字>` 下面。

## 开和关

- 在「扩展 → 插件」里开：别人写的会先问两次。开了就载入它的代码，它带来的连接方式、聊天里的那一份马上生效，桥会启动。
- 关了：它带来的都不再起作用，桥停下。代码已经载入了，要彻底拿掉就从文件夹里删掉或者卸掉那个包，再重启小窝。
- 改了插件的代码：重启小窝才生效。
- 载入时出错，「插件」里会写出错在哪，它保持关着。运行时出错（比如 `prompt` 抛了异常）只记在日志里，不会影响家里的聊天。

## 引擎

家里有几步可以换一种做法。插件带来引擎以后，主人在「扩展 → 引擎」里选用哪个；默认是「家里自带」。

| `kind` | 什么时候用 | `run` | 交回什么 |
| --- | --- | --- | --- |
| `recall` | 家人说话或想做什么时，挑出想起来的记忆 | `run(db, member_id, about, memories)`，可以是 async（比如要问嵌入模型） | `memories` 里的记忆编号，最合适的在前 |
| `brush` | 画画时出图 | `async run(db, prompt, *, member, by_owner)` | 一张图的路径（png、jpg、webp） |
| `read` | 家人读阅读清单里的一篇 | `async run(url)` | `{"title", "text", "url", "read"}`，`text` 至少 80 个字 |
| `look` | 主人在 Telegram 群里发图 | `async run(db, image, prompt, *, member)` | 一段话，说图里是什么 |

- **只是帮忙**：交回的东西家里会检查（编号要是给它的那些记忆里的、图要真的是一张图……）。出错或者交回的不对，这一次就用家里自带的，记下出错的原因（「引擎」里看得到），每小时最多在聊天里告诉主人一次。
- **记忆还在家里**：`recall` 只拿到她能记得的那些（她自己的和全家的，已经按范围筛过）。无外部存储的引擎直接使用这个快照；维护索引或关系网络的插件通过下面的 `sync` 接口同步变化。常驻的记忆照样总会带上。
- **写清楚数据去哪**：`where` 写「本机」，或者「会上传到 某某」，会显示在「引擎」里；以「本机」、`local` 或 `this computer` 开头的显示成绿色。也可以是 `where(db)`，按设置算出来。
- `id` 在所有插件里不能重复，主人选的就是它。

例子：仓库里的 [`examples/engine-recent`](../examples/engine-recent)（「最近的事」，一个只想起最近几件事的 `recall` 引擎）。

### 有状态的记忆组件

记忆插件继续使用 `Engine(kind="recall", ...)`，可以额外提供：

```python
async def sync(db, member_id, memories, *, namespace="live"):
    # 用当前允许的完整快照建立或更新索引，并删除已撤销/修改的旧文档。
    # 尚未完成或失败时抛出异常，小窝本次回退到内置召回。
    ...

async def recall(db, member_id, about, memories, *, namespace="live"):
    # 可以在插件内部做混合搜索、关系遍历、排序。
    # 返回原始 memories 中的编号；必须有准确的原始来源映射。
    ...

PLUGIN = Plugin(
    name="my_memory", title="我的记忆组件", about="组件说明", settings=Settings,
    engines={"my_memory": Engine(
        "recall", "我的记忆组件", "如何找回经历", recall,
        where=where, sync=sync, status=status,
    )},
)
```

- `sync` 存在时，核心会把同一家庭、同一引擎、同一家人、同一 namespace 的同步与查询串行执行；`sync` 和 `run` 都要接受 namespace。原有向量及外部无状态引擎无需改签名。
- `namespace="live"` 用于正式决策，`"replay"` 用于回放。插件必须使用不同索引空间，不能拿回放的历史子集覆盖正式索引。
- 插件拿到的原始经历、事实和来源是可重建索引的依据。换引擎、停用插件不会搬走或删除本地记忆；再次选择时对照新快照补齐。核心返回结果前再次检查当前可见记忆，避免网络等待期间删除或改为私有的旧内容被交回。
- `status(db)` 是本地同步诊断接口；插件设置页可展示索引数量、进行中的任务和错误。不得返回密钥。
- 关闭插件或服务不可达时不会继续向该服务发同步请求，所以外部已保存的副本不会自动消失；下一次同步会撤销不再允许的记录。彻底停用服务时应按服务自身的删除接口清理其记忆库。
- 插件可在自己的服务中生成图谱及整合认知。这版交给角色的仍是有出处的本地原文，尚未把 `reflect` 的生成性结论直接写入角色记忆或人格；不要把推断冒充亲历。

首个有状态实现是 `src/nookling/plugins/hindsight/`。入口为「扩展 → 插件 → Hindsight 记忆」填写服务地址，然后在「扩展 → 引擎 → 想起来」选择 Hindsight。多个插件可以启用，但同一时间只选择一个召回引擎；尚未接入的 Mem0、Graphiti、Letta 不显示为可用选项。

Hindsight 适配器按家庭、家人及 live/replay 隔离记忆库，通过异步 retain 建索引，先撤销旧文档，再补充新增或改过的文档。索引还没完成时暂用内置召回，下次查询继续检查。结果从 document_id/source_fact_ids 精确映射回本地编号。页面的「验证测试记忆」仅使用虚构中文样例，核对两条来源并删除临时库，不选中引擎、不上传正式生活记录。服务端的模型、费用和数据去向由 Hindsight 自己配置，不计入小窝的调用预算。

插件卡片还提供可选的「原文精排服务」（设置字段 `rerank_url`），默认留空关闭。填入 HTTP/HTTPS 地址，例如 `http://127.0.0.1:18889`，可连接运行在本机 GPU 上的 TEI 服务，对候选记忆原文精排。精排服务只接收当前查询及该角色可见的候选记忆原文；本机运行的这一精排步骤没有逐次模型 API 费用，Hindsight 建索引时的模型调用费用仍由它自己的配置决定。这项设置独立于 Hindsight 的「服务地址」和「服务密钥」；保存它不切换当前召回引擎，仍可在引擎页切回内置召回或其他已启用的记忆插件。

可选的「本机证据判断服务」（`evidence_url`）需要先配置 `rerank_url`，默认留空关闭。使用 HTTP/HTTPS 地址，例如 `http://127.0.0.1:18890`，让本机小模型判断候选是否真正支持当前问题，并允许返回「无相关证据」。它只接收当前查询及该角色可见的候选记忆原文。在本机 GPU 运行的判断步骤没有逐次模型 API 费用；它与 Hindsight 的索引抽取分别配置，已有的 Claude 索引抽取仍由 Hindsight 调用并按其服务配置计费。
