# ARAM Picker

《英雄联盟》大乱斗换人助手。

大乱斗里刚换完英雄，队友又把你想玩的英雄放回了替补席。用 ARAM Picker 可以在换人冷却期间先选好英雄，冷却一过就会自动尝试交换，不用一直盯着倒计时。

## 下载

[下载 aram_picker.exe](https://github.com/lay-codes/aram-picker/releases/latest/download/aram_picker.exe) · [历史版本](https://github.com/lay-codes/aram-picker/releases)

支持 Windows 10 / 11。下载后直接运行，不需要安装 Python。程序通过本机的 League Client API（LCU）连接英雄联盟客户端，不需要填写账号密码。

## 使用方法

程序和游戏客户端哪个先开都行。进入大乱斗选人阶段后，助手窗口会自动置顶。左侧显示当前英雄和替补席，右上角是选人倒计时。选人结束后，窗口会取消置顶。

- **换人**　左键点替补席上的英雄头像或名字。
- **冷却中换人**　头像变暗时也可以点。选中的英雄会有黄色边框，窗口顶部会显示还要等多久。
- **改选或取消**　等待时点另一个英雄就会改选，再点一次已选的英雄就会取消。

等待期间，队友仍然可以换走这个英雄。被换走后，助手会自动取消等待。

右上角的「自动接受对局」默认关闭。想用的话，排队前打开就行。自动接受也会在其他模式下生效，切换模式时记得关掉。

右侧日志可以查看换人结果和失败原因，右键可以清空。

## 常见问题

### 一直显示「客户端未连接」

先确认英雄联盟客户端已经打开，能正常进入游戏大厅。如果客户端是以管理员身份启动的，助手可能也需要相同权限。重启客户端后，助手会自动重连。

### 点了头像，为什么提示「替补席已变化」？

队友刚好换了英雄，原来那个位置上的英雄已经变了。为了避免换错，这次点击会取消，等头像刷新后再点一次就行。

### 显示「交换验证超时」怎么办？

助手发出换人请求后，会等客户端更新当前英雄。如果一直没收到确认，先看一眼游戏里的英雄有没有变，再决定要不要点第二次。

### 头像不显示，或者名字变成了编号

头像从本机客户端读取，加载失败时会用名字的第一个字代替。英雄名优先从客户端读取，读不到再查本地缓存和 Riot 的 Data Dragon。暂时拿不到名字时会显示英雄编号，不影响点击换人。

如果是客户端更新后开始出问题，可以到 [Issues](https://github.com/lay-codes/aram-picker/issues) 里附上客户端版本和出错时的日志。请勿上传 `lockfile` 或认证令牌。

## 从源码运行

需要 Python 3.10 或更高版本。在项目目录下打开 PowerShell，执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

### 打包成 exe

```powershell
python -m pip install pyinstaller
pyinstaller --clean main.spec
```

打包后的文件在 `dist/main.exe`。程序图标用的是根目录下的 `lol.ico`，换图标后需要重新打包。

## 说明

本项目并非 Riot Games 官方工具。LCU 接口可能随客户端更新而变化。使用第三方工具有封号风险，请自行评估并遵守游戏服务协议。

[MIT License](LICENSE)
