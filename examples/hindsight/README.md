# Hindsight 记忆服务

这是可选的独立记忆组件。小窝本身、角色连接和原始 SQLite 记忆不依赖它；只在扩展中启用并选用 Hindsight 后，才会同步实际可见记忆。

`compose.yaml` 固定为已经验证的 Hindsight 1.2.0 官方镜像，只监听本机 18888，使用独立数据卷、多语言 E5 嵌入和本地重排模型。镜像与模型首次下载需要时间。服务使用的抽取模型费用由服务端承担，不计入小窝模型账本。

在本目录运行，先启动 Docker Desktop，并用你自己的模型服务填写环境变量：

```powershell
$env:HINDSIGHT_LLM_PROVIDER = 'openai'
$env:HINDSIGHT_LLM_MODEL = '你的模型名称'
$env:HINDSIGHT_LLM_BASE_URL = 'https://你的模型服务/v1'
$env:HINDSIGHT_LLM_API_KEY = '你的模型密钥'
docker compose up -d
Invoke-RestMethod http://127.0.0.1:18888/health
```

**让小窝里的一个连接来处理（推荐）**：在「扩展 → 插件 → 记忆 → Hindsight 记忆」里展开「让 Hindsight 服务接到小窝」，复制那四行（`HINDSIGHT_LLM_PROVIDER=openai`、指向小窝的 `HINDSIGHT_LLM_BASE_URL`、`HINDSIGHT_LLM_MODEL=nookling`、转接用的 key），按上面的方式设好再 `docker compose up -d`。之后在卡片上「谁来处理」里选家里的连接（只能选 API 的，命令行订阅不行），换人不用重启服务，每次调用记在那个连接的账上、受它的限额管。小窝要开着，服务才能抽取。

Anthropic 等服务请按 [Hindsight 官方配置文档](https://hindsight.vectorize.io/developer/configuration) 选 provider。环境变量是给服务使用的模型凭证；小窝插件界面里的 key 则是访问 Hindsight 服务的凭证，两者不同。本机这个 compose 未配置服务访问认证，插件 key 留空。

有 NVIDIA GPU 时，可叠加 `compose.gpu.yaml`，使用同一多语言 `hs-rerank-1` 模型在本机 GPU 上重排，保留 300 个候选，不增加逐次大模型调用，也不重建记忆索引。需要 Docker 的 GPU 透传支持；已用 RTX 4090 验证。先在运行中的基础服务准备固定版本的公开模型，再启用覆盖文件：

```powershell
docker compose exec hindsight python -c "from huggingface_hub import snapshot_download; snapshot_download('hindsight-ai/hs-rerank-1', revision='927f5be31280298a51cf29af8a29cb111ed812c5', allow_patterns=['*.json', 'model.safetensors'])"
docker compose -f compose.yaml -f compose.gpu.yaml up -d
Invoke-RestMethod http://127.0.0.1:18889/health
```

GPU 服务固定官方镜像摘要和模型版本，只读挂载公开模型缓存，不挂载家庭数据库；首次 CUDA 初始化可能需要几分钟，之后复用独立编译缓存。标准重排接口是 `http://127.0.0.1:18889/rerank`，Docker 内部地址是 `http://hindsight-reranker:80`。客户端每批最多 128 条文本。使用该覆盖文件时，后续 `up`、`down` 也带上相同的两个 `-f` 参数。

需要在重排后判断“原始记录是否真正提供回答依据”时，可另启本机 `hs-decide-1-flash` 决策服务。它只输出选择或概率，不生成聊天，也不使用付费 API。`prepare-decision.ps1` 复用本机已验证的 `ai-vllm-runtime:0.1` 镜像并校验其 ID，只增加固定版本的官方插件和必要的返回形状兼容；不升级 vLLM、Torch 或 CUDA。公开模型权重约 1.40 GiB，首次下载后保存在独立卷中：

```powershell
.\prepare-decision.ps1
docker compose -f compose.yaml -f compose.gpu.yaml -f compose.decision.yaml --profile decision up -d --no-deps decision
Invoke-RestMethod http://127.0.0.1:18890/health
```

决策接口是 `http://127.0.0.1:18890/v1/systemone`，内部地址是 `http://hindsight-decision:8000`。默认 GPU 预算 20%、窗口 8192 token、最多 8 个并发序列，关闭请求正文日志。`questions` 中每条可用 `type: "noul"`；响应的 `noul` 是判断为真的概率。建议每批 8 条候选、2 路并发，并在超出窗口时拆批。合成测试只验证运行和基本区分能力；实际记忆的弃答阈值仍需结合评测决定。启用容器不会自动改变插件配置或记忆引擎。

该部署在 Docker Desktop / WSL 下使用旧版运行器；兼容层仅在返回全部 token 行时，按原始问题槽位读取同一组 logits。镜像构建时运行 `decision_readout_check.py`，核对两种布局读出一致，并拒绝未知形状和错误槽位。决策服务由 `nookling-hindsight` 项目的 `decision` profile 管理，容器名为 `nookling-hindsight-decision-1`；上面的 `--no-deps decision` 仅维护该服务。准备脚本创建模型与编译缓存两个独立 external 卷，模型只读挂载，Compose 停止或删除容器时保留缓存。停止此服务时用同样的 Compose 文件运行 `stop decision`。

在小窝中：

1. 刷新页面，进入「扩展 → 插件 → Hindsight 记忆」并开启插件。
2. 填服务地址 `http://127.0.0.1:18888`，保存。
3. 点击「验证测试记忆」。它只写入两条虚构中文经历，核对召回来源后删除临时库，不会上传正式记录或切换引擎。
4. 验证通过，再进入「扩展 → 引擎 → 想起来」，选择 Hindsight。首次建立索引期间，小窝暂用内置召回，之后的查询继续检查同步进度。
5. 随时切回「家里自带」。原始记忆不变；停用插件不删除远端副本，后续变更会在重新选用并同步时处理。

停止服务并保留数据：

```powershell
docker compose down
```

这版接入 retain/sync 和关联 recall，结果通过原始文档编号返回小窝。Hindsight 的 reflect 结论尚不自动写入角色人格或长期记忆。Mem0、Graphiti、Letta 可以使用相同的有状态引擎接口实现；组件约定见 [插件文档](../../docs/plugins.zh-CN.md)。
