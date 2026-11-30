# OpenList Deck

给掌机（SteamOS / Armada OS 一类）用的 **OpenList 外壳**：把 OpenList 的文件浏览包进一个原生窗口，
全程手柄操作，下载、装游戏、装 Decky 插件都能在沙发上完成。

![库图标](assets/openlist-icon.png)

![界面](docs/ol_grid.png)

![阅读器](docs/ol_reader.png)

## 它解决什么

OpenList 的网页版是桌面布局：1920 宽的掌机屏幕上只有中间一条窄栏，字号按鼠标设计，手柄更难用。
这个外壳不套网页，而是自绘了一套界面，用 OpenList 当后端：

```
GTK4 窗口
  └─ WebKit ─→ http://127.0.0.1:5250/   ← 自绘界面（ui/）
        ↑
   本地桥接服务（app.py 内置）
        ├─ /api/list     代持 token 调 OpenList 的 /api/fs/list
        ├─ /api/dl       取 fs/get 的 raw_url 再流式转发
        ├─ /api/install  下载 / 解压 / 写 Steam 快捷方式 / 装 Decky 插件
        ├─ /api/settings 界面设置持久化
        ├─ /api/init/*   首次使用的管理员设置
        └─ /api/qr/baidu 百度网盘扫码登录
```

## 功能

- **手柄优先**：方向键走格子、A 打开、B 返回、L1/R1 翻页、SELECT 屏幕键盘、Y 设置、X 多选。
- **网格图标**（可调小/标准/大三档），文件夹与文件用不同底色，切换目录有滚动跟随。
- **下载**：文件直下到 `~/Downloads`，走 WebKit 下载器。
- **装游戏**：`.zip` 一键装到 `~/.local/share/levelup-apps/<名字>`，自动找可执行文件，
  然后写入 Steam 的 `shortcuts.vdf`（**写入前做逐字节自检 + 自动备份**，坏了能立刻回滚）。
- **分卷包**：多选 `.z01/.z02/…/.zip`，按自然序拼回整包再用 7z 解压；解压后单层目录自动上提。
- **装插件**：`.zip` 解到 Decky 的 `~/homebrew/plugins`，装完重载 `plugin_loader`；
  没有写权限时落到 `~/Downloads` 并打印一条 `sudo cp` 命令。
- **网盘登录**：夸克用内嵌浏览器登录（手机号+验证码），自动抓 cookie、写入、验证、跳回；
  百度支持开放平台 OAuth 授权（client_id/secret → 授权码 → refresh_token）。
- **纯按键**：方向键长按连发（0.36s 后每 0.11s），L1/R1 翻页，全程不需要鼠标。
- **阅读**：txt / md / csv / 日志 / docx / pdf / 图片都能直接在窗口里看
  （pdf 用 poppler 转图，docx 直接解析 `word/document.xml`，不依赖 Office）。
- **压缩包内浏览**：`.zip` 选中「浏览压缩包」即可像目录一样进去，按 A 打开包内文件。
- **扫码登录**：百度网盘扫码链路是完整实现的（取码 → 轮询 → 拿 BDUSS → 写回存储 → 重载）。
- **首次设置**：没有管理员时弹自绘的注册页，用屏幕键盘设账号密码（OpenList 的双层 SHA256 算法）。

## 需要先装 OpenList

从 [OpenListTeam/OpenList](https://github.com/OpenListTeam/OpenList) 下载 `openlist-linux-arm64.tar.gz`：

```bash
mkdir -p ~/.local/opt/openlist
tar xzf openlist-linux-arm64.tar.gz -C ~/.local/opt/openlist
```

数据目录默认 `~/.local/share/openlist`。命令行注意：**全局参数要写在子命令前面**

```bash
~/.local/opt/openlist/openlist --data ~/.local/share/openlist server
```

## 安装这个外壳

```bash
git clone https://github.com/wann1216/openlist-deck.git
cd openlist-deck
mkdir -p ~/.local/opt/openlist-app/ui
cp app.py ~/.local/opt/openlist-app/
cp ui/* ~/.local/opt/openlist-app/ui/
install -Dm755 scripts/openlist-app ~/.local/bin/openlist-app
```

桌面入口（可选）：

```ini
[Desktop Entry]
Type=Application
Name=OpenList
Exec=/var/home/你的用户名/.local/bin/openlist-app
Icon=~/.local/share/icons/openlist-quark.png
Terminal=false
```

## 键位

| 键 | 作用 |
|---|---|
| ◀ ▶ ▲ ▼ | 移动焦点（网格） |
| A | 打开文件夹 / 下载文件 / 确认 |
| B | 返回上级 / 清空多选 / 关闭浮层 |
| L1 / R1 | 上下翻一行 |
| X | 多选（用于分卷包） |
| Y | 设置页 |
| SELECT | 屏幕键盘 |
| START | 刷新当前目录 |

## 设置项

图标大小（184/232/288）、排序方式（名称/时间/大小）、隐藏文件开关、下载目录、账号与版本。
存在 `~/.local/share/openlist-app/settings.json`，重启保留。

## 目录结构

```
app.py              外壳主体（GTK4 + WebKitGTK + 桥接服务 + 手柄读取）
ui/                 自绘界面（纯静态，无构建步骤）
scripts/openlist-app 启动器：清掉 Steam 注入的 LD_LIBRARY_PATH 后启动
tools/make-art.py   生成 Steam 封面素材（咪咕式版式）
assets/             已生成的图标与封面
docs/               截图
```

## 已知限制

- 桥接服务的端口写死 `5250`，OpenList 写死 `5244`。
- Decky 插件目录 `~/homebrew/plugins` 属 root，普通用户装不进去；外壳会退化成"解压 + 给命令"。
- 夸克网盘没有公开可用的扫码接口，目前需要手动填 cookie；百度扫码已实现。
- 界面文案为中文，字体依赖系统自带 `system-ui` / 苹方 / 雅黑。

## 许可

MIT
