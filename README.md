# OpenList Deck

给掌机（SteamOS / Armada OS 一类）用的 **OpenList 外壳**：把 OpenList 的文件浏览包进一个原生窗口，
全程手柄操作，下载、装游戏、装 Decky 插件都能在沙发上完成。

![库图标](assets/openlist-icon.png)

![界面](docs/ol_grid.png)

![阅读器](docs/ol_reader.png)

---

## v1.1.2-kylin（2026-12-10）：修百度网盘下载 403

- **根因**：`/百度网盘` 存储的 `web_proxy=false`，OpenList 的 `/d` 只会 302 跳到百度 CDN；CDN 需要浏览器 cookie，命令行/内嵌下载必然 403。之前的「百度里找不到这个文件」是后面的 cookie 兜底在目录里按文件名找，找不到就报这个。
- **修法**：① 存储开 `web_proxy=true`（由 OpenList 服务端转流，带驱动自己的鉴权）；② `_open_raw` 改用 OpenList 4.x 的 `/d<path>?sign=<sign>` 下载入口，不再依赖 `raw_url`；`raw_url` 与 cookie 直连降级为兜底。
- 实测：同一 752MB 文件稳定 20MB/s 下载完成。
- 注意：装完需重启一次应用，`app.py` 才会生效。

## v1.1.1-kylin（2026-12-10）：下载进度 + 打开文件夹

- **下载进度**：原来点下载是交给 WebKit 的 `<a download>`，应用内看不到。改成后端任务式：
  `/api/dl/start`（线程落盘 `~/Downloads`，先写 `.part` 再改名）、`/api/dl/progress`（done/total/speed/state）、
  `/api/dl/cancel`。右下角浮层显示进度条、百分比、速度，完成后按钮变成「打开文件夹」，失败显示原因。
- **下载目录可点**：设置里 `~/Downloads` 从纯文本改成可点，调用 `/api/reveal` →
  xdg-open（回退 peony/caja/nautilus/dolphin/gio/dbus FileManager1）。麒麟实测拉起 Peony 到下载目录。
- 修：新增块里的尺寸格式化函数改名 `dlSizeTxt`，避开文件里已有的 `dlFmt`。

## 麒麟桌面版（aarch64 / Linux 桌面）

与掌机版共用同一份 `app.py` / `ui/`，只额外提供桌面窗口层：

```bash
install -Dm755 scripts/openlist-shell   /usr/lib/openlist-deck/openlist-shell
install -Dm755 scripts/openlist-desktop /usr/bin/openlist-deck
install -Dm644 assets/openlist-icon-rounded.png /usr/share/icons/hicolor/256x256/apps/openlist-deck.png
```

`.desktop` 需要两行（**没有 `StartupWMClass` 时 UKUI/UK 任务栏匹配不到窗口，只会画一个齿轮占位**）：

```ini
Exec=/usr/bin/openlist-deck
Icon=openlist-deck
StartupWMClass=app.py
```

### 为什么需要 `openlist-shell`

`app.py` 用的是 `Gtk.Application` —— 天生**单实例**。一旦某次启动卡死（典型诱因：数据目录
`~/.local/share/openlist` 权限坏掉，openlist 后端读不到 `config.json`，前端等 45 秒超时），
后面每次启动都只是"激活"那个僵尸实例，新进程立刻退出：

```
[ui] cookie 持久化: ...
[boot] openlist 已就绪
[auth] 登录成功              ← 日志永远停在这里
（没有 [ui] 界面已加载，窗口一片白）
```

`scripts/openlist-shell` 只替换窗口层（`import app as ol` 复用后端），并且把启动顺序固定成：

```
serve_ui() → 等 5250 端口可连 → ensure_server() 取 token → 开窗 → load
```

顺带两个坑：
- **加载要等桥接端口**：`serve_ui` 跑在子线程，端口要几十毫秒才 listen，直接 load 会 connection refused，WebKit 只留白页且不重试；
- **持久化 cookie**：`WebContext().get_cookie_manager().set_persistent_storage(...)`，否则每次重启都要重新登录。

### 已知数据问题

权限事故后 openlist 会重建数据库（`x_users` 只剩 `guest`、`x_storages` 为空）。管理员可以走
UI 的「首次使用」创建，也可以直接打桥接接口：

```bash
curl "http://127.0.0.1:5250/api/init/create?u=<用户名>&p=<密码>"
```

存储（云盘挂载）只能在界面里重新添加。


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

### 外壳要记得接的两处钩子

`app.py` 里有两处依赖 `App` 实例的状态，换成独立窗口层后必须补上，否则"点网盘没反应"：

| 位置 | 作用 | 不接的后果 |
| --- | --- | --- |
| `APP["v"].window` | `open_web_login()` 拿主窗口做 transient parent | 直接 `return False`，前端已弹出"已打开登录窗口"的提示，但窗口不会出现 |
| `GLib.timeout_add(500, App._poll_login)` | 消费 `PENDING_LOGIN` 标记 | 桥接服务收到"打开登录窗口"只是塞标记，没人取走，同样不开窗 |

### 手工创建网盘挂载（必须带默认字段）

壳只会**更新**已有挂载的 cookie，不会创建挂载。用管理接口建存储时，
`addition` 不能只给 `cookie`——缺字段会让驱动拼出非法请求参数，列目录报
`failed to list objs: query fail [61004]`（同一个 cookie 用 curl 直连夸克 API 却是正常的，
很容易误判成 cookie 或 UA 问题）。

正确的最小 `addition`（夸克）：

```json
{
  "cookie": "<粘贴完整 cookie>",
  "root_folder_id": "0",
  "order_by": "none",
  "order_direction": "asc",
  "use_transcoding_address": false,
  "only_list_video_file": false,
  "AdditionVersion": 2
}
```

```bash
TOK=$(curl -s -X POST http://127.0.0.1:5244/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"<admin>","password":"<pwd>"}' | jq -r .data.token)
curl -s -X POST http://127.0.0.1:5244/api/admin/storage/create \
  -H "Authorization: $TOK" -H 'Content-Type: application/json' \
  -d '{"mount_path":"/夸克网盘","driver":"Quark","order":0,"cache_expiration":30,
       "status":"work","addition":"<上面的 JSON 字符串>"}'
```

关键就是 `root_folder_id` 要给 `"0"`、`order_by` 给 `"none"`（驱动会对空串拼出 `_sort=file_type:asc,:`）。

### 启动 / 加载优化（2026-12-08）

冷启动实测（本机 aarch64）：

| 阶段 | 优化前 | 优化后 |
| --- | --- | --- |
| 窗口可见 | 1.55s | **0.15s**（先显示本地启动页） |
| 界面可用 | 2.59s | **1.0~1.7s** |
| 再次启动（后端常驻） | 2.59s | **0.6s** |
| 首次点进网盘 | 340~445ms | **~22ms**（预热后） |

做了四件事：

1. **后端与 GTK 并行启动**：原来 `ensure_server()` 跑完才建窗口，现在后端先起线程，GTK 同时初始化；
2. **启动页**：窗口一建好就 `load_html()` 一张本地页（不联网，0.15s 可见），后端就绪后再 `load_uri()` 切真界面。
   顺带把 WebKit 的 web/network 进程预热了，切换只花 0.2s（原来首帧要 1.0s）；
3. **后端常驻**：退出不再 `pkill openlist`（`OPENLIST_KEEP_BACKEND=0` 可恢复），下次启动省掉二进制冷启动；
4. **预取首屏**：后端就绪后后台把根目录下每个挂载列一遍，用户点进去时命中 openlist 缓存。

> `load-changed` 的 FINISHED 对启动页也会触发，日志里按 URI 区分（只认 `http://127.0.0.1:`）。

### 安装（deb）

```bash
sudo dpkg -i openlist-deck-v1.1.2-kylin.deb
# 依赖缺失时：
sudo apt -f install
```

装完菜单里就有 OpenList（圆角云朵图标）。卸载：

```bash
sudo dpkg -r openlist-deck
```

包内容：`/usr/bin/openlist-deck`（启动器）、`/usr/lib/openlist-deck/{app.py,openlist-shell,ui/}`、
桌面项、6 个尺寸图标。`postinst` 会刷新图标缓存和桌面数据库。

