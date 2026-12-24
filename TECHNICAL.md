# KnowledgeSync 技术手册

[返回用户入门指南](README.md)

采集器把支持的对话文本先写入当前电脑数据目录的 `queue.sqlite3`。每个目的地各自记录送达进度。打开数据目录里的 `归档面板.html` 可以看到本地、飞书、Obsidian 主库的状态，点击最近归档可查看笔记。

## 下载与运行

[GitHub Releases](https://github.com/Ginger118/KnowledgeSync/releases/latest) 提供 Apple 芯片 Mac 的 DMG、macOS 源码 ZIP、Windows x64 安装程序、独立 ZIP 及 SHA-256 校验清单。仅 macOS 源码 ZIP 需要本机 Python 3.9+。归档和同步没有 pip 依赖。通过 CLI 自动派发多 Agent 任务还需要 Git 和已登录的 Agent CLI。视觉任务也支持桌面交接。

| 平台 | 选择路线 | 单次同步 | 开启定时同步 | 停止定时同步 |
| --- | --- | --- | --- | --- |
| Windows 10/11 x64 | `Start-Windows.cmd` 或菜单选 1 | 选 2 | 选 3 | 选 4 |
| macOS DMG | 打开 KnowledgeSync → 同步设置 | 立即同步 | 编辑计划 → 开启计划 | 暂停计划 |
| macOS ZIP | `Settings.command` | `python3 install.py once` | `Install.command` | `Stop.command` |

首次使用建议先选路线，再单次同步查看回执。Windows 使用当前用户的计划任务与 HKCU 浏览器注册项。浏览器扩展在 Chrome 或 Edge 的扩展管理页加载已解压的 `app/browser`。普通归档不需要打开设置窗口；若本机限制监听回环地址，可用命令行切换路线，或在交互终端的路线选择菜单中操作。

| 同步路线 | 飞书断线时 | Obsidian 收到什么 |
| --- | --- | --- |
| 直连 Obsidian | 继续写笔记 | 源对话正文 |
| 只发飞书 | 消息留在本地队列 | 此路线只投递到飞书 |
| 飞书 → Obsidian | 对应消息等待飞书回执 | 从飞书文档回读的正文，允许落笔前在飞书修订保留标记的文本 |
| 两端独立 | 本地正常写入，飞书稍后补传 | 源对话正文，沿用旧版行为 |

所有模式都保留本地 SQLite 队列。新配置默认直连 Obsidian，已有 2.0 配置自动沿用原路线。切换目标会补齐该目标尚未收到的历史归档。飞书回读之后已送达的笔记以本地个人编辑为准，本工具的串联路线适用于它自己归档到飞书的对话。在管理器中点「暂停计划」会停止系统调度并保留队列。点「立即同步」会显式运行一次，不重新开启计划。浏览器插件另行在扩展管理页启停。

```sh
python3 kbsync.py route
python3 kbsync.py route obsidian
python3 kbsync.py route feishu
python3 kbsync.py route relay
python3 kbsync.py route parallel
```

## 多 Agent 协作

用 Codex、Claude Code 或 Gemini CLI 打开本项目目录，客户端会加载随项目提供的协作指引。也可以在终端直接操作。运行 `python3 kbsync.py cast agents` 可扫描本机命令行成员。同一项目里可以继续用熟悉的 Agent 作主控，给它一句指令，例如「让 Claude 和 GPT 各自为这条归档设计索引，只给它们原始问题，我看完再选」。主控可用下列接口执行。首次使用先运行 `python3 kbsync.py init`。

| 场景 | 输入 | 返回 |
| --- | --- | --- |
| `plan` 独立出方案 | 原始需求、约束，相同材料交给不同成员 | 每位成员的独立方案，归在同一批次 |
| `check` 核实方案 | 已有方案及需要核实的材料 | 事实、风险、证据和未能核实的问题 |
| `work` 委派任务 | 具体交付物、文件及验收标准 | 答复和各自工作目录中的改动，由主控验收 |
| `review` 审改动 | 目标及选定的 UTF-8 `.patch` 或 `.diff` | 分级清单，同一任务最多进行一次复核 |
| `ask` 问另一个模型 | 一个问题及可选背景 | 独立意见，可继续追问 |

```sh
python3 kbsync.py cast agents
python3 kbsync.py cast run plan '给知识库的增量检索各出一套方案' --to claude --to codex
python3 kbsync.py cast run check '核实这份方案的重试策略' --to claude --file proposal.md
python3 kbsync.py cast run ask '这条记录适合用哪些关键词检索？' --to codex --entry 12
python3 kbsync.py cast list
```

将下面的 `JOB_ID` 换成返回的 12 位任务编号。用 `show` 查看正文、材料来源与工作目录。支持原生会话续接的成员复用会话 ID；其他成员收到上一轮答复和本轮要求。首次失败或执行中断后可显式 `retry`，调用可能再次产生模型用量。

```sh
python3 kbsync.py cast show JOB_ID
python3 kbsync.py cast resume JOB_ID '用一个断网例子验证你的建议'
python3 kbsync.py cast retry JOB_ID
python3 kbsync.py cast accept JOB_ID
python3 kbsync.py cast accept JOB_ID --edited verified.md
```

每位成员只收到指定的任务、归档编号和文本文件副本。多份方案并行执行，互不传阅。派活文件保存在数据目录的 `cast-jobs/JOB_ID/workspace`。工作目录是文件副本，实际运行权限取决于各客户端的设置。答复先进入本地草稿。核实后运行 `accept`，或通过 `--edited` 采用整合后的最终稿。该操作把来源标为“协作”，交给同一套飞书、Obsidian 队列，重复采用同一任务只入库一次。原有按时归档不会主动发起模型调用。

成员、场景偏好和自定义模型使用 Agent Cast 的配置。默认位置为数据目录的 `agent-cast/config.json`，可用 `AGENT_CAST_CONFIG` 指向已有配置。配置旁边的 `scenes/` 可放自定义场景 Markdown。下面示例将审改动的首选设为已经登记的 Codex。多个提供方的登录分别由自己的 CLI 管理。

```sh
python3 kbsync.py cast configure set review --first codex
python3 kbsync.py cast configure models codex
```

本项目内置 Agent Cast 的固定版本。原作者为数字生命卡兹克，第三方代码与五种场景保留原 MIT 许可证。[上游来源与版本](vendor/agent_cast/UPSTREAM.md)

## 工作目录与首次配置

| 平台 | 默认数据目录 | 安装后的程序目录 |
| --- | --- | --- |
| macOS | `~/Library/Application Support/KnowledgeSync/Data` | `~/Library/Application Support/KnowledgeSync/app` |
| Windows | `%LOCALAPPDATA%\KnowledgeSync\Data` | `%LOCALAPPDATA%\KnowledgeSync\app` |

安装器优先读取已有的 `data-path.txt`，也能复用项目旁兼容的 `KnowledgeData` 目录。安装结束会打印最终的数据目录。直接运行 `kbsync.py` 时，可用全局参数 `--root` 指定同一份数据。收件箱在数据目录的 `inbox`，设置中也能添加专用目录。普通 UTF-8 文本和 Markdown 会以文件名为标题，按 Gemini 导入资料收录。

## 飞书接入

在「同步设置 → 目标位置与飞书连接」填写飞书 CLI 可执行文件的绝对路径、知识空间 ID 和归档父节点 token。需要能够以用户身份执行 API 请求的 CLI。先确认该用户能在所选父节点下创建和编辑文档，再选择包含飞书的路线并运行一次同步。对话的可见范围取决于目标空间的分享设置。

Mac 通过 `Connect-Feishu.command` 恢复登录，Windows 主菜单选 `6`。重新授权后检查飞书的 `delivered` 和 `pending`。飞书已送达数只在回读成功后增加；本地笔记计数单独记录。

## 任务与窗口

「编辑计划」支持间隔 1 至 1440 分钟，也支持按设备本地时间选择一周中的任意多天。间隔任务在 macOS 上使用 `StartInterval` 与 `RunAtLoad`，在 Windows 使用重复时间触发器。指定时刻使用 `StartCalendarInterval` 或每周日历触发器，仅在选定时刻调度。计划时间与笔记按北京时间分日互相独立。系统可能推迟或合并休眠期间的任务，首页下次时间为估计值。

每个系统用户共用一条任务。管理器读取系统注册状态，计划写入 `config.json` 的 `schedule` 字段。编辑已启用计划时会重新注册，注册失败时尝试还原旧计划。修改计划和同步通过同一文件锁互斥。运行期间的手动重复请求会提示稍后重试。SQLite 表 `sync_runs` 仅保留最近 100 次执行的汇总，不存消息正文。浏览器扩展可独立继续把消息写入队列。

DMG 版使用 Swift + WebKit，界面与 Python 通过短生命周期的进程管道通信，无需监听端口。ZIP 管理器使用本机回环地址，闲置 10 分钟或点关闭后退出，重新打开可继续管理。四条路线、执行明细、计划和数据目录在两种入口间共享。

### 构建 DMG

在装有 Xcode 命令行工具和 uv 的 Apple 芯片 Mac 上，在仓库根目录执行以下命令。构建会使用独立 CPython 3.13、标准库与随附许可证，排除第三方 site-packages。验证阶段将映像以只读方式挂载，把应用复制到带空格和中文的目录，推出后校验签名，在临时用户目录内测试渲染、保存计划和手动同步，并启动 WebKit 界面自检。

```sh
uv python install 3.13
runtime=$(uv python find --managed-python 3.13)
python3 scripts/dmg.py --python-home "$(dirname "$(dirname "$runtime")")" --mount-test
```

## macOS 安装与浏览器接入

DMG 版支持 macOS 13 及以上的 Apple 芯片设备。拖入「应用程序」并从那里启动后，在「同步设置」中确认路径，先执行一次同步，再按需开启计划。不要把系统任务指向只读的磁盘映像。已安装旧版时先核对数据目录，再重新保存计划。移除应用前请暂停计划。当前应用仅有临时签名，尚未经过 Apple 公证。首次启动与源码 ZIP 备选方式见[安装与升级](README.md#安装与升级)。

以下脚本入口位于 macOS 源码 ZIP 中。

1. 在 Finder 里打开解压后的 `Install.command`。它复用已建归档、现有的飞书 CLI 配置和当前打开的 Obsidian 库，按已保存计划注册用户级任务，默认每五分钟运行。系统询问是否允许访问“文稿”时，允许访问才能写入主库。如果 macOS 阻止打开下载的脚本，可以在解压目录的终端运行 `zsh Install.command`。使用 Python 3.9 或更新版本。
2. 在管理器中查看送达计数。飞书显示授权到期时打开 `Connect-Feishu.command`，在飞书官方页面完成授权。授权返回后会立即重传。若提示空间权限不足，应确认当前飞书身份能编辑目标位置；更换身份不会自动更换归档目标。
3. 需要收普通 ChatGPT 或 Gemini 网页对话时，到 Chrome 的 `chrome://extensions` 打开开发者模式，点“加载已解压的扩展程序”，选择安装器显示的 `~/Library/Application Support/KnowledgeSync/app/browser`。Edge 可在 `edge://extensions` 操作。刷新已有对话标签页，使扩展生效。扩展图标显示“待传”表示浏览器仍保留着待交给本机的数据，点击图标可立即重试。
4. 飞书目标由当前配置中的知识空间与父节点决定。笔记写到 Obsidian 的 `归档笔记/AI 对话/年-月/来源/`。同一会话在同一天汇为一篇。工具只追加新文本和修订版，重写已有笔记时先在库外保存备份。可以直接在笔记中加自己的批注。

安装器会在当前用户的 Application Support 目录放置运行程序和浏览器本机通信清单，在 LaunchAgents 中注册定时任务。已有归档可复用数据库和待传记录；首次使用则会初始化数据目录。已有库有多个打开选项时，可在配置的 `vault` 填入所需库的绝对路径。

## 多设备版本与恢复

多设备功能使用两台设备间已有的私有网盘客户端。不同设备的路径可以不同。首次启用请先阅读[连接步骤](README.md#mac-和-windows-接着写同一篇笔记)。应用不会自行创建交换根目录，目录离线时保留本地文件，下次同步再扫描。网盘状态由客户端报告。两台设备均需开启计划，或手动点「立即同步」。每次执行完成归档投递后，再独立检查文件变化。

- **范围**　仅处理所选库 `归档笔记/AI 对话` 下的普通 UTF-8 .md 和 .txt 文件，每个至多 1 MiB。跳过隐藏项，遇到路径穿越、链接、大小写冲突及不兼容的 Windows 文件名时停止相应操作。文件重命名按新文件处理，原名可能恢复。别把队列数据库、备份、登录凭据或应用目录放入网盘。
- **传输**　交换根下的 `KnowledgeSync-v1` 内每个 JSON 是一份完整明文版本，含相对路径、正文、设备名、时间和父版本。文件名为内容 SHA-256。不同设备分别写新文件，可以任意顺序到达。缺少祖先时暂停对应笔记，等网盘补齐。校验值用于检测损坏，不能鉴别作者。只使用可信的私人目录，注意历史版本空间占用。不要手动精简版本链。
- **冲突**　本地库与交换路径共同决定本机记录范围。SQLite 中的 `peer_versions` 缓存版本关系，`peer_state` 保存最近一致的正文摘要、待写入操作、冲突快照和本机暂存稿。两端从同一份笔记分开编辑后，只要内容不同就需要人工确认。不会按设备时间选赢家。所有并行末端都可查看。手动发布时核对本机内容摘要及可见末端集合，变化则拒绝旧决议。若另一台电脑的修改晚于确认到达，后续同步仍可能再次提示冲突。长文请对照全文，行差异只显示在长度限制内的文本。保留原始归档标记可确保日后追加到同一篇笔记。
- **恢复**　发布或替换前记录本地待执行操作，采用 SQLite WAL 与 FULL 同步。文件经同目录临时写入、刷盘和替换。下次执行时先重放未完成的操作，同一版本沿用相同编号。若编辑器已再次修改目标文件，保留编辑器版本，重新同步后核对。原文备份在数据目录的 `backups/devices/<相对路径摘要>/<正文摘要>.txt`。有冲突或异常时查看「多设备」及「执行记录」。暂存稿需要点击保存，浏览器尚未提交的输入无法从断电中恢复。正在编辑期间请避免同时用外部程序写入同一文件。
- **维护**　独立备份笔记库、交换目录和本机数据。复制数据库前退出管理器并暂停计划及扩展采集，确保没有写入，保留数据库及其 WAL 文件。磁盘损坏、网盘权限丢失和设备丢失仍需从独立备份恢复。关闭多设备功能请清空交换目录设置并保存。切换到「只同步到飞书」前也请先清空。

## Windows 安装与浏览器接入

推荐双击 `KnowledgeSync-Setup.exe`，选择当前用户可写的独立目录。桌面和开始菜单快捷方式使用内置 pythonw 打开本机管理器，开始菜单「工具菜单」可使用下述编号操作。详细步骤见[安装与发布手册](PUBLISHING.md)。下面介绍 ZIP 备用版。

发布包包含隔离的 CPython 3.12 x64 和许可文件。先完整解压，建议选择较短的本机路径。双击 `Check-Windows.cmd` 在临时目录模拟两台设备，测试冲突合并与中断恢复，检查完毕自动清理。双击 `Start-Windows.cmd` 打开管理器，关闭管理器后对应进程退出。安装定时任务时后台运行环境会复制到当前用户安装目录，无需依赖解压路径或系统 Python。

在 Windows 10/11 完整解压 ZIP 并打开 `KnowledgeSync.cmd`。选 `1` 设置路线和目标，选 `2` 验证单次同步。选 `3` 会注册当前用户的计划任务及 Chrome、Edge 本机消息清单。到 `chrome://extensions` 或 `edge://extensions` 开启开发者模式，加载安装后程序目录下的 `browser` 文件夹，再刷新已有对话。选 `5` 查看状态，选 `4` 停用计划任务。网页采集可在浏览器扩展管理页单独关闭。

## 来源覆盖

| 来源 | 自动采集条件 | 补录途径 |
| --- | --- | --- |
| Codex | 本机主会话日志已经落盘。采集用户提问、最终答复及额外的旧版事件 | 支持当前和归档会话目录；使用下方 JSON 接口可接其他来源 |
| ChatGPT | Chrome / Edge 扩展已启用，打开了有会话 ID 的网页版对话，正文已加载 | 在 ChatGPT 设置中导出数据。已下载且文件名可识别的官方 ZIP、`conversations*.json` 会自动发现；也可把 ZIP 或 JSON 放进 `inbox` |
| Gemini | 扩展采集已打开的网页；Mac 采集器还读取 Gemini/Antigravity 的本机文本记录和支持格式的 Gemini CLI 会话 | 将导出的 Markdown、文本或标准事件放入专用 Drive 收件箱，或使用附带的 Google Docs 转换脚本 |

新安装默认从当天开始，以北京时间分日。需要补更早的历史时，把 `config.json` 的 `start_day` 改为所需的 YYYY-MM-DD 并再次同步。导入已有时间戳的消息使用原消息日期，网页未提供时间戳时使用首次采集时间。没有在已启用扩展的浏览器中打开的手机、原生应用或其他浏览器对话，需要账户导出或独立适配器补齐。ChatGPT 官方导出可能需要数天。来源保留的文字可能已经截断；附件、图片、语音、工具调用、内部推理不在本版本采集范围内。

网页扩展只处理已打开且具有稳定会话地址的页面。浏览器中的消息先进入扩展的本地重试队列，再经 Native Messaging 交给本机数据库。网页改版后需复核采集选择器；本机状态输出中 `browser_last_ChatGPT` 和 `browser_last_Gemini` 是最近的真实接收时间。扩展未启用或登录失效时，本机与官方导出通道仍可使用。

[OpenAI 官方导出说明](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) · [Google 官方数据导出说明](https://support.google.com/gemini/answer/16920332)

## Agent 工作课

解压后双击 `Agent-Lab.html`，或从归档面板、同步设置进入；Windows 主菜单也可选 8。课程本身直接在浏览器中运行，无需 Python、模型账号或网络。官方参考链接需要联网。打开归档面板的已有用户可在下次同步刷新面板后看到入口。

从三条脱敏示例工单开始，七节练习将任务简报、续聊指令、新会话交接、Agent 工具与停止条件、独立派活、审批恢复和验收说明拼成一份 Markdown 交接单。可选择 WorkBuddy、Codex CLI、Claude Code、Gemini CLI 或其他工具。每步都能独立重练；选择答案后有针对性反馈，可填入示例也可用自己的任务练习。课程不调用 Agent，不读取真实对话或更改同步设置。

进度保存在当前浏览器对该本地文件的存储内。继续使用同一浏览器和文件路径可续学；浏览器禁止存储时仍可完成练习。换设备、移动文件或使用隐私窗口前可导出当前 Markdown 草稿。

## 可选的 Gemini → Google Drive 路线

将选定 Gemini 回复导出到 Google Docs，再把文档放进已有的 `Gemini-Feishu-Inbox`。Mac 上的 `.gdoc` 是指向云端文档的指针。需要自动取得这些正文时，在自己的 Google Apps Script 项目中粘贴 `drive/GeminiDrive.gs` 并运行一次 `install`，按照 Google 提示授权。脚本每 15 分钟在同一收件箱为已变化的原生文档写一份 `.kbsync.json`。Drive for desktop 下载文件后，本机归档任务接手。文档包含的文本按一份导入资料归档。Google Docs 导出了哪部分内容，归档就包含哪部分内容。该可选脚本需要在 Google 账户内单独启用。手工放入收件箱的 `.md` 和 `.txt` 可直接处理。

## 断线和验证

- 每个目的地单独确认。飞书先在指定父节点查找带稳定会话标识的归档文档，追加文本块，再逐块回读，确认后写本地回执。请求超时后优先核对远端，补缺少的块。每批写入使用与内容对应的幂等键。
- 网络、凭据、权限或远端故障会留下待传记录。失败退避从一分钟起，最长一小时，下一个定时运行机会重试。当前路线中的每个目标分别显示送达计数。能否持续采集取决于电脑开机、来源落盘、驱动挂载、账号授权与可用磁盘。
- 程序按“来源、会话、消息标识、正文版本”去重。重复扫描和同一事件的重复投递只保留一份。不同来源生成了不同 ID 的文档（如网页回复再次导出为 Google 文档），作为两份有各自来源的资料保存。修改消息会新增修订内容，删除云端对话不会自动删除已经归档的副本。
- 飞书 CLI 负责正常的令牌续期。如果服务端撤权或系统拒绝更新凭据，需要本人恢复授权。状态里飞书的 `delivered` 增加代表回读已通过；本地的同名字段只代表 Markdown 已送达。
- 要暂停 Mac 登录任务，运行 `launchctl bootout gui/$(id -u)/org.local.knowledge-sync`。如需下次登录仍暂停，运行 `launchctl disable gui/$(id -u)/org.local.knowledge-sync`，重启用时先将 `disable` 改成 `enable` 再运行安装器。另行启用的 ChatGPT 每小时归档任务，可在 ChatGPT 的定时任务中单独暂停。浏览器采集可在扩展管理中关闭。
- 备份时停止写入并完整复制数据目录，或用 SQLite 的在线备份功能保存数据库。数据目录有会话正文，只应保存在自己的设备或自己选定的备份位置。

## 给其他程序的接口

在代码目录运行以下命令。Windows 可将示例里的 `python3` 换为 `.\runtime\python.exe -X utf8`。非默认数据目录可在子命令前加 `--root "/实际的数据目录"`。安装器会显示真实路径。

```sh
python3 kbsync.py init
python3 kbsync.py sync
python3 kbsync.py sync --retry-now
python3 kbsync.py status
python3 kbsync.py import event.json
python3 kbsync.py export --after 0 --limit 100 --source ChatGPT
```

导出逐行 JSON，按 `seq` 递增。调用方保存最后成功消费的 `seq`，下次作为 `--after` 传入，即可把新增消息接到 RAG、全文索引或其他笔记工具。消息版本的 `uid` 可作为下游幂等键。只在本机进程交换数据，无须开网络端口。

自定义采集器把以下结构原子写入 `inbox/任意名.kbsync.json`，或通过标准输入调用 `python3 kbsync.py import -`。保留来源提供的稳定消息 ID 和带时区时间戳。

```json
{
  "schema": 1,
  "source": "Gemini",
  "conversation_id": "sample-chat",
  "title": "接口示例",
  "messages": [
    {"id":"turn-1","at":"2026-12-10T10:00:00+08:00","role":"user","text":"如何给知识库做增量索引？"}
  ]
}
```

`config.json` 中的 `import_dirs` 可以添加专用收件箱；`watch_chatgpt_downloads` 设为 false 可关闭 Downloads 中官方导出的发现。飞书配置包含 `cli`（飞书官方 CLI 或封装脚本的绝对路径）、`space`（空间 ID）和 `parent`（个人知识库父节点 token）。登录材料保存在原有飞书凭据管理器中。接其他写入端时在 `kbsync.sinks_for` 注册处理函数，目标名应包含目标标识；函数在远端写入验证结束后返回，由同步器提交回执。

### 指定飞书文档的单次导入

适用于需要把选定的消息或笔记追加到一篇**已有**飞书文档的脚本。使用包含 `publish.py` 的源码或新构建的程序包。先确认目标页的可见范围适合所选内容。使用可信的数据目录和已配置用户身份的飞书 CLI，要求支持 `docs +fetch`、`docs +update` 和 XML。程序不启动后台服务，不在命令行传递正文或令牌，也不修改同步路线、自动队列或已送达状态。

把上文的 JSON 示例存为 `event.json`。下面是 macOS 或 Linux 命令，替换数据目录、链接和标题后分步运行。Windows 将解释器改成 `.\runtime\python.exe -X utf8`，PowerShell 变量赋值用 `$DOC = "…"`。从其他程序调用时，用参数数组和 UTF-8 标准输入。

```sh
DATA="/path/to/KnowledgeData"
DOC="https://example.feishu.cn/wiki/ReplaceMe"
python3 kbsync.py publish --packet event.json --doc "$DOC"
python3 kbsync.py --root "$DATA" publish --packet event.json --doc "$DOC" --check
python3 kbsync.py --root "$DATA" publish --packet event.json --doc "$DOC" --expect-title "学习记录" --apply
```

| 选择一种输入 | 范围 |
| --- | --- |
| `--packet event.json` 或 `--packet -` | 上文 schema 1。只提交 messages 中选定的用户与助手文本。时间为带时区的 ISO 8601 字符串，按北京时间展示。 |
| `--source ChatGPT --thread sample-chat` | 只读本地 queue.sqlite3 中该来源和会话的全部记录。可从 export 结果确定 conversation_id。也支持 Codex、Gemini、协作。 |
| `--codex session.jsonl` | 仅解析指定日志，沿用现有用户与最终回答过滤。显式读取 .jsonl.zst 需要带 compression.zstd 的 Python 3.14 或以上，解压上限 128 MiB。不会扩展定时采集范围。 |
| `--markdown note.md --key lesson-01` | 文件或用 `-` 从标准输入读取。转换首行标题、分节、三反引号代码块和简单表格行，其他标记按原文字面保留。省略 key 时使用内容摘要，修改后会成为新笔记。 |

默认只向标准输出打印一份含正文 XML 的 JSON 预览。预览可能包含私人内容，请勿转发日志。指定会话或文件时以执行时内容为准，若只需要历史的一部分，先固定为对话包。每次最多 500 块、256000 字节 XML。超出时拆分为多份，保持消息 ID 稳定，每份独立笔记使用不同的 key。

| status | 如何处理 |
| --- | --- |
| preview | 离线检查 xml、url、sections 和 blocks。 |
| ready | --check 已读到页面，pending 是需要新增的段数。核对 title 和 revision。 |
| verified | --apply 已回读更高版本，逐段核对标签和文本，pending 为 0。 |
| unchanged | 所有标记与正文相符，无需写入。 |
| error | 操作错误返回非零，错误 JSON 发到标准错误。检查授权存储、网络或目标。超时后先用 --check 回读。 |

每条消息的标识取自来源、会话 ID 和消息 ID。页面中显示短标记，方便核对。远端正文或同一 ID 的输入变动、标记重复、目标标题不符时停止。不要移除标记。手动写入、旧同步器写入及其他未带标记的内容不能可靠识别，请勿对同一内容混用入口。提交按读取到的版本追加，先前的段落不做覆盖。回执丢失时只多读一次，不自动重发。该命令不设后台重试，输入文件应保留到核验成功。

**复用边界**　`load_sections` 将来源转换为 Section 列表。新增来源可以直接输出 schema 1。`xml_for` 和 `parse_doc` 分别处理安全转义和回读解析。`Docs` 封装 CLI。要换成 SDK，只需实现同样的 url、read() 和 append(revision, sections)。由 `publish` 统一核对标题、版本、缺失段和回执。命令行可用 `--packet -` 接收其他程序选出的消息，无需读取原始会话目录。

## 验收

```sh
python3 -m unittest discover -s tests -v
node tests/browser.cjs
```

测试覆盖故障隔离、七天模拟断网、数据库重启、回执丢失、长消息分块、重放去重、保留个人批注、分页、分支过滤、浏览器离线队列、本机消息协议和增量导出。飞书服务端使用模拟端验证故障场景；账号的实际权限以第一次真实写入及回读为准。

## 视觉协作与个人设计 Skill

| 任务 | 默认执行方式 | 交付物 |
| --- | --- | --- |
| `design` 美术方向、前端实现 | 已安装可调用的 `agy` 时派给 Antigravity；只有桌面客户端时生成任务单 | UTF-8 的 `design.md`，实现文件保留在任务工作目录供审核 |
| `image` 封面、插图等位图 | Gemini 桌面交接；也可显式指定已配置的 Antigravity 使用它的出图工具 | `result.png`，最大 32 MiB、6400 万像素 |

在数据目录已初始化的情况下，从发行包目录运行以下命令。若使用其他数据目录，在 `cast` 前添加全局参数 `--root 路径`。

```sh
python3 kbsync.py cast run design "给第一次归档的用户设计首页，在 design.md 解释取舍" --file index.html
python3 kbsync.py cast run image "为读书笔记的空书架画一幅 4:3 插画，暖灰纸纹，中央一本半开的书，无字" --open
python3 kbsync.py cast collect JOB_ID --file "/path/to/downloaded.png"
python3 kbsync.py cast show JOB_ID
python3 kbsync.py cast accept JOB_ID
```

手动交接时，将任务单作为新会话第一条消息发送，打开任务工作目录处理前端文件。输入图片任务时选择 Gemini 的图片生成工具。需要沿用 Antigravity 的工作环境，可显式运行 `cast run image "完整的出图提示词" --to antigravity`。是否能出图取决于账号、模型额度和客户端工具。文字回复或缺少文件会保留失败记录，桌面任务未收件时显示「等待桌面交付」。收件会检查 PNG 结构、尺寸和压缩像素数据，图片内容、文字以及设计质量由主助手或使用者核实。桌面收件记录采用所选渠道，不验证图片的模型来源。

文件保存在 `cast-jobs/JOB_ID/deliverables/`，前端改动在同级 `workspace/`。采用后同步的笔记包含说明及本机相对路径，原图保存在本机。视觉协作按次运行。发行包的 `python3 install.py design-skill` 可把规则安装到当前用户的 Codex skills 目录，在新会话中使用；已有不同内容的个人版本会提示核对。
