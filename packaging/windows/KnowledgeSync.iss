#ifndef AppVersion
  #error Pass /DAppVersion=x.y.z
#endif
[Setup]
AppId=Ginger118.KnowledgeSync
AppName=KnowledgeSync
AppPublisher=Ginger118
AppPublisherURL=https://github.com/Ginger118/KnowledgeSync
AppUpdatesURL=https://github.com/Ginger118/KnowledgeSync/releases/latest
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
DefaultDirName={localappdata}\Programs\KnowledgeSync
DefaultGroupName=KnowledgeSync
DisableProgramGroupPage=yes
DisableDirPage=no
DisableReadyPage=yes
PrivilegesRequired=lowest
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
OutputDir=..\..\dist
OutputBaseFilename=KnowledgeSync-Setup
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\runtime\pythonw.exe
ChangesAssociations=no
CloseApplications=yes
RestartApplications=no
AllowUNCPath=no

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"

[Files]
Source: "..\..\dist\stage\KnowledgeSync\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\KnowledgeSync"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -X utf8 ""{app}\windows_manager.py"""; WorkingDir: "{app}"
Name: "{userdesktop}\KnowledgeSync"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -X utf8 ""{app}\windows_manager.py"""; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{group}\工具菜单"; Filename: "{app}\KnowledgeSync.cmd"; WorkingDir: "{app}"

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B -X utf8 ""{app}\windows_manager.py"""; WorkingDir: "{app}"; Description: "打开 KnowledgeSync"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\runtime\python.exe"; Parameters: "-B -X utf8 ""{app}\windows_manager.py"" --uninstall"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated skipifdoesntexist; RunOnceId: "RemoveWorker"

[Messages]
SetupWindowTitle=%1 安装程序
ButtonBack=上一步(&B)
ButtonNext=下一步(&N)
ButtonInstall=安装(&I)
ButtonCancel=取消
ButtonFinish=完成
ButtonBrowse=浏览…
ButtonWizardBrowse=浏览…
ButtonNewFolder=新建文件夹
ButtonOK=确定
ButtonYes=是
ButtonNo=否
BrowseDialogTitle=选择安装文件夹
BrowseDialogLabel=选择文件夹，然后点击「确定」。
WizardSelectDir=选择安装位置
SelectDirDesc=将 [name] 安装到哪个文件夹？
SelectDirLabel3=程序将安装到以下目录。
SelectDirBrowseLabel=点击「浏览」可更换磁盘或文件夹，例如 D:\Apps\KnowledgeSync。笔记和同步数据单独保存。
DiskSpaceGBLabel=至少需要 [gb] GB 可用空间。
DiskSpaceMBLabel=至少需要 [mb] MB 可用空间。
WizardSelectTasks=快捷方式
SelectTasksDesc=选择打开 [name] 的方式
SelectTasksLabel2=开始菜单中会添加程序入口。也可以在桌面上创建快捷方式。
WizardPreparing=准备安装
PreparingDesc=正在准备安装 [name]。
WizardInstalling=正在安装
InstallingLabel=正在安装 [name]，请稍候。
StatusCreateDirs=正在创建文件夹…
StatusExtractFiles=正在安装程序文件…
StatusCreateIcons=正在创建快捷方式…
FinishedHeadingLabel=[name] 已安装
FinishedLabel=可从开始菜单打开 [name]。管理器将在默认浏览器中打开。
FinishedLabelNoIcons=[name] 安装完成。
ClickFinish=点击「完成」退出安装向导。
ConfirmUninstall=确定卸载 %1 吗？笔记和设置会保留。
UninstalledAll=%1 已卸载。笔记和设置已保留。
