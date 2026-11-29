# MSU2 MINI Demo —— 智能体迁移继承指南

> 面向接手本项目的 AI 智能体 / 开发者。读完本文 + README.md，即可无损接续开发。
> 当前版本：**V1.61r4（V1.64 稳定性修复批次）** · 最后更新：2026-11-29 · 完善者：icecity0079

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
| 4 | `docs/逆向解析报告_MSU2_MINI_DemoV1.6.md` | **核心技术档案**，76 章，每章 = 需求→根因→改造→证据→局限 | 216KB |
| 5 | `src/MSU2_MINI_DemoV1.61_最终版.py` | 最新可读源码（单文件，约 21 万字节） | 209KB |
| 6 | `tests/最终版验证测试.py` | 48 项回归测试 F1~F48 | 92KB |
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
│   ├── 逆向解析报告_MSU2_MINI_DemoV1.6.md   # 76 章技术档案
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
2. **回归先行**：任何改动后必须跑 `python3 tests/最终版验证测试.py`，当前 **48 PASS / 0 FAIL**。
   新增功能要补对应 F 编号测试（当前最大 F48）。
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
- **V1.64 帧源黏性铁律**：WGC 出过帧后 `_frame_kind=wgc`，`_WGC_STICK_SEC=6s` 内空窗期一律复用 `_last_window_frame`、
  绝不切 PrintWindow（WGC 帧与 PW 帧内容/尺寸不同，交替=频闪）；超时才降级 PW；切换窗口必须重置 `_frame_kind*`。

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
python3 tests/最终版验证测试.py        # 期望 48 PASS / 0 FAIL

# 2) 新增版本（在 Wine + PyInstaller 环境）
python3 tools/build_auto_version.py    # 版本号 +1，改源码/spec/测试，打包 exe 到 /workspace

# 3) exe 完整性校验（解析 CArchive）
# 期望 984 条目，含 _tcl_data / _tk_data / windows_capture / base_library.zip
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
- V1.61 全部功能 + V1.62 稳定性修复（WGC 退避、歌词首帧兜底、枚举按 hwnd 去重与刷新重试）
  + V1.63 抗遮挡被遮挡失效根治（无帧禁用矩形抓屏）+ V1.64 频闪与找全窗体修复（帧源黏性锁定、枚举放宽），48 项回归通过；
  V1.64 修复版 exe 已重新编译并校验（CArchive 条目与 tcl/tk/wgc 齐全）。
- 源码 docstring / `GITHUB_URL` / 「关于」对话框已标注完善者 icecity0079 与开源地址。
- README / CHANGELOG / 逆向报告（第七十八~八十章）同步至 V1.64 修复批次。

### 部署状态
- **GitHub 已发布**：<https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource>（公开，main 分支），
  全部历史版本源码与 exe 已推送。克隆即可接续：
  ```bash
  git clone https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource.git
  cd MSU2_MINI_Demo_OpenSource && python3 tests/最终版验证测试.py   # 48 PASS / 0 FAIL
  ```
- 后续如需从本地工作区再推送，可用 `tools/upload_to_github.sh`（gh / PAT 双模式）。

### 局限
- **真机验证缺口**：WGC 捕获、托盘菜单弹窗、歌词窗 alpha 合成需 Windows 10 1903+/11 真机确认；
  沙箱（Wine/Xvfb）只做 mock 状态机与静态契约验证。
- **测试脚本兼容两种布局**：平铺工作区（源码与测试同级）与仓库分层（测试在 `tests/`、源码在 `src/`、字节码在 `docs/`），
  均实测 48 PASS / 0 FAIL。

---

## 7. GitHub 地址

- 目标仓库：<https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource>（已创建，公开，main 分支）
- 源码中的 `GITHUB_URL` 已指向该地址；仓库创建后代码内地址无需再改。

---

## 8. 接手清单（New Agent Checklist）

- [ ] 读 README.md + 本文 HANDOVER.md
- [ ] 运行 `python3 tests/最终版验证测试.py`，确认 48 PASS / 0 FAIL
- [ ] 按版本号在 `docs/逆向解析报告` 中定位待改功能的历史决策
- [ ] 改动后补测试 + 更新报告 + 更新 CHANGELOG
- [ ] 用 `build_auto_version.py` 升版本并打包
- [ ] 校验 exe CArchive 条目数 ≥ 980 且 tcl/tk/wgc 齐全
- [ ] 遵守合规边界，不碰授权破解与商业克隆
