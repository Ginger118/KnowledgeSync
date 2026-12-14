# KnowledgeSync 2.5.1

## Windows 可选安装盘

- **推荐下载 KnowledgeSync-Setup.exe**。双击后点「浏览」选盘，选择是否创建桌面快捷方式，点击「安装」。完成后从桌面或开始菜单直接打开本机管理器。安装包已包含 Python，无需另行安装环境。
- 仅安装到当前用户可写的文件夹。笔记库位置在「同步设置」中指定。已有计划请在升级后重新保存一次。卸载保留笔记与配置。
- 本版 EXE 未签名。请核对本页 SHA256SUMS.txt。详见[安装与发布手册](https://github.com/Ginger118/KnowledgeSync/blob/v2.5.1/PUBLISHING.md)。

## 免安装版与 Mac

- **Windows 10 / 11 x64** 下载 `KnowledgeSync-2.5.1-Windows.zip`，完整解压。先双击 `Check-Windows.cmd` 做离线自检，看到 PASS 后双击 `Start-Windows.cmd`。已内置 Python，原菜单 `KnowledgeSync.cmd` 仍可用。
- **Apple 芯片 Mac** 下载 `KnowledgeSync-2.5.1-macOS-arm64.dmg`，拖到「应用程序」后打开。支持 macOS 13 及以上，采用临时签名，尚未经过 Apple 公证。
- **Intel Mac** 下载 macOS ZIP，需本机 Python 3.9+。请核对发布页 SHA256SUMS.txt。

## 第一次连接两台设备

升级前保留原笔记和应用数据。两端更新后各自打开「编辑计划」重新保存一次，以更新已有的后台任务。多设备功能默认关闭。

在自己的网盘创建一个只供本人使用的空文件夹，两台电脑都设为始终保留在本机。在「同步设置」里分别填设备名和该文件夹在本机的路径。先同步第一台，等网盘传送完成，再同步另一台。两端笔记库和数据库保持独立。

交换范围为所选本地库「归档笔记 / AI 对话」下的 UTF-8 Markdown、TXT，每个文件最多 1 MiB。历史版本保留明文，删除不会传播。出现冲突时，在「多设备」里选版本或合并编辑，核对后确认发布。暂存稿留在本机。断网或意外中断后可再次同步，待完成的写入会重试。

[使用说明](https://github.com/Ginger118/KnowledgeSync/blob/v2.5.1/README.md) · [恢复与限制](https://github.com/Ginger118/KnowledgeSync/blob/v2.5.1/TECHNICAL.md)
