# Yonderlight · 彼方 v2.20.6

<p><img src="src/app.ico" alt="Echo's Wallpaper icon" width="64" height="64"></p>

## Screenshots

The light parchment photo wall, browsing the combined feed from the built-in sources:

![Echo's Wallpaper — light parchment photo wall](docs/screenshots/main-window.png)

The dark vinyl gallery, with the featured wallpaper, rotation interval and filmstrip:

![Echo's Wallpaper — dark vinyl gallery](docs/screenshots/dark-gallery.png)


**English** | [中文](#中文)

Yonderlight · 彼方 (formerly Echo's Wallpaper) is a Windows desktop application for discovering, previewing, collecting, and automatically rotating wallpapers. It is built with Python, Tkinter, and Pillow, supports multiple monitors, and works with several wallpaper sources that do not require an API key.

## What's new in v2.20.6

Since v2.17.0 the app was renamed from Echo's Wallpaper to Yonderlight · 彼方. The 2.18–2.20 releases add system/Chinese/English interface switching, artwork captions, unified rounded controls, higher-resolution lightbox caching, and search, loading, and empty-result fixes shared by the light and dark themes. Existing install paths, settings, and favorites stay compatible.

## Features

- **Discover and preview:** Browse a combined feed, adjust source weights, search in Chinese or English, and open images in a preview viewer.
- **Library management:** Keep favorites and downloaded wallpapers together, organize them with tags, hide and restore images, save favorites offline, and import or export favorite metadata as JSON.
- **Automatic rotation:** Five modes — online random, favorites only, local only, favorites plus online, and time-based themes.
- **Multiple monitors:** Apply wallpapers per monitor through the Windows IDesktopWallpaper API and restore up to 20 saved wallpaper history groups.
- **Desktop integration:** System tray, single-instance handling, optional launch at login, and keyboard shortcuts.
- **Appearance:** A light parchment-style photo wall and a dark vinyl-style gallery, responsive layouts, and Chinese/English interface localization.
- **Network:** Automatic per-domain choice between a direct connection and the system HTTP proxy, or a direct-only mode.

## Wallpaper sources

| Source | API key | Content |
| --- | --- | --- |
| Pexels | Required | Photo search and curated images |
| Unsplash | Required | Photo search and random images |
| Bing | Not required | Daily wallpapers and a local archive |
| SkyPixel | Not required | Photography and selected images |
| Picsum | Not required | Photography collection and random discovery |
| Local folder | Not required | Your own images |

Enter your own Pexels or Unsplash API key in Settings; changes take effect without restarting. Sources without a key are omitted from the combined feed. Existing favorites from the retired Openverse and Wikimedia Commons sources remain usable, but those sources no longer provide new images.

API keys are stored in the local `settings.json` file. Do not share or commit that file.

## Architecture

The entry point assembles the Tkinter interface. Discovery, search, and rotation modules request images through a source registry, and the source adapters use a shared network layer. Manual changes and automatic rotation share one download-and-apply pipeline that calls the Windows wallpaper API.

~~~text
yonderlight/
├── src/
│   ├── wallpaper_picker_gui.py   # Entry point and window assembly
│   ├── wp_*_view.py              # Search, gallery, rotation, settings and pages
│   ├── wp_discovery.py           # Browsing and search
│   ├── wp_sources.py             # Source registry and combined feed
│   ├── wp_source_*.py            # Individual online wallpaper sources
│   ├── wp_rotation.py            # Rotation modes
│   ├── wp_scheduler.py           # Rotation scheduling
│   ├── wp_library.py             # Local library and offline copies
│   ├── wp_gallery.py             # Favorites, tags and hidden images
│   ├── wp_history.py             # Multi-monitor history and restoration
│   ├── wp_apply.py               # Download and apply pipeline
│   ├── wp_wall.py                # Windows multi-monitor wallpaper integration
│   ├── wp_desktop.py             # Single instance, startup and desktop integration
│   ├── wp_tray.py                # System tray
│   ├── wp_net.py                 # HTTP requests, rate limits and proxies
│   ├── wp_net_policy.py          # Per-domain direct/proxy policy
│   ├── wp_settings.py            # Settings and library persistence
│   ├── wp_const.py               # Version, brand and application paths
│   ├── wp_controls*.py           # Shared buttons, segmented controls and inputs
│   ├── wp_caption_*.py           # Artwork captions and caption sources
│   ├── wp_about_view.py          # About view
│   └── app.ico                   # Application icon
├── tests/                        # Standalone regression tests
├── tools/                        # Testing, packaging and installation
├── requirements.txt
├── run_tests.bat
├── 调试运行.bat                    # Run from source
├── 打包EXE.bat                    # Test, build and install executable
└── CHANGELOG.md                  # Release history (Chinese)
~~~

## Installation and running from source

Yonderlight · 彼方 targets Windows. It requires Python 3.13 or later with Tkinter and has been tested with Python 3.14.

~~~powershell
git clone https://github.com/rockchild2332/yonderlight.git
cd yonderlight
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python src\wallpaper_picker_gui.py
~~~

You can also double-click `调试运行.bat`. The batch files use the project's `.venv` when it exists, then fall back to `py -3.14` and `python`. Pillow is required; pystray enables the system tray, and PyInstaller is needed only for packaging.

When running from source, application data is stored in `src\data`; a packaged build stores it in `data` next to the executable. Set `WP_DATA_DIR` to use a different data directory. Finished wallpapers are saved by default to `%USERPROFILE%\Pictures\WallpaperPicker`, which you can change in Settings. Start with `--minimized` to hide the application in the tray at launch.

### Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `/` or `Ctrl+K` | Focus search |
| `Esc` | Close a dropdown or exit search |
| `G` | Open the library |
| `R` | Load another set of wallpapers |
| `←` / `→` | Move between images in the preview or vinyl gallery |
| `Ctrl+←` / `Ctrl+→` | Switch between top-level pages |

## Running tests

~~~powershell
python tools\verify_release.py
~~~

Alternatively, run `run_tests.bat`, which writes output to `test_log.txt`. Each test runs as a separate script with isolated application data. **Do not use pytest**: these are standalone test scripts. Some tests open Tkinter windows, so run the suite on a Windows desktop.

## Building the Windows executable

Run the tests and create a verified standalone build without replacing the application in the project root:

~~~powershell
python tools\verify_release.py --build
~~~

The output is a PyInstaller one-directory build under `src\dist\candidate_<timestamp>\`. Distribute the executable together with its `_internal` folder.

To run the tests, build, verify, and install the executable into the project root:

~~~powershell
python tools\build_and_install.py
~~~

Double-clicking `打包EXE.bat` does the same thing. The installer does not forcibly close or replace an application that is in use.

## Contributing

Issues and pull requests are welcome. Run the test suite before submitting changes, and make sure that no API keys, personal data, or generated files are included.

## License

The source code is released under the [MIT License](LICENSE). Wallpapers retrieved from third-party services remain subject to the licenses and terms of their respective providers and creators.

---

## 中文

**Yonderlight · 彼方**（原 Echo's Wallpaper）是一款 Windows 桌面壁纸应用，用于发现、预览、收藏和自动更换壁纸。项目使用 Python、Tkinter 和 Pillow 开发，支持多显示器；不配置 API Key 也可以使用多个免密钥图源。

### 界面截图

浅色羊皮纸照片墙，浏览内置图源合并的壁纸流：

![Echo's Wallpaper — 浅色羊皮纸照片墙](docs/screenshots/main-window.png)

暗色黑胶展厅，展示精选壁纸、轮换间隔与底部胶片条：

![Echo's Wallpaper — 暗色黑胶展厅](docs/screenshots/dark-gallery.png)

### v2.20.6 更新要点

自 v2.17.0 以来，应用由 Echo's Wallpaper 更名为 Yonderlight · 彼方。2.18 至 2.20 增加了跟随系统 / 简体中文 / English 的界面切换、作品导览短语、统一圆角控件、更高分辨率的灯箱缓存，以及浅色与暗色主题共用的搜索、加载和空结果修复。原有安装路径、配置和收藏保持兼容。

### 功能

- **发现与预览：** 浏览多个图源合并的壁纸流，调整各图源权重，使用中文或英文搜索，并打开大图预览。
- **图库管理：** 统一管理收藏和已下载壁纸，支持标签分类、隐藏与恢复、收藏离线保存，以及收藏元数据的 JSON 导入和导出。
- **自动轮换：** 支持在线随机、仅收藏、仅本地、收藏加在线、时段主题五种模式。
- **多显示器：** 通过 Windows IDesktopWallpaper API 为不同显示器设置壁纸，并可恢复最近最多 20 组壁纸历史。
- **桌面集成：** 系统托盘、单实例运行、可选开机自启和键盘快捷键。
- **外观：** 提供浅色羊皮纸照片墙和暗色黑胶展厅两种主题，采用响应式布局，界面支持中文和英文。
- **网络：** 可按域名自动选择直连或系统 HTTP 代理，也可设为仅直连。

### 图源

| 图源 | 是否需要 API Key | 内容 |
| --- | --- | --- |
| Pexels | 需要 | 图片搜索与精选图片 |
| Unsplash | 需要 | 图片搜索与随机图片 |
| Bing | 不需要 | 每日壁纸与本地归档 |
| SkyPixel | 不需要 | 摄影图片与精选图片 |
| Picsum | 不需要 | 摄影图片与随机发现 |
| 本地文件夹 | 不需要 | 自己的图片 |

在设置页填写自己的 Pexels 或 Unsplash API Key，无需重启即可生效。未配置密钥的图源不会加入合并壁纸流。已下线的 Openverse 和 Wikimedia Commons 图源仍可继续使用旧收藏，但不再提供新图片。

API Key 保存在本地 `settings.json` 中，请勿分享或提交此文件。

### 架构

`src/wallpaper_picker_gui.py` 负责装配界面。发现、搜索和轮换模块通过图源注册表调用各图源适配器，网络层统一处理请求、限流和代理。手动设置壁纸与自动轮换共用下载及应用流程，最终由 `wp_wall.py` 调用 Windows 多显示器壁纸接口。设置、收藏和缓存均保存在本地。详细目录见 [Architecture](#architecture)。

### 安装与从源码运行

本项目面向 Windows，需要带 Tkinter 的 Python 3.13 或更高版本，已在 Python 3.14 上测试。

~~~powershell
git clone https://github.com/rockchild2332/yonderlight.git
cd yonderlight
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python src\wallpaper_picker_gui.py
~~~

也可以双击 `调试运行.bat`。批处理脚本优先使用项目内的 `.venv`，否则依次尝试 `py -3.14` 和 `python`。

从源码运行时，应用数据保存在 `src\data`；打包后保存在可执行文件旁的 `data`。可通过环境变量 `WP_DATA_DIR` 指定其他数据目录。成品壁纸默认保存到 `%USERPROFILE%\Pictures\WallpaperPicker`，可在设置中更改。使用 `--minimized` 可在启动后隐藏到系统托盘。快捷键见 [Keyboard shortcuts](#keyboard-shortcuts)。

### 运行测试

~~~powershell
python tools\verify_release.py
~~~

也可以运行 `run_tests.bat`，输出会写入 `test_log.txt`。每个测试都是独立脚本，并使用隔离的应用数据。**请勿使用 pytest**，这些测试需要作为独立脚本运行。部分测试会打开 Tkinter 窗口，请在 Windows 桌面环境中运行。

### 打包 Windows 程序

~~~powershell
# 测试并生成独立候选包，不替换项目根目录中的程序
python tools\verify_release.py --build

# 测试、打包、校验并安装到项目根目录
python tools\build_and_install.py
~~~

独立候选包位于 `src\dist\candidate_<时间戳>\`。分发时请将可执行文件与同级的 `_internal` 文件夹放在一起。双击 `打包EXE.bat` 与第二条命令效果相同。如果正在使用的程序被占用，安装程序不会强行关闭或替换它。

### 许可证

源代码采用 [MIT 许可证](LICENSE)。从第三方图源获取的壁纸仍受相应平台及创作者的许可条款约束。
