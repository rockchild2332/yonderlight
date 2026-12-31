# Yonderlight · 彼方 v2.20.7

<div align="center">

**DESIGNED BY ECHO**

*A little window to somewhere else.*

> What light through yonder window breaks?  
> — William Shakespeare, *Romeo and Juliet*, Act II, Scene II

**Windows · Public edition 2.20.7 · MIT**

[**Download / 下载**](https://github.com/rockchild2332/yonderlight/releases) · [Features](#features) · [简体中文](#简体中文) · [License](#license)

</div>

Yonderlight is a quiet desktop wallpaper gallery for Windows. It turns the daily choice of a wallpaper into a small moment of discovery. Browse landscapes, build a personal collection, or let your desktop change with the passing hours.

> Perhaps the most moving thing about Yonderlight isn’t finding a random landscape, but being reminded, each time you look at your screen, that **this very moment is unfolding.**

Two visual identities. One consistent experience.

## A gallery in two moods

### Vinyl · 黑胶展厅

A dark, cinematic single-image exhibition with a filmstrip, restrained brass accents, and a caption beneath the artwork.

![Vinyl exhibition — Yonderlight 2.20.6, English](docs/screenshots/vinyl.png)

### Parchment · 羊皮纸画廊

A warm, light photographic grid that keeps the focus on the images.

![Parchment gallery — Yonderlight 2.20.6, Simplified Chinese](docs/screenshots/parchment.png)

*Actual Windows screenshots of public edition 2.20.6; appearance is retained in 2.20.7. [Artwork credits / 图片来源](docs/screenshots/CREDITS.md).*

<a id="features"></a>

## Features

| | |
| --- | --- |
| **Discover** | Search Wikimedia Commons or browse local photographs; explore curated landscapes and themed collections. |
| **Collect** | Save favorites, organize with tags, and revisit your wallpaper archive. |
| **Make it yours** | Preview images, apply wallpapers, and set automatic rotation intervals. |
| **Two visual themes** | Vinyl and Parchment share search, favorites, previews, rotation, and settings. |
| **Bilingual** | Simplified Chinese and English, with a system-language option. |
| **Local-first** | Local imagery and collections stay on your device; no account or API key required. |

## Download & first launch

1. Open [GitHub Releases](https://github.com/rockchild2332/yonderlight/releases) and select the **v2.20.7** release when published.
2. Download `Yonderlight-v2.20.7-Public-Windows-x64.zip`.
3. Extract the archive; open its single Yonderlight-v2.20.7 folder, keeping `_internal` beside `Yonderlight.exe`.
4. Launch `Yonderlight.exe`. Choose a wallpaper directory in System settings, then explore, preview or apply an image.

The portable package is intended for Windows 10/11 x64. Python is not required to run the packaged app. Online discovery requires an internet connection; local browsing works offline. No installer is required.

## Keyboard shortcuts
| Key | Action |
| --- | --- |
| `/` or `Ctrl+K` | Focus search |
| `Esc` | Close a dropdown or exit search / preview |
| `G` | Open the archive |
| `R` | Load another set of wallpapers |
| `←` / `→` | Navigate images in the preview or vinyl exhibition |
| `Ctrl+←` / `Ctrl+→` | Switch between top-level pages |

## Run from source

Windows with Python 3.14 and Tk:

```powershell
py -3.14 -m pip install -r requirements.txt
py -3.14 src/wallpaper_picker_gui.py
```

To run release checks and build a standalone candidate:

```powershell
py -3.14 tools/verify_release.py --build
```

The verifier uses isolated temporary profiles and does not automatically overwrite an existing installation. See [release QA](PUBLIC_QA.md), [architecture](ARCHITECTURE.md), and [changelog](CHANGELOG.md).

## Images, privacy & open source

The public edition supports local images and Wikimedia Commons artwork accepted only after explicit CC0 / public-domain metadata checks. The app links to the source page, author and license. Other online providers from the original personal edition are not enabled here. Wikimedia's live search can be temporarily unavailable; the app does not bypass its limits.

Local images, preferences and collections remain on the device. Online searches send the query and request metadata to official Wikimedia services; no account, application key, cloud sync or analytics. The public edition uses separate storage and does not automatically migrate a personal installation.

[Privacy policy](PRIVACY.md) · [Wikimedia reuse guidance](https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia) · [API access policy](https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy)

## Contributing

Issues and pull requests are welcome. Run the standalone release verifier on Windows before submitting changes. Keep private metadata, settings, caches, generated binaries and credentials out of commits.

## Roadmap

- **Windows:** focus on reliability, display scaling, and the details of everyday use.
- **macOS:** planned future native-quality port.
- **Linux:** possible future port.

macOS and Linux are not supported by this Windows release. Feedback and reproducible bug reports are welcome in [Issues](https://github.com/rockchild2332/yonderlight/issues).

---

<a id="简体中文"></a>

## 简体中文

**彼方**是一款面向 Windows 的轻量壁纸管理软件。每天打开一扇小小的窗，看一看远处的风景。

> 彼方最动人的地方，也许并不是随机换到一张风景，而是让人每次望向屏幕，都能意识到：**此刻正在发生。**

黑胶展厅以沉静的暗色和单幅作品为中心，羊皮纸画廊则用温暖明亮的照片墙浏览图片。两种外观保留各自的气质，搜索、预览、收藏、标签、轮换和设置使用一致的功能与交互。

### 下载与使用

1. 打开 [Releases](https://github.com/rockchild2332/yonderlight/releases)，在 v2.20.7 发布后选择对应版本。
2. 下载 `Yonderlight-v2.20.7-Public-Windows-x64.zip`。
3. 完整解压，打开 Yonderlight-v2.20.7 文件夹，保留 EXE 旁的 `_internal` 文件夹，运行 `Yonderlight.exe`。
4. 在「系统」中选择壁纸保存目录，即可浏览、预览、收藏及设置自动轮换。

适用于 Windows 10/11 x64，免安装，无需额外安装 Python。本地图像可离线浏览；在线搜索和图片下载需网络连接。

- **公开图源**：Wikimedia Commons 中通过 CC0 / 公有领域元数据校验的作品，以及本地图库。可查看原作者、来源和许可证。图片权利与程序的 MIT 许可证相互独立。
- **隐私优先**：不内置账号或 API Key，不同步个人馆藏。在线关键词只发送到声明的 Wikimedia 服务，公共版与个人版数据独立。[隐私说明](PRIVACY.md)
- **开发与验证**：上方提供源码运行、测试和构建命令；查看 [验收范围](PUBLIC_QA.md)、[更新日志](CHANGELOG.md)。
- **未来计划**：优先打磨 Windows 版，在稳定基础上探索 macOS 原生体验及 Linux 移植，不把尚未实现的平台写成已支持。

有建议或遇到问题，欢迎在 [Issues](https://github.com/rockchild2332/yonderlight/issues) 反馈。注明 Windows 版本、显示缩放比例、软件版本与复现步骤即可；请勿上传个人文件、日志中的路径或其他隐私信息。

<a id="license"></a>

## License

Project code: [MIT](LICENSE), Copyright © 2026 Echo (rockchild2332). Dependencies and artwork retain their respective licenses. See [third-party notices](THIRD_PARTY_NOTICES.md) and [screenshot artwork credits](docs/screenshots/CREDITS.md). CC0 metadata does not establish all possible non-copyright rights; consult the individual source page and applicable restrictions.

<div align="center">

**YONDERLIGHT · 彼方**  
DESIGNED BY ECHO

</div>
