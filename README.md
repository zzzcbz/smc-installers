# 机动都市阿尔法 · 乌鸦服安装工具

卟啉君维护的 Windows 玩家工具。两套程序可以分别修改和测试。只改界面、提示或按钮时，提交改动的源码即可，无需重新打包游戏资源。

| 项目 | 当前基线 | 从哪里开始 |
| --- | --- | --- |
| [iPhone 与 iPad 安装向导](ios/) | 0.4.3，配套 iLoader 2.4.9 | [界面与按钮](ios/guided.py)、[新手说明](ios/onboarding.py)、[错误诊断](ios/diagnostics.py)、[设备操作](ios/device.py) |
| [安装中心](center/) | 0.1.1 | [窗口和下载入口](center/Program.cs)、[安装包识别、解压和账号备份](center/HubCore.cs)、[版本清单示例](center/versions.example.json) |

仓库提供开发源码、测试和随包文字说明。游戏安装包、资源、驱动和第三方程序需另行准备。玩家可先看[安装中心使用说明](center/使用说明.txt)、[苹果向导使用说明](ios/从这里开始.txt)或[小更新说明](ios/小更新使用说明.txt)。

## 在本机运行

以下命令在 64 位 Windows 的 PowerShell 里执行。每组都从仓库根目录开始。

### iOS 安装向导

使用带 Tk 的 Python 3.12。首次安装依赖需要联网。日常改界面和跑测试无需连接手机或登录 Apple 账户。

```powershell
cd ios
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B guide_tests.py
.\.venv\Scripts\python.exe -B guided.py
```

基线有 157 项离线测试。遇到 `ModuleNotFoundError` 时，先确认安装依赖和运行测试用的是同一个虚拟环境。需要定位失败用例时，在 `ios` 目录执行以下命令。

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests guide_tests review_regressions update_tests
```

要构建本地向导程序，在同一目录执行 `.\.venv\Scripts\python.exe -B build_package.py freeze`。产物位于 `local-build/crow-0.4.3-player-build/dist/Crow-iOS-Installer/`，运行时保留同目录的 `_internal`。构建器会拒绝覆盖已有产物，可在新工作目录重新构建。

完整包和小更新还依赖本地原包、第三方工具及对应版本的审核记录。发行时，[启动程序](ios/CrowStart.cs)会嵌入本次构建的文件校验清单。只替换旧包中的可执行文件会导致校验失败。

### 安装中心

使用 Windows 的 .NET Framework 4.x 64 位 C# 编译器。编译完成后运行自检，退出码为 0 表示通过。

```powershell
cd center
& "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319/csc.exe" /nologo /codepage:65001 /platform:x64 /optimize+ /warnaserror+ /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Security.dll /r:System.Web.Extensions.dll /r:System.IO.Compression.dll /target:winexe /out:Hub-local.exe Program.cs HubCore.cs HubTests.cs
Start-Process -FilePath .\Hub-local.exe -ArgumentList '--self-test' -Wait -PassThru | Select-Object ExitCode
```

双击生成的 `Hub-local.exe` 可看界面。自检使用临时模拟数据。真实备份由当前 Windows 用户加密保管，请保留原始备份。

## 一起维护

按[协作说明](CONTRIBUTING.md)提交合并请求。更新 iLoader 时，请一并检查[工具来源](ios/iLoader-PROVENANCE.json)和[文件校验清单](ios/manifest.json)。发布新的苹果安装包后，还需要更新安装中心识别的文件摘要。

iOS 向导沿用 [GPL-3.0-or-later](ios/LICENSE)，第三方组件见[随包声明](ios/THIRD_PARTY_NOTICES.txt)。安装中心的授权单独处理。
