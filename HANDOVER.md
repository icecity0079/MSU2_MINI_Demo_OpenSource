# MSU2 MINI Demo —— 智能体迁移继承指南

> 面向接手本项目的 AI 智能体 / 开发者。读完本文 + README.md，即可无损接续开发。
> 当前版本：**V1.61r19（V1.79 修复批次）** · 最后更新：2026-11-30 · 完善者：icecity0079

---

## 0. 一句话定位

本项目是对闭源上位机 `MSU2_MINI_DemoV1.6.exe` 做**字节码级逆向 + 功能等价重建**后，
持续迭代到 V1.61 的可读源码工程。技术栈：Python 3.11 + tkinter + pyserial + PIL + numpy + mss/dxcam/WGC，
用 PyInstaller（Wine 交叉）打包成 onefile/windowed 的 Windows exe。

---

## 1. 必读文件与阅读顺序（按优先级）

| 顺序 | 文件 | 作用 | 大小 |
|---|---|---|---|
| 1 | `README.md` | 项目全貌、功能总览、快速开始、目录结构、验证体系 | 13KB |
| 2 | `HANDOVER.md`（本文） | 继承要点、开发约定、踩坑清单、续作路线 | 本文件 |
| 3 | `CHANGELOG.md` | V1.26~V1.61 逐版本功能变更 | 19KB |
| 4 | `docs/逆向解析报告_MSU2_MINI_DemoV1.6.md` | **核心技术档案**，86 章，每章 = 需求→根因→改造→证据→局限 | 245KB |
| 5 | `src/MSU2_MINI_DemoV1.61_最终版.py` | 最新可读源码（单文件，约 21 万字节） | 209KB |
| 6 | `tests/最终版验证测试.py` | 51 项回归测试 F1~F51 | 98KB |
| 7 | `tools/build_auto_version.py` | 自动版本构建器（版本号 +1 → 改源码/spec/测试 → Wine 打包） | 5.6KB |
| 8 | `docs/版本记录.txt` | V1.8~V1.61 构建时间线 | 6KB |

> `docs/逆向解析报告` 是本项目的**记忆主体**。任何功能改动前，先按版本号定位到对应章节，
> 理解当时的根因与证据，避免重复踩坑。

---

## 2. 目录结构与取舍说明

```
MSU2_MINI_Demo_OpenSource/
├── README.md              # 项目入口
├── HANDOVER.md            # 继承指南（本文）
├── CHANGELOG.md           # 版本变更
├── LICENSE                # MIT
├── version.txt            # 当前版本号 1.61（构建器唯一事实来源）
├── 版本记录.txt
├── docs/
│   ├── 逆向解析报告_MSU2_MINI_DemoV1.6.md   # 86 章技术档案
│   ├── 使用及开发指南-MSU2系列可编程USB屏幕.pdf  # 官方协议参考
│   ├── MSU2_原始字节码.bin                  # 逆向基准（原始 code object）
│   └── 版本记录.txt
├── original/
│   └── MSU2_MINI_DemoV1.6(1).exe            # 原始闭源 exe（逆向对照存档）
├── src/                   # V1.26~V1.61 全部可读源码（36 份）
├── releases/              # V1.26~V1.61 全部 exe（36 份）
├── tests/最终版验证测试.py
├── tools/build_auto_version.py
└── assets/                # 图标、底图、底图设计器 HTML
```

**体积提示**：完整仓库约 2.3GB（`.git` 历史 1.2GB + 36 个 exe 各约 32MB）。
若只需源码接续，**轻量包**（排除 `releases/`）约 19MB，已含全部源码、文档、测试、构建脚本。

---

## 3. 开发约定（必须遵守）

1. **版本号单一来源**：`version.txt`。每次发布用 `tools/build_auto_version.py` 自动 +1，
   它会同步源码版本标记、PyInstaller spec、验证脚本的 `FINAL` 指向。
   - 注意：构建器的测试同步只改 `FINAL = BASE / '...'` 这一行，F36 等历史测试仍读 V1.57 源码，勿整体替换。
2. **回归先行**：任何改动后必须跑 `python3 tests/最终版验证测试.py`，当前 **51 PASS / 0 FAIL**。
   新增功能要补对应 F 编号测试（当前最大 F50）。
3. **证据化记录**：每章改造在 `docs/逆向解析报告` 里按「需求 → 根因 → 核心规则 → 证据 → 局限 → 交付」六段写。
4. **不照搬、只重建**：输出等价功能实现，不复制受版权保护的原始源码或资源。
5. **合规边界**：仅用于学习/研究/个人合法设备；原始 exe 与官方指南版权归原权利方，禁止破解授权或商业克隆。

---

## 4. 关键技术规则速查（避免重复踩坑）

### 4.1 设备协议（来自逆向 + 真机验证）
- 串口：19200 8N1，帧头编码，ACK 逐帧确认；`ui_call` 队列保证线程安全。
- Flash 页布局：3826 时钟背景、3651~3798 字库、4026~4037 PC 状态数字、4038~4044 PC 状态底图。
- 单色图：160×80，20B/行，MSB-first，宽度必须 8 的整数倍。
- `LCD_Photo_wb_MIX` 传入宽高必须等于字模实际尺寸，否则字形错位。

### 4.2 投屏
- 三级采集降级链：WGC（系统级，抗遮挡）→ PrintWindow → 置前矩形抓屏。
- ZN 关键修复：歌词窗按高度缩放、桌面/普通窗体按长宽比例（V1.52 隔离）；
  选窗体绝不置前（V1.48）；超界时 PrintWindow 优先（V1.54 真机日志结论）。
- V1.61：投屏来源下拉用 `ttk::combobox::PopdownWindow` 把 popdown listbox `-height` 从 10 改为 20，
  并用 `postcommand` 每次展开前重设，防止主题切换重置；展开宽度经 place 临时放大到 450px 后异步恢复。
- **V1.62 抗遮挡三不要**：① 不要用永久 `fail_hwnds` 黑名单（一次慢启动会永久失去 WGC，改 `fail_until` 指数退避）；
  ② 不要在 WGC `pending` 空窗直接返回黑帧（歌词要复用 `_last_lyrics_frame`）；
  ③ 不要依赖采集线程首次调用才启动 WGC（`_on_source_select` 选中窗口时主动预热）。
- **V1.62 枚举三不要**：① 不要按 title 去重（同名不同窗口会丢，改按 hwnd）；
  ② 不要把句柄刷新/显示器枚举/窗体枚举塞进一个 `try`（拆分异常域，失败保留上次列表）；
  ③ 不要静默吞 callback 异常（记 `窗体枚举跳过统计`，空结果 200ms 后重试一次）。
- **V1.63 抗遮挡根治铁律**：抗遮挡开启时，普通窗体路径 **绝不回退矩形抓屏 `grab_rect`**
  （矩形抓屏抓到的是遮挡物画面，正是"被遮挡无法显示"根因）。WGC/PW 都无帧 → 复用按 hwnd
  缓存的 `_last_window_frame`（`_cache()` 在成功时写入）→ 完全没有才返回 `None` 保留 LCD 上一帧。
  矩形抓屏仅在 `anti_occlusion=False` 时保留。PW 节流未超界路径已由 0.5s 收紧到 0.12s。
- **V1.68 抗遮挡终章铁律（真机日志根治，推翻 V1.65/66 的 PW 主路径 + 帧源锁定）**：
  真机日志铁证——"WGC 抗遮挡已启动"后，抓屏诊断只有 `抗遮挡-PrintWindow主路径` 与
  `抗遮挡-PW锁定-节流间隙复用`，**全程无 WGC 取帧路径**，证明 V1.65/66 的 PW 锁定 2s 把 WGC 饿死；
  且 PW 对视频/硬件加速窗返回的是"非全黑但陈旧"帧，`_is_blank()` 只判 `max<=8` 识别不出。
  故：① 每帧先试 **WGC 新鲜帧主路径** `wgc_get_frame(max_age=2.5, allow_stale=False)`，命中即用；
  ② PW 降为**兜底**且**绝不锁定**（节流 0.12s 超界/0.15s 未超界），两源都失败才复用按 hwnd 缓存的
  `_last_window_frame`，仍无才 `None` 保留 LCD 上一帧；
  ③ **已彻底移除帧源锁定**（V1.64 `_WGC_STICK_SEC` / V1.66 `_PW_HOLD_SEC`）——任何"单源锁定"都会饿死另一源；
  ④ `_diag_capture` 增加 `WGC帧龄=X.Xs` / `WGC无帧` 字段，真机一眼可判 WGC 是否真正推帧：
  持续 `WGC无帧`=回调没推帧（查 windows-capture 兼容性）；帧龄很小仍不显示=取帧内容问题。
- **V1.69 eslyric 歌词窗枚举铁律（修"下拉里没有 eslyric"）**：V1.65 把普通窗收紧为"可见+有标题"，
  eslyric 桌面歌词条无标题又非分层/工具窗 → 被一刀切掉。修法：普通窗分支按**几何特征**精准捞回
  `is_lyrics_bar = (w>=100 and 20<=h<=120 and w>=h*3)`，加 `【歌词窗】` 前缀归入透明/工具分组并自动开歌词黑底；
  系统匿名窗/全屏窗不满足该特征，**不重现 V1.64 隐藏窗暴增**。另加 `_no_title_diag` 记录前 20 个被跳过
  的无标题窗（类名|进程|尺寸|可见），真机仍缺某歌词窗时可据此调门槛，不再靠猜。
  **构建铁律**：Wine 打包必须设 `TCL_LIBRARY`/`TK_LIBRARY` 为 `Z:\...\Python311\tcl\tclX.Y` 真实宿主路径
  （不能用 `C:\...`，C: 映射会失效导致 tkinter 被判 broken、exe 缺 tcl/tk 仅 57 条目），
  校验 exe CArchive 必须 ≥980 条目且 tcl/tk/wgc/base 齐全。
- **V1.70 歌词窗分类闭环铁律（真机二次修正，推翻 V1.69 纯几何判定）**：V1.69 横条规则在真机把
  **哪吒（1795×1050 有标题正常视频窗）误标【歌词窗】**——某帧最小化时矩形退化为
  `(-32000,-32000,276,45)`，`-32000` 是 Windows 最小化哨兵坐标，276×45 命中横条规则 →
  自动开歌词黑底 → 视频被当歌词合成/净化 → 画面丢失。修法形成三条闭环：
  ① 类名含 `eslyric` 的窗口（uie_eslyric_desktop/ctrlbar）无条件归【歌词窗】（白名单优先）；
  ② 横条歌词条增加 `not _minimized and not title`——最小化哨兵坐标(`left/top<=-30000`)、有标题窗
  都不判歌词条，标签改用类名不用 title；  ③ 其余有标题窗回落【应用窗体】走 V1.68 抗遮挡 WGC 主路径。
  F50 覆盖 6 类窗口，F25 断言同步（eslyric 现归【歌词窗】）。
- **V1.71 切后台 WGC 停帧锁定铁律（真机三修，根治"显示上一个窗口+抖动"）**：视频窗(硬件加速 DXVA)
  切后台后 WGC 间歇停帧（帧龄 0.0↔14s 横跳），V1.68 的 PW 兜底趁空窗抓到**非全黑的陈旧/错误合成表面**
  （`_is_blank` 只判 max≤8 识别不出）→ 投"上一个窗口"且与 WGC 帧交替 = 抖动。修法：
  ① 窗口 WGC 一旦成功出帧 → `_wgc_trusted=True` 锁定 WGC 为**唯一可信帧源**；
  ② WGC 会话健康但无新鲜帧 → 只 `wgc_get_frame(allow_stale=True)` 复用 WGC 自己末帧（同源同尺寸，不闪不跳），
  路径标记 `抗遮挡-WGC停帧复用WGC末帧(不碰PW·V1.71)`；
  ③ PW 分支加 `not _wgc_trusted` 门禁——仅 WGC 从未成功过的窗口（如 `Failed to convert item to GraphicsCaptureItem`
  的 foobar）才用 PW；④ 换窗口清空 `_wgc_trusted`/`_pw_has_frame` 防串窗。
  与 V1.64 黏性锁区别：WGC 新鲜帧优先级不变，只在 WGC 自己空档复用末帧，从不让 PW 进缓存链。F51 行为级覆盖。
- **V1.72 超界分流铁律（真机四修，根治"移到桌面外冻结在移出前画面"）**：V1.71 的 `_wgc_trusted` 门禁**只许作用于未超界**。
  窗口移到屏幕外(`outside=True`)时 WGC 抓 DWM 合成表面只有黑边/陈旧帧，必须让 **PW 优先**（`PrintWindow` 让应用重绘整窗到内存 DC，与屏幕位置无关——V1.61 真机结论）。
  实现要点：① WGC 主路径加 `if not outside and wgc_ensure(hwnd) == 'ready':` 前置条件，否则它会抢在超界分支前 return；
  ② 超界分支独立：PW 有效 → `抗遮挡-超界PW重绘主路径(V1.72)`；PW 失败 → WGC 新鲜帧 `抗遮挡-WGC回退(超界)`；
  全失败 → `抗遮挡-超界全路径失败复用上一帧`；③ 未超界保持 V1.71 trusted 锁定与 PW 门禁不变。
  F33 改写 + F52 新增（trusted=True 且超界时 PW 仍必须可达）。**三类场景（超界/切后台/歌词窗）帧源优先级不同，严禁混用一套规则。**
- **V1.73 投屏源输入过滤铁律（功能新增）**：`_SOURCE_COMBO` 由 `state='readonly'` 改 `state='normal'` 可编辑；
  模块级 `filter_capture_sources(sources, query)` 做多关键词 AND 子串匹配（显示标签 / 完整 `title` / `hwnd` / `kind`，大小写不敏感，
  有查询词时剔除分组分隔行）。关键坑：① 过滤后 `values` 是子集，`<<ComboboxSelected>>` 必须用 `_shown_sources[sel]` 映射，
  不能再用 `_sources[sel]`；② `<FocusOut>` 要延迟 150ms，否则点击候选项时它可能早于 `<<ComboboxSelected>>` 触发、
  提前恢复 values 打乱 `current()` 索引；③ 中文输入法组合中 keycode=229 要跳过过滤，避免半截拼音误匹配；
  ④ 选中 / 刷新后调用 `_reset_source_filter()` 恢复完整列表与标签。F53 行为级覆盖 7 场景。
- **V1.74 串口重枚举铁律（真机五修，根治"恢复后 COM5 反复无法打开"）**：`Get_MSN_Device` 开头必须先调
  `_close_stale_serial_for_rescan()` 释放旧 ser 句柄——日志"枚举结束 当前ser=COM5"证明旧句柄从未释放，
  本进程自己占着 COM5 再 `serial.Serial(COM5)` 必然失败。未命中设备分支必须 `time.sleep(1)`——旧版只有
  "端口数=0"分支有退避，端口存在但打不开时主循环 0.1s 疯狂枚举刷屏并反复重置 USB CDC。
  与 `_ser_fail` 的"绝不 close"不冲突：那是瞬时读写失败，close 会让句柄永久失效；这里是已判定断联、旧句柄无价值。
- **V1.74 托盘显示模式铁律（功能）**：托盘右键菜单增加「显示模式」（7 状态直选），
  回调 `_tray_set_mode_ui(idx)` 与界面「确认」等价（设 `State_machine`/`State_change` + 同步下拉）。
  必用 `lambda _i=_i` 默认参数绑定避免 7 个回调全指向最后一项；Win32 后备菜单 `_ID_MODE_BASE=1010` 同步添加。
  F54（句柄释放 3 场景）+ F55（模式切换 3 场景）行为级覆盖。
- **V1.75 托盘显示模式菜单铁律（优化）**：显示模式**不用二级子菜单**——移除 `add_cascade`，7 个模式作为一级
  `add_command` **列在「恢复」上方**（顺序：7 模式 → 恢复 → 关于 → 分隔 → 退出）；当前模式 `State_machine`
  对应项 label 前缀 `'✔ '`、其余项 `'  '` 等宽空格对齐；`_tray_set_mode_ui` 开头 `if idx == State_machine` 拦截
  **重复选择不再切换**（不写 `State_change`/不动下拉，避免无意义重绘）。tkinter 主路径与 Win32 后备路径同步。
  F55 行为新增「重复选择 State_change 恒 0」。**注意 V1.77 起托盘允许 `add_cascade`**：
  「显示模式」必须保持一级菜单带 ✔，「电子计时」用二级菜单——两者区分，F55 已移除全局 `add_cascade not in src` 断言。
- **V1.76 中文过滤铁律（真机回归修复）**：投屏源输入过滤**主触发必须是 `_var.trace_add('write', _on_source_var_write)`**，
  **严禁只绑 `<KeyRelease>` 且判断 `keycode == 229`**——V1.73 就是这么写，而中文输入法所有按键 keycode 都是 229，
  等于禁用中文过滤（F56 静态断言 `keycode == 229 not in src` 守护）。trace 靠"上屏才改变量"天然规避组合中误触发，
  配 `_filt_guard` 防程序设值递归。`_apply_source_filter` 打印 `[投屏过滤]` 诊断供真机确认。
- **V1.76 工具窗排除铁律**：`enumerate_windows` 的 `is_float` 分支开头 `if is_tool and not is_layered: _skip('工具窗已排除')`——
  纯 WS_EX_TOOLWINDOW 不纳入投屏源（真机 100 个塞满）。**必须带 `not is_layered`**：分层窗(WS_EX_LAYERED)可能是透明歌词条；
  eslyric 由 `is_lyrics_app`、横条歌词由 `is_lyrics_bar` 单独捞回，都不依赖工具窗路径。F57 行为守护。
- **V1.77 电子计时菜单铁律**：托盘「显示模式」是一级菜单带 ✔（状态），「电子计时」是二级菜单（开始/暂停/重置）
  **子项严禁加 ✔**——计时是命令非状态。回调 `_tray_timer_ui(op)` 复用 `timer_start/pause/reset`，
  「开始」时若 `State_machine != 6` 先切模式+同步下拉再计时。Win32 后备用 `_MF_POPUP` + `_ID_TIMER_START/PAUSE/RESET=1020~1022`
  并加 WM_COMMAND 路由。F58 行为守护。
- **V1.77 重构批次数铁律**：窗口标题用常量 `REBUILD_COUNT`（当前 19，与版本记录 `V1.61r19` 一致）显示「重构N次」。
  **每次重构 +1，只改这一处常量**；F59 已改为正则动态读取常量值，无需随批次改测试。
- **V1.78 近黑帧拦截铁律（PC投屏黑闪根治）**：`_is_blank` 只判 `max<=8` 纯黑，挡不住 WGC 抓 DXVA 视频
  转场推的"近黑合成表面"（零星亮点让 max>8）。`_is_near_black_frame` 用**均值<12 且高亮(gray>=90)占比<0.4%**
  双判据识别；`_near_black_guard` 管理 `_near_black_streak`：**孤立 1~2 帧拦截复用上一帧，连续>=3 帧放行**
  （真实夜景暗场不永久卡旧帧）。只挂 anti_occlusion 的 WGC 两处返回点，换窗口清零。F60 行为守护。
- **V1.79 带宽保护稳帧铁律（投屏闪/顿根治）**：帧长随画面复杂度在 16KB~37KB 突变时，旧逻辑 `safe_fps=900000/帧长`
  逐帧立即改帧率 → 24↔55fps 横跳 → 屏幕随机闪/顿。`bandwidth_stable_fps(state, frame_len)` 改为**滑动平均 8 帧** +
  **滞回双阈值**（低于 `0.70*15000` 才升、高于 `1.15*15000` 才降）+ **稳定期 90 帧**内不重复调整 + 降帧一次到位留 15% 余量
  + 下限 20fps。单帧突刺被平均吸收，不立即改帧率。超时警告预算随当前帧率 `1000/cur_fps`。F61 行为守护。
  **构建铁律**：wine 下 `import tkinter` 失败致 PyInstaller 6.x 自动探测 tcl/tk 失效（57 条目坏包）；spec 必须 `datas`
  手动打包 `tcl8.6/tk8.6` 到 `_tcl_data/_tk_data` + `tk_env_hook.py` runtime hook 设库路径，CArchive 须 ≥980 条目。
- **V1.67 歌词切后台铁律**：歌词路径 `IsIconic/!IsWindowVisible` 不再直接 `_black_frame()`，先按 `_last_lyrics_hwnd` 匹配复用 `_last_lyrics_frame`，无帧才黑底；切源时清理 hwnd 缓存防串窗。
- **V1.67 枚举铁律（推翻 V1.66 默认不枚举）**：`enumerate_capture_sources()` 默认恢复 `include_hidden=True`——
  V1.66 改成 False 导致"显示不出透明窗体程序"(eslyric 分层歌词窗被挡在下拉外)，是用户最早的核心需求，属自造回归。
  保留 V1.65 收紧：浮窗仅分层/工具窗且带标题或可识别进程名，匿名浮窗跳过、上限 100，不重现 V1.64 暴增。

### 4.3 托盘（ctypes 踩坑重灾区）
- **不要用 `CreateWindowW`**（C 宏，非 DLL 导出）；用 `CreateWindowExW`（12 参）——V1.57/V1.58 两次翻车结论。
- `ctypes.wintypes` 无 `HCURSOR`/`LRESULT`，用 `wintypes.HANDLE` / `ctypes.c_ssize_t`。
- 托盘中文菜单**不要**用 Win32 `AppendMenuW`（ctypes 传 LPCWSTR 中文不稳）；
  用 tkinter 原生 `tk.Menu` + `tk_popup()`，在 UI 线程 `ui_call` 投递——V1.60 根治方案。

### 4.4 电子时钟
- 字体下拉用本机字体枚举 + `raqm_layout()`；失败时用 BASIC 布局绕开（V1.37）。
- 字模 1:1 显示避免缩放变形（V1.40）；三段字库区分两种字号（V1.41）。

---

## 5. 构建与验证流程

```bash
# 1) 回归验证（Linux 沙箱可跑，无需 DISPLAY）
python3 tests/最终版验证测试.py        # 期望 51 PASS / 0 FAIL

# 2) 新增版本（在 Wine + PyInstaller 环境）
python3 tools/build_auto_version.py    # 版本号 +1，改源码/spec/测试，打包 exe 到 /workspace

# 3) exe 完整性校验（解析 CArchive）
# 期望 983 条目，含 _tcl_data / _tk_data / windows_capture / base_library.zip
```

exe 校验脚本要点（可复用）：
```python
from PyInstaller.archive.readers import CArchiveReader
r = CArchiveReader('MSU2_MINI_DemoV1.61_最终版.exe')
names = list(r.toc)
assert len(names) >= 980 and any('_tk_data' in n for n in names)
```

---

## 6. 当前状态与未完成事项

### 已完成
- V1.61 全部功能 + V1.62~V1.71 抗遮挡/枚举稳定性演进 + V1.72 超界 PW 优先分流 + V1.73 投屏源输入文本模糊过滤
  + V1.74 串口死循环根治与托盘显示模式切换（重枚举前释放旧句柄+未命中退避1s，托盘右键 7 状态直选）
  + V1.75 托盘显示模式菜单优化（一级菜单置于「恢复」上方 + 当前模式 ✔ 标注 + 重复选择不切换）
  + V1.76 中文过滤根治与工具窗排除（StringVar trace 触发绕开输入法 229、投屏源排除纯工具窗）
  + V1.77 托盘电子计时二级菜单与标题重构批次数
  + V1.78 WGC 近黑帧拦截根治 PC投屏视频播放黑闪
  + **V1.79 带宽保护稳帧根治帧率横跳导致的投屏闪/顿**（滑动平均 8 帧 + 滞回双阈值 0.70/1.15 + 稳定期 90 帧 + 降帧一次到位留 15% 余量；超时预算随当前帧率），61 项回归通过；
  V1.79 exe 已重新编译并校验（CArchive 1069 条目，tcl/tk/wgc/base 齐全，sha256 `13b2fce9…9eeb24eeca566e2a6d6`）。
- 源码 docstring / `GITHUB_URL` / 「关于」对话框已标注完善者 icecity0079 与开源地址。
- README / CHANGELOG / 逆向报告（第七十八~九十四章）同步至 V1.79 修复批次。
- **V1.72~V1.79 全部仅本地编译交付待真机测试，尚未推送 GitHub / 更新 Release**（按用户要求：测试通过并发上传命令后再上传）。

### 部署状态
- **GitHub 已发布**：<https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource>（公开，main 分支），
  全部历史版本源码与 exe 已推送。克隆即可接续：
  ```bash
  git clone https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource.git
  cd MSU2_MINI_Demo_OpenSource && python3 tests/最终版验证测试.py   # 51 PASS / 0 FAIL
  ```
- 后续如需从本地工作区再推送，可用 `tools/upload_to_github.sh`（gh / PAT 双模式）。

### 局限
- **真机验证缺口**：WGC 捕获、托盘菜单弹窗、歌词窗 alpha 合成需 Windows 10 1903+/11 真机确认；
  沙箱（Wine/Xvfb）只做 mock 状态机与静态契约验证。
- **测试脚本兼容两种布局**：平铺工作区（源码与测试同级）与仓库分层（测试在 `tests/`、源码在 `src/`、字节码在 `docs/`），
  均实测 51 PASS / 0 FAIL。

---

## 7. GitHub 地址

- 目标仓库：<https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource>（已创建，公开，main 分支）
- 源码中的 `GITHUB_URL` 已指向该地址；仓库创建后代码内地址无需再改。

---

## 8. 接手清单（New Agent Checklist）

- [ ] 读 README.md + 本文 HANDOVER.md
- [ ] 运行 `python3 tests/最终版验证测试.py`，确认 51 PASS / 0 FAIL
- [ ] 按版本号在 `docs/逆向解析报告` 中定位待改功能的历史决策
- [ ] 改动后补测试 + 更新报告 + 更新 CHANGELOG
- [ ] 用 `build_auto_version.py` 升版本并打包
- [ ] 校验 exe CArchive 条目数 ≥ 980 且 tcl/tk/wgc 齐全
- [ ] 遵守合规边界，不碰授权破解与商业克隆
