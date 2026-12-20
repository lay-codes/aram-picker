# ARAM Picker

《英雄联盟》大乱斗换人助手。可以提前点选替补席上的英雄，冷却结束后自动尝试交换。也支持自动接受对局。

**[下载 aram_picker.exe](https://github.com/lay-codes/aram-picker/releases/latest/download/aram_picker.exe)** · [历史版本](https://github.com/lay-codes/aram-picker/releases) · Windows 10 / 11，下载即用，无需安装 Python

![大乱斗选人界面，左侧为当前英雄和替补席，右侧为操作日志](docs/champ-select.png)

**绿勾**标记当前英雄，**黄勾**标记想换的英雄。左上角显示换人冷却时间，右上角显示当前选人阶段的剩余时间。

## 怎么换人

助手和游戏客户端谁先开都行。助手通过本机的 League Client API（LCU）自动连接，无需输入账号密码。进入大乱斗选人阶段，窗口会自动置顶，选人结束后取消置顶。

| 想做什么 | 怎么操作 |
| --- | --- |
| 立即换人 | 初选结束且冷却完毕后，左键点替补席上的英雄卡片。头像、名字和右上角的方框都能点。 |
| 提前选人 | 「初选中」就能点。助手先登记，等初选结束、当前英雄确定后再换。 |
| 冷却中换人 | 头像变暗也能点，冷却结束后自动尝试交换。 |
| 改选或取消 | 等待时点另一个英雄就能改选，再点已选的英雄就能取消。一次只能选一个，显示「交换验证中」时暂时不能改选。 |

**黄勾不能占座。** 英雄换了位置，助手照样认得。队友把英雄换走，等待就会取消，放回来后需要重新点选。助手只处理替补席换人，不能向队友发起交换。

直接在游戏里换人也行。助手识别到交换后，会重新计算 5 秒冷却，并取消之前登记的其他英雄。换完才打开助手的话，剩余冷却时间以游戏里显示的为准。

## 自动接受对局

排队前勾选右上角的「自动接受对局」，匹配成功后助手会自动确认。每次启动默认关闭。**勾选后，打完一局或切换模式仍然有效。** 准备离开电脑时记得取消勾选。

遇到连接异常或服务器错误，同一次匹配最多尝试 3 次。看到「自动接受失败」请及时切回客户端手动确认。

## 常见问题

右侧日志能查看操作时间、换人结果和失败原因。右键点击日志区可以清空。

| 提示 | 怎么处理 |
| --- | --- |
| 客户端未连接 | 确认能进入游戏大厅，检查助手和客户端的运行权限是否一致。重启客户端后助手会自动重连。 |
| 替补席已变化 | 点击时那个位置刚好换了英雄。等头像刷新，再点一次。 |
| 选人信息中断 | 助手会暂时隐藏替补席，取消之前的登记。恢复后先确认当前英雄，再重新选择。 |
| 交换失败 | 连接异常或服务器报错时，助手会先等 1 秒重试，仍失败再等 2 秒重试，含首次请求最多 3 次。提示「已停止尝试」后需手动重选。 |
| 交换验证超时 | HTTP 204 只表示客户端收到了请求。8 秒内没确认换人成功，助手会停止等待。先看游戏里的英雄有没有变，再决定是否重试。 |

**头像或名字没显示？** 头像从本机客户端读取，加载失败时用名字的首字代替。英雄名依次从客户端、本地缓存和 Riot Data Dragon 读取，暂时查不到会显示编号，不影响点击换人。

如果名字一直没更新，关闭助手，删除 `%LOCALAPPDATA%\ARAM Picker\champion_names.json` 后重新启动。

[反馈问题](https://github.com/lay-codes/aram-picker/issues)时，请附上助手版本、客户端版本、操作步骤和相关的几行日志。请勿上传 `lockfile` 或认证令牌。

## 从源码运行

在 Windows 上安装 Python 3.10 或更高版本，然后在项目目录打开 PowerShell。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

<details>
<summary>运行测试和打包 EXE</summary>

测试会打开窗口，用模拟数据检查选人、冷却和自动接受，无需启动游戏客户端。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

使用 PyInstaller 打包，输出文件为 `dist/aram_picker.exe`。更换根目录的 `lol.ico` 后需要重新打包。

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --clean main.spec
```

</details>

---

本项目并非 Riot Games 官方工具。LCU 接口可能随客户端更新而变化。使用第三方工具有封号风险，请自行评估并遵守游戏服务协议。

[MIT License](LICENSE)
