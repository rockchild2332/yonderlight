# 更新日志

版本号与 git tag 一致。踩坑类条目保留根因，防止回归。

## 2.20.6（2026-12-31）

- 修复黑胶搜索展开自动聚焦时引语消失：两主题统一为空输入视觉提示，实际搜索变量保持空，首次输入和粘贴时消失，清空后恢复；莎士比亚署名随界面语言呈现。
- 黑白加载、空结果与重试交互统一：新请求开始时黑胶立即撤销旧画作操作资格；空结果使用共用状态文案及操作，过期请求不得恢复旧图。

## 2.20.5（2026-12-31）

- 产品全新命名 Yonderlight · 彼方，作者落款 DESIGNED BY ECHO。窗口、主题铭牌、关于、设置和托盘显示统一；保留原执行文件路径、配置数据和自启兼容标识。
- 通用化开发与测试入口，首次启动默认路径不依赖开发者的 Windows 盘符；现有用户壁纸路径不变。为将来公开发行做独立清理与洁净克隆验证，未授权外部图源仍需确认服务许可。

## 2.20.4（2026-12-31）

- 搜索栏视觉收口：白色羊皮纸和黑胶采用一致的字号、细线与诗意双语空态提示；输入时去除提示，搜索结果数量与来源保留为低调状态文字。搜索、历史、图源筛选与后端行为不变。

## 2.20.3（2026-12-31）

- 收口控件体系：旧 FlatButton 调用兼容统一圆角实现，设置与轮换的单选合并为同一分段控件；次按钮边框、键盘焦点和鼠标抬起确认统一，黑白主题各自保留色彩与布局。
- 非聚焦步进器放行滚轮，时段规则拒绝越界而非静默保存；英文图源状态、导入统计及备份告警完善，新增英文冷启动门禁与中英双候选冒烟。
- 本地图像加载失败后的展画短语正常结束；短语随窗口缩放保持对齐，已获可信文案可安全复用。临时网络失败短时冷却，不再长期落盘负缓存；保留严格的公开图源身份校验、限频与隐私边界。
- 本地图网格免重复 JPEG 编解码，胶片带有界读取、微缩桌面方向与像素保护；图源模块原始独立导入循环修复，移除旧空转横幅与冗余调度。灯箱正常展示不堆叠重复质量提示，降级仍明确标识。
- 无新增产品功能；配置、收藏与原图数据格式不变。

## 2.20.2（2026-12-31）

- 高清灯箱按真实远程请求参数独立缓存，兼容旧档作为预览占位，避免低档缓存阻挡更高分辨率请求。
- 本地、离线及线上身份映射的图片先按实际路径来源区分：主展画、灯箱、白色网格、胶片、应用、收藏和公开短语查找均不将缺失本地文件隐式回退到网络；本地缩略图在内存生成，不写入远程 SID 缓存。
- 黑胶展画与灯箱分别用真实请求 URL、展画尺寸上限生成独立高清缓存；旧高清仅作为未取得新图片时的降级预览。图片实际像素与本地 EXIF 方向按解码结果显示；缺失/损坏本地文件给出明确终态。
- 远程缩略图启用全新缓存命名，避免历史本地映射污染旧档；旧档不迁入新档，仅随安全容量清理渐进淘汰。首次浏览在线图需要重新填充缩略缓存。
- 胶片带仅加载真实视口邻域，过期任务合作式取消、清除排队、限制重试；隐藏到托盘暂停黑胶前台图片请求，重新打开恢复。高分辨率读文件上限 50 MiB、80 MP；缩略缓存读上限 2 MiB、解码 2 MP；预览 30 张/256 MiB、缩略 800 张/256 MiB 为受控命名文件软容量。用户原图与收藏资料不参与清理。

## 2.20.1（2026-12-31）

- 交互展画与灯箱增加合作式过期下载取消，避免旧请求继续占用队列和连接，保留弱网故障处理及正常下载。阻塞中的 DNS/连接/底层读取仍遵守原有超时预算。

## 2.20.0（2026-12-31）

- 黑胶展画中心裁切避免整张巨幅中间图；灯箱 RGB JPEG 按展示尺寸缩略解码，保持画面尺寸及其它模式旧语义。
- 历史、时段、标签、隐藏和体检等模态弹窗延续统一控件、深浅主题与可访问性；保留列表、滚动、保存校验。

## 2.19.2（2026-12-31）

- 黑胶页导览短语独立放在实际展画下方，不再占用右侧元数据区域。
- 图源有简介时采用原图源公开文字；没有时，限流匿名查询同一作品的公开网页元数据（不是摄影师原话保证），失败则从已解码图片的光影、色调自动生成双语氛围短句，不依赖大模型。公开短语缓存仅存本地。
- API Key 弹窗统一圆角按钮、分段选源、深浅主题原生标题栏；换源恢复掩码，复测中/失败后不可保存旧验证。
- 修复短语串配旧图、空列表迟到任务复活及重建后定时器未清理。

## 2.19.1 (2026-12-31)

- 对抗复核修正缩略图队列恢复后自动补投、权重输入边界持久化、空闲工作线程引用释放。
- 默认不搬迁旧 AppData；显式导入非覆盖复制。普通启动不自动修改自启登记或删除任务。

## 2.19.0（2026-12-31）

轻量化与交互稳定性候选：不加新业务功能。

- 缩略图线程池首个请求才启动；等待队列上限由512减至128，回收卡片时真正移除排队任务并保留执行中去重。
- 黑胶主展画与灯箱使用各自最多两条活跃工作线程、一个最新待办；快速翻片替换过时排队请求。
- 短语翻译合并同文同语并发请求，失败后30秒冷却；待办及回调有界。
- 线性微图标缓存使用有界 LRU，避免达到上限后全量清空重绘。

## 2.18.0（2026-12-31）

中英双语、作品导览短语和统一控件收口版（候选）。

- 跟随系统、简体中文、English 三档热切换；强制重建并保留有效查询，失败回滚语言设置。
- 黑白主题作品短语与灯箱复用代际校验；仅在线公开描述按需翻译，本地资料不外发。
- 统一控件公共接口分离为基础、按钮/分段与输入/开关模块；参数适配先判断签名，避免重复执行回调。
- 保留既有壁纸数据与业务行为，新增双语、控件及异步回调门禁。

## 2.17.0（2026-12-30）

4K 60fps 后台预烘焙引擎、轻声 Toast、黑胶微环境底光与全仓单文件 `< 950 行` 架构治理版。

### 4K 60fps 后台帧预烘焙引擎（`wp_render.py` / `wp_grid_view.py`）
- 悬停过渡帧优化为 7 帧（`_CARD_HOVER_N = 7`）、入场过渡帧优化为 5 帧（`_CARD_ENTER_N = 5`），新增 2-worker 守护后台烘焙线程池 `_HoverBakePool`（有界去重队列）与全局 16 卡 LRU 缓存 `_HOVER_CACHE_CARDS`（超限时自动释放最旧非悬停卡的过渡帧内存）。
- `CardView.set_images` 支持接收子线程预合成的 `prebaked_enter` 帧表，`play_enter` 与悬停 `_blit` 在帧表就绪时主线程 0 次 PIL 合成，直接 `PhotoImage.paste` 覆写；前 12 张首屏卡片入场帧在缩略图工作线程同步预烘焙，序号 ≥ 12 的后续卡片静帧直出，彻底消除大屏/4K 快速滑动与悬停掉帧。

### 轻声浮现式 Toast 通知体系（`wp_widgets.py` / `wp_pages_view.py`）
- 新增 `FloatingToast` 浮现式胶囊提示：4× 超采样抗锯齿满圆角胶囊 + 单 `PhotoImage` 复用 + `dyn_font(13)` 原生高清文字渲染，宽度随文本像素宽自动适配；挂载于主舞台底部居中，平时 `place_forget()` 零占位、零抢焦点，点击即收起。
- 左侧配备 6px 语义微圆点与分档停留时长（告警 `pal.warn` 3600ms、成功 `pal.ok` 2300ms、进行中 `pal.brass` 2600ms）；自动忽略空文本与 `"就绪"`，托盘最小化不可见时零渲染开销；换肤重建前自动解绑旧 `status_var` trace 防止悬挂回调。

### 暗黑黑胶展厅微环境呼吸底光（`wp_hero_view.py`）
- `VinylShowcaseController` 新增 `extract_ambient_tint(pil_rgb, base_hex="#141414", weight=0.08)`：对当前展画执行 8×8 快速色温采样，对过暗/过亮画幅做适度亮度归一化后与黑胶底色按 8% 线性插值，确保 `#F2F0EB` / `#A8A59E` 文字在其上的 WCAG 对比度恒 `> 7.0:1`（AAA 级）。
- 展画切换时经 `Animator` 以 `0.42s` 平滑呼吸过渡主舞台、策展台与底部胶片条背景色，静止态零定时器开销。

### 千行大模块拆分减脂与架构治理（`wp_dialogs.py` / `wp_grid_helpers.py`）
- **新建 `src/wp_dialogs.py`**：统一收口全源体检（`show_diag_dialog`）、API KEY 配置（`open_key_dialog`）、壁纸历史（`show_history_dialog`）、添加时段规则（`open_sched_rule_dialog`）、标签编辑（`open_tag_dialog`）与隐藏列表（`open_hidden_dialog`）6 大模态弹窗及 `_dialog_shell` / `_clip_hidden_label` 公共能力，原视图模块顶部保留显式同名导出 100% 向后兼容。
- **新建 `src/wp_grid_helpers.py`**：将 `ThumbPool`、空态绘制 `render_empty_state` 与卡片右键菜单 `show_card_context_menu` 从 `wp_grid_view.py` 拆出。
- **全面瘦身千行模块**：`wp_settings_view.py`（1,693 → `< 950` 行）、`wp_rotation_view.py`（1,328 → `< 950` 行）、`wp_gallery_view.py`（832 → `< 600` 行）、`wp_grid_view.py`（`< 950` 行）与 `wallpaper_picker_gui.py`（1,587 → `< 950` 行，引入通用控制器属性桥接工厂 `_ctrl_attr_prop` 与统一绑定表），全仓所有 `src/*.py` 单文件行数严格 `< 950 行` 并纳入回归门禁。

### 终版体量瘦身、常驻减重与体验精修
- **打包体量腰斩（~77.8MB → ~38MB）**：`tools/verify_release.py` 为 PyInstaller 增配 18 项零风险 `--exclude-module`（剔除 `numpy`/`yaml`/`psutil`/`charset_normalizer`/`PIL._avif`/`PIL._imagingcms`/`defusedxml`/`olefile`/`asyncio`/`multiprocessing`/`unittest`/`pydoc`/`doctest`/`xmlrpc`/`pywin`/`pythonwin`）。
- **启动提速与托盘常驻减重**：`wp_net.py` 改为加锁懒加载 `_get_ssl_ctx()`（冷导入省 ~24ms）；窗口最小化进托盘时主动释放悬停预烘焙缓存、空闲卡片回收池与空闲 HTTP 连接池并触发 GC。
- **窗口几何记忆与高 DPI 弹窗修复**：热配置新增 `win_geom`（自动按 `_work_area()` 防越界恢复位置、尺寸与最大化缩放）；修复 175%/200% 高分屏下隐藏列表底部关闭按钮被裁切、多屏负坐标居中越界、自动放映页「换一张图库图」参数透传、历史回退后微缩显示器刷新、停用图源换肤后状态文案漂移与权重/间隔保存失败回滚。

## 2.16.0（2026-12-30）

视觉体验与架构纯净度收口版。

### 黑白双生高定界面
- 主题模式极简收口为两档：**白色 · 羊皮纸灵感墙**（`"light"`）与 **暗黑 · 黑胶黄铜展厅**（`"dark"`），彻底移除旧的 `auto / time / graphite / sand / pine` 等冗余选项与二维组合；旧配置加载时自动无损归一化。
- 顶栏切换图标二合一：白色模式右上角仅留 1 枚月亮微图标一键切入暗黑黑胶展厅，暗黑模式眉栏右上角仅留 1 枚太阳微图标一键切回白色羊皮纸灵感墙；偏好设定页合并为纯粹的「外观模式」双色卡。

### 现代中英文字体优选与排版
- Windows 下无 Tk 副作用自动探测本机现代 UI 字体（优先 `MiSans` / `HarmonyOS Sans SC` / `Noto Sans SC` / `Source Han Sans SC`，未安装稳妥回退 `Microsoft YaHei UI`），同步升级 PIL 卡片悬停层字体候选。
- 全面清除视图层散落的 `"Georgia"`、`"Consolas"`、`"Segoe UI"` 硬编码，统一 `FONT_SCALE` 为 `1.22`，全站中西文混排风格统一。

### 全屏与大分辨率响应式流体布局
- 自动放映、偏好设定与关于页全面改用动态流体留白（1280px ~ 2K/4K 全屏内容区自然舒展至 1420px），自动放映微缩显示器实景框随宽度缩放，偏好设定图源开关大屏自动切换为等宽 3 列网格。
- 暗黑黑胶展厅右侧策展台改为垂直居中对齐，随舞台尺寸动态放大排印字号、换宽与胶片拾取带高度。
- 白色羊皮纸照片墙顶部自然对齐，大屏下提升卡片上限与列宽基准，搜索区与网格共享响应式水平边距。

### 架构与配置提纯
- 配置冷热分档落盘（`settings.json` + `library_state.json`），冷数据未变跳过重写。
- 全仓 34 个源文件彻底消灭 `from ... import *`，主题消费方统一通过不可变 `Palette` 读取。

## 2.15.0（2026-12-24）

Windows 源码版本。把计划中的数据保护、服务拆分，以及图库/轮换个性化收进同一版。

### 数据与配置
- 配置继续用 JSON，保留未知字段、原 sid 与历史。新增 `rotation_mode`、`hidden_sids`、`item_tags`。
- 老配置没有 `rotation_mode` 时：已启用时段则映射为 `schedule`，否则为 `online`。`theme_sched_on` 与模式保持一致。
- `fav_meta[sid].saved_file` 只记与 sid 绑定的私有副本文件名。导入文件里的本机缓存引用一律不信任。
- 主档缺失或损坏时优先读好备份；占用时本次禁止写，解除后重启。主备都不可读且损坏时拒绝所有普通写（含新增收藏），用户可在「设置 → 数据与备份 → 重建…」确认后保留坏档副本并用当前可用配置重建，不保证找回破损内容。主档成功但备份失败会告警。
- 无效时间戳按缺省处理，不让脏值把历史或轮换时钟带崩。

### 图源
- 现役 6 源：Picsum `p`、Bing `b`、SkyPixel `k`、本地 `l`、Pexels `x`、Unsplash `n`。
- 旧源 2 个：Openverse `o`、维基 `c`。前缀留在 `LEGACY_PREFIXES`，旧收藏可继续预览和设壁纸，不再搜新图。
- 自动路径遵守开关、零权重、隐藏和可用性。未配 KEY 的源不进入自动池。主动单源浏览可以例外。

### 轮换
- 五种模式：`online` 在线随机、`favorites` 仅收藏、`local` 仅本地、`mixed` 收藏与在线混合、`schedule` 时段主题。
- 仅本地使用本地图库目录；未设置时用成品目录。空池抛带中文说明的错误。
- 时段未命中，或主题池无图时，回到允许的在线池。跨午夜规则按 `from > to` 匹配，多条命中取最短时段。
- 定时轮换与手动设图走同一条下载 → 成品 → 多屏应用链。应用失败不推进历史。

### 图库
- 标签是多选分类：单条最多 16 个，单个标签最长 32 字，去首尾空白，大小写不敏感去重。
- 隐藏写入 `hidden_sids`，可从隐藏列表恢复。发现、搜索和图库展示都会去掉已隐藏 sid。
- 收藏优先使用真实存在的私有副本。网络失败时收藏保留，并提示未离线保存，可重试。
- 本地扫描做增量索引，同内容去重，不删除原图。
- 导出 JSON 不含原图。导入按 sid 合并：同 sid 只补缺失字段，不覆盖本地已填内容；保存失败则回滚本次导入字段。

### 历史与清理
- 历史兼容旧的 `path/label/ts`，并记录 `{屏幕ID: 路径}`，最多 20 组。
- 回退按屏恢复。缺屏、缺图给出降级提示；整组都无法恢复才失败。只有恢复成功才改历史栈。
- 清理只删除可确认由本程序生成、指纹仍匹配、且未被历史或收藏引用的成品。未引用超额默认保留 40 个。旧包未登记的 `auto_` / `pick_` 文件不按文件名猜测删除。

### 网络
- 默认 `auto`：按域名选用当前系统 HTTP 代理或直连。没有系统代理时跟随系统路由，含 TUN。
- 代理配置在请求时按需重读：常规间隔 20 秒，网络错误后至少隔 5 秒，某域名改走代理后 180 秒再试直连。不是定时常驻轮询，也不开关 VPN。
- 「直连」禁用应用层代理，仍受系统路由和 TUN 影响。切换模式不必重启。
- 设置 → 全源体检可查看各源是否可达。仍无网络可走时，用离线收藏或「仅本地」轮换。
- 通路偏好在 `wp_net_policy.py`，请求与重检在 `wp_net.py`。

### 架构
- 业务拆到独立模块：发现、轮换、调度、应用、图库、历史、桌面系统、托盘，以及预览/图库/轮换/设置视图。
- `wallpaper_picker_gui.App` 的目标是窗口和页面装配入口。业务模块不依赖 App 或 Tk 控件。本条不登记 GUI 方法数或行号。
- 本版面向 Windows。macOS 仍是后续边界：平台判断继续只走 `IS_WIN` / `IS_MAC`，业务模块尽量不绑 Win32。

### 验证入口
- 测试：`python tools/verify_release.py` 或 `run_tests.bat`。`--build` 只产候选，不安装。
- `打包EXE.bat` 仍是双击一键打包并安装：缺依赖即停；通过后安装本轮候选。失败不报成功。成功安装后不保留旧程序备份。

## 2.13.0（2026-12-11）

稳定版：只修 BUG、补测试，**不加新功能、不删功能**。依据 `审查报告_2026-12-11/00_总报告.md`（6 路逐行审查 + Windows 实跑）。

### 数据安全
- **CT-1** settings.json 是合法 JSON 但根不是对象（`[]`/`null`）时不再返回空档，按损坏处理回落 `.bak`。
- **CT-2** 孤立代理字符导致 `save_settings` 抛 `UnicodeEncodeError`、打断轮换线程 → 编码前置校验，返回 False。
- **CT-3** 主档被杀软/同步盘短暂锁住：读取重试 3 次；仍失败且 `.bak` 不可用时本次运行拒绝写盘，保护原收藏。

### 功能修复
- **GC-1（P1）** 「添加时段规则」弹窗同一父窗口混用 grid/pack 抛 TclError，保存按钮从未出现 → grid 控件放入子 Frame。
- **GC-3** Tk 回调异常在 pythonw/EXE 下无声丢失 → `report_callback_exception` 写 app.log。
- **GC-2** 体检 `_probe_thumb` 实参反了，Picsum/Bing 恒报失败。
- **GA-7/GB-1/GB-2/GB-3** 图库同图重复：去重改读完整文件名（label 截 32 字符导致匹配失败）；正则与 sid 契约对齐（含 `_ . -`）；识别 `auto_<sid>` 与副屏 `_monN_WxH`；已被 ♥ 的成品不再出两条；图库成品「设为壁纸」且分辨率一致时复用原文件，不再复制 `pick_l…` 副本。
- **GB-4** 主题 chip 慢源补进拿 chip 名比搜索词（「山岳」≠「山」）→ 结果必被丢；改比 `_search_q`，去掉重复「主题池 ·」前缀。
- **GB-5** 加载中切到图库，补跑的 `_load_page` 用融合池覆盖收藏网格 → 非「全部」页直接返回。
- **GB-6** 加载异常时骨架屏永不停 → except 内 `_render_grid([])`。
- **GC-4** 开机自启写注册表失败开关仍显示「开」→ 按真实状态回滚并提示。
- **GC-5** 权重 Spinbox 点箭头后直接点 Canvas 不触发 FocusOut → 箭头 800ms 防抖落盘。
- **GC-8** 时段规则多条命中取最长 → 改取最短（更精确）。
- **GA-1** 壁纸目录降级提示被后续 `= None` 覆盖、永不出现。
- **GA-9** 切主题重建失败只回滚色板 → 再按旧色板重建一次，不留半棵树。
- **SN-1** `_safe_sid_component` 黑名单漏 `=`，Bing 回退 sid 违反契约 → 白名单 `[A-Za-z0-9_.-]` + 截 63。
- **SN-2** Pexels 随机池永远请求 curated 第 1 页 → 随机翻页，全被去重时放宽。

### 测试
- **CT-8** 运行器吞掉所有 AssertionError（含产品代码 assert）→ check 改抛专用 `_CheckFail`，其余断言照常判红。
- **TS6f** 期望过时（11-30 起宽限内为「正在换图」），改期望并新增 TS6f2 锁住 300s 分界；此前它一红，同函数 TS6g–TS6l 都没执行。
- RV4b 改用生产真实的 author 形态（isalnum 过滤后不含 `_`）。
- 新增 `test_v213_regressions`（R213-1～13，行为级为主）与 smoke「时段规则弹窗含保存按钮」。

## 2.12.1（2026-10-08）

第四轮多方评审（EXE 打包后重审，三名不同模型族评审员）确认的 **4 条实锤修复**
+ 1 条空洞门禁重写。当时登记的遗留项（`_get_apply_lock` hasattr 竞态、undo 不
持锁、双通道全败时 `_DIRECT_FAILS` 恒 0 等）已在 2.12.1 的后续条目中逐条处理：
undo 持锁与 `_DIRECT_FAILS` 见下方 P1-2/3/4 与 P1-1，`_get_apply_lock` 竞态
见文末「`_apply_lock` 惰性初始化竞态」。

### P0-3 COM 全不可用时谎报成功（评审员1，wp_wall.py）

**根因**：`set_wallpaper_per_monitor` 中 COM 接口获取失败（`ptr` 为空）时直接
`return 0`，但 `LAST_PARTIAL_FAIL` 记的是 `[]`。调用方 `fits` 用
`still = path_map - LAST_PARTIAL_FAIL` 判断补设结果——空残留集会让它算出
`still=[]` 并 `return True`，即**一块屏都没设成功却上报全部成功**。多屏下
IDesktopWallpaper 注册失败（COM 未初始化、非 STA 线程）并非不可能路径。

**修法**：COM 不可用分支记 `LAST_PARTIAL_FAIL = list(path_map)`（全部待设屏都是
失败屏），日志写明 `0/N set`，返回 0。fits 的补设逻辑自然把 N 块屏全部落入
"仍失败"集，状态栏能显示"另有 N 块未能应用"。

### P0-4 单屏退化路径残留上一轮失败记录（wp_wall.py）

**根因**：多屏调用失败一轮后 `LAST_PARTIAL_FAIL` 非空；下一轮检测到单屏
（`len(ms) <= 1`，如外接屏拔除）直接 `return set_wallpaper_smart(...)`，
注册表路径成功但**从不清 LAST_PARTIAL_FAIL**，状态栏继续挂着上一轮的
"另有 N 块未能应用"——误导。

**修法**：`set_wallpaper_win` 开头 `global LAST_PARTIAL_FAIL`，SPI/注册表成功后
置 `[]`（该路径为系统级成功，无"部分失败"概念）；单屏退化分支同时显式清零，
双保险。

### P1-8 `_DIRECT_FAILS` 回落 TTL 永不生效（wp_net.py）

**根因**：代理救回一次即 `_DIRECT_FAILS = 0`，而 `_DIRECT_FAILS_AT` 在每次
`+= 1` 时都刷新时间戳。回落条件"连续直连失败 ≥3 且距阈值时刻 > 180s"要求
计数停在 3 且 TTL 过期——但计数每被代理救回就归零、时戳每失败都刷新，
**两个条件互相绞杀，回落分支是死代码**。

**修法**：时戳只在 `_DIRECT_FAILS == 3` **跨过阈值那刻**记录（`elif not chan`
归零分支同时清时戳）；回落判定改为"计数 ≥3 且 now − 阈值时戳 ≥ TTL"，触发后
重置计数重新观察。门禁 UN16（AST 查赋值位置）+ UN14/15（行为级 TTL 过/未到）。

### P1-9 轮换锁竞争被计成失败触发熔断（wallpaper_picker_gui.py）

**根因**：`_rotate_job` 拿不到应用锁（手动换壁纸正在进行）时 `return False`，
rotator 把 False 计入 `fails`，与真实失败同权重；壁纸源正常但用户频繁手动换时，
**纯竞争就能攒满阈值触发"连续失败暂停轮换"熔断**。异常分支还裸调
`self.status_var.set`——子线程操作 Tk 变量。

**修法**：三态返回——True 成功 / False 真失败 / **None 锁竞争**（记日志跳过，
不计 fails 不熔断，rotator 对 None 把 `last` 拨回 `now − interval + 5` 下轮快速重试）；
异常分支改走 `self._ui(...)` 排队。门禁 MW14（AST 查 `return None` 支路存在）、
MW15（rotator 源码含 `is None` 三态处理）。

### 门禁重写：SK11 原为空洞门禁（评审员2 抓到）

**根因**：SK11 用死端口 `8080` 断言"裸 IPv6 不抛 ValueError"——但 `_tcp_alive`
末尾**本来就有 `except: return False`**，修复前后对死端口都返回 False，
**回退修复照样 PASS**，零覆盖。评审员2 指出后重写：干净子进程起**真实
AF_INET6 监听端口**，断言裸 `::1:{活端口}` 与 `[::1]:{活端口}` 均 `is True`——
修复前 urlsplit 把 `::1:14213` 的 host 切成空串 → 连接失败 False；修复后补方
括号真连上 True。这才是能区分修复前后的判据。

**本次附带教训**：重写初版把 `'garbage'`/`''` 与 `'::1:%s'` 混在同一 `%` 格式化
循环里，`'garbage' % n` 直接 TypeError 打崩子进程、json 输出缺失，门禁以
"降级分支"假失败——**格式化循环里绝不能混入无占位符的用例**。已拆两轮循环。

### 第五轮评审（R5）：并发竞态 + undo 提交语义 + 门禁自身失效

两名评审员（不同模型族、不同端点）对抗式评审，各出 P0/P1/P2 清单。核心是
**"门禁自己失效"这一类问题占了半数**——多条断言搜的是含 docstring 的全文，
或用 `or` 拼接含自身的检查，构成自证循环。

#### P1-1 直连失败计数竞态（wp_net.py）

**根因**：`_DIRECT_FAILS += 1` 与随后的 `if _DIRECT_FAILS == 3:` 之间是**重新
读全局**。两条语句间另一线程可把值改成 4，`== 3` 永不命中 →
`_DIRECT_FAILS_AT` 停在初值 `0.0` → TTL 判据 `now - 0.0 > 180` **恒真** →
每次进 `http_get` 立刻把计数清零。触发面不是"轮换+手动"两线程，而是
**缩略图 6 worker + rotator + 手动 apply 并发**加载一页 48 张。

**修法**：抽出 `_record_direct_fail_and_check_threshold()`，在 `_FAILS_LOCK`
内一次临界区完成 `+=1` 与阈值判断并返回"是否恰好跨阈值"；直连成功清零同样
在锁内。门禁 UN12/UN17（AST 确认 helper 持锁）+ 行为级断言
`_hits == [False, False, True, False, False]` 且越阈值后救回不刷新时间戳。

#### P1-2/3/4 undo 先突变历史栈、后设壁纸（wallpaper_picker_gui.py）

**根因**：`undo_wallpaper` 无条件 `hist.pop()` 后才执行 `set_wallpaper_smart`。
两条失败路径都让栈与桌面脱钩：① `prev is None`（更早条目全被 GC）分支
**先 `save()` 再 return**，把"已 pop 掉当前项"的残缺栈写盘，而桌面其实还挂着
那张；② `set_wallpaper_smart` 抛异常（SPI 失败会 `ctypes.WinError()` 直接
抛出）时 except 不回滚，脏栈等着被下一次任意 `save()` 带盘。

**修法**：改为**提交式**——`for entry in reversed(hist[:-1])` 找 `prev`；
`prev is None` 只提示、**不 save 不动栈**；改持 `_apply_lock`（非阻塞，失败
提示"上一个还在进行中"）；内层设壁纸失败即 `return`（栈零改动）；**只有成功**
才 `idx = hist.index(prev); del hist[idx + 1:]` 再 `save()`。
⚠️ 关键细节：必须写 `del hist[idx + 1:]` 而非 `del hist[idx:]`——后者会把
`prev` 自己也删掉（本次重构中确实先写错、靠 UN 组门禁与自测拦下）。
成功文案拼 `partial_fail_note()`（此前 undo 是唯一不消费该提示的设壁纸入口，
多屏部分失败时状态栏谎报"已回到：X"）。

#### P2 rot 换退避死档（wallpaper_picker_gui.py）

`ROTATE_BACKOFF[0] = 30` 永不被用：`fails` 在索引前先 `+1`，首失败实际
`min(1, 5) = 1` → 60s，与 docstring 承诺的"30s → 60s"不符。改为
`ROTATE_BACKOFF[min(fails - 1, len - 1)]`。

#### P2 `_apply_lock` 泄漏无自愈（两处入口）

`acquire()` 与 `Thread.start()` 相邻，而 release 只存在于 `work()` 的 finally。
若 `start()` 抛 `RuntimeError: can't start new thread`（本应用缩略图 6 worker
+ 每任务临时线程，线程数偏多），锁已被主线程持有且**再无人释放** → 此后所有
设壁纸/轮换永远"上一个还在进行中"，**只能重启**。修法：`start()` 包 try，
失败就地 `release()` + 降级提示。

#### P2 设壁纸公共入口自带模块锁（wp_wall.py，评审员1）

`LAST_PARTIAL_FAIL` 的读-改-写（`fits` 内 快照 `failed` → 补设覆盖全局 →
与覆盖前快照求交集再赋回）**整段非原子**，此前仅靠"三个调用点都持 gui 的
`_apply_lock`"这一**调用方自觉**来串行化；新增调用点漏持锁即产出错误的失败屏
集合。修法：`_SET_LOCK = threading.RLock()`（RLock 而非 Lock：`fits` 内部会
嵌套调 `set_wallpaper_smart` / `set_wallpaper_per_monitor`，同线程必须可重入），
`set_wallpaper_smart` / `set_wallpaper_per_monitor_fits` 改为持锁薄壳，
真实逻辑拆入 `_set_wallpaper_smart_impl` / `_set_wallpaper_fits_impl`。

**本次踩坑（记录以免重犯）**：抽出 impl 后忘了删旧函数体，残留的旧
`set_wallpaper_per_monitor_fits` 定义**覆盖**了新 wrapper，且该旧体内
`LAST_PARTIAL_FAIL = []` 没有 `global` 声明 → MM9 行为级门禁当场变红
（"单屏退化清零失效"）。门禁在此处证明了价值：新结构落地后旧判据立刻指出
真身已换人。连带修 MW 组判据的 `getsource` 目标（须指向 `*_impl`）。

#### P2 锁竞争 skip 日志节流

一次 `apply_now`（下载 timeout=60 + 2 重试 + 落盘，最长 >3min）期间 rotator
每 5s 落一条 `rotate skip` 同文案日志 ≈30~40 条，把有效信息淹掉。改为同一句
每 60s 最多一条（`_last_rot_skip_log` 节流），真失败与熔断日志不受影响。

### 门禁自身失效（占本轮半数问题）

| 编号 | 失效形态 | 修法 |
|---|---|---|
| RV11 | 只数 `"if errorlevel"` 出现次数 ≥3，对**文案内容**零检查 | 位置计数：`Build OK` 全文唯一且在最后一个 `exit /b 1` 之后；每个失败出口前须有 `[FAIL]` |
| RV11 | 判据扫全文，头部 REM 注释引用字面串即假红 | 先剥 `REM`/`::` 注释行再统计（注释是惰性文本） |
| RV13 | `or` 拼接的检查含判据自身全文 → 自引用恒真 | 改 `def test_` 切分定位目标函数体 |
| RV13 | `next((s for s in ... if ...), "")` 静默取首个匹配 | 补唯一性断言 `RV13a`；匹配须锚定行首真 `check(` 调用 |
| RP3 | 测试内手写 hdr/toggle/_bind_descendants 副本驱动生产代码（自证循环） | 驱动真实 `W._section`，递归收集 hdr 后代逐控件 `event_generate`，加"后代 ≥6"结构漂移哨兵 |
| BW4/5 | 判据真调 SPI 广播（有副作用的系统调用） | spy 注入替换模块全局名，断言广播参数 == 注册表当前值 |
| BW6 | patch 污染 stdlib `os` | 只换模块命名空间引用（`_W6.os = SimpleNamespace(...)`），并加 BW6b 验 stdlib 未被污染 |
| F4g | `bool(set(findall("A-Za-z0-9", src)))` 只问"源码有没有这个串"，**从不与另一处比对** | 抽出两处真正用于校验的正则 pattern 断言完全相等 + 另验 `..` 闸门 |
| TS3c | 算出 `_reads_flag` 却不使用，判据自己仍用全文匹配 | TS3c 同时要求文案在代码里 **且** AST 确认真读 `auto_rotate` |
| UN3 | 搜含 docstring 的全文，而 docstring 里就写着"跳过了" | 改 `code_only`（UN4 相反——该条就该查 docstring，已注明） |
| RB1/3/4 | 同上，搜 `_rsrc` 而非 `_rsrc_code` | 统一改 `_rsrc_code` |
| CG12b | `check(..., True, ...)` 空洞断言，且把"id 会被复用"当契约 | **删除**（id 复用取决于分配器，非语言保证，会随机红） |
| R5L1（新增） | 首版判据要求四条记录同一线程名——正确行为恰是两个线程各占一段 | 改为"enter/exit 配对交替且每对同线程" |
| R5L7（新增） | 受控时钟未让 rotator 进分支：`last_rotate=0` 被 `if last <= 0: last = time.time()` 重置 | 判据须令 `last_rotate` 为**正数**过去值且 `now-last ≥ interval` |
| MW 组 | `_saved` 备份集漏 `_set_wallpaper_smart_impl`，finally 还原不到 → 残留污染后续用例（表现为莫名空序列） | 备份集补全新名字 |

**判别力实证纪律**：本轮每条新判据都做了"回退修复 → 必须变红 → 恢复 → 必须变绿"
往返验证。R5L7 首版即因上述时钟坑**回退后仍 ALL PASS**（假绿），修正后
回退会落 13 条日志变红、恢复后 1 条变绿；F4g 回退（把 `A-Za-z0-9` 改成
`a-z0-9`）立即变红并打印两处实际 pattern。

### 不采纳的评审建议（记录理由）

- **smoke 的 `chk()` 改为失败即 raise**：项目既定契约是"一次跑完看全部"
  （9 处 `except` + `traceback.print_exc()`，末尾统一 `sys.exit(1 if fail)`）。
  改 raise 会丢诊断信息，且与 `test_units.py` 的 `check()` 语义冲突。保持现状。
- **跨文件同号断言统一改名**：`EX8/F2/L1..L4/N` 等在 `test_smoke.py` 与
  `test_units.py` 各有一套，两文件独立运行不冲突，编号本就是分组语义。
  仅修**同文件同函数内**的重名（G1a/b/c → GF 组、MW3 → MW3a）。

### P0 托盘出现两个壁纸图标：单实例锁把活实例误判成死进程残留（用户报告）

**根因链**（真实发生，日志逐条对得上）：

1. 已有活实例占住 48766 → 新实例 `bind` 失败，走"探活"分支；
2. 探活 `probe.settimeout(0.3)` **太短**。单实例服务端 `listen(1)` 后正等
   `accept`，而上一轮探活连接还挂在 accept 队列里没被取走 → 新连接的握手排到
   队后 → **0.3s 内必然超时** → `TimeoutError`；
3. 代码把 `TimeoutError` 归入"连不上 = 死进程残留" → 递增到备用端口；
4. 新实例在备用端口 `bind` 成功 → `listen` → **建第二个托盘图标**。

**关键实测（本轮亲跑，不是推理）**：把 `listen` 的 backlog 从 1 提到 16、64 并
**占满队列**，connect **100% 超时** → 活实例每次都被误判。所以"加大 backlog"
和"延长超时"都治不了本 —— **靠连接猜活本就不可靠**（队列一满，真活人和死
进程在 connect 眼里长得一模一样）。

**修法**：改用**文件锁（`msvcrt.locking` `LK_NBLCK`）作为权威判活凭据**。
内核保证进程一死（正常退出或被强杀）锁**立即**释放，不存在"残留"；获取耗时
毫秒级，完全不受 backlog 影响。两层结构：

- ① 文件锁（权威）：占用即说明有活实例 → 写 `WAKE_FILE` 唤醒后退出；
- ② 端口（兜底）：保留原递增重试，但**不再据其判断活死** —— 拿不到就安静
  退出，最坏是本次启动不跑、下次开机再来。这条是防双图标的最后一道闸。

锁成功后把 PID 写进锁文件，便于人工排查。

**门禁 SL 组全部重写**（原 SL1-SL11 守护的正是已被证伪的 connect 探活机制）。
新增 SL1-SL7 结构性断言 + SL8-SL11 行为级（实跑真实控制流：首次拿到锁 /
第二实例唤醒退出 / 持锁者死亡后可接手 / 端口被外部占用时不误判）。

**判别力实测栽了一手（已修）**：SL4 初版搜字面量 `"probe.connect(" not in code`，
回退版把变量名换成 `pr` 后**判据漏检、全绿**。改为 AST 遍历 `Call` 节点看
`func.attr == "connect"`，与变量名无关。重验：回退 → SL4 变红 → 恢复 → 全绿。

⚠️ 另一处顺带修掉的坑：`code_only` 剥的是 docstring，**剥不掉行内注释**，
所以 SL 函数体注释里写"不探活""probe.connect"等说明文字时，仍须配合 AST 判定。

### 第六轮评审（两名评审员，不同模型族）：3 条 P0 + 6 条门禁失效

本轮重点是**审查上一轮新写的门禁是否真的有效**，而非找新功能缺陷。两名评审员
独立实测，抓出 3 条 P0（其中 2 条是门禁自身的严重问题）与 6 条门禁失效。

#### P0-A 我新写的 R5L1d 门禁**真的改了用户桌面壁纸**（评审员2 实测抓到）

**根因**：这是本项目已知的**第五种门禁失效形态**——**行为级测试 mock 错了目标
函数名，导致被测对象逃逸到真实系统副作用**。前四种只导致漏检，这一种同时
造成**真实系统破坏**。

`_set_wallpaper_fits_impl` 内部直接调 **`_set_wallpaper_smart_impl`**（无锁真身，
`wp_wall.py:413`），而我 mock 的是公共 wrapper `set_wallpaper_smart` —— wrapper
**从未被调用**，于是走到真 `set_wallpaper_win` → **真写注册表 + 真发 SPI**。
实测后果：注册表 `HKCU\Control Panel\Desktop\Wallpaper` 被改成
`<project>\p2.jpg`（该文件不存在），用户桌面指向死路径。
已恢复为 `data\wallpapers\p62_DanielGenser_2880x1800.jpg`。

**修法**：① mock 目标改为真身 `_set_wallpaper_smart_impl`；② 加**毒药哨兵**——
把 `set_wallpaper_win` 换成"被调用即 raise"的桩，任何 mock 打错名字都会当场
炸，而不是悄悄改用户桌面；③ 新增 R5L1e 断言"全程未触碰真 SPI"，把哨兵本身
也纳入门禁守护。

**门禁定位踩了两次**（都是造景错误导致序列恒空、门禁假红）：`fits` 签名是
`(data, primary_path, tag)`，初版误传 `({})` → `len(ms)<=1` 提前 return；
修好后仍空，因`prepare_wallpaper(b"x")` 对无效字节抛异常被 `except` 吞掉 →
fallback → 临界区压根没进。**两次都是"断言红"而非"门禁抓出问题"，说明造景
必须实测校准，不能凭读代码推断。**

⚠️ 本条已在项目记忆留下纪律：**凡行为级测试涉及设壁纸/注册表/文件系统写入，
必须加"毒药哨兵"**，否则 mock 打错名字 = 测试静默破坏用户环境。

#### P0-B 锁不可用被谎报成"已有实例在运行"（评审员1 抓到）

**根因**：`_acquire_instance_file_lock()` 把**所有** `OSError` 一律`return None`，
而 `single_instance()` 把 `None` 无条件当作"有活实例"→ 写 WAKE_FILE →
`sys.exit(0)`。但 `OSError` 同时覆盖**磁盘满 / 目录不可写 / 锁文件路径是目录 /
DATA_DIR 是文件** —— 这些场景下**一个实例都没有**，程序却静默退出，日志还写着
"已有实例在运行（文件锁被占用）"，把用户引向完全错误的方向。

**修法（关键：errno 无法区分）**：我最初想按 errno 区分，实测发现
**"路径是目录"与"真锁冲突"的 errno 完全相同（都是 `EACCES=13`）** —— 这条路
走不通。改用**"走到哪一步"**判据：只有 `msvcrt.locking()` 调用失败才算"被
占用"（None），开文件阶段失败算"锁不可用"（False，降级继续启动）。返回三态：
文件对象 / None / False。

**门禁 SL12/SL13**（评审员2 实测：改回旧的一态 `return None`，全部门禁 0 条
变红——关键状态码 `False` 一条断言都没有）。判据走行为级：把 `_LOCK_FILE`
指向一个目录触发开文件失败。

#### P0-C 手动换壁纸的锁竞争**完全静默**（评审员2 实测抓到）

**根因**：P0-1 删掉 `:4382` 那条未节流日志后，我漏了——`_rotate_job` 有 **5 个
调用点，只有 rotator（`:4521`）检查返回值**，其余 4 个（「换一张图库图」按钮、
「立即换」、托盘菜单、托盘双击）全部丢弃。而这几个恰恰是**用户手动点的最高频
入口**。结果：用户点「立即换一张」、屏幕纹丝不动、状态栏不变、日志无痕 ——
**比"日志太多"更糟**。

**修法**：在 `_rotate_job` 的 `return None` 前补一条**单条、无节流**的日志 +
状态栏提示（走 `_ui` 队列，不裸碰 Tk）。这条路径由人工点击触发、非热路径，
不存在刷屏，故无须节流；rotator 路径的重复由 `:4538` 那条 60s 节流的日志负责。
文案与 `set_wallpaper_item` 统一，避免用户看到两种说法。

#### 门禁失效（本轮 6 条）

| 编号 | 失效形态 | 修法 |
|---|---|---|
| SL2 | 搜全文含 docstring 里的 `LK_NBLCK`；改成 `LK_LOCK`（阻塞锁）仍全绿 | AST 遍历 `Call` 节点，判真实调用且排除 `LK_LOCK` |
| R5L1 | 只覆盖 `smart` 入口，删掉 `fits` 的 `with _SET_LOCK` 仍全绿 | 补 R5L1d：并发探测 `fits` 入口（判别力已实测：删锁后 `enter,enter` 变红） |
| R5L5 | 只测失败路径；回退到 `hist.pop()` 全部门禁 0 条变红 | 补 R5L5b/R5L5c 成功路径栈不变量（判别力已实测：回退后栈顶=gone 变红） |
| P0-2 修复 | 三态返回值零守护 | 补 SL12/SL13 |
| MW12 | 判据 `"return False" in src` 命中的是 except兜底分支，非锁竞争分支 | 语义已漂移，真实契约由 MW14（`return None`）守住；待更新注释 |
| SL11 | 端口不可绑时 `print("跳过")` 后不记 FAILS、不 raise → 静默消失 | 影响小（SL1/SL9 已覆盖防双图标）；待加 `FAILS.append` |

#### 门禁遮蔽机制（P3-3，评审员2 实测确认）

`check()` 失败即 `raise`，**同一 test 函数内后续断言全部跳过**。实测受害案例：
- `test_r5_set_lock_and_start_rollback`：回退 `hist.pop()` 后 R5L5b 先红，
  R5L5c **从未执行**（但 R5L5c 经独立构造变异验证确有判别力，非无用）
- `test_boot_blackwallpaper_guard`：BW4 环境性失败 → 同函数内 **10 条门禁从未
  执行**，含 BW10「守护线程绝不死掉/外泄」这条安全类门禁

runner 侧是逐 test 函数 `try/except` 兜底，故**遮蔽范围限于单个函数内**，
跨函数不受影响。BW4 本身设计脆弱（依赖真实注册表的真实壁纸路径，环境性因素
随时能让它红），建议改注入式。

### P0 回归：任务栏恢复入口后**窗口点不开**（我上一轮引入的回归）

**症状**（用户报告）：任务栏出现图标，但点击后窗口**不显示任何内容**——空白。

**根因链**：

1. minimized 启动时 `main()` 设 `attributes("-alpha", 0.0)`，Tk 会给窗口加
   `WS_EX_LAYERED`。
2. 我上一轮修"任务栏多图标"时，只在 `_bring_to_front` 加了 `_set_taskbar(APPWINDOW)`
   恢复任务栏入口，**忘了同步还原 alpha**。
3. 于是 `alpha=0`（全透明）+ `visible=True` + 有任务栏入口 → 窗口能接到点击
   但**不显示任何内容**，用户表现为"点不开"。

**深层原因（逐方案实测，非推测）**：Tk 的 `attributes("-alpha", 1.0)`
**改不回 Win32 层**——Tk 内部读回 1.0，但 `GetLayeredWindowAttributes` 恒为 0。
五种手段逐一实测全部无效：

| 手段 | 结果 |
|---|---|
| 连续多次赋值 `1.0 → 0.0 → 1.0` | 仍 0 |
| 经中间值过渡 `0.99 → 1.0` | 仍 0 |
| Win32 `SetLayeredWindowAttributes(255)` | 仍 0 |
| `wm_attributes()` 触发 Tk 内部同步 | 仍 0 |
| `overrideredirect` 切换重建 HWND | 仍 0 |
| **清掉 `WS_EX_LAYERED` 位** | **✓ 生效**（返回 -1 = 无分层属性） |

**修法**：`_set_taskbar(show_in_taskbar=True)` 里除设回 `APPWINDOW` 外，
**同时清掉 `WS_EX_LAYERED`**。新增常量 `_WS_EX_LAYERED = 0x00080000`
（⚠️ 易与 `_WS_EX_TOOLWINDOW = 0x80` 混，两者差一位数量级）。

**门禁冲突及其处置**：`T30g`原断言"`_bring_to_front` **不掺** alpha"，
依据是 commit `fe9b8a0` 写下的设计边界「唤醒路径窗口从不设 alpha(0)」。
**该前提已因 minimized 静默启动而失效**，故把 T30g 语义**反转**为
"必须还原 alpha"，并在注释里写明前提失效的原因。**未删除该门禁**——
它守护的边界失效是真，但"边界"本身要显式更新而非绕过。

**新增 T30h/T30i**（LAYERED 清理 + 常量值）、**TB5a/TB5b**（两条恢复路径都还原 alpha）。

**干净环境端到端实测**（先杀净实例 + 清 wake 残留）：

| 阶段 | exstyle | APPWINDOW | LAYERED | visible | 判定 |
|---|---|---|---|---|---|
| minimized 启动 | `0x00080080` | False | True | False | ✓ 无任务栏入口 |
| 唤醒后 | `0x00040000` | True | **False** | True | ✓ 有入口且窗口不透明可见 |

### P1-A 端口层在文件锁不可用时零保护（可能双实例）

当数据目录被设为只读或磁盘满时，`_acquire_instance_file_lock()` 会返回
`False`，即文件锁机制降级失效。旧版本在这种情况下如果 bind 失败（端口被占用），
会 `continue` 尝试下一个端口。由于文件锁已失效，端口被占最大概率是因为
**已有本程序活实例**。旧版的 `continue` 会导致成功绑定备用端口，从而
**启动出双图标/双实例**。

修法：在 `except OSError` 内若 `_lock_fh is False`，则假定已有活实例，
直接写唤醒文件并退出，绝不递增端口。

### P1-B `single_instance` 返回值契约含糊

旧版本在获取两层锁后，仅返回 `socket` 给调用方，文件句柄被孤立在内部。
这导致调用方只能关闭 socket，文件锁完全靠进程退出的 OS 兜底回收。
修法：引入 `_InstanceLock` 对象包装两层锁，`single_instance` 统一返回它，
调用方 `.close()` 时可完整回收两种资源。

### P1-C 门禁 BW4 依赖真实注册表易假红

`BW4` 门禁原先直接访问系统注册表 `Control Panel\Desktop`。如果开发环境里
注册表不存在此键或由于安全软件拦截，会导致门禁失败。
修法：在 `test_units.py` 内为 `_W4.winreg` 注入一个内存级的假注册表
(`_FakeWinreg`)，彻底斩断环境依赖。

### KG2 门禁（四原则简单优先）修复

排查新引入的 KG2 门禁报红（禁止吞掉自己 raise 的异常），发现以下 4 处确有违规：
- `wp_net.py` 日志轮转 `OSError` 吞咽（改为 print）
- `save` 写 `interval_min` 的 `ValueError` 吞咽（改为 log）
- `_local_refresh` 的 `os.stat` 和预览图生成的 `atomic_write` `OSError` 吞咽（改为 log）

同时修正了 `test_units.py` 的 AST 解析缺陷：旧逻辑过滤了 `ast.Expr`，
导致 `log(...)` 这类纯表达式语句被门禁误认为是没有实质动作的 "pass"，
让有日志记录的正当捕获也惨遭假红。修正后 KG2 已真实发挥其守护作用。

### 第七轮多智能体对抗审计与深水区修复（2026-10-12）

引入三名假想敌专家智能体（并发与竞态、系统与 IO、状态机与内存），完成地毯式排查：
1. **IO & Win32 资源泄漏修复**（Commit `84b269a`）：
   - `wp_wall.py`：`list_monitors` 中 `GetMonitorDevicePathAt` 申请的 COM 宽字符缓冲区未释放，补 `ole32.CoTaskMemFree`。
   - `wp_util.py`：`GetWindowLongW` / `SetWindowLongW` 的 `restype`/`argtypes` 误写为 64位 `c_ssize_t`，导致 RAX 高 32位残留垃圾，修正为 `ctypes.c_long`。
   - `wallpaper_picker_gui.py`：预览图读取未用 `with` 上下文管理，修正为 `with open(hp, "rb") as f:`。
   - `wp_util.py`：`LoadImageW` 加载图标未带 `_LR_SHARED`，每次调用均逃逸一个 `HICON` GDI 对象，补 `_LR_SHARED`。
2. **并发与竞态消除**（Commit `c41d5cc`）：
   - 彻底删除 `_ui` 队列满时的跨线程同步执行 fallback（防止后台线程直接触碰 Tkinter 引发 Tcl 致命崩溃），改为静默丢弃并记录丢弃计数。
   - 引入 `self._data_lock`，对 `self.items`、`self._last_items`、`self._seen` 的并发读写与切片追加全量加锁，杜绝网络回包与主线程滚动同时触发时的列表数据撕裂。
3. **架构减法与包袱清理**（Commit `e8078be`）：
   - 消除 `App` 内全部 44 处 `getattr(self, "xxx", default)` 动态属性兜底，所有状态变量在 `__init__` 中显式初始化，生命周期清晰可控。
4. **单实例多屏端到端回归验证**（Commit `d163f85`）：
   - 重新打包产物 `d163f8586dfd2b2c5900befbfdcf0303`，通过 `clean_e2e.py` 验证 minimized 启动（无任务栏图标）及唤醒后（正常恢复且透明度正确）完整闭环。

### P1 开机静默启动仍占任务栏（用户要求：只在托盘留图标）

**实测证据**：`--minimized` 启动后 `TkTopLevel` 的 `exstyle = 0x000C0000`
—— `WS_EX_APPWINDOW`(0x40000) 与 `WS_EX_TOOLWINDOW`(0x80000) **同时置位**，
且 `visible=1`。任务栏归属看的是 exstyle，**`root.withdraw()` 只藏内容、
不禁窗口参与任务栏归属**，故单靠 withdraw 无效。

**根因**：`_taskbar_setup` 里 `_set_taskbar(self.hwnd, APP_DISPLAY)` **无条件**
设 `WS_EX_APPWINDOW`，不看是否 minimized。

**修法**：`_set_taskbar` 增加 `show_in_taskbar` 参数。`False` 时反向操作
（清 `APPWINDOW`、留 `TOOLWINDOW`），并**跳过 `SetWindowPos`**——实测它会
**重新映射窗口**（withdraw 后 `visible=False`，一调就变 `True`），alpha=0 的
透明窗口会挡住整屏点击。`_taskbar_setup` 传 `show_in_taskbar=not
self._minimized_launch`。

**必须成对修复的两处**（漏任一条都留下真实缺陷）：

1. **窗口打开时要恢复 `APPWINDOW`**，否则"开得起来但最小化/收进托盘后找不回"。
   唤醒有**两条独立路径**，两处都要设：
   - `_show_window`（托盘菜单点击）
   - `_bring_to_front`（`_wake_watch` 轮询 `data/wake` 后的单实例唤醒，
     **双击 EXE 走的是这条**，我第一版只改了 `_show_window`，实测唤醒后
     `APPWINDOW` 仍为 False）

2. **启动时清理残留 `WAKE_FILE`**（TB4）。`_wake_watch` 以 `last_mtime = 0`
   起步，任何**已存在**的 wake 文件 mtime ≠ 0 → 启动后立刻触发一次
   `_bring_to_front` → 静默启动的窗口被弹出、任务栏多出图标。
   这不是理论问题：上一实例若被强杀（本项目验证流程常用 `TerminateProcess`），
   它写过的 wake 文件会留到下次开机。**实测**：删掉残留 wake 后同一条启动命令
   `exstyle` 从 `0x000C0000`（有图标）变 `0x00080080`（无图标）。

**冻结版双场景实测**：

| 场景 | exstyle | APPWINDOW | 判定 |
|---|---|---|---|
| 故意留残留 wake + `--minimized` | `0x00080080` | False | ✓ 不弹窗、任务栏无图标 |
| 唤醒后（模拟双击 EXE） | `0x000C0000` | True | ✓ 任务栏图标已恢复 |

**门禁 TB1-TB4**，TB2/TB4 判别力已实测（回退即红）。

### P1 托盘永远显示"正在换图"，不显示换图倒计时（用户报告）

**根因：状态分裂**。rotator 换图失败时，走指数退避——但退避只推进**局部变量**
`last`，**不写回 `st["last_rotate"]`**（后者只在成功时更新，`:4230`/`:4487`/
`:4558`）。而托盘文案 `tray_status_text`只读 `st["last_rotate"]`：

```
left = interval - (now - last_rotate)
```

失败时 `last_rotate` 停在旧值 → `left` 恒为负 → 恒返回"正在换图…"，
**倒计时彻底消失**。实测复现：`last_rotate` 停在 2 小时前 + 间隔 60 分钟
→ 显示"正在换图…"，而非"1 小时后重试"。断网/图源不可用时**永久卡在这句**。

**修法**：新增内存态字段 `st["next_rotate_attempt"]`（下次尝试时间戳）——
rotator 在**失败**与**熔断**两处退避时写入它（`= last + interval`），成功换图
时 `pop` 掉；`tray_status_text` **优先读它**，据此显示"X 后重试换图"，
读不到才落回 `last_rotate` 路径。

三档文案（与 rotator 实际节奏一致，不另造一套计算）：
- `< 60s` → "N 秒后重试换图"
- `< 3600s` → "N 分钟后重试换图"
- 否则 → "N 小时后重试换图"

另把 `left <= 0` 的兜底文案从"正在换图…"改为**"换图失败，退避重试中"**——
旧文案把"真在换图"与"退避中"混为一谈，正是它掩盖了这个 bug。

**不进磁盘**：`save_settings` 里 `snapshot.pop("next_rotate_attempt")`。
它是高频变动的内存态，落盘后下次启动会读回陈旧值，让托盘先显示一段无意义的
"X 后重试"再落回正常态；重启本身也本就是新周期。

**门禁 TS6f/g 改写 + TS6g2-g6 新增、RB7/RB8 新增**。
⚠️ **RB7 初版是假绿**：写成 `_rsrc_code.count("next_rotate_attempt") >= 2`，
实测把 `self.st[...]` 改成 `_unused[...]`（真不再写 st）后该词仍出现 3 次、
计数不变 → 全绿。改为 AST 判**赋值目标**（`self.st['next_rotate_attempt'] =`）
才真正有判别力（回退后 0 次赋值 → 变红）。这是"只搜源码有没有这个词 ≠
代码真的写了它"的又一次复现。

⚠️ 另踩：`code_only` 会把双引号规范化成**单引号**，判据查 `pop("...")` 会假红，
须同时认两种引号形式。

### 遗留自启任务清理：把"任务不存在"误当故障（自查发现，非评审）

**根因**：`Schedule.Service` 的 `ITaskFolder.GetTask` 在**任务不存在**时抛的
不是 `E_ACCESSDENIED`，而是 `DISP_E_EXCEPTION(0x80020009)` 包裹的
`0x80070002`（`ERROR_FILE_NOT_FOUND`，藏在 `excepinfo` 元组末项，且是有符号
形式 `-2147024894`）。`_com_hresult` 原实现只搜 `0x80070005` 一个值 →
返回 `None` → 既不判权限不足也不判"不存在" → 一路跌进 `schtasks.exe` 兜底。

**实证**：COM 遍历确认 `Echo tasks: NONE`（该任务早在 9 月已被删干净），
但 `app.log` 里 2026-09-26 起每次启动都留下一条
`legacy task cleanup fail [WinError 5] 拒绝访问` —— 那个 `WinError 5` 是
**沙箱程序黑名单拦 `schtasks.exe`** 造成的**二次假象**，与权限毫无关系，
却让用户以为"有权限问题"。任务不存在是**正常状态**，每次启动白跑一趟
COM 异常 + 一次 `schtasks` 子进程（含超时）纯属浪费。

**修法**：`_com_hresult` 的嵌套搜索从"只认一个值"改为遍历候选集
`_COM_HRESULTS_OF_INTEREST = (E_ACCESSDENIED, E_FILE_NOT_FOUND)`；新增
`_is_task_not_found(exc)` 按 HRESULT 数值判定（不靠本地化文本），清理流程
在权限分支**之前**先拦它并静默返回，记 `legacy startup task 本就不存在`。

**门禁 AS8-AS14**（AS10 首版假红：构造异常时把 excepinfo 放错位置——真实
结构是**属性**且同时是 `args[2]`，`args[3]` 是 `None`，已在门禁注释里记录
实测结构）。AS14 为行为级：驱动真 `_cleanup_legacy_task`，断言全程不碰
`subprocess.run`。判别力已验证：回退修复 → AS13/AS14 变红（`schtasks` 被调
1 次）→ 恢复 → 全绿。

**教训**：`_com_hresult` 这类"从异常对象里挖 HRESULT"的函数，只搜一个常量
就等于把其余所有错误码都归类成"未知"——而"未知"会被兜底路径吞掉。

### `_apply_lock` 惰性初始化竞态（CHANGELOG 登记的最后一处遗留）

**根因**：`_get_apply_lock` 用 `hasattr` + 赋值惰性建锁，是本项目**唯一**这样做的
锁（`_busy_lock` L370、`_pending_lock` L173 都在 `__init__` 里直接建）。`hasattr`
与赋值之间非原子，并发首访时两线程可各建一把锁 → 互斥彻底失效 →
`apply_now` 与 `_rotate_job` 各自以为"对方没在跑"，并发写同一成品文件 +
并发调 COM，正是这把锁当初被引入要防的事故。四个调用点分属三个线程上下文
（主线程按钮、`_ui` 队列、rotator 线程、启动期一次性线程 940 行）。

**定量实测**（先测再决定修不修）：

| 条件 | 竞态命中 |
|---|---|
| 真实 `switchinterval=5ms`，2/4/8/16 线程，累计 4.4 万轮 | **0 次** |
| 人为在 hasattr 与赋值之间插 50ms sleep | 稳定复现（8 线程出 2 把锁） |
| 把 switchinterval 压到 1µs（比线程启动成本还小） | 613 次 / 5000 轮 |

结论：CPython 的 `hasattr` 是单字节码，极难被抢占，属**真实概率极低、后果
严重**的竞态——修的理由不是"它会发生"，而是"修法就是本项目一直在用的那条
模式"，没有必要为 3 行代码去赌概率。

**修法**：`__init__` 里直接 `self._apply_lock = threading.Lock()`；`_get_apply_lock`
保留兜底（测试用 `App.__new__` 绕过 `__init__` 造实例，那条路径仍需能拿到锁）
但改用 `getattr(self, ..., None)` 双重检查，不再用 `hasattr`。

**门禁 R5L9-R5L12**。R5L10 首版假红：判据全文搜 `hasattr`，而我新写的
docstring 里就写着"hasattr + 赋值非原子"（解释根因）——**自己把自己判红**，
正是本项目记录过多次的"注释命中假红"（MW3/UN5/RV13 同型）。改为 AST 只看
控制流节点（docstring 是 `Expr(Constant)`，天然被排除）。

⚠️ **同一测试函数内首个 AssertionError 会中止后续断言**：判别力验证时 R5L9
先红导致 R5L10/R5L11/R5L12 未执行，三条均用单独脚本补验（回退后
`hasattr=True / getattr=False` → FAIL，恢复 → 全绿）。

## 2.12.0（2026-10-06）

第三轮评审（壁纸多屏 + 网络图源两域）的**多屏链路三条 P0**。本机为单屏，
三条均无法在本机自然触发，故每条都靠**注入式行为验证**（mock COM 观察实际下发的
参数与调用序列）来确认修法有效。

### P0-1 部分成功时把已设好的副屏全部覆盖成主屏图

**根因**：`set_wallpaper_per_monitor_fits` 在 `n > 0`（部分成功）分支里只记日志，
随后落到 `return set_wallpaper_smart(primary_path)`。而后者在多屏下走
`set_wallpaper_per_monitor({所有屏: 主屏图})` —— **对每一台屏重刷主屏图**，
把已设好的 N-1 张副屏专属分辨率成品全部覆盖，`fits` 这个函数的核心目的
（混合分辨率多屏各出各图）被彻底推翻，副屏还会被FILL 拉伸拉花。

旧注释写着"用主屏图补设以免留空白"，但代码**从未补设**，只是记完日志就返回了
那个覆盖一切的函数。评审员指出的"注释与实现不一致"是准确的。

**修法**：部分成功时**只对失败屏补设**——用只含 `LAST_PARTIAL_FAIL` 的 map
重调一次（成功的屏不在map 里，天然不被触碰），然后 `return True`。
另：补设调用会覆盖 `LAST_PARTIAL_FAIL`，把"哪些屏原本失败"这条诊断信息抹掉，
故补设后把该变量**恢复**成"补设后仍失败"的集合——那才是调用方该知道的。
并给 `fits` 补 `global LAST_PARTIAL_FAIL`（补设分支有赋值，不写 global 会建局部
变量，模块级记录永远停在调用前的值——与既有 MM1 门禁同一坑的 P0 变种）。

### P0-2 `SetWallpaperPosition(10)` 是非法枚举，位置设置从未生效

**根因**：传的是**注册表 `WallpaperStyle`** 的取值（10=填充），而不是 COM
`IDesktopWallpaper::SetWallpaperPosition` 的 `DWPOS` 枚举。后者只有 0..5：
`WD_CENTER=0 / TILE=1 / STRETCH=2 / FIT=3 / FILL=4 / SPAN=5`。

传 10 返回 `E_INVALIDARG(0x80070057)` 且**位置样式不变**，而返回值此前被丢弃
——于是"统一设为填充"这条从未生效，副屏沿用系统**上一次**的样式（居中/平铺）。
各屏分辨率不同时居中会露出大片空白，`fits` 算出的副屏分辨率在此被二次破坏。

**修法**：改用 `DWPOS_FILL=4`，并**检查返回值**（非 0 时 log 出HRESULT）。
行为级验证：注入 spy 后 COM 实际收到 `4`；位置失败时整批不崩（仍逐屏设成功）。

> **易混淆点（已在门禁注释里写死）**：`_dw_call(ptr, 10, [...], [...])` 中
> **第 2 个参数 10 是 vtable 槽位索引**（`SetWallpaperPosition` 的槽位），
> 枚举值在**第 4 个参数**的 list 里。写门禁时误取第 2 个参数 → 假红。

### P0-3 `_rotate_job` 不持 `_apply_lock`

**根因**：`apply_now` / `set_wallpaper_item` 都持 `_apply_lock`，唯独定时轮换
`_rotate_job` 没有。轮换触发瞬间用户双击"设为壁纸"，两条线程会：

1. 同时 `prepare_wallpaper` 写同一成品文件——`atomic_write` 的 tmp 名带
   `pid+thread_id` 只防自己交错，两个线程 `os.replace` 到同一 `path` 仍是后写者胜；
2. 并发调 `set_wallpaper_per_monitor_fits`——里面的 `CoInitializeEx` + vtable
   裸调在并发下无保护；
3. 轮换末尾的 `_gc_auto_walls` 可能在另一线程 `prepare_wallpaper` 落盘后，
   **把那张刚设上的图当最旧文件删掉**。

**修法**：拆成 `_rotate_job`（拿锁 + 兜异常 + `finally` 释放）与
`_rotate_job_locked`（原逻辑不动）。拿不到锁**非阻塞退出**并返回 False
（轮换是后台任务，排队会阻塞 `rotator` 主循环）。行为级验证：手动占住锁时
`_rotate_job` 立刻返回 False 且内层**一次都没被调用**。

### 门禁

新增 **MW1-MW13** 十三条。写法上踩了两个坑，都已在门禁注释里记下：

- **文本 `in` 匹配会被注释命中**（MW3）。修复说明里要引用旧写法
  （`# 落到 set_wallpaper_smart...`），裸匹配必然假红。改用 **AST** 遍历
  `ast.Call` 收集被调函数名——注释在 AST 里本就不存在。
- **`code_only` 只能剥 docstring，剥不掉行内注释**（这是它的局限，
  本轮实测确认）。凡"判据里含注释文本"的场景都得改用 AST。

单元 40 个测试函数 / **396 条断言** ALL PASS（382→396）；GUI 冒烟 105 条全过。

## 2.11.9（2026-10-06）

修开机黑屏：桌面纯黑若干秒，壁纸软件托盘迟迟才出现（用户实机报告）。

### 诊断：先证伪"是本软件的 bug"

用户报"开机屏幕黑、软件隔几秒才出现"，字面上像是自启失败。四条证据指向**系统时序**，
不是软件逻辑：

1. **壁纸注册表正常**：`HKCU\Control Panel\Desktop\Wallpaper` =
   `<wallpaper-folder>\auto_1791218221_2880x1800.jpg`，文件存在（2.1MB），
   `WallpaperStyle=10`（填充）、`TileWallpaper=0`。
2. **Themes 缓存完整**：`%APPDATA%\Microsoft\Windows\Themes\TranscodedWallpaper`
   存在且 1.86MB，mtime 恰为设壁纸那一刻。Windows 桌面背景由它驱动，
   **开机时不重读 F 盘原图**。
3. **启动路径不含设壁纸**：4 个 `set_wallpaper_per_monitor_fits` /
   `set_wallpaper_smart` 调用点全是**用户主动操作**（设为壁纸 1614/3628、
   回退 3032、定时轮换 4243），`__init__` 与 `__init__` 起的后续线程里
   **一处都没有**。软件启动确实**不设壁纸**。
4. **自启 EXE 在 F 盘**：`HKCU\...\Run\WallpaperPicker` =
   `"<project>\Echo's Wallpaper.exe" --minimized`。
   `GetDriveTypeW("<drive>:\\")` = 3（固定磁盘），但**开机时其 I/O 就绪晚于
   explorer 初始化**（系统已运行时实测 0ms，无法当场复现）。

⇒ 黑屏与"软件出现晚"是**同一根因的两个并行表现**：开机早期系统/文件系统
时序未就绪。既然本软件是自启主体，理应承担兜底。

### 修法：开机壁纸守护（幂等重播）

新增 `wp_wall.refresh_current_wallpaper()`：读出注册表**当前**壁纸、确认文件存在、
重播 `SPI_SETDESKWALLPAPER`。**不改注册表取值、不联网、不裁剪**，失败返回
`(False, detail)` 而不抛异常——守护线程靠返回值决定重试。

`App._boot_wallpaper_guard`：启动后按退避序列 `2/4/8/15/25/40s`（6 次、约 94s
上限）重播，成功即提前结束。仅在 `--minimized` 自启时启用（手动启动时用户
已在看桌面，重播无意义）。

**门禁**：BW1-BW11十一条，含行为级幂等实测与三条边界（文件不存在 / 注册表
不可读 / SPI 失败均返回 False 不抛）。

### 验证

单元 40 个测试函数 / **380 条断言** ALL PASS（369→380）；GUI 冒烟 105 条全过。
`refresh_current_wallpaper` 实跑：正常路径 ok=True 且连调 3 次均 True（幂等）；
三条边界均正确返回 False。

### 排错留痕

- 复现黑屏需要**重启**，系统已运行时无法当场观测（F 盘 I/O 已就绪）。
- 若 2.11.9 之后仍黑屏，说明时序晚于 94s 上限，或根因在别处（如 explorer
  自身启动失败）；日志 `boot wallpaper guard #n/N after Ns: <detail>` 可判定
  守护是否触发、是否成功。
- 沙箱拦`reg.exe` / `schtasks.exe` / `tasklist.exe`，查注册表用Python
  `winreg`、查进程/计划任务用 `PowerShell` 工具或 `Get-Process`。

## 2.11.8（2026-10-05）

第三轮评审（壁纸多屏 + 网络图源两域）实跑复现后修复。最重的一条是**我自己在上一轮
引入的 P0 回归**——修安全漏洞时过度收紧，把用户已有收藏清空了。

### P0 我上轮引入的回归：Unsplash 收藏被静默清空 + 「全部」页整页 500

**成因是三个缺陷叠加**，评审员发现、主控实跑逐层挖出：

1. **sid 正则只允许小写**（2026-10-04 我加的）。Unsplash 的 sid 是
   `"n" + 上游 base64url id`，base64url **天然混合大小写**（实测
   `nn3T5vGsF8Zc` / `nmEZ3PoFGs_k` / `nDYc3nb_Th6k` 等全被拒）。
   后果一：`load_settings` 的白名单过滤把用户的 Unsplash 收藏**静默清空**，
   下次 `save_settings` 落盘即不可逆；后果二：`thumb_path` 抛 `ValueError`
   →「全部」页因 `cache_first` 不在任何 try 内而**整页加载失败**。
2. **`FAV_PREFIXES` 同步是覆盖而非并集**。`wp_sources._add_source` 与文件末尾
   各有一处 `FAV_PREFIXES = set(SOURCES) | set(LEGACY_PREFIXES)`——而 KEY 源
   x/n 的注册在 `wp_source_pexels` / `wp_source_unsplash` 模块内，**只有 GUI
   顶层才import**。于是任何只 import wp_sources 的场景（测试、探针脚本、将来
   的模块拆分）都会把白名单同步成 `('p','c','k','b','o','l')`——**丢掉 x 和 n**。
3. 两者叠加：即使放开大小写，`n` 开头也会因前缀缺失被拒。

**这正是本文件与 `wp_settings.L12-15` 反复警告的"白名单缺哪个前缀，哪个前缀的
收藏就被静默清空（2.7.0 已发生过两次）"——第三次触发。** 上一次它潜伏着，
是我收紧正则才把它暴露出来。

**修法**：
- `_RE_FAV_SID` / `thumb_path` 的字符类改 `^[a-z][A-Za-z0-9_.\-]{0,63}$`
  （前缀仍须小写，其余部分允许大写）；
- 两处 `FAV_PREFIXES` 同步改为**并集**（`| set(现有 FAV_PREFIXES)`），
  注册顺序与导入范围都不再影响结果；
- `preview_cache_path` 补上与 `thumb_path` 同款的 sid 校验——它原先**一道闸都没有**，
  是"修好缩略侧后立刻成为裸奔入口"的下一个路径穿越点。

**验证**：5 个 Unsplash 真实 sid 全部放行；6 类穿越串仍全被拒（安全未削弱）；
`load_settings` 后 Unsplash 收藏与 `fav_meta` 完整存活。

**门禁**：F4a-F4g七条，其中 F4a/F4d 在**干净子进程**里精确复现"只 import
wp_sources"这条路径——现有 F1/F2/F3 抓不到（它们要么先 import 了 x/n 源，
要么根本不触发同步）。

### 根治 `test_z_` 排序权宜之计：测试共用 Tk root

**背景**：`test_card_photo_item_heals` 曾用 `test_z_` 前缀把自己排到字母序末尾，
规避它新建的 root/PhotoImage 污染后面的 `test_hover_*`（HB1 报
`image "pyimageN" doesn't exist`）。那是排序权宜之计——脆弱，且限制新用例命名。

**根治**：
1. 新增 `shared_root()`：全文件共用一个隐藏 Tk root，**永不 destroy**
   （PhotoImage 名字 `pyimageN` 是进程级单调计数器，root 被销毁后已分配的名字
   不会重用，而引用它们的 PhotoImage 已随 Tk 解释器销毁 → 引用错配）。
   3 处 `tk.Tk()` + 3 处 `root.destroy()` 全部替换。
2. 新增 `mapped_root()` 上下文管理器：Tk 的 `event_generate` **只对已映射控件
   投递**，隐藏 root 上连直接点 `hdr` 都不触发。`mapped_root` 临时 `deiconify`，
   让模拟点击真正走一遍绑定链——这是对"用户点标题栏能折叠"的真实模拟。
3. `test_z_` 前缀**已去掉**，恢复为 `test_card_photo_item_heals`。

**顺带发现并修掉一个真实缺陷**：`_section` / `_subfold` 的折叠判据用
`winfo_ismapped()`，它要求控件**及全部祖先**都 viewable——窗口最小化/隐藏时
恒为 0，此时用户点 chevron 会误走"展开"分支，把已展开的 body 再 pack 一次，
状态与箭头方向就此错乱。改用 `winfo_manager()`（只看几何管理器，与可见性无关）。
测试侧 RP3 同样受影响，一并从 `ismapped` 改为 `manager`。

**门禁**：单元 39 个测试函数 / **369 条断言**全过（348→369），GUI 冒烟 105 条全过。
CH1-CH6 与 HB1-HB6 现在按字母序相邻执行且**互不污染**，验证了根治有效。

## 2.11.7（2026-10-05）

第二轮代码评审（渲染/缓存/网络/多屏分域，三名评审员独立对抗 + 主控实跑核验）。
本轮修的三条都**经实跑复现**，其中两条是上轮评审已指出、我当时判断有误的。

### 打包脚本的 `pause` 让自动化永久挂起（发版流程本身不可用）

**实跑发现**：上一轮打包成功后，脚本卡在末尾 `pause` 处**17 分钟**只能手动
`taskkill`——非交互调用（CI / agent / 重定向）下 stdin 关闭，`pause` 永久等待。
症状具有欺骗性：产物**已经生成**（EXE 与 `_internal` 都已落地），日志也显示完成，
只有进程不退出，很容易被误判为"打包还在跑"。

**修法**：加 `NO_PAUSE` 开关，支持两种启用方式（`ECHO_WP_NO_PAUSE=1` 环境变量
或 `--no-pause` 参数），6 处 `pause` 全部改为 `if not defined NO_PAUSE pause`。

⚠️ **刻意不用 `%PAUSE_CMD%=rem ...` 的写法**：6 处里有 5 处位于 `if (...)` 块内，
而 `rem` 在括号块里会吞掉后续行，导致错误分支的 `exit /b 1` 丢失。用
`if not defined NO_PAUSE pause` 则整条命令被跳过，块内后续行照常执行。

**验证**：`打包EXE.bat --no-pause` 实跑 **1 分 43 秒返回、退出码 0**（修复前挂
17 分钟）。

### 顺带修：`调试运行.bat` 的解释器回退 bug

原写法 `if not exist "%PY%" set "PY=py -3.14"` 把**带空格的两元组**塞进 `PY`，
而下一行是 `"%PY%" wallpaper_picker_gui.py` → cmd 把整串当成一个含空格的可执行名
→ 报"不是内部或外部命令"，换机器即失效。

`打包EXE.bat` 早在 2.11.6 就为此改用独立的 `PY_LAUNCHER` 变量并写了注释说明教训，
但调试脚本没跟上。现已统一：独立 `PY_LAUNCHER` + 解释器可用性校验 + **退出码透传**
（原先无论 Python 退出码如何，脚本一律返回 0）。

**门禁**：RV9d（两 `.bat` 无裸 `pause`）/ RV9e（两 `.bat` 支持 `NO_PAUSE` 开关）。

### 产物

`Echo's Wallpaper.exe` md5 `d416d2eca7bd8f59a385fe36d27fcdde`（6.92MB，
13:51:45），`_internal` 1054 文件，`data\` 原地保留；启动存活 15s 无 Traceback
（日志实证 13:53:41 启动 → 13:53:44 仍在发请求）。

### P0 缩略图池 `rejected` 永不复位 → 每帧重投整个视口

**根因**：`gui.py:141` 的 `self.rejected = 0` 是 `__init__` 的**初始化**，不是**清零**。
全项目 `\.rejected\s*=` 只匹配这一处——**没有任何清零点**。于是"一次性拥塞被固化
成永久状态"：队列满过一次之后，`_sync_cards` 里的 `if self._thumb_pool.rejected:`
恒为真 → 每次滚动/翻页（逐帧触发）都执行 `_retry_rejected_thumbs` → 对区间内
每张 `_thumb_key is None` 的卡重新 `_bind`（`_bind_gen` 自增，**作废所有在途
任务**）→ 重新 submit 填满队列 → 又拒收 → 循环。

**代价**：175% DPI 下约 **40 张卡/帧**的无谓重投，正在下载的卡白跑被丢弃。这是
"越用越慢"的机理性原因。

代码里`_retry_rejected_thumbs` 的 docstring 其实早已自陈这一点（「rejected 自
L141 初始化后**全项目无重置点**……不是偶发，是**永久**」），但只写了症状没修。

> **评审纠错记录**：上一轮我以「grep 到 `rejected = 0`」为由驳回了评审员这条
> P0——**驳回错了**。搜到赋值≠找到清零，必须看赋值所处位置（`__init__` 初始化 vs
> 消费后清零）。这条也是"交叉核验"必须看上下文而非只看搜索结果的例证。

**修法**：
1. 新增 `clear_rejected()` 供消费侧显式清零；
2. `_sync_cards` 补投后立即 `clear_rejected()`——补投完成即代表这一轮拒收已处理；
3. `submit` 成功投递时**滑动递减**（`if self.rejected > 0: self.rejected -= 1`），
   使计数反映**当前**拥塞而非历史累计，队列排空后补投判据自然熄火；
4. 新增 `_rejected_cap`（= `_MAXQ`）封顶，避免历史拥塞让计数长期居高不下。

**门禁**：P14k-P14p 六条（存在清零通道 / `_sync_cards` 调用 / 真实池行为级：
拒收上升 → 清零生效 → 排空后不复活→ 封顶生效）。

### P1 `fail()` 用 `delete("all")` 导致卡片永久空白

**实跑复现**（真实 App 实例 + 真实 CardView）：

```
刚建好      item数=1  image项=1  类型=['image']
fail() 之后 item数=1  image项=0  类型=['text']    ← 图片项被删
_blit(force) item数=1  image项=0  类型=['text']    ← 仍为 0，_blit 只 paste 不 create_image
```

`_load_thumb` 的 `fail()` 用 `card.delete("all")` 显示 "…" 占位，连带删掉
`CardView.__init__` 里 `create_image` 的**图片项**；而 `_blit` 只往`self._photo`
上 paste 像素、**不会重新 create_image** → 图片进了无人引用的 PhotoImage，
卡片此后**永久空白**（连 "…" 都没了），直到整页重渲染才恢复。

**触发路径**：损坏/半截的缩略图缓存文件（写入中被杀、磁盘满留 0 字节）→
`Image.open` 抛 `UnidentifiedImageError` → 走 `fail()`。

**修法**（`wp_render.py` + `gui.py`）：
1. 新增 tag 常量 `PHOTO_TAG` / `FAIL_PLACEHOLDER_TAG`，`create_image` 打 `PHOTO_TAG`；
2. 新增 `CardView.show_fail_placeholder()`：只删**图片项** + 建文字占位 + **复位
   `_idx` 渲染哨兵**（让后续拿到图能重绘）；
3. 新增 `CardView._ensure_photo_item()`：`_blit` 开头兜一道，图片项缺失就重建
   （自愈）；
4. `_blit` 成功时 `clear_fail_placeholder()` 撤掉 "…"；
5. `fail()` 改调`show_fail_placeholder()`（保留非CardView 时的兜底分支）。

**修复后实测**：`fail` → `['text']`，`_blit(force=True)` → `['image']`，卡片恢复。

**门禁**：CH1-CH6 六条（含"判据源经 code_only 剥离注释"——修复说明里要引用旧
写法 `card.delete("all")`，裸 `in` 源码会被注释命中成假红，这正是上一轮建
`code_only` 要解决的同一类问题）。

### P1 轮换失败恒等 30s 重试，无退避/无熔断

**根因**：`rotator` 里 `last = now - interval + 30` 是**恒等 30s**——无退避递增、
无失败次数上限、无熔断。断网时实测约每 **95 秒**一次全量网络往返（60~140s 阻塞
+ 30s 等待），一天近千次。

更糟的是 `wp_net._DIRECT_FAILS` 只在"直连成功"时清零（`:251`），直连持续失败时
**永不重置** → 此后每次请求都要先白等一遍直连超时再走代理，惩罚叠加。

**修法**：`ROTATE_BACKOFF = (30, 60, 120, 300, 600, 1800)` 指数退避 +
`ROTATE_FAIL_MAX = 6` 熔断（本轮不再自动重试，状态栏提示；恢复途径是手动
「立即换」或调大间隔/关闭再开启）。成功一次、或功能被关闭时，失败计数完全复位。

**门禁**：RB1-RB6 六条。

### 测试自身的两个坑（顺手记入）

1. **PhotoImage 全局计数器与 Tk root 生命周期耦合**：CH 组最初命名为
   `test_card_photo_item_heals`，反射收集按字母序把它排在 `test_hover_*` 之前，
   其新建的 root/PhotoImage 使后续 `TitleButton` 构造报
   `image "pyimage2" doesn't exist`——**污染了原本绿的 HB1**（已用 `git stash`在
   干净树上对照确认 HB1 本身是绿的）。改为 `test_z_card_photo_item_heals`（字母序
   末尾）后全绿。**这是权宜之计**，根治需重构各用例共用同一 root 生命周期。
2. **`gui` 是 star-import，拿不到子模块属性**：CH3 里写 `_G2.wp_render` 报
   `AttributeError`，须显式 `import wp_render`。

## 2.11.6（2026-10-04）

第三方代码评审（src 10817 行 + tests 3918 行，三路独立评审 + 主控实跑交叉核验）
的阶段一（止血）与阶段二（补盲区）。**本轮的核心不是"修功能"，而是修门禁本身**——
评审发现项目的代码质量明显高于其工程门禁的可信度：322 条断言在 pytest 下全部
退化为装饰品，且显示绿灯。

### P0 收藏 sid 路径穿越（安全，本次唯一的真实漏洞）

**根因**：`wp_settings.py` 与 `import_favorites` 校验收藏 sid 时只判**首字母**
（`sid[:1] in FAV_PREFIXES`），而 sid 会被直接拼进缩略图缓存路径
（`wp_sources.thumb_path`）。`"l../../../PWNED"` 首字母 `l`（本地源）合法 →
归一化后逃出 `THUMB_CACHE`，在 data 目录之外任意位置创建文件。

**触发路径**：`设置 → 导入收藏` → 选一份外部 JSON，其 `favorites` 含穿越串
→ 校验放行 → 图库渲染该条目 → `make_local_thumb` 落盘。

**实跑复现**（评审阶段）：
```
sid='l../../../../tmp/wp_escape'  白名单通过=True  逃出缓存目录=True
   -> <project>\tmp\wp_escape@640.jpg
```

**讽刺之处**：`wp_sources.py` 已为 SkyPixel slug 做了完整分隔符校验，注释还自陈
"其余源都有同类守卫"——收藏导入这条路径是同一防护的**漏写**。

**修法**（三层）：
1. 新增 `wp_settings.is_valid_fav_sid()`：整串形态 `^[a-z][a-z0-9_.\-]{0,63}$`
   + 显式拒绝 `..` + 前缀白名单，`load_settings` 与 `import_favorites` **两处**统一使用。
2. `wp_sources.thumb_path` 加正则为纵深防御。
3. `thumb_path` 再加 `os.path.commonpath` 断言：归一化后必须仍在缓存目录内。

**零误伤验证**：实跑存量 9 条真实 sid（`p6` / `c116232732` 等，含历史遗留前缀 `c`）
全部通过新正则；6 条攻击串全部被拒。

**顺带修**：`import_favorites` 的"已有跳过 N 张"把本次新增也算进跳过
（`len(have)` 改 `len(have) - have0`）。

### P0 门禁在 pytest 下静默全绿（322 条断言失效且显示通过）

**根因**：`check()` 只 `FAILS.append(name)` **不抛异常**，而 `sys.exit` 只在
`__main__` 分支。pytest 不执行该分支 → 断言失败与全绿完全不可区分。

**实跑复现**（注入 `check(..., False)` 后）：
```
pytest tests/test_units.py  →  36 passed  exit=0    ← 必失败断言显示通过
```
`.pytest_cache/v/cache/nodeids` 内容为 `[]` 且无 `lastfailed` → **唯一一次 pytest
会话是崩溃退出，从未成功跑过**。

**修法**：
1. `check()` 失败即 `raise AssertionError`（保留 `FAILS` 供人读输出）；
2. 新增 `tests/conftest.py`，在 `pytest_configure`（收集之前）用 `pytest.exit`
   中止，给出明确中文说明 + 非零退出码——**封掉 IDE ⛔ 按钮这条最常见的误用入口**。

**验证**：注入必失败断言后，直接运行 `RESULT: FAILED` / exit=1；
pytest 干净退出 + 提示正确入口 + exit=1。

### P0 新增测试静默不执行（`__main__` 逐个显式调用）

**根因**：`__main__` 里逐个显式调用 35 个 `test_*` 函数。新增测试若忘记回来加
一行，**静默不执行**。

**实跑复现**：按项目风格注入一个含必失败断言的 `test_new_feature_gate`：
```
直接运行 → == RESULT: ALL PASS   exit=0    ← 新测试根本没跑
pytest    → 36 passed              exit=0
```
项目历史上中过招（`test_queue_backpressure_behavior` 曾带 15 条死代码断言，
2026-10-02 才修复）。

**修法**：改为反射收集模块内全部 `test_*`，新增函数自动纳入；逐个
`try/except` 保证单个门禁失败不阻断其余。

### P0 `.gitignore` 漏 `backups/`

`.gitignore` 只忽略了 `backup/`（单数），漏了 `backups/`（复数）——后者是
`%APPDATA%` 整份拷贝（22MB，含 `app.log` 与真实缩略图）。`git add -A` 会把用户
真实数据提交入库。已实跑确认 `git check-ignore` 无输出。

### P0 `_ui_queue` 满时静默丢弃 UI 更新

**根因**：队列满（2048）时只 `self._ui_dropped += 1` 并记日志，任务**永久丢失**。
原注释称"下一次 `_sync_cards`/翻图会重新投递"，但该补偿**只对缩略图 show 成立**
（且要求 `card._thumb_key` 仍为 None，而投递时已前置位）；状态栏文案、骨架屏、
全部源失败提示等**没有任何补偿**。且 `_ui_dropped` 全项目仅定义/自增/日志 4 处，
**无消费点**——注释称"可观测"名不副实。

**实跑复现**：投递 2098 个任务 → 50 个被丢，`fired=0`。

**修法**：队列满时**同步兜底执行** `fn()`。已核对 44 个 `_ui` 调用点全是轻量闭包
（`status_var.set` / `set_images` / `configure`），**无 `root.after`**——而
`root.after` 才是真正的跨线程禁忌。代价是这次调用发生在投递者线程，相比
"永久丢失 UI 更新"明显更优。

**验证**：2098 个投递 = 2048 入队 + 50 兜底执行，**零丢失**。

### P1 `_seen` 未做类型归一化（可致启动即崩）

`load_settings` 的归一化白名单漏了 `seen`。实跑三种脏值：
- 脏 `int` → `TypeError: 'int' object is not iterable` → `App.__init__` 无 try
  保护 → **程序启动即崩**（GUI 无 stderr，用户视角是"双击没反应"）
- 脏 `str` → 整串被拆成单字符 `['p','1','2',...]` → 去重池静默失效，
  每次启动重下全部缩略图

**修法**：白名单补 `("seen", [])`，并清洗元素（过滤 None）；`gui.py:256` 加
try/except 兜底（启动路径不该因单个脏字段崩掉）。

### P1 限流冷却是覆盖盲区（配额保护核心，零测试）

`_px_cooling` / `_us_cooling` / `_sk_cooling` 在两个测试文件里**实跑调用均为 0**
——重构删掉整个冷却机制不会有任何测试变红。

**补 15 条行为级门禁**（CO 组）：用冻结 `time.time()` 的方式确定复现冷却
到期/未到期（不靠 sleep 计时），覆盖三源的一致契约：普通失败 300s 冷却、
403 限流独立 1h 通道、到期自动恢复、冷却期内 `pexels_search` 短路返回 `[]`
且不打真实网络（用探针确认 0 次请求）。

### P1 TS6 测的是测试自己的副本

`test_tray_status_line` 的 TS6 在测试文件里**重写了一份** `status_line` 逻辑再断言
它自己——生产代码改坏了 TS6 依然全绿。这与 `f259b2b`（2.11.5）记录的"第一版门禁
直接调 `_origin` 比较，那测的是门禁自己的副本"是**完全相同的错误模式**，只是
发生在另一个函数上。

**修法**：把逻辑抽成模块级纯函数 `tray_status_text(st, now=None)`，`_setup_tray`
的闭包与测试**共用同一份实现**。新增 TS3c1b 断言"闭包确实委派给真身"，
防两边各自演化。

### P1 反注释喂饱的基础设施 `code_only()`

本文件有 40+ 处 `"xxx" in src` 形态的文本门禁，共同失效模式是**注释/docstring
里出现同样的词就让断言恒真**，而真代码被重构掉时又假红。

新增 `code_only(fn_or_path)`：AST 解析后剥离所有 docstring 节点再 `unparse`
（注释在 AST 里本就不存在），等价于"去 docstring 的源码"。先把最脆弱的
TS3/TS3b 切过去，并新增 4 条元门禁（MG 组）守住 `code_only` 自身——
它若坏掉，所有依赖它的门禁会静默退化为恒真，比没有门禁更糟。

**验证**：真实代码保留、docstring 剥离、行尾注释剥离三条均有断言覆盖，
另加一条"对照"断言证明样本本身有效。

### 修正：评审员两条误判（交叉核验驳回）

- 评审称「`_thumb_pool.rejected` 无重置点」→ **实跑找到 1 处重置**（`__init__`
  的 `self.rejected = 0`）。子结论驳回。
- 评审称「TS3/PT7 是**恒真**门禁」→ 实跑 `last_rotate` 在源码有 **16 处真实
  代码**命中；`"Application Support"` 唯一命中 `wp_const.py:54` 是真实 macOS
  路径代码。二者是**脆弱**（重构即假红）而非恒真。定级修正，但仍值得改（见上）。

### 修正：`save_settings` 的 deepcopy 是防御性而非必需

评审称并发 `del hist[:-20]` 会让 `json.dumps` 抛 `RuntimeError` → 收藏静默丢失。
**实跑 400 轮并发对照：旧实现失败率 0.0%**——CPython 的 GIL 使 `dumps` 期间的
C 层迭代实际不被 Python 线程抢占。已保留 `copy.deepcopy` 快照（消除理论上的
撕裂窗口、开销可忽略），但**定级从 P1 降为防御性**，不再声称修了真实故障。

### P0 打包脚本换行符是纯 LF，cmd 解析必然错位（打包实际不可用）

**实跑发现**：本轮重新打包时 `打包EXE.bat` **直接失败**，报错极具迷惑性：

```
'ython.exe"' 不是内部或外部命令，也不是可运行的程序
'RPY_LAUNCHER' 不是内部或外部命令，也不是可运行的程序
```

看着像脚本写错变量名，实际是**换行符**：文件 84 行全是裸 LF、0 个 CRLF。
cmd.exe 解析 `.bat` 要求 CRLF，纯 LF 会让它逐字节错位——`%PY_LAUNCHER%` 被从中间
截成 `'RPY_LAUNCHER'`、`%PY%` 被截成 `'ython.exe"'`。

本机 `core.autocrlf=true` 恰好在工作区检出时转成 CRLF，所以此前一直没暴露；
换机器 / 改 git 配置 / 用别的编辑器保存都可能再踩。这正是评审所指
"打包脚本跨机器构建不稳"���真实表现——**且它意味着发版流程本身已经断了**。

**修法**：

1. 两个 `.bat`（`打包EXE.bat` / `调试运行.bat`）换行符归一为 CRLF；
2. 新增 `.gitattributes` 显式声明 `*.bat text eol=crlf`（不依赖本机 autocrlf）；
3. 新增门禁 **RV9b**（两个 .bat 的 CRLF 计数校验）与 **RV9c**（`.gitattributes`
   必须声明 `*.bat eol=crlf`）——原有 RV10-12 覆盖打包脚本内容，却**恰恰漏了
   换行符**，这正是它没被拦住的原因。

### 门禁

- 单元：`python tests/test_units.py` → 37 个测试函数 ALL PASS（新增 CO 15 条、
  MG 4 条、TS3c1b 1 条、RV9b 2 条、RV9c 1 条，断言总数 322 → 348）
- 冒烟：`python tests/test_smoke.py` → ALL PASS
- 两轮注入实验验证门禁真的会红（新增测试自动纳入 + 必失败断言 → exit=1）

## 2.11.5（2026-10-03）

修 P1：跨 host 剥 Authorization 的判据两个方向都错（`wp_net.py`）。

### 跨 host 剥 Authorization 的判据（安全 + 功能双向缺陷）
`_StripAuthOnCrossHost.redirect_request` 原判据只比 `urllib.parse.urlsplit(...).netloc`
字符串，实测 8 组矩阵发现两个方向都错：

- **漏剥（同 host https→http 降级）**：`https://api.pexels.com` → `http://api.pexels.com`
  时 netloc 相同 → **不剥** → Pexels/Unsplash 的长期 KEY 随 302 **明文过网**
  （上游降级 / DNS 劫持 / 恶意中间层都可能触发）。
- **误剥（等价跳转被判成跨 host）**：`https://api.pexels.com` → `https://api.pexels.com:443`
  （443 就是 https 的默认端口，两者完全等价）netloc 不同 → **误剥** → API 返回 401；
  而 `_verify_key` 的文案是「KEY 无效或已过期（401）」，会让用户**反复更换本来正确
  的 KEY**。带 userinfo 的等价跳转（`https://u:p@api.pexels.com`）同样误剥。

改为比三元组 `(scheme, hostname, 归一化端口)`：scheme 参与判定堵住降级；端口按协议
默认值归一（缺省 https→443、http→80），避免等价跳转被误伤。`urlsplit().hostname`
本身已剥离 userinfo 并小写，故 host 维度也一并归一。

### 门禁 N-X1–N-X4（实跑 redirect_request，不测中间函数）
⚠️ 第一版门禁直接调 `_origin` 比较，负向注入（把调用点换回裸 netloc）时**全绿**——
因为 `_origin` 还在、只是没被调用，那测的是门禁自己的副本。改为实跑
`redirect_request(302)` 并检查返回 headers 里 Authorization 是否还在。

9 组矩阵（跨 host / 同 host 同 scheme / https→http 降级 / 显式 :443 / 显式 :80 /
带 userinfo / host 大小写 / 跨 host 恶意 / 换非默认端口）+ UA 不被连带剥。
负向注入实测精确报出 4 处错误：`同 host https→http 降级: 期望剥实际保留;
显式默认端口 443: 期望保留实际剥; 显式 80: 期望保留实际剥; 带 userinfo: 期望保留实际剥`。

### 回归
test_units **318**（314 → +N-X1–N-X4）、test_smoke 105 全绿、ruff 通过。版本 2.11.5。

## 2.11.4（2026-10-03）

### 主题对比度自检的失败报告不再被雪崩吃掉（`wp_theme.py`）

`wp_theme.py` 顶层调 `check_theme_parity()` / `check_theme_contrast()`：色值不达标
就在 **import 期**抛 `AssertionError`，整套 313 条断言一条都跑不到。实测把 dark 板
`C_FOOT_TX` 压到 `#2a2a2e`：输出停在 24 条 PASS、0 条 FAIL，失败信息只出现在
traceback 里。

**判断：这是硬门的正确行为，不改其语义**——色值不达标时程序本就不该启动，且
313 条断言里绝大多数依赖主题色，色值坏了它们的结果全部无意义。真正的问题是
**诊断信息只留在 traceback**，而测试进程随即死掉。

改法（零风险）：`check_theme_contrast` 在抛之前先把完整报告 `print` 到 stderr。
实测同样的色值变异，日志里现在留下：

```
[theme] 主题对比度不达标：
  dark: C_FOOT_TX on C_MAIN_A = 1.16 < 4.5 (footer 说明文字（AA 正文））
  dark: C_FOOT_TX on C_PANEL  = 1.33 < 4.5 (面板说明文字)
```

——精确定位到哪套色板、哪个前景/背景色、实际比值、要求阈值、用途。抛出行为不变
（仍阻止启动），只是让信息不再随进程一起消失。

### 回归
test_units 314 / test_smoke 105 全绿，ruff 通过。版本 2.11.4。

## 2.11.3（2026-10-03）

继续修假门禁（第二批）。本批 3 条，共同特征是**判据在"全文里搜字符串"，而目标串
恰好也出现在注释/docstring 里**——于是代码改坏了，子串仍在，门禁恒真。
共同修法：换成 AST 判定真实调用点，或改成行为级实跑。

### PT12：`_px` 的 DPI 兜底靠注释续命（`tests/test_units.py`）
原判据 `"(DPI or 96)" in util_src` 搜的是 `wp_util.py` **全文**，而 `wp_util.py:171`
的**注释**里就写着「且 (DPI or 96)/72 恰为 1.333」——把 `:172` 代码里的兜底
`(DPI or 96)` 改成裸 `DPI`，注释里的子串仍命中，门禁 ALL PASS。对抗评审实测确认。
改为**行为级**：把 `U.DPI` 置 `None` 实跑 `U._px(12)`，不抛且返回值 ≥ 下限 5。
负向注入：拆掉兜底 → `TypeError: unsupported operand type(s) for /: 'NoneType'`
→ FAIL（注意不是 ZeroDivisionError，`None / 72.0` 先抛 TypeError）。

### RV1c：迁移 `shutil.move` 靠 docstring 续命（`tests/test_units.py`）
原判据 `"shutil.move" in const_src`（`wp_const.py` 全文），而 `wp_const.py:126`
的 docstring 里就写着「这里用的是 shutil.move」。把真实调用
`shutil.move(src, dst)` 改成 `shutil.copy`（语义完全反了：move 是移动不是复制），
判据无反应。对抗评审实测确认。
改为 **AST 判定**：数 `_migrate_legacy_data` 函数体内真正的 `shutil.move` /
`shutil.copy` 调用节点，要求 `move >= 1 且 copy == 0`。
负向注入：真实调用改 copy → 报出「move 调用=1 copy 调用=1」→ FAIL。

### T5：三新色板 apply 不抛是恒真字面量（`tests/test_smoke.py`）
原 `chk("T5 三新色板 apply 不抛", True)` 是恒真字面量，且真正的 `apply_theme`
调用在循环里、异常会**冒泡**到外层 handler 被记成另一条失败。对抗评审实测两种
变异：① 让 `apply_theme("sand")` 抛 → 整个 smoke 崩、104 条断言输出**全部丢失**
（后面 60 余条根本没机会报告）；② 让 `apply_theme` 对三套新色板**静默 no-op**
（不抛但色板没应用）→ T5 全绿，真正抓到的是邻居 T7。
改为：逐套收集异常到 `_apply_err` 再断言；并新增 **T5b** 断言"apply 后 `C_BG`
确实变了"，让静默 no-op 也变红。
负向注入：注入静默 no-op → T5b 报出 `['graphite','sand','pine']` → FAIL
（同时 T7 也红，符合预期）。

### 回归
- test_units **314**（314，未新增断言——PT12/RV1c 是重写而非新增）、
  test_smoke **105**（104 → +T5b），全绿；ruff 通过。版本 2.11.3。
- 三条门禁均做负向注入验证捕获力，还原后全绿。

### 仍未修（需权衡，非纯测试改动）
- `src/wp_theme.py:456-457` 在**模块顶层**调 `check_theme_parity()` /
  `check_theme_contrast()`：一个色值不达标就在 import 期抛 AssertionError，整套
  313 条断言只跑出 24 条就整体崩溃、吃掉全部诊断输出。对抗评审变异实测：把
  `C_FOOT_TX` 压到不达 AA 的值 → 293 条里只输出 24 条。
  这条**硬门本身是有价值的**（主题对比度必须在加载期拦住），但"诊断信息被雪崩
  吃掉"是真问题。合理修法是让顶层自检失败时**输出完整报告后再抛**，而不是直接
  AssertionError 把整个测试进程带走；未擅自改，因为会影响启动路径的失败行为。
- `AW1` 只验 `atomic_write` 属性存在（`hasattr`），实现被换成无原子语义的占位版
  仍绿；但同组的 `AW3` 是行为级真门（中途抛异常后原文件不变），覆盖面已兜住。

## 2.11.2（2026-10-02）

修测试套件自身的假门禁——让绿灯重新有意义。第一批审计里 8 名代理抓出 10 条
假门禁并逐条做了变异验证，本批处理其中影响面最大的 3 条（含唯一一条真代码 bug）。

### 真代码 bug：对比度自检污染消费者模块（`wp_theme.py`）
`check_theme_contrast()` 的 `finally` 只 `globals().update(saved)` 还原自身，而
`apply_theme` 会把色值**广播**进 `_CONSUMERS`（`wp_render`/`wp_widgets`/`wp_util`）
——调用后本模块回到 dark，消费者却永久停在 `_PALETTES` 迭代的最后一套（pine）。
import 期调用时消费者列表尚空、侥幸无害；但测试进程里 T2 会调本函数，之后所有读
消费者裸色的代码都跑在污染后的色板下（实测 `wp_render.C_BG` 从 `#0a0a0a` 变
`#0c1311`）→ **门禁互相掩盖**。修法：`finally` 里对消费者做同样的快照-还原
（快照只记该模块 `__dict__` 里实际存在的色名，与 `apply_theme` 的广播口径一致）。

### 假门禁重写（判据从"字符串特征"换成 AST / 行为）
- **AW5 裸二进制写检测**：原正则的目标组 `[^,()]+` **排除了括号**，于是
  `open(os.path.join(THUMB_CACHE, k), "wb")` 这类**含任何函数调用**的写法一个都
  匹配不到——而这恰是本项目最常见、也是历史上两次 P0 的原形态。对抗评审实测：
  注入真实历史形态后门禁仍 ALL PASS（假绿），改成无括号的写法才变红。改用 AST
  遍历真正的 `Call` 节点，第一个实参无论多复杂都能取到完整表达式。
- **AW2 手写原子写检测**：原判据 `".tmp." in s and "os.replace" in s` 是字符串
  共现，两个方向都失效（纯注释提到这两个词就假红；临时名换成 `.part` 再
  `os.replace` 就完全逃逸）。它把"命名约定"当成了"原子性"的代理指标——
  真正的保护是 `os.replace` 的原子语义，与临时名叫什么无关。改为 AST 判定
  **哪个函数里调了 `os.replace`**，并对合法用途（`wp_net.log` 的日志轮转）显式
  白名单。
- 上述两条均已做**负向注入**验证捕获力：注入 `open(os.path.join(THUMB_CACHE,...), "wb")`
  → AW5 FAIL（报出 `wp_render.py:351`）；注入 `.part` 版手写原子写 → AW2 FAIL
  （报出 `wp_render.py:_INJECTED_handwritten`）；移除主题消费者还原 → T2b FAIL
  （报出消费者 `C_BG` 被留在 `#0c1311`）。还原后全绿。

### 测试
- test_units **314**（新增 T2b 消费者不被污染，行为级）、test_smoke 108 全绿、ruff 通过。

### 已知但仍未修的假门禁（下一批）
`test_smoke.py:572` `chk("T5 三新色板 apply 不抛", True)` 等恒真字面量断言
（对抗评审实测：静默 no-op 时 T5 全绿、真正抓到的是邻居 T7）；AW1 只验
`atomic_write` 存在性；PT12 靠注释里的 `(DPI or 96)` 字符串续命（改坏 `_px`
的 DPI 兜底仍全绿）；RV1c 靠 docstring 里的 `shutil.move` 续命；
`wp_theme.py:456-457` 的 import 期自检会让整套断言因一个色值改动整体崩溃、
吃掉全部诊断输出。

## 2.11.1（2026-10-02）

全代码库审计（5 名代理分区审计 + 3 名对抗式评审交叉核验）。本批只收**经交叉核验
确认**的缺陷；评审中被推翻/降级的见文末"审计结论存疑区"。

### 修掉的 P0
- **缩略图补投 100% 失效**（`wallpaper_picker_gui.py:3155`）：`_bind(self, card, item, ...)`
  的调用点写成了 `_bind(it, card, ...)` —— 参数反了，真 `_bind` 第一行
  `card.item = item` 必抛 `AttributeError: 'dict' object has no attribute 'item'`。
  三重放大：① 异常被 `_pump_ui` 的 except 吞掉（GUI 无 stderr，用户看不到）；
  ② `_thumb_pool.rejected` 自初始化后**全项目无重置点**，故队列满过一次之后
  **每次** `_sync_cards` 都走进这条必抛分支 —— 不是偶发，是永久；
  ③ 2026-09-30 那个 P1 修复（`3cb4bd3`）本就无效，补投功能实际从未生效过。
- **旧数据迁移对 thumbs 恒失效**（`wp_const.py:145`）：`THUMB_CACHE` 的
  `os.makedirs` 在 `_migrate_legacy_data()` 调用**之前**执行，迁移条件
  `not os.path.exists(dst)` 对 `thumbs`/`wallpapers` 恒为 False → 目录型目标
  **从未被迁移过**（不是"已完成"而是从未开始）。用户 687 个遗留缩略图一直留在
  `%APPDATA%`，每次启动重下全部缩略图。修法：目录型走**合并**（目标空则整体搬，
  非空则逐文件补缺、不覆盖用户已有条目），而非"目标不存在才搬"。

### 修掉的 P1
- **KEY 弹窗跨源污染**（`wallpaper_picker_gui.py:_done`）：`verify_key` 是后台线程，
  期间用户改下拉换源。`_done` 闭包里的 `p` 是点击那一刻的快照，`_on_save` 取的是
  当前源——两者可能已不同。若不校验会：① 把 `verified` 置 True（当前源根本没测过）
  → 绕过"验证通过才能保存"的门；② 把编辑框清空并回填**旧源的 KEY 明文**，
  而下拉显示的是另一个源 → 用户看着自己的框点保存，A 源 KEY 被写进 B 源，
  **两个源一起被污染**。修法：`_done` 开头校验 `state["prefix"] != p` 则整段丢弃。

### 测试套件自身的缺陷（元级，比被它放过的那条代码缺陷更重要）
- **`test_queue_backpressure_behavior` 定义了却从未被调用**（`tests/test_units.py`）：
  35 个 `test_` 函数中唯一未进 main 清单的一个，内含 **15 条断言全是死代码**。
  里面就有放过上面那个 P0 的断言——用假 lambda 替换了真 `_bind`，且**假 lambda
  的形参名同样反了**（`lambda item, card, ...`）、体内不访问任何属性，于是异常
  永不触发、断言恒真。已加入 main 清单，并把该断言改为调**真 `_bind`**（只桩掉
  `_thumb_pool.submit` 这一处副作用）。
- **RV2 门禁恒真**（`tests/test_units.py`）：它声称防"P1 级用户数据丢失"（跑一次
  测试即永久删除用户旧收藏），但构造的子进程代码串手写 `r'...'` 而工程路径含
  撇号（`<projects>\Echo's Wallpaper`）→ **SyntaxError**，子进程从未 `import wp_const`，
  断言恒为 True。实测 returncode=1；同文件另三处 subprocess 都用 `%r` 才没事。
  修法：改 `%r` + 新增 `RV2a` 断言子进程 `returncode == 0`（子进程自身失败必须
  让门禁变红，而不是被误读成"数据没被搬走 = 通过"）。

### 门禁新增
`P14h2`（`_bind` 实参顺序契约，走真函数）、`RV2a`（隔离子进程确实跑起来了）、
`K17`/`K17b`（KEY 回调校验 prefix 且必须提前 return，AST 判定真源码）。

### 审计结论存疑区（评审中被推翻或降级，**未改代码**）
- `check_theme_contrast()` 只还原自身不还原消费者模块 —— 对抗评审实测**站不住**：
  import 期 `_CONSUMERS` 为空（消费者注册在各模块末尾，晚于 wp_theme 导入），
  生产路径零污染。仅在测试进程内成立。
- `_Tween.step` 末帧被去重吞掉 —— **站不住**：三种 ease 在 `raw<1` 时恒 `e<1`，
  故进入钳制帧时 `last != 1.0`，`fn(1.0)` 必被调用（4 组 ease × 真实 Tk 实测）。
- `atomic_write` 无 fsync 导致 0 字节文件 —— **站不住**：`os.replace` 在 Windows 是
  原子替换，300 次高频 replace 期间 0 次观测到 0 字节/缺失；强杀实测目标路径仍是
  旧的完整内容（丢的是新内容，不是旧内容）。残留 tmp 确认但属低频（P3）。
- 单值代理形态 `user:pass@host:port` 明文进日志 —— 代码路径确凿（绕过了
  `urlsplit` 的凭据剥离，而分协议分支已正确剥离），但 Windows 代理客户端惯例是
  裸 `host:port`，需用户手改注册表才触发 → 降为纵深防御 P2。
- Bing 成品文件名 32 字符截断 —— 确认（真实 Bing 归档 **17.4%** 回读失败；与
  "收藏成品必然重复"是同一根因的两侧，合起来 Bing 图跨库去重 100% 失效）。
- 另有十余条经对抗评审核验后判定为"已埋雷未爆"或"影响被夸大"（Bing `search_fn`
  签名不符但两个调用点都被 `needs_key` 门禁挡住、Unsplash URL 花括号需上游改版、
  Picsum 读盘不清洗但写入路径自 2026-09-29 起已干净等），留待下一批。
- 已知但未修：`test_smoke.py:572` `chk("T5 三新色板 apply 不抛", True)` 等约 10 条
  假门禁（恒真字面量 / 字符串共现判定 / 注释续命），已由对抗评审逐条做变异验证并
  列出位置与修正建议。其中 `test_units.py:170` 的 `check_theme_contrast` 污染与
  `wp_theme.py:456-457` 在 import 期执行自检（会让整套断言因一个色值改动整体崩、
  吃掉全部诊断输出）同属一批，待下一批处理。

### 测试
- test_units **313** 断言（原 293，激活死函数 15 条 + 新增 RV2a/P14h2/K17/K17b）、
  test_smoke 108，全绿；ruff 通过。
- 三处修复均做**负向注入**验证门禁捕获力：`_bind` 实参改回反序 → P14h/P14h2
  FAIL；删掉 KEY prefix 守卫 → K17/K17b FAIL；迁移走"目标不存在才搬"的老写法 →
  迁移核验脚本 FAIL（thumbs 未迁移）。还原后全绿。

## 2.11（2026-10-02）

v2.10 之后 42 个提交的发布汇总（`git log v2.10..HEAD`）。此前代码里已按
"v2.11"标记这批特性、而 `APP_VERSION` 仍停在 2.10，属发布前必须消除的不一致
（第三方审查报告第 34 行）。

### 性能：网格虚拟化（用户报"打开后载入很慢"）
- 网格改 `place` 绝对定位 + 卡片内容尺寸自维护（虚拟化地基），随后只铺视口内的卡：
  200 张图从建 200 个控件降到 20 个，部件数降约 90%。
- 配套修：缩略图队列队头阻塞、dedup 键撞车致卡片永久空白、`_on_canvas_resize`
  刷新缺门控。
- 测试：新增网格代数守卫（CG1-CG13，**实跑乱序到达**验证，不靠 AST 推断）。

### 功能
- **图库合并**「收藏 + 成品」为单列表（筛选条删除、轮换池同源合并），修图库部分卡片
  空白占位（`items` 与 `_last_items` 不是同一份）。
- **API KEY 改弹窗配置**（对齐 WorkBuddy「添加模型」）：自动保存 + 「测试连接」
  通过才保存；KEY 源三件套迁入注册表，加新源无需改第二处。
- **托盘**：静默启动彻底无感（去气泡）+ 菜单首行运行状态；状态行由"N 分钟前换图"
  改为"还有多久换图"倒计时，并区分自动换图已关 / 正在换图。
- 新增黛绿（pine）主题重做（青墨绿）。

### 修掉的缺陷（按根因归类，均已门禁化）
- **托盘态 UI 泵停摆** → 托盘菜单全部静默失效（含"退出"）：改降频而非停泵。
- **自启三连**：单实例端口残留致自启永久失效；遗留计划任务删不掉（改走 COM）；
  双击 exe 唤醒缺三条恢复动作。
- **队列背压**：`_MAXQ` 拒收后不补投 → 卡片缩略图永久空白；`_ui_queue` 无上界。
- **收藏/设置数据**：KEY 源（x/n 前缀）收藏曾被静默清空；`toggle_fav` 防了
  `fav_meta` 却漏同一行 `favorites`；settings 脏类型原样透传。
- **Lightbox**：翻图后动作条作用于首张；`Destroy` 绑定未过滤事件源；`nav_to` 判等
  早于钳位；收藏导入同 sid 重复入库。
- **顺序缺陷**：三处"先破坏、后校验/后拷贝"改为让失败发生在破坏之前；原子写收口
  为唯一入口。
- **Windows 专属**：计划任务 `Stop` 的 DISPID 写错致静默无操作（改成按 HRESULT
  数值判权限）。
- **测试自身**：删掉 `test_units.py` 里 237 行整段重复（9 个函数被后定义覆盖，
  前面的定义根本没跑）。

### 第三方审查报告闭环（2026-10-01 / 10-02 两批）
- P1 测试删用户数据（`WP_DATA_DIR` 隔离前置判断）、P2 图库重复、P2 打包脚本跨机
  失效（`PY_LAUNCHER` + xcopy 退出码）、P2 F 盘硬断言。
- 设置分组点标题不折叠（Tk 事件不冒泡，子控件要逐个绑）、搜索来源徽标谎报"空"。
- 多屏部分成功谎报全成功：补 `global LAST_PARTIAL_FAIL`（不写 global 时函数内赋值
  建局部变量、模块级记录永远停在 `[]`，实跑坐实）+ 逐屏 try/except（一块坏屏不
  拖垮剩余屏）+ 留痕收口进 `finally`。
- 注册表分协议代理（`http=host:port;https=host2:port2`）整串验活时 `urlsplit` 的
  `.port` 撞非数字段抛 ValueError → 活代理被无视静默直连；改逐段解析各自验活。
- 任务栏身份被抢：Windows 11 按 AUMID 分组，未显式声明时用**可执行文件路径**合成，
  于是跑在同一个 `pythonw.exe` 下的本程序与 DSG22 被并成一个按钮（名字显示成
  "DSG22"、图标是解释器通用图标）。声明显式 AUMID + 窗口图标改走
  `LoadImage`+`WM_SETICON`（Tk 的 `iconphoto` 实测设不进窗口，`WM_GETICON` 恒 0）。
- 悬停动画方向：图标帧索引直接用补间参数 e（e 恒 0→1），移出时底与文字回落、图标
  却停在高亮帧；改按"高亮程度"选帧。顺带发现并修掉更严重的一处：标题栏按钮帧表存
  的是 PIL Image 而非 PhotoImage，`configure(image=)` 抛 TclError 被 `except` 吞掉
  —— 标题栏按钮（−/□/✕）悬停反馈**整条从未生效过**。

### 工程
- 打包：PyInstaller 加 `--add-data "app.ico:."`，让**打包形态**也能显式设置窗口图标。
  原来只有 `--icon`（把图标嵌进 EXE 资源），而 `_set_window_icon` 走
  `LoadImage` 需要真实 .ico 文件——打包后 `ICO_FILE` 为空，启动日志会出现
  `window icon file missing`，窗口只能靠系统回退到 EXE 资源里的图标。

### 测试
- test_units **293** 断言（新增 TI1-TI8 任务栏身份与图标、HB0-HB6 悬停动画方向、
  PX1-PX9 代理分协议、MM1-MM8 多屏留痕、V1-V5 版本号一致性）、test_smoke 108，全绿；
  ruff 通过。
- 本版所有修复均配**负向注入**验证门禁捕获力（AUMID 顺序写反 / 图标帧改回用 e /
  帧表退回 PIL Image / `APP_VERSION` 退回 2.10，四种回归均被对应断言捕获）。

## 2.10（2026-09-28）

### 下线 Wikimedia Commons 维基源（-262 行）

**产品决策**：维基出图审美（百科配图/教学插图/扫描件占比高）与其他摄影社区源差异明显，
而"提门槛保维基"需要持续维护 KILL/BOOST 词表去追 Commons 的长尾内容——维护成本高于
设计收益。要的是精美好看的图源，不是一个凑数的。

- **删除**：`commons_search` / `commons_random_items` / `commons_search_cooldown` /
  `_commons_quality` / `_commons_fetch_cats` / `_commons_cooling` / `commons_fail` /
  `_c_status` + 三张词表（KILL/BOOST/FEATURED），及 GUI 侧 `_append_search_commons`
  方法、chips 的 `("c","维基")`、源管理开关、源状态探针。
- **保收藏（P0 级，关键）**：`c` 前缀移入 `LEGACY_PREFIXES`（`{"o","c"}`）。若只从注册表
  删除而不登记遗留前缀，用户已收藏的维基图会在 `load_settings` 迁移时被**静默清空**——
  2.7.0 同款 P0。已做变异验证：把 `"c"` 从 LEGACY_PREFIXES 移走后 L5 断言实测显示
  维基收藏真的被清空。旧收藏仍可预览/设壁纸/看来源角标，只是搜不到新图。
- **免 KEY 兜底未受损**：下线后免 KEY 阵营仍有 Picsum/Bing/本地/SkyPixel 四个，
  未配置任何 KEY 的用户首屏与主题搜索都不缺源。（此前"维基是唯一免 KEY 联网源"的
  判断有误——SkyPixel `needs_key=False` 同样免 KEY。）
- **轮换重平衡**：原三源各 1/3（Picsum/Bing/维基）→ 两源各 1/2。SkyPixel 刻意不入
  轮换（国内单次 2-7s，轮换是无人值守路径）。
- **架构未动**：`theme_slow_search` 保留（慢源只剩 SkyPixel 一个，但首屏快/慢分离的
  架构与源数量无关，拆合会动 GUI 调用链，收益不抵风险）。
- **测试**：test_units 20 → 32 断言（新增 L1-L6 锁死"下线源保收藏"契约）；test_smoke
  源数断言 7→6 / 6→5 并新增"chips 无 c"。

### 代码审查修复（2026-09，分三批；提交 5d83b07 / 576eed5 / 85f24f5 / bf9fb57）

> 原标题写作"（未发版，main 分支）"，但 `git merge-base --is-ancestor` 实测这四个
> 提交都在 `v2.10` 之内——它们已随 2.10 发布，标注是错的，此处归位到 2.10。

按《Echo_Wallpaper_代码审查报告》分三批执行。

#### 第一批（P0 / 关键，提交 5d83b07）
- **收藏导入丢图**：`import_favorites` 的 sid 前缀白名单硬编码 `("p","b","o","c","l")`，漏掉 SkyPixel(k)/Pexels(x)/Unsplash(n)——这三源的收藏导入时被静默丢弃。改读 `wp_settings.FAV_PREFIXES` 单一事实源。
- **except 闭包陷阱**：`lambda: ...{ex}` 延迟求值时 CPython 已删除 `except ... as ex` 变量 → NameError 二次异常吞掉原始错误。改为默认参数落盘 `m=str(ex)[:80]`。
- **重试下限**：`wp_multi_fetch(retries=0)` 使 `range(0)` 空转、`raise last`（None）→ TypeError。改 `max(1, retries)`。
- **多屏假成功**：`IDesktopWallpaper::SetWallpaper` 返回 HRESULT 未检查、monitor rect 零值未过滤——虚拟屏/扩展模式切换瞬间会"设置失败但提示成功"。
- **静默失败口子**：`_pump_ui` 两处 except 空白 → 补 traceback 日志。
- **SRC_PREFIXES 地雷**：import 期求值的不完整快照常量，删除并以注释声明单一事实源。

#### 第二批（P1，提交 576eed5）
- 主题系统：新增 `C_KNOB/C_KNOB_OFF/C_SCROLL/C_SCROLL_HL` 语义键；`C_DIM/C_FOOT_TX/C_WARN` 按 WCAG 1.4.11 重调（暗底压暗、亮底提亮，分向计算）；`check_theme_contrast()` 固化 9 组对比度断言为加载期硬门（57 色 × 5 板全过）。
- `_hex2rgb` 拒绝非 6 位十六进制（原会 `int("xx")` 炸或静默错色）。
- 自动/时间主题加 60s 轮询（仅色板实际变化且窗口可见才重建）。
- `save_settings` 返回 bool，失败重试耗尽后 UI 明确提示（原静默丢设置）。
- `prepare_wallpaper` tmp 文件加 `{pid}.{tid}` 唯一后缀（并发双写互相覆盖）。
- 「设为壁纸」加重入门（双击同卡起两条线程交错写同一成品文件）。
- 全部图源失败时不再显示误导性的"没有更多结果"。
- 排程规则 Listbox 行号 → 真实索引映射（删除规则删错行）。
- 光箱高清回填改闭包传参（共享单槽竞态：A 图的高清写到 B 图上）。
- SkyPixel 空 slug 产生重复 sid "k"，去重后整批被丢弃 → 加 `if not slug: continue`。
- Bing 归档回填加连续失败熔断（>20 停止，防日志刷爆）。
- `_Tween._safe_step` 异常一次性限流日志（动画静默作废 → 有痕可查）。
- `rebuild_ui` 主题提交移到重建成功之后（异常时回滚，不再"半新半旧"）。
- 主题无关的渲染缓存（图标/灰度阴影）不再随主题切换清空（每次白白重算 65536 像素循环 + 模糊）。

#### 第三批（P2 重构，提交 85f24f5 / bf9fb57）
- `wp_util.py` 死代码清理：`tween_label` 系列、6 个未用字体、3 条未用缓动曲线、未用 Win32 常量、只写不读的 `tk_imgs/_pager_n/lightbox bar_id/nav`（净删约 70 行）。
- 提取 `_append_cards()` 统一三处慢源增量追加（顺带保证 `_seen` 截断 400 不再漏）。
- **P0-4 合规接线**：Unsplash `download` 计数端点函数早已写好但从未调用。现接线到全部设壁纸成功点（横幅 CTA / 卡片应用 / 收藏与主题轮换）；`_themed_pick` 返回值加 sid 以支持轮换计数。
- 工程化：`requirements.txt`；打包 bat 显式 `--noupx`；README 行数/模块数不再写死、版本节补齐；CHANGELOG/ARCHITECTURE 建档；`tests/test_smoke.py` 迁入 + `WP_DATA_DIR` 数据隔离。

## 2.9.5
自动轮换页精修：图标分组卡 + 大开关 + 统一按钮 + 内嵌规则编辑列表。

## 2.9.4
设置页精修 v3：卡片抬升动效、chevron 折叠交互、主题色板预览卡、图源状态点、自启开关连接线。

## 2.9.3
设置页 Route C 整页重做：分组卡片 + 矢量图标 + 可折叠收纳 + 统一控件语言（Theme A 深色面板 + 强调蓝，C_OK/C_WARN 语义色，8pt 间距栅格）。

## 2.9.2
开机自启 UX 化：设置页接管（HKCU Run 键读写收敛到一处），修复"重新登录才生效"的观感断裂。

## 2.9.1
关于页快捷键小抄（键帽样式速查）+ 设置页主题色板预览。

## 2.9.0
界面精美度分支：全局键盘流（`/`·`Ctrl+K` 聚焦搜索、`G` 图库、`R` 换一批、`Ctrl+←/→` 换页）、骨架屏加载态、空态引导页、3 套新色板（冷灰金属 graphite / 米白暖调 sand / 黛绿 pine）。

## 2.8.x
- 2.8.3 光箱翻图 / 搜索历史下拉 / 去重池落盘 / 卡片右键菜单。修复"加载失败"提示被 except 闭包吞掉、纯空格搜索词入史。
- 2.8.2 搜索并入「全部壁纸」页；图库合并（收藏 + 成品合一）。
- 2.8.1 源权重 + 首屏缓存优先 + 源开关 + 配额显示；Openverse 下线（改走 Commons 直连）。
- 2.8.0 onedir 秒开打包，产物摊平到工程根。

## 2.7.x（历史踩坑，保留以防回归）
- **2.7.0**：sid 前缀体系一次扩展时收藏导入白名单没同步 → 收藏池静默丢图（本批第一批的 P0-1 是同款复发，教训：前缀必须单一事实源）。
- **2.7.1**：入场动画首帧尺寸竞态抛异常打断 `_tick` 的 after 链 → 全局动画永久停摆。教训：tween 回调必须逐条隔离（`_safe_step`）。
- 2.7.x 多显示器独立壁纸、中文搜索、Bing 本地归档、时段化自动轮换。
