# KnowledgeSync 2.2.0

提供 macOS 和 Windows 两个轻量 ZIP 包。归档、浏览器本机通信和设置界面使用 Python 标准库。使用前需安装 Python 3.9 或更高版本；多 Agent 协作还需要 Git 和所选 Agent 的 CLI。

## 新增 Agent 工作课

从归档面板、同步设置、Windows 主菜单或双击 Agent-Lab.html 进入七节离线互动练习。可切换工具提示，保存进度，导出 Markdown 交接单。课程练习不启动后台服务，不调用模型。

## 同步与运行

- 在可视化设置中选择直连 Obsidian、只发飞书、飞书确认后再写 Obsidian，或两端独立投递。旧版配置继续使用双端独立投递。
- 串联模式按消息检查飞书回执，获取远端正文后写入笔记。飞书修改了文字且同步标记完整时，Obsidian 会收到修改后的内容。已经送达的笔记保留，后续飞书编辑不会持续覆盖个人笔记。
- 关闭、暂停和换目标都保留 SQLite 队列。Windows 计划任务每五分钟按需启动，重复触发时跳过新实例；单次计划任务最长十分钟。macOS 沿用 launchd。设置服务在保存、点击关闭或空闲十分钟后退出。
- 投递每次处理最多四十条消息，ChatGPT ZIP 逐个会话读取。单个超长对话仍会占用相应的内存。

## 运行

**Windows**　解压后双击 `KnowledgeSync.cmd`。选 1 配置路线，选 2 单次归档。需要无人值守时选 3 安装定时任务。选 4 停止当前定时任务并禁止再次调度。默认程序与数据位于当前用户的 `%LOCALAPPDATA%\KnowledgeSync`。可单独启用 Chrome 或 Edge 扩展，目录为安装位置的 `app\browser`。

**macOS**　解压后双击 `Settings.command` 设置路线，双击 `Install.command` 启用定时任务，双击 `Stop.command` 停用。运行 `python3 install.py once` 可在终端单次归档。使用 ChatGPT 另设的定时任务时，可在 ChatGPT 内单独停用其调度。

飞书需要为本机 CLI 配置能够编辑目标知识空间的身份。文档、凭据与真实聊天数据都保存在用户侧。Mac 和 Windows 的客户端、凭据和目标路径分别配置；两台机器各自维护本地队列。

GitHub 工作流先在 macOS 和 Windows 分别测试，再上传两个成品包及 SHA-256 清单。Windows 专项检查在 GitHub 托管运行器中注册、启动、停止和清理临时计划任务，并检查本机消息协议。实际平台测试状态以对应提交的 Actions 记录为准。
