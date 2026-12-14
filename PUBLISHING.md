# KnowledgeSync 桌面版发布手册

**给使用者**　[下载 Windows 安装程序](https://github.com/Ginger118/KnowledgeSync/releases/latest/download/KnowledgeSync-Setup.exe) · [查看所有平台和历史版本](https://github.com/Ginger118/KnowledgeSync/releases)

**给维护者**　[查看自动构建进度](https://github.com/Ginger118/KnowledgeSync/actions/workflows/release.yml) · [发布流程源文件](https://github.com/Ginger118/KnowledgeSync/blob/main/.github/workflows/release.yml)

## 在 Windows 上安装

1. 在 Windows 10 或 11 的 x64 电脑上下载完整的 EXE，双击打开。文件已包含 Python，安装过程无需联网。安装包尚未做发布者签名，系统可能提示未知发布者。请核对来源和校验值，有疑问时取消安装。
2. 在「选择安装位置」点「浏览」，选择目标盘里的独立文件夹，例如 `D:\Apps\KnowledgeSync`。也可接受默认位置。使用当前用户可写目录，避开系统目录和已有笔记库。
3. 保留或取消「创建桌面快捷方式」，点击「安装」。勾选「打开 KnowledgeSync」后点「完成」。桌面快捷方式会在默认浏览器打开本机管理器，无需命令窗口。开始菜单的「工具菜单」保留旧版命令入口。
4. 先在「同步设置」选好目标，再点「立即同步」校验结果。只想手动同步时，无需开启定时计划。飞书登录、网盘和网页扩展仍需各自配置。详见[使用说明](README.md)。

| 你想做的事 | 怎么操作 |
| --- | --- |
| 换程序安装盘 | 在首次安装时选盘。已安装的用户先关闭管理器，备份数据，卸载旧程序后再选新路径。 |
| 让笔记也放到 D 盘 | 在「同步设置」选择 D 盘上的 Obsidian 库。改路径不会自动搬走历史笔记。 |
| 从旧 ZIP 或上一版升级 | 关闭旧管理器，运行新版 EXE。核对数据目录和投递目标。已有定时计划请进「编辑计划」重新保存，确认成功后再移走旧程序。 |
| 彻底退出管理器 | 用页面里的关闭操作。直接关浏览器标签页后，本机管理器最多还会空闲等待约 10 分钟。定时任务独立运行。 |
| 卸载 | 若已开计划，先在管理器暂停。在 Windows「设置 → 应用」中卸载 KnowledgeSync。保留笔记、配置、队列和应用数据。浏览器中手工加载的扩展需在浏览器内移除。 |

默认程序目录为 `%LOCALAPPDATA%\Programs\KnowledgeSync`。默认数据目录为 `%LOCALAPPDATA%\KnowledgeSync\Data`，旧用户可能沿用之前的数据目录。开启计划后会在 `%LOCALAPPDATA%\KnowledgeSync\app` 存一份后台运行文件，卸载后该副本也可能保留。请勿直接删除上级目录。

### 校验下载

在下载目录打开 PowerShell，运行下方命令。把结果与**同一版本**发布页的 `SHA256SUMS.txt` 中同名文件那一行逐字对照。若不一致，请勿运行。校验值用于检查文件是否一致，无法替代发布者数字签名。

```powershell
Get-FileHash .\KnowledgeSync-Setup.exe -Algorithm SHA256
```

## 以后怎么发新版

平时在功能分支上开发并提交拉取请求（PR），GitHub 会在 Windows 和 macOS 上分别测试和打包。PR 只生成临时测试包。对外发布时按下列顺序操作。

1. **确定版本。** 例如从 2.5.1 升到 2.5.2。修改根目录的 `VERSION`、`RELEASE.md` 和 README 中的版本链接。只放程序、示例和许可文件。不要把对话、个人笔记、授权信息或本机数据目录加入安装包。
2. **看两端结果。** PR 页的 Windows、macOS 必须都通过。Windows 会实际安装、启动本机管理器、重装和卸载。Mac 会构建并挂载 DMG。需要试用时可从对应 Actions 运行页下载测试包，默认保留 5 天。
3. **合并并等候发布。** 新版本合并到 `main` 会自动重新构建并发布，通常无需自己打标签。仅更新文档、未提高版本号时不会替换已发布的同版本文件。手动推送版本标签时须与 `VERSION` 完全一致。
4. **核对结果。** 等待 `publish` 成功。发布流程先上传草稿、重新下载并逐个比对 SHA-256，然后才公开。到 Releases 检查下表的五项。发布时发给用户本文开头的固定链接即可。用户需主动下载新版运行，客户端不会自动更新。

| 发行文件 | 用途 |
| --- | --- |
| `KnowledgeSync-Setup.exe` | Windows 首选，文件名固定，方便长期分享 |
| `KnowledgeSync-版本号-Windows.zip` | Windows 免安装备用版 |
| `KnowledgeSync-版本号-macOS-arm64.dmg` | Apple 芯片 Mac |
| `KnowledgeSync-版本号-macOS.zip` | 使用本机 Python 的 Mac |
| `SHA256SUMS.txt` | 以上四项的校验值 |

**失败时**　先打开失败任务的日志。临时网络错误可重跑失败任务。同一提交的草稿可续传。若草稿来自别的提交，先核实版本归属，修复后使用新版本号。已经公开的版本保留原样。用户需要回退时先备份笔记和配置，再从历史版本页选择旧版，留意数据格式兼容性。

## 迁移到其他项目

GitHub Actions 负责构建和测试，Releases 保存安装包。KnowledgeSync 已有公开源码仓库，这两步在同一仓库完成。私有项目如果要公开下载，应独立配置公开发行仓库和最小写入权限，并检查安装包内是否含有不希望公开的源码。当前 EXE 内含 Python 脚本，打包不提供源码保密。

复用时按顺序替换以下部分。先在分支通过真实安装测试，再开通正式发布。

| 文件 | 需要适配的内容 |
| --- | --- |
| `scripts/release.py`、`scripts/win_runtime.py` | 程序白名单、许可证、依赖和运行环境 |
| `packaging/windows/KnowledgeSync.iss` | 独立且固定的 AppId、程序名、目录、入口和卸载策略 |
| `windows_manager.py`、`scripts/setup_smoke.py` | 启动、退出、后台任务归属和数据保留测试 |
| `.github/workflows/release.yml` | 平台、文件名、触发条件、校验和发布权限 |

每个应用都应有自己的安装标识和数据目录。更新同一应用时保持 AppId 不变，避免出现多个卸载入口。
