"""
MSU2 MINI Demo V1.61 - 逆向还原/改造版源码
============================================================
来源 : MSU2_MINI_DemoV1.6(1).exe
       PyInstaller 打包 / Python 3.11 / tkinter / pyserial
性质 : "USB屏幕助手 V1.61" —— 串口 19200 驱动 MSN 系列 MCU 的
       烧录、LCD 显示、PC 屏幕投屏上位机。

还原方法 : PyInstaller 归档解包 -> marshal 加载 -> pycdc 逐函数反编译
           -> 关键函数按 CPython 3.11 反汇编逐条手工校正。

局限 :
  * pycdc 对 Python 3.11 异常表(try/except)支持不完整，带异常处理的
    函数其异常分支被扁平化；正常路径语义可靠，异常路径以反汇编为准。
  * 这是"可读的等价逻辑"，非逐字原始源码，供学习/改造参考。
  * 目标设备协议细节来自对字节码常量的静态推断，未经硬件实测验证。

完善者 : icecity0079（开源维护 / 功能完善）
修复批次 : V1.84（在 V1.83 双修基础上新增「竖屏窗体完整显示」：resize_window_fit 整窗等比缩放居中贴黑底，根治 ComicsViewer 竖窗(852×1180)被 resize_crop 垂直居中裁切只剩中间约36%、且窗口尺寸变化时裁切范围漂移的问题；仅 h>w 竖屏窗体生效，横屏窗体/显示器仍铺满不变。V1.83 双修为：① 根治「切换投屏源后下位机画面停在旧内容」——抓屏帧龄0.0s证明新帧正常产出，但 set_capture_source 置的 _display_dirty 标志对应 consume_display_change() 全文件无调用点，下位机图像流会话未重建；补接状态机消费→State_change=1→LCD_ADD 重建会话。② 新增「电子时钟纯黑背景」复选——勾选后电子时钟整屏纯黑底+彩色字(逐笔带黑底不读烧入图片)，取消后恢复显示当前烧入图片；仅作用于电子时钟状态4。V1.82 移动跳变滞回锁/投屏过滤、V1.81 可输入框、V1.80 切源设备丢失/轮播屏闪、V1.79 稳帧均保留;源码文件名沿用 V1.61）
开源仓库 : https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource
发布下载 : https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource/releases
============================================================
"""

import serial
import serial.tools.list_ports
import time
import threading
import queue
import psutil
import os
import pyautogui
from datetime import datetime
import tkinter as tk
from tkinter import *
from tkinter import messagebox          # V1.61: 二次退出确认弹窗
import tkinter.filedialog
import ctypes                           # V1.61: 系统托盘 Shell_NotifyIcon
from ctypes import wintypes
from PIL import Image
import sys
import warnings
import numpy as np
warnings.filterwarnings('ignore', message='.*mss.*deprecated.*', category=DeprecationWarning)
import tkinter.ttk as ttk


def _set_dpi_awareness():
    """Windows 高 DPI 感知（V1.61）。

    问题背景：ParsecVDisplay 等虚拟显示器按【物理分辨率】创建，而进程若
    未声明 DPI 感知，Windows 会对 mss/pyautogui 的 screen API 做 DPI 虚拟化，
    返回【逻辑分辨率】和缩放后的坐标。日志里枚举到 2800x1575 = 1600x900×1.75
    正是 175% 缩放的产物 —— 与 ParsecVDisplay 设置值对不上，且抓屏区域坐标
    被偏移，投屏内容因此在硬件 LCD 上错位（向上移动）。

    设为 Per-Monitor DPI Aware V2，让所有 screen API 返回真实物理坐标，
    与虚拟屏设置一致、抓屏不再偏移。必须在任何窗口/抓屏调用之前执行。
    """
    if sys.platform != 'win32':
        return '非Windows(跳过)'
    try:
        import ctypes
        # Win10 1607+ 首选 PER_MONITOR_AWARE_V2
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
            return 'PER_MONITOR_V2'
        except Exception:
            pass
        # Win8.1 回退
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            return 'PER_MONITOR'
        except Exception:
            pass
        # Vista+ 最后回退
        try:
            ctypes.windll.user32.SetProcessDPIAware()
            return 'SYSTEM_AWARE'
        except Exception:
            pass
        return '设置失败(使用系统默认)'
    except Exception as e:
        return '异常:%s' % e


def _log_dpi_info():
    """打印各显示器 DPI 缩放信息，便于核对 ParsecVDisplay 设置值。"""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        u = ctypes.windll.user32
        # 当前进程 DPI 感知模式下 GetDpiForSystem 返回真实 DPI
        try:
            dpi = u.GetDpiForSystem()
            scale = dpi / 96.0
            print('[DPI诊断] 系统DPI=%d 缩放=%.2f (96=100%%)' % (dpi, scale))
        except Exception:
            pass
    except Exception:
        pass


class MSN_Device:
    def __init__(self, com, version):
        self.com = com
        self.version = version
        self.name = 'MSN'
        self.baud_rate = 19200

My_MSN_Device = []

class MSN_Data:
    def __init__(self, name, unit, family, data):
        self.name = name
        self.unit = unit
        self.family = family
        self.data = data

My_MSN_Data = []

# RGB565 颜色常量
RED    = 63488    # 0xF800
GREEN  = 2016     # 0x07E0
BLUE   = 31       # 0x001F
WHITE  = 65535
BLACK  = 0
YELLOW = 65504
GRAY0  = 61309
GRAY1  = 33808
GRAY2  = 16904

hex_code = b''
G_screnn0 = bytearray()
G_screnn1 = bytearray()
Img_data_use = bytearray()
G_screnn0_OK = 0
G_screnn1_OK = 0
size_USE_X1 = 0
size_USE_Y1 = 0
Show_W = 800
Show_H = 712   # V1.61: 增高以容纳新增的「电子计时」配置行（时间选择器/开始/倒计时/暂停/重置）

# 运行时全局状态 (模块入口处初始化)
Device_State = 0
State_change = 0
State_machine = 0
gif_num = 0                 # 动图帧计数（show_gif 用；原字节码为全局状态）
Screen_Error = 0
time_out = 0
key_on = 0
key_eff = 0
_ADC_LOW_N = [0]            # ADC 连续低于阈值次数（按键去抖）
_ADC_HIGH_N = [0]           # ADC 连续高于阈值次数（按键去抖）
ADC_det = 125
LCD_Change_now = 0
LCD_Change_use = 0
color_use = 0
# V1.61: 颜色选择器状态联动 —— 记录上次关联状态，仅在"刚进入"状态2/4时设默认色
_last_color_state = [-1]
write_path1 = write_path2 = write_path3 = write_path4 = 0
# V1.61: PC状态底图手动选择烧写（与背景/固件/相册/动图行结构一致）
write_bg_flag = 0
bg_file = 'PC状态图'          # 不含 .bin 后缀；烧写时由选中路径决定
bg_path = None                # 选中的底图 bin 路径（手动选择）；恢复原图时指向内置默认底图
photo_path1 = photo_path2 = photo_path3 = photo_path4 = ''
path1 = path2 = path3 = path4 = ''
# V1.61: 电子时钟控制——是否显示秒数、本机字体下拉、字库烧写标志/数据
SHOW_SECONDS = False                 # 单选框：是否在角落显示小秒
# V1.83: 电子时钟「纯黑背景」开关——True 用整屏黑底+彩色字(不读烧入图片页)，
#   False 保持原行为(先铺 Flash 3826 页烧入的时钟背景图，再用 MIX 绘制数字)。
#   仅作用于电子时钟(状态4)，不影响电子计时(状态6，本就纯黑)。
CLOCK_PURE_BLACK = False
font_path = ''                       # 选中字体对应的本地字体文件(.ttf/.otf/.ttc)路径
font_family = ''                     # 选中的字体族名（下拉预览显示用）
FONT_ITEMS = []                      # [(字体族名, 字体文件路径)]，启动时枚举本机所有字体
write_font_flag = 0                  # 字库烧写排队标志（状态机线程执行）
font_bin_data = None                 # 生成的三段式时钟字库字节(37888B=148页)
_last_sec_drawn = [-1]               # 兼容保留：V1.61 起秒并入一行，每行重画不再用此缓存
D = 0
ser = None
Thread1 = None
_CAPTURE_STOP = threading.Event()   # 采集线程停止信号
_NO_DEV_WARNED = [False]            # 无设备警告只打印一次（去抖）
_APP_RUNNING = [True]               # 全局运行标志：关闭窗口时置 False，停止 TIM1 递归定时器（避免进程残留）
# V1.61: 实时网速采样状态 [上次时间戳, 上次累计收发字节]。首次调用只建立基准返回 0。
# V1.61 起不再用于 PC 状态显示，保留函数备查。
_net_sample = [None, 0]
# V1.61: 磁盘读写活动率采样 [时间戳, 上次累计忙碌ms, 上次读写总字节, 是否有busy_time]
_disk_sample = [None, 0, 0, None]
# V1.61: Wifi 带宽占用率采样 [时间戳, 上次累计字节, 上次使用的网卡名]
_wifi_sample = [None, 0, None]
# V1.61: 可视化平滑+峰值保持状态 [EMA平滑值, 保持峰值]，分别对应 带宽(右下)/磁盘(左下)
# 有活动立即跳起，活动停止后峰值按帧衰减，约 3 秒回落到 0，避免瞬时采样恒显 0。
_net_vis = [0.0, 0.0]
_disk_vis = [0.0, 0.0]

# ---- 串口容错：瞬时异常绝不 close 句柄，改容错计数 + 自动重连 ----
# 真机日志证据：切换显示模式时设备端 USB CDC 瞬时无响应 →
# SER_Read 抛 ClearCommError(PermissionError 13) → 旧代码 ser.close() →
# 句柄永久失效 → 上百次 OSError(9)/PortNotOpenError → 假性断联。
_SER_FAIL_STREAK = [0]              # 连续失败次数（成功即清零）
_SER_LOG_COUNT = [0]                # 失败日志计数（去抖用）
_SER_LAST_PORT = [None]             # 记住端口名，供自动重连使用
_SER_RECONN_THRESHOLD = 12          # 连续失败达到阈值才尝试重连

# UI 控件句柄：原始字节码中 UI_Page 以 STORE_GLOBAL 写入，Get_MSN_Device / 状态机以 LOAD_GLOBAL 引用，故必须在模块顶层定义
s1 = s2 = s3 = None
Label1 = Label2 = Label3 = Label4 = Label5 = Label6 = Label7 = Label8 = None
Label7 = None   # V1.61: PC状态底图行的路径显示 Label
Text1 = None
_DISPLAY_INIT_LOCK = threading.Lock()

# ---- 新版界面：状态选择下拉 / 当前状态标签 / 烧写区显隐 ----
STATE_NAMES = ['动图屏保', 'PC状态默认色', 'PC状态自选色', '电子相册', '电子时钟', 'PC投屏', '电子计时']
# State_machine 数值 0..6 与上表一一对应（V1.61 新增状态6：电子计时）

# ---- V1.61: 电子计时状态机（正计时/倒计时/暂停/重置）----
# 设计：以 time.monotonic() 为基准，避免 sleep 漂移；显示值在读取时现算，
# 暂停时冻结当前秒数。所有状态集中在一个 dict，便于 UI 与屏幕共用。
TIMER_STATE = {
    'mode': 'up',          # 'up' 正计时 / 'down' 倒计时
    'running': False,      # 是否在计时
    'paused': False,       # 是否暂停
    'base_sec': 0,         # 本段起点秒数（开始/恢复时的显示值）
    'start_ts': 0.0,       # 本段计时起点 monotonic
    'frozen_sec': 0,       # 暂停时冻结的秒数
    'initial_sec': 0,      # 倒计时初始秒数（重置回此值）；正计时为 0
}
# UI 计时控件句柄（复选框/时间选择器 Spinbox/按钮），供 _sync_ui 只读联动
TIMER_WIDGETS = []
UI_STATE_COMBO = None     # 状态选择下拉框
UI_STATE_LABEL = None     # 当前状态标签（显示【状态名】）
UI_CONFIRM_BTN = None     # 确认按钮
UI_SETTINGS_BTN = None    # 设置按钮（显隐烧写区）
UI_BURN_WIDGETS = []      # 烧写区控件列表（可隐藏/显示）
UI_BURN_VISIBLE = False   # 烧写区当前可见性（默认关闭，点『设置』展开）
_SOURCE_COMBO = None      # 投屏来源下拉框(显示器/窗体)
_SOURCE_BTN = None        # 投屏来源刷新按钮

# ---- UI 线程安全调度 ----
# 架构：UI_Page 在子线程 Thread2 运行 tkinter mainloop；设备逻辑在主线程。
# tkinter 控件只能由创建它的线程操作，否则窗口关闭后抛
# "RuntimeError: main thread is not in main loop"。
# 所有跨线程的控件更新统一通过 ui_call() 投递到 UI 线程执行。
UI_ROOT = None            # Tk 根窗口对象（UI 线程内赋值）
_UI_RUNNING = False       # UI 线程是否存活（关闭时置 False，投递自动丢弃）
UI_JOB_QUEUE = queue.Queue()   # 主线程 -> UI 线程的更新任务队列
_TK_TRAY_MENU = None      # V1.61: 持有托盘菜单引用，防止 GC 提前销毁


def ui_call(fn, *args, **kwargs):
    """线程安全地把 fn(*args, **kwargs) 投递到 UI 线程执行。"""
    if not _UI_RUNNING or UI_ROOT is None:
        return False
    try:
        UI_JOB_QUEUE.put_nowait((fn, args, kwargs))
        return True
    except Exception:
        return False


# ============================================================
# V1.61: 系统托盘（纯 ctypes 调 Shell_NotifyIconW，零新增依赖）
# ------------------------------------------------------------
# 设计要点：
#   1) 托盘图标必须有消息窗口接收鼠标事件。这里在独立守护线程里
#      RegisterClassW + CreateWindowExW 建一个不可见消息窗，跑自己的
#      GetMessageW 循环——不占用 tkinter 主线程的消息循环。
#   2) 菜单命令（恢复/退出）在托盘线程产生，绝对不能直接操作 tkinter
#      控件，统一经 ui_call() 回投到 UI 线程执行。
#   3) 退出时 NIM_DELETE 删除图标，避免任务栏托盘残留幽灵图标。
#   4) Windows 专属：非 Windows（如沙箱/Linux）静默降级为不可用，
#      不影响程序其余功能，便于跨平台回归测试。
# ============================================================
_TRAY = {
    'hwnd': 0,
    'thread': None,
    'running': False,
    'tid': 0,
    'status': 'idle',        # V1.61: idle/starting/ready/failed —— 隐藏前防呆依据
    'error': '',
}
_WM_TRAY = 0x0800 + 1        # WM_USER + 1：托盘回调消息
_ID_TRAY = 1                 # 托盘图标 ID
_ID_RESTORE = 1001           # 菜单「恢复」命令 ID
_ID_EXIT = 1002              # 菜单「退出」命令 ID
_ID_ABOUT = 1003             # V1.61: 菜单「关于」命令 ID
_ID_MODE_BASE = 1010         # V1.74: 「显示模式」子菜单命令 ID 起始（+0~6 对应 STATE_NAMES）
_ID_TIMER_START = 1020       # V1.77: 托盘「电子计时」二级菜单命令 ID（开始/暂停/重置）
_ID_TIMER_PAUSE = 1021
_ID_TIMER_RESET = 1022
# V1.77: 重构批次数——窗口标题显示，用于标记当前重构进度。
# 与版本记录 V1.61rNN 的 NN 一致：V1.72=r12 … V1.84=r24。每次重构 +1。
REBUILD_COUNT = 24
# V1.61: 「关于」信息（完善者 / GitHub 地址）——集中为常量，发布前改这里即可
# 完善者身份 + 开源仓库 + Release 下载页，程序内「关于」对话框完整展示。
GITHUB_URL = 'https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource'
GITHUB_RELEASE_URL = GITHUB_URL + '/releases'
_ABOUT_TITLE = '关于 MSU2 MINI Demo'
_ABOUT_TEXT = (
    'MSU2 MINI Demo —— 上位机程序（逆向重建与功能扩展版）\n\n'
    '完善者：icecity0079（开源维护 / 功能完善）\n'
    '本程序由 MSU2_MINI_DemoV1.6.exe 经字节码级逆向、等价重建而来，\n'
    '并在真机反馈驱动下持续迭代至 V1.61。\n\n'
    'GitHub 开源仓库（源码 / 开发文档 / 完整版本记录）：\n'
    + GITHUB_URL + '\n\n'
    'Release 发布下载（exe / 底图设计器 / 继承包）：\n'
    + GITHUB_RELEASE_URL + '\n\n'
    '许可证：MIT\n'
    '构建：Python 3.11 + tkinter + PyInstaller'
)
_NIF_MESSAGE = 0x00000001
_NIF_ICON = 0x00000002
_NIF_TIP = 0x00000004
_NIM_ADD = 0x00000000
_NIM_DELETE = 0x00000002
_MF_STRING = 0x00000000
_MF_POPUP = 0x00000010          # V1.77: Win32 后备菜单二级弹出标志
_TPM_RIGHTBUTTON = 0x00000002
_IDI_APPLICATION = 32512


def _is_windows():
    return os.name == 'nt'


def _tray_diag(msg):
    """V1.61: 托盘诊断写入 %TEMP%/msu2_tray_diag.log + 控制台。

    windowed 程序无控制台，且托盘线程早于 UI 日志区就绪，故必须落盘，
    真机排查"托盘没出现"时直接看这个文件。
    """
    line = '[托盘诊断] %s' % msg
    try:
        print(line)
    except Exception:
        pass
    try:
        import tempfile
        _p = os.path.join(tempfile.gettempdir(), 'msu2_tray_diag.log')
        with open(_p, 'a', encoding='utf-8') as _f:
            _f.write('%s %s\n' % (time.strftime('%H:%M:%S'), line))
    except Exception:
        pass


if _is_windows():
    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ('cbSize', wintypes.DWORD),
            ('hWnd', wintypes.HWND),
            ('uID', wintypes.UINT),
            ('uFlags', wintypes.UINT),
            ('uCallbackMessage', wintypes.UINT),
            ('hIcon', wintypes.HICON),
            ('szTip', wintypes.WCHAR * 128),
            ('dwState', wintypes.DWORD),
            ('dwStateMask', wintypes.DWORD),
            ('szInfo', wintypes.WCHAR * 256),
            ('uTimeout', wintypes.UINT),
            ('szInfoTitle', wintypes.WCHAR * 64),
            ('dwInfoFlags', wintypes.DWORD),
            ('guidItem', ctypes.c_byte * 16),
            ('hBalloonIcon', wintypes.HICON),
        ]

    class _WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ('style', wintypes.UINT),
            ('lpfnWndProc', ctypes.c_void_p),
            ('cbClsExtra', ctypes.c_int),
            ('cbWndExtra', ctypes.c_int),
            ('hInstance', wintypes.HINSTANCE),
            ('hIcon', wintypes.HICON),
            # V1.61a: ctypes.wintypes 在 Windows Python 3.11 无 HCURSOR，
            # 用 HANDLE(c_void_p) 等价替代，避免模块加载即 AttributeError
            ('hCursor', wintypes.HANDLE),
            ('hbrBackground', wintypes.HBRUSH),
            ('lpszMenuName', wintypes.LPCWSTR),
            ('lpszClassName', wintypes.LPCWSTR),
        ]

    # V1.61a: wintypes 同样无 LRESULT，Windows LRESULT = LONG_PTR = 有符号指针宽
    _WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND,
                                  wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


def _tray_restore_ui():
    """在 UI 线程执行：从托盘恢复窗口。"""
    root = UI_ROOT
    if root is None:
        return
    try:
        root.deiconify()      # 撤销 withdraw，重新显示
        root.lift()
        root.attributes('-topmost', True)
        root.after(180, lambda: root.attributes('-topmost', False))
    except Exception as _e:
        print('[托盘] 恢复失败: %s' % _e)
    print('界面已从托盘恢复')


def _tray_exit_ui():
    """在 UI 线程执行：托盘菜单「退出」→ 走统一二次确认退出流程。"""
    request_app_exit('托盘菜单退出')


def _tray_set_mode_ui(idx):
    """V1.75: 在 UI 线程执行——托盘「显示模式」一级菜单直选。

    与界面「确认」按钮 `_on_confirm()` 等价：设置 State_machine + State_change，
    并同步界面下拉，避免托盘切完模式后界面下拉显示旧值造成误解。

    V1.75: 重复选择当前模式（idx == State_machine）直接返回——不写 State_change、
    不动下拉，避免无意义的模式重绘/抖动。
    """
    global State_machine, State_change
    try:
        idx = int(idx)
    except Exception:
        return
    if not (0 <= idx < len(STATE_NAMES)):
        return
    if idx == State_machine:                       # V1.75: 重复选择不再切换
        print('[托盘] 已是当前模式【%s】，跳过重复切换' % STATE_NAMES[idx])
        return
    State_machine = idx
    State_change = 1
    try:
        if UI_STATE_COMBO is not None:
            UI_STATE_COMBO.current(idx)
    except Exception:
        pass
    print('[托盘] 切换显示状态 => 【%s】' % STATE_NAMES[idx])


def _tray_timer_ui(op):
    """V1.77: 在 UI 线程执行——托盘「电子计时」二级菜单（开始/暂停/重置）。

    复用界面计时器的核心函数 timer_start/pause/reset，行为与点界面按钮一致。
    「开始」需要时间选择器 h/m/s 与倒计时标志，从 UI 控件读取；若当前不在
    状态6(电子计时)，先切过去再操作，确保计时画面立即显示。
    """
    global State_machine, State_change
    try:
        if op == 'start':
            # 读界面时间选择器值（正计时按界面逻辑强制从 0 起算）
            h = m = s = 0
            countdown = False
            try:
                # TIMER_WIDGETS 前三项固定为时/分/秒 Spinbox
                if UI_ROOT is not None and len(TIMER_WIDGETS) >= 3:
                    def _iv(_w):
                        try:
                            return int(_w.get()) if str(_w.get()).strip() else 0
                        except Exception:
                            return 0
                    h, m, s = _iv(TIMER_WIDGETS[0]), _iv(TIMER_WIDGETS[1]), _iv(TIMER_WIDGETS[2])
            except Exception:
                pass
            if State_machine != 6:
                State_machine = 6
                State_change = 1
                try:
                    if UI_STATE_COMBO is not None:
                        UI_STATE_COMBO.current(6)
                except Exception:
                    pass
            timer_start(h, m, s, countdown)
            print('[托盘] 电子计时-开始: %02d:%02d:%02d' % (h, m, s))
        elif op == 'pause':
            timer_pause()
            print('[托盘] 电子计时-暂停: %02d:%02d:%02d' %
                  timer_sec_to_hms(timer_now_sec()))
        elif op == 'reset':
            timer_reset()
            print('[托盘] 电子计时-重置: %02d:%02d:%02d' %
                  timer_sec_to_hms(timer_now_sec()))
        else:
            return
        State_change = 1     # 确保主循环刷新显示（暂停冻结后也要重绘一帧）
    except Exception as _e:
        print('[托盘] 电子计时操作 %s 失败: %s' % (op, _e))


def _tk_tray_menu_ui(x, y):
    """V1.61: 在 UI 线程用 tkinter 原生菜单显示托盘菜单（中文渲染可靠）。

    背景：V1.58/V1.59 用 Win32 AppendMenuW 弹原生菜单，即便补了 argtypes，
    真机上中文菜单项仍不显示/乱码。根因是 ctypes 调 AppendMenuW 的字符串
    指针在不同 Python/系统组合下不稳定，且 SetForegroundWindow 常被系统
    前台锁拒绝导致菜单闪退。tkinter 菜单由 Tk 用系统字体渲染中文，与本程序
    其他中文控件一致可靠，故 V1.61 改为主路径。
    """
    global _TK_TRAY_MENU
    root = UI_ROOT
    if root is None:
        _tray_diag('tkinter菜单跳过：UI_ROOT=None')
        return
    try:
        root.update_idletasks()   # 主窗口已 withdraw，先处理挂起的 idle 任务
        # 先销毁上一个残留菜单，避免连续点击叠加多个 popup
        if _TK_TRAY_MENU is not None:
            try:
                _TK_TRAY_MENU.unpost()
                _TK_TRAY_MENU.destroy()
            except Exception:
                pass
            _TK_TRAY_MENU = None
        m = tk.Menu(root, tearoff=0)
        # V1.75: 「显示模式」改为一级菜单，直接列在「恢复」上方。
        # 当前模式前加 ✔ 标注（非当前项用等宽空格对齐）；重复选择由
        # _tray_set_mode_ui 内部拦截，不触发重绘。
        # lambda 默认参数 _i=_i 绑定，避免循环结束后闭包全部指向最后一个值。
        _cur_mode = State_machine if 0 <= State_machine < len(STATE_NAMES) else -1
        for _i, _name in enumerate(STATE_NAMES):
            _mark = '✔ ' if _i == _cur_mode else '  '
            m.add_command(
                label=_mark + _name,
                command=lambda _i=_i: _tray_set_mode_ui(_i))
        # V1.77: 「电子计时」二级菜单——开始/暂停/重置，子项无 ✔ 标注
        # （与显示模式的 ✔ 当前态区分：计时动作是命令而非状态，无需标记选中）。
        _timer_menu = tk.Menu(m, tearoff=0)
        _timer_menu.add_command(label='开始', command=lambda: _tray_timer_ui('start'))
        _timer_menu.add_command(label='暂停', command=lambda: _tray_timer_ui('pause'))
        _timer_menu.add_command(label='重置', command=lambda: _tray_timer_ui('reset'))
        m.add_cascade(label='电子计时', menu=_timer_menu)
        m.add_command(label='恢复', command=_tray_restore_ui)
        m.add_command(label='关于', command=_tray_about_ui)
        m.add_separator()
        m.add_command(label='退出', command=_tray_exit_ui)
        _TK_TRAY_MENU = m       # 持有引用，防止 GC 在 popup 期间销毁
        # tk_popup 会 grab 指针/键盘并处理焦点，点击选项或失焦后自动收起，
        # 比 post 更适合托盘这种"主窗口已隐藏"的场景。
        m.tk_popup(int(x), int(y))
        _tray_diag('tkinter托盘菜单已显示 (%d,%d)' % (x, y))
    except Exception as _e:
        _tray_diag('tkinter托盘菜单失败: %s' % _e)


def _tray_show_menu(hwnd):
    """在托盘线程响应点击：取鼠标坐标 → 投递 UI 线程弹 tkinter 菜单。

    V1.61: 主路径改为 tkinter 菜单（ui_call 回投 UI 线程，符合"不跨线程操作
    tkinter"的既有约束）；Win32 原生菜单降级为后备（UI 线程未就绪时）。
    """
    try:
        u = ctypes.windll.user32
        pt = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(pt))
        # 主路径：投递 UI 线程用 tkinter 弹菜单（中文可靠）
        if ui_call(_tk_tray_menu_ui, pt.x, pt.y):
            _tray_diag('菜单: 已投递tkinter菜单 (%d,%d)' % (pt.x, pt.y))
            return
        # 后备：UI 线程未就绪，退回 Win32 原生菜单
        _tray_diag('菜单: UI线程未就绪，回退Win32菜单')
        _tray_show_win32_menu(hwnd, pt.x, pt.y)
    except Exception as _e:
        _tray_diag('弹菜单失败: %s' % _e)


def _tray_show_win32_menu(hwnd, x=None, y=None):
    """后备路径：Win32 原生弹出菜单（仅 UI 线程未就绪时用）。保留 argtypes。"""
    try:
        u = ctypes.windll.user32
        u.CreatePopupMenu.restype = wintypes.HMENU     # 64 位句柄不可截断
        u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT,
                                  ctypes.c_void_p, wintypes.LPCWSTR]
        u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT,
                                     ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     wintypes.HWND, ctypes.c_void_p]
        hmenu = u.CreatePopupMenu()
        # V1.75: 后备菜单同样把 7 个显示模式作为一级菜单列在「恢复」上方，
        # 当前模式前加 ✔ 标注（与主路径 tkinter 菜单一致）。
        _cur_mode = State_machine if 0 <= State_machine < len(STATE_NAMES) else -1
        for _i, _name in enumerate(STATE_NAMES):
            _mark = '✔ ' if _i == _cur_mode else '  '
            u.AppendMenuW(hmenu, _MF_STRING, _ID_MODE_BASE + _i, _mark + _name)
        # V1.77: 「电子计时」二级菜单（开始/暂停/重置，子项无 ✔ 标注）
        u.CreatePopupMenu.restype = wintypes.HMENU
        _sub = u.CreatePopupMenu()
        u.AppendMenuW(_sub, _MF_STRING, _ID_TIMER_START, '开始')
        u.AppendMenuW(_sub, _MF_STRING, _ID_TIMER_PAUSE, '暂停')
        u.AppendMenuW(_sub, _MF_STRING, _ID_TIMER_RESET, '重置')
        u.AppendMenuW(hmenu, _MF_POPUP | _MF_STRING, _sub, '电子计时')
        u.AppendMenuW(hmenu, _MF_STRING, _ID_RESTORE, '恢复')
        u.AppendMenuW(hmenu, _MF_STRING, _ID_ABOUT, '关于')
        u.AppendMenuW(hmenu, _MF_STRING, _ID_EXIT, '退出')
        if x is None or y is None:
            pt = wintypes.POINT()
            u.GetCursorPos(ctypes.byref(pt))
            x, y = pt.x, pt.y
        u.SetForegroundWindow(hwnd)
        u.TrackPopupMenu(hmenu, _TPM_RIGHTBUTTON, x, y, 0, hwnd, None)
        u.DestroyMenu(hmenu)
    except Exception as _e:
        _tray_diag('Win32后备菜单失败: %s' % _e)


def _tray_about_ui():
    """在 UI 线程执行：弹出「关于」对话框（完善者 / GitHub 地址）。"""
    try:
        messagebox.showinfo(_ABOUT_TITLE, _ABOUT_TEXT)
    except Exception as _e:
        print('[托盘] 关于对话框失败: %s' % _e)


def _tray_load_taskbar_icon(u, shell, hinst):
    """V1.61: 加载与任务栏一致的 exe 图标作为托盘图标。

    按优先级尝试：
      1) LoadIconW(hinst, MAKEINTRESOURCE(1)) —— exe 内嵌主图标（PyInstaller icon=）
      2) ExtractIconExW(sys.executable, 0, ...) —— 从 exe 文件提取第一个图标
      3) 回退系统默认应用图标 IDI_APPLICATION
    返回 (hicon, source) 便于诊断日志定位。
    """
    # 方案1：exe 资源里的 ID=1 图标
    try:
        h = u.LoadIconW(hinst, ctypes.cast(1, wintypes.LPCWSTR))
        if h:
            return h, 'exe资源ID1'
    except Exception:
        pass
    # 方案2：从 exe 文件提取（任务栏显示的就是它）
    try:
        import sys as _sys
        exe = _sys.executable
        hbig = wintypes.HICON()
        hsmall = wintypes.HICON()
        shell.ExtractIconExW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_int,
            ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON),
            wintypes.UINT,
        ]
        shell.ExtractIconExW.restype = wintypes.UINT
        n = shell.ExtractIconExW(exe, 0, ctypes.byref(hbig),
                                 ctypes.byref(hsmall), 1)
        if n > 0:
            h = hsmall.value or hbig.value
            if h:
                return h, 'ExtractIconEx'
    except Exception as _e:
        _tray_diag('ExtractIconEx 失败: %s' % _e)
    # 方案3：系统默认图标（V1.58 旧行为）
    h = u.LoadIconW(None, ctypes.cast(_IDI_APPLICATION, wintypes.LPCWSTR))
    return h, 'IDI_APPLICATION(系统默认)'


def _tray_thread_main():
    """托盘线程：建隐藏消息窗 + Shell_NotifyIcon + 消息循环。"""
    _TRAY['status'] = 'starting'
    _tray_diag('线程启动 status=starting')
    try:
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        shell = ctypes.windll.shell32
        # V1.56a: 64 位 Windows 上 ctypes 默认把返回值当 32 位 int，
        # HWND/HICON/HMENU/HINSTANCE 都是指针，必须显式声明 restype 否则截断。
        k.GetModuleHandleW.restype = wintypes.HINSTANCE
        k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        u.CreateWindowExW.restype = wintypes.HWND
        u.LoadIconW.restype = wintypes.HICON
        u.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
        u.DefWindowProcW.restype = ctypes.c_ssize_t
        u.CreatePopupMenu.restype = wintypes.HMENU
        u.RegisterClassW.argtypes = [ctypes.c_void_p]
        u.RegisterClassW.restype = wintypes.ATOM
        # V1.61 关键修复（真机日志证据）：
        #   V1.57 报 "function 'CreateWindowW' not found" —— CreateWindowW 在
        #   user32.dll 里根本不是导出函数（它只是 C 语言宏），实际导出的是
        #   CreateWindowExW。必须用 CreateWindowExW（12 参，首参 dwExStyle）。
        # 签名: (dwExStyle, lpClassName, lpWindowName, dwStyle, x, y, w, h,
        #        hWndParent, hMenu, hInstance, lpParam)
        u.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        shell.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
        shell.Shell_NotifyIconW.restype = wintypes.BOOL
        hinst = k.GetModuleHandleW(None)
        _tray_diag('GetModuleHandleW=%s' % hinst)

        _keep = {}   # 保持 WNDPROC 引用，防止被 GC

        @_WNDPROC
        def _wndproc(hwnd, msg, wparam, lparam):
            if msg == _WM_TRAY:
                ev = lparam & 0xFFFF
                # 左键/右键点击都弹菜单（用户要求"点击后有恢复、退出"）
                if ev in (0x0204, 0x0205, 0x0201):  # RBUTTONUP / LBUTTONUP / LBUTTONDOWN
                    _tray_show_menu(hwnd)
                return 0
            if msg == 0x0111:   # WM_COMMAND
                cmd = wparam & 0xFFFF
                if cmd == _ID_RESTORE:
                    ui_call(_tray_restore_ui)
                elif cmd == _ID_ABOUT:
                    ui_call(_tray_about_ui)
                elif cmd == _ID_EXIT:
                    ui_call(_tray_exit_ui)
                elif _ID_MODE_BASE <= cmd < _ID_MODE_BASE + len(STATE_NAMES):
                    # V1.74: 后备菜单的显示模式命令 → 回投 UI 线程切换
                    ui_call(_tray_set_mode_ui, cmd - _ID_MODE_BASE)
                elif cmd in (_ID_TIMER_START, _ID_TIMER_PAUSE, _ID_TIMER_RESET):
                    # V1.77: 后备菜单的电子计时命令 → 回投 UI 线程
                    ui_call(_tray_timer_ui, {
                        _ID_TIMER_START: 'start', _ID_TIMER_PAUSE: 'pause',
                        _ID_TIMER_RESET: 'reset'}[cmd])
                return 0
            if msg == 0x0002:   # WM_DESTROY
                u.PostQuitMessage(0)
                return 0
            return u.DefWindowProcW(hwnd, msg, wparam, lparam)

        _keep['proc'] = _wndproc
        wc = _WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = ctypes.cast(_wndproc, ctypes.c_void_p)
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = hinst
        wc.hIcon = None
        wc.hCursor = None
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = 'MSU2MiniTrayWnd'
        _keep['cls'] = wc.lpszClassName
        atom = u.RegisterClassW(ctypes.byref(wc))
        # RegisterClassW 返回 0 可能是"类已存在"(ERROR_CLASS_ALREADY_EXISTS=1410)，
        # 此时仍可直接 CreateWindow，不视为失败。
        _tray_diag('RegisterClassW atom=%s err=%s' % (atom, ctypes.get_last_error()))

        hwnd = u.CreateWindowExW(
            0,
            'MSU2MiniTrayWnd', 'MSU2Tray', 0,
            0, 0, 0, 0,
            0, 0, hinst, None)          # V1.61: CreateWindowExW 12 参数完整
        _tray_diag('CreateWindowExW hwnd=%s err=%s' % (hwnd, ctypes.get_last_error()))
        if not hwnd:
            _TRAY['status'] = 'failed'
            _TRAY['error'] = 'CreateWindowExW 返回 0 (err=%s)' % ctypes.get_last_error()
            _tray_diag('隐藏消息窗创建失败: %s' % _TRAY['error'])
            return
        _TRAY['hwnd'] = int(hwnd)

        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = _ID_TRAY
        nid.uFlags = _NIF_MESSAGE | _NIF_ICON | _NIF_TIP
        nid.uCallbackMessage = _WM_TRAY
        # V1.61: 用任务栏 exe 图标，而非系统默认空白图标
        nid.hIcon, _icon_src = _tray_load_taskbar_icon(u, shell, hinst)
        _tray_diag('托盘图标来源=%s hIcon=%s' % (_icon_src, nid.hIcon))
        nid.szTip = 'MSU2 MINI Demo 点击恢复/显示模式/关于/退出'
        ok = shell.Shell_NotifyIconW(_NIM_ADD, ctypes.byref(nid))
        _tray_diag('Shell_NotifyIconW(NIM_ADD)=%s err=%s hIcon=%s' % (
            ok, ctypes.get_last_error(), nid.hIcon))
        if not ok:
            _TRAY['status'] = 'failed'
            _TRAY['error'] = 'Shell_NotifyIconW 失败 (err=%s)' % ctypes.get_last_error()
            _tray_diag(_TRAY['error'])
            return

        _TRAY['status'] = 'ready'
        _tray_diag('STATUS=READY 托盘图标已创建（点击图标弹 恢复/显示模式/关于/退出）')

        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
    except Exception as _e:
        _TRAY['status'] = 'failed'
        _TRAY['error'] = '%s: %s' % (type(_e).__name__, _e)
        _tray_diag('线程异常 %s' % _TRAY['error'])
    finally:
        _TRAY['running'] = False


def tray_start():
    """启动托盘图标（UI 就绪后调用；非 Windows 静默跳过）。"""
    if not _is_windows() or _TRAY['running']:
        return False
    try:
        t = threading.Thread(target=_tray_thread_main, name='TrayIcon', daemon=True)
        _TRAY['thread'] = t
        _TRAY['running'] = True
        _TRAY['tid'] = t.ident or 0
        _TRAY['status'] = 'starting'
        t.start()
        _tray_diag('tray_start 已启动线程')
        return True
    except Exception as _e:
        _TRAY['status'] = 'failed'
        _TRAY['error'] = str(_e)
        _tray_diag('启动失败: %s' % _e)
        _TRAY['running'] = False
        return False


def tray_stop():
    """退出时删除托盘图标并结束消息循环。"""
    if not _is_windows():
        return
    hwnd = _TRAY.get('hwnd', 0)
    try:
        if hwnd:
            shell = ctypes.windll.shell32
            nid = _NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = _ID_TRAY
            shell.Shell_NotifyIconW(_NIM_DELETE, ctypes.byref(nid))
            # PostMessage WM_CLOSE -> WndProc 里 PostQuitMessage 结束循环
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
    except Exception as _e:
        print('[托盘] 清理失败: %s' % _e)
    _TRAY['running'] = False
    _TRAY['hwnd'] = 0


def request_app_exit(reason=''):
    """V1.61 统一退出入口：二次确认 → 完整清理。

    必须在 UI 线程调用（窗口关闭协议本身就是 UI 线程；托盘菜单已通过
    ui_call 回投）。用户点「否」则取消退出，程序继续运行。
    """
    global _UI_RUNNING
    try:
        ok = messagebox.askyesno(
            '退出确认',
            '确定要退出 MSU2 MINI Demo 吗？\n\n点「否」可继续运行。')
    except Exception:
        ok = True          # 无头/测试环境弹窗失败时按确认处理，保证可退出
    if not ok:
        print('[退出] 已取消%s，程序继续运行' % (('(' + reason + ')') if reason else ''))
        return False
    _do_app_exit()
    return True


def _do_app_exit():
    """真正退出：清理托盘/采集/WGC/窗口后强制终止进程。"""
    global _UI_RUNNING
    _UI_RUNNING = False
    _APP_RUNNING[0] = False
    _CAPTURE_STOP.set()
    try:
        wgc_stop()                   # 释放 WGC 捕获会话(若开启)
    except Exception:
        pass
    tray_stop()
    root = UI_ROOT
    if root is not None:
        try:
            root.withdraw()      # 先隐藏，避免 destroy 瞬间托盘图标闪烁
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass
    # 主循环可能卡在 comports()/串口读取；os._exit 彻底避免后台残留
    os._exit(0)


def hide_ui_to_tray():
    """V1.61 隐藏界面按钮：确认托盘就绪后才 withdraw，避免藏起来找不回。"""
    root = UI_ROOT
    if root is None:
        return False
    # V1.61 防呆：托盘未就绪时禁止隐藏，否则用户无法恢复程序
    if _is_windows():
        st = _TRAY.get('status')
        if st not in ('ready',):
            detail = _TRAY.get('error', '')
            msg = ('托盘图标尚未就绪（状态=%s），现在隐藏将无法恢复程序。\n\n'
                   '请稍候 1~2 秒重试；若一直失败，可查看诊断日志：\n'
                   '%%TEMP%%/msu2_tray_diag.log' % st)
            if detail:
                msg += '\n\n错误：%s' % detail
            try:
                messagebox.showwarning('无法隐藏界面', msg)
            except Exception:
                pass
            _tray_diag('拒绝隐藏：托盘状态=%s error=%s' % (st, detail))
            return False
    try:
        root.withdraw()          # 撤销任务栏与桌面显示，窗口仍存活
        print('界面已隐藏到托盘（点击托盘图标可恢复）')
        _tray_diag('界面已 withdraw，托盘 status=%s' % _TRAY.get('status'))
        return True
    except Exception as _e:
        print('[托盘] 隐藏失败: %s' % _e)
        return False


# ---- GUI 日志桥：所有 print 同步投递到日志区（由 UI 线程执行） ----
# 目的：真机上"识别一下马上断联"必须可观测。诊断日志不再只存在控制台，
# 而是直接出现在界面"日志输出"区；console 版仍保留原始 stdout。
_LOG_LIMIT = 600                      # 日志区最多保留行数，超出自动裁剪
_LOG_HIGHFREQ = ('截屏耗时',)         # 60fps 高频日志降频显示
_LOG_SKIP = [0]


def _append_log_line(line):
    """在 UI 线程内向日志区追加一行；调用方必须已切换到 UI 线程。"""
    try:
        if Text1 is None:
            return
        Text1.insert(END, line + '\n')
        Text1.see(END)
        _lines = int(Text1.index('end-1c').split('.')[0])
        if _lines > _LOG_LIMIT:
            Text1.delete('1.0', '%d.0' % (_lines - _LOG_LIMIT))
    except Exception:
        pass


def _push_log(line):
    """任意线程安全地投递一行日志。"""
    ui_call(lambda: _append_log_line(line))


class _GuiLogWriter:
    """把 print 桥接到 GUI 日志区，同时保留原 stdout。"""

    def __init__(self, orig):
        self._orig = orig
        self._buf = ''

    def write(self, s):
        if not s:
            return 0
        try:
            if self._orig is not None:
                self._orig.write(s)
                self._orig.flush()
        except Exception:
            pass
        self._buf += s
        while '\n' in self._buf:
            line, self._buf = self._buf.split('\n', 1)
            line = line.rstrip()
            if not line:
                continue
            if any(k in line for k in _LOG_HIGHFREQ):
                _LOG_SKIP[0] += 1
                if _LOG_SKIP[0] % 30 != 0:
                    continue
            _push_log(line)
        return len(s)

    def flush(self):
        try:
            if self._orig is not None:
                self._orig.flush()
        except Exception:
            pass


def _install_gui_log():
    """在 UI 控件创建完成后调用，此后所有 print 自动进日志区。"""
    try:
        orig = sys.stdout
    except Exception:
        orig = None
    sys.stdout = _GuiLogWriter(orig)


# ============================================================================
# 【增强模块 1】60fps 高速采集 + 【增强模块 2】投屏来源选择(显示器+窗体)（已内联，无需外部文件）
# ----------------------------------------------------------------------------
# 三板斧：dxcam/mss 高速采集 -> numpy 向量化 RGB565 -> FrameLimiter 精确 60fps
# 协议不变：resize_crop -> to_rgb565_fast -> Screen_Date_Process 逐字节等价
# 带宽保护：USB Full Speed CDC ~900KB/s，帧长超预算时自动降帧，动态画面不丢包
# ============================================================================
TARGET_FPS = 60
FRAME_INTERVAL = 1.0 / TARGET_FPS
USB_CDC_BW = 900000                          # CH32X033 USB Full Speed CDC 保守带宽 ~900KB/s
MAX_FRAME_BYTES = int(USB_CDC_BW / TARGET_FPS)   # 60fps 预算 15000 B/帧
CAPTURE_BACKEND = 'auto'                     # auto | dxcam | mss

# V1.79 稳帧带宽保护：真机日志铁证——帧长在 16KB~37KB 间随画面复杂度突变，
# 旧逻辑对每个超预算帧立即 safe_fps=900000/帧长 降帧，帧长一降又逐帧 +1 回升，
# 导致帧率在 24↔55fps 反复横跳，屏幕出现随机闪/顿。改为滑动平均 + 滞回 + 稳定期：
#   • 用最近 N 帧平均帧长判断，单帧突刺不立即改帧率；
#   • 降帧/升帧用双阈值滞回，中间区保持不动；
#   • 每次调整后锁定 hold_frames 帧不重复调整，杜绝锯齿。
BW_AVG_WINDOW = 8           # 滑动平均窗口(帧)
BW_HYST_UP = 0.70           # 平均帧长低于 0.70*预算才升帧(留足余量)
BW_HYST_DOWN = 1.15         # 平均帧长高于 1.15*预算才降帧(容忍单帧突刺)
BW_DOWN_MARGIN = 0.85       # 降帧目标留 15% 带宽余量，一次降到位不逐步降
BW_HOLD_FRAMES = 90         # 调整后稳定期帧数(~1.5s@60fps)，防帧率锯齿
BW_MIN_FPS = 20             # 降帧下限(旧逻辑 max(5) 过低，5fps 画面必卡)

# 投屏来源选择状态（线程安全：UI 线程写、采集线程读）
_DISPLAY_LOCK = threading.Lock()
_selected_monitor = 1          # mss.monitors 索引: 0=全部屏幕合成, 1=主屏, 2=虚拟屏...
_display_dirty = False
display_capture = None         # 全局采集器，UI 下拉框与采集线程共享

# 投屏源：kind='monitor' 按显示器索引抓屏；kind='window' 按窗体句柄抓窗口矩形
_capture_source = {'kind': 'monitor', 'index': 1, 'hwnd': 0, 'title': ''}

# 抗遮挡模式：开启后窗体投屏优先用 PrintWindow(不受遮挡)，全黑/失败则回退置前抓屏
_ANTI_OCCLUSION = False
_ANTI_LOCK = threading.Lock()

# V1.61 纯歌词黑底模式：把透明歌词窗的 alpha 合成到黑底（去掉背后画面）
_LYRICS_BLACK = False
_LYRICS_LOCK = threading.Lock()

# V1.61 歌词按高度缩放时占 LCD 高度的比例(0<f<=1)。
#   1.0 = 字撑满 80px 高度（默认，用户要"按高度显示"）；
#   0.85 = 上下各留 6px 黑边，避免贴边裁切。改这里即可全局调节字号。
LYRICS_HEIGHT_FILL = 1.0

# V1.61 歌词水平对齐：'left'(默认,从左侧开始)/'center'/'right'。
#   超宽歌词按高度放大后，从哪一侧裁切/贴靠；改这里即可全局切换。
LYRICS_X_ALIGN = 'left'


def get_lyrics_black():
    with _LYRICS_LOCK:
        return _LYRICS_BLACK


def set_lyrics_black(flag):
    global _LYRICS_BLACK
    with _LYRICS_LOCK:
        _LYRICS_BLACK = bool(flag)
    return _LYRICS_BLACK


def get_anti_occlusion():
    with _ANTI_LOCK:
        return _ANTI_OCCLUSION


def set_anti_occlusion(flag):
    global _ANTI_OCCLUSION
    with _ANTI_LOCK:
        _ANTI_OCCLUSION = bool(flag)
    return _ANTI_OCCLUSION


def get_capture_source():
    """返回当前投屏源快照（线程安全）。"""
    with _DISPLAY_LOCK:
        return dict(_capture_source)


def set_capture_source(kind, index=0, hwnd=0, title=''):
    """切换投屏源：kind='monitor'|'window'。返回实际生效的快照。"""
    global _capture_source, _display_dirty, _selected_monitor
    with _DISPLAY_LOCK:
        new = {'kind': kind, 'index': int(index), 'hwnd': int(hwnd), 'title': title}
        if new != _capture_source:
            _capture_source = new
            _display_dirty = True
        if kind == 'monitor':
            _selected_monitor = new['index']
        return dict(_capture_source)


def get_selected_monitor():
    """兼容旧接口：显示器源返回 mss 索引；窗体源返回 0。"""
    with _DISPLAY_LOCK:
        return _capture_source['index'] if _capture_source['kind'] == 'monitor' else 0


def set_selected_monitor(idx, total=None):
    """兼容旧接口：切换到显示器投屏源。"""
    global _selected_monitor, _display_dirty, _capture_source
    with _DISPLAY_LOCK:
        if total is not None:
            idx = max(0, min(total - 1, int(idx)))
        if (_capture_source['kind'] != 'monitor' or
                idx != _capture_source['index']):
            _capture_source = {'kind': 'monitor', 'index': idx, 'hwnd': 0, 'title': ''}
            _selected_monitor = idx
            _display_dirty = True
        return idx


def consume_display_change():
    global _display_dirty
    with _DISPLAY_LOCK:
        changed = _display_dirty
        _display_dirty = False
        return changed


def enumerate_monitors(mss_module=None):
    """枚举系统显示器 -> [(index, label), ...]；index 为 mss.monitors 索引"""
    if mss_module is None:
        import mss as mss_module
    with mss_module.mss() as sct:
        mons = sct.monitors
    out = []
    for i, m in enumerate(mons):
        w, h = m['width'], m['height']
        if i == 0:
            label = f'全部屏幕 ({w}x{h})'
        else:
            label = f'显示器{i} ({w}x{h}) @({m["left"]},{m["top"]})'
        out.append((i, label))
    return out


# V1.61: 隐藏/工具/分层窗体识别所需常量
WS_EX_TOOLWINDOW = 0x00000080     # 工具窗：不在任务栏/Alt-Tab 显示，但 EnumWindows 可见
WS_EX_LAYERED    = 0x00080000     # 分层窗：eslyric 透明歌词窗的核心标志
WS_EX_NOACTIVATE = 0x08000000     # 不激活窗：歌词悬浮窗常见
GWL_EXSTYLE      = -20
# 系统壳/无客户区窗口类名黑名单：这类窗口即使可见也无投屏价值
_SYS_WINDOW_CLASSES = {
    'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd',
    'Button', 'Static', 'Edit', '#32768', '#32769', '#32770',
    'MSCTFIME UI', 'IME', 'DWM', 'TooltipWindowClass',
}


def _win_exstyle(hwnd):
    """读窗口扩展样式 GWL_EXSTYLE(-20)，返回无符号 32 位值。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        is64 = ctypes.sizeof(ctypes.c_void_p) == 8
        fn = u.GetWindowLongPtrW if is64 else u.GetWindowLongW
        fn.restype = ctypes.c_longlong if is64 else wintypes.LONG
        fn.argtypes = [wintypes.HWND, ctypes.c_int]
        return int(fn(hwnd, GWL_EXSTYLE)) & 0xFFFFFFFF
    except Exception:
        return 0


def _is_layered_hwnd(hwnd):
    """V1.61 动态判断窗口是否为分层透明窗（WS_EX_LAYERED）。

    关键：不能依赖枚举时的 lyrics 标记——eslyric 歌词窗若有标题会被归入
    普通「应用窗体」、标记 False，从而走矩形抓屏+置前路径（永在最前+白闪）。
    这里在抓屏时直接读窗口样式，覆盖一切枚举标记，从源头根治。
    """
    try:
        return bool(_win_exstyle(hwnd) & WS_EX_LAYERED)
    except Exception:
        return False


def _win_class_name(hwnd):
    """读窗口类名（用于无标题窗的可读标签兜底）。"""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
        return buf.value or ''
    except Exception:
        return ''


def _win_process_name(hwnd):
    """读窗口所属进程名（如 foobar2000.exe），用于无标题窗标签兜底。"""
    try:
        import ctypes
        from ctypes import wintypes
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ''
        try:
            import psutil
            return psutil.Process(pid.value).name()
        except Exception:
            return ''
    except Exception:
        return ''


def enumerate_windows(include_hidden=True):
    """枚举可投屏窗体 -> [(hwnd, title), ...]。

    V1.61 扩展：支持隐藏/工具/分层窗体（典型：foobar2000 eslyric 透明歌词窗）。
    这类窗口特征：WS_EX_TOOLWINDOW|WS_EX_LAYERED|WS_EX_NOACTIVATE，标题为空、
    高度偏小（歌词条常 30~70px）。旧版用「无标题直接跳过」+「高<80 判小窗」
    两道规则把它们挡在列表外。

    过滤规则（V1.65 收紧）：
      1) 系统壳类名 / 本程序自身窗口 → 跳过
      2) 普通窗口：必须可见 + 有标题，宽>=60 且 高>=40 → 加入
      3) 浮窗（仅 WS_EX_LAYERED 分层窗 / WS_EX_TOOLWINDOW 工具窗）：
         include_hidden=True 时加入，宽>=40 且 高>=20，且需有标题或可识别
         进程名；加 【透明窗】/【工具窗】 前缀 + hwnd 尾号区分。
         V1.64 曾把"不可见/无标题"也算隐藏窗候选，真机后台大量匿名窗口
         涌入下拉 → V1.65 移除该规则，根治"隐藏窗口过多"。
      4) 按 hwnd 去重(非标题)；最多 100 个，避免下拉爆炸。
    V1.62: 旧版按标题去重会丢掉同名的不同窗口(多个资源管理器/Chrome 窗口)；
           且 callback 异常静默 pass、整体异常返回空列表，导致用户点"刷新"
           有时拿不到桌面窗体列表。现改为按 hwnd 去重、跳过原因统计、异常
           时保留上次成功枚举结果。
    非 Windows 平台返回空列表。
    """
    if sys.platform != 'win32':
        return []
    skipped = {}                      # V1.62: 跳过原因统计，替代静默 pass
    _no_title_diag = []               # V1.69: 无标题窗诊断样本(最多20条)

    def _skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self_pid = os.getpid()
        found = []

        def _cb(hwnd, _lparam):
            try:
                visible = bool(user32.IsWindowVisible(hwnd))
                cls = _win_class_name(hwnd)
                if cls in _SYS_WINDOW_CLASSES and cls != '#32770':
                    # V1.64: #32770 是对话框类，大量真实应用主窗口（设置/播放器）
                    # 用它，不能一刀切当系统壳过滤；其余系统壳类仍跳过。
                    _skip('系统壳类')
                    return True
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == self_pid:
                    _skip('自身进程')
                    return True
                r = wintypes.RECT()
                if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
                    _skip('矩形读取失败')
                    return True
                w, h = r.right - r.left, r.bottom - r.top
                if w <= 0 or h <= 0:
                    _skip('零尺寸')
                    return True

                n = user32.GetWindowTextLengthW(hwnd)
                title = ''
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    title = (buf.value or '').strip()

                ex = _win_exstyle(hwnd)
                is_tool = bool(ex & WS_EX_TOOLWINDOW)
                is_layered = bool(ex & WS_EX_LAYERED)
                # V1.65 收紧隐藏窗（修复"隐藏窗口过多"）：
                # V1.64 把 (not visible) 和 (not title) 也算隐藏窗候选，真机上
                # 系统后台几百个不可见/无标题窗口全部涌进下拉。真正有价值的
                # "隐藏窗"只有两类：分层窗(WS_EX_LAYERED，eslyric 歌词窗)和
                # 工具窗(WS_EX_TOOLWINDOW)。且要求具备可识别标识（标题或进程名），
                # 纯无标题 + 无进程名的匿名不可见窗口一律跳过。
                # V1.70「控制过滤此类应用」：已知歌词应用类名白名单。
                #   真机日志确认 foobar2000 eslyric 插件窗口类名含 uie_eslyric_*
                #   （desktop_wnd_class 桌面歌词 / ctrlbar_wnd_class 控制栏）。
                #   这类窗口无条件归入歌词窗（不受标题/最小化/分层标志影响），
                #   与下方"有标题普通窗不判歌词条"形成闭环：歌词应用进歌词窗，
                #   哪吒等正常视频窗回落普通【应用窗体】。
                is_lyrics_app = ('eslyric' in cls.lower())
                if is_lyrics_app:
                    _pn = _win_process_name(hwnd)
                    _parts = [p for p in (_pn, cls) if p]
                    _base = title or '·'.join(_parts) or '歌词应用'
                    found.append((int(hwnd),
                                  f'【歌词窗】{_base} #{int(hwnd) & 0xFFFF}'))
                    return True

                is_float = is_tool or is_layered
                if is_float:
                    if not include_hidden:
                        _skip('浮窗未纳入')
                        return True
                    # V1.76: 纯工具窗(WS_EX_TOOLWINDOW 且非 WS_EX_LAYERED)作用不大，
                    # 真机日志里这类窗口大量涌入投屏源下拉(100 个塞满)。eslyric
                    # 歌词窗由上方 is_lyrics_app 白名单单独捞回、横条歌词窗由下方
                    # is_lyrics_bar 捞回，均不依赖纯工具窗路径，故这里直接排除。
                    # 分层窗(WS_EX_LAYERED)保留——可能是透明歌词条(V1.67 核心需求)。
                    if is_tool and not is_layered:
                        _skip('工具窗已排除')
                        return True
                    # 分层/工具窗放宽尺寸下限（歌词条常 30~70px）
                    if w < 40 or h < 20:
                        _skip('浮窗过小')
                        return True
                    pn = _win_process_name(hwnd)
                    parts = [p for p in (pn, cls) if p]
                    if not title and not parts:
                        _skip('浮窗无标识')
                        return True
                    base = title or '·'.join(parts) or '窗口'
                    tag = ('【透明窗】' if is_layered else '【工具窗】')
                    label = f'{tag}{base} #{int(hwnd) & 0xFFFF}'
                    found.append((int(hwnd), label))
                else:
                    # 普通窗：V1.65 恢复"必须可见 + 有标题"。
                    # V1.64 允许不可见/无标题普通窗导致列表爆炸。
                    #
                    # V1.69 精准捞回 eslyric 桌面歌词条：
                    #   真机反馈"eslyric 窗口还是显示不出来"——eslyric 桌面歌词
                    #   是没有标题的横条窗，且部分版本不带 WS_EX_LAYERED/TOOLWINDOW，
                    #   于是落入本分支被"无标题"一刀切掉。歌词条的几何特征极鲜明：
                    #   宽远大于高(>=3 倍)、高度 20~120px。只捞满足该特征且带
                    #   类名/进程名的窗，系统后台匿名小窗/全屏窗都不满足，不会重现
                    #   V1.64 的隐藏窗暴增。用【歌词窗】前缀归入透明/工具分组并
                    #   自动开启歌词黑底。
                    #
                    # V1.70 真机修正（用户："哪吒那个是正常窗体，不应显示在歌词窗口中"）：
                    #   哪吒是 1795x1050 的正常视频窗(有标题)。真机在某帧被最小化，
                    #   矩形退化为 (-32000,-32000,276,45)——-32000 是 Windows 最小化
                    #   哨兵坐标，而 276x45 恰好命中 V1.69 横条规则 → 误标【歌词窗】→
                    #   自动开歌词黑底 → 视频被当歌词合成/净化 → 画面丢失。
                    #   两道保险：① 最小化/超界矩形(left<=-30000 or top<=-30000)不判歌词条；
                    #   ② 有标题=正常窗体(真歌词条 eslyric 无标题、用类名做标签)，不判歌词条。
                    #   这样哪吒回落到普通窗分支→【应用窗体】→V1.68 抗遮挡 WGC 主路径。
                    _minimized = (r.left <= -30000 or r.top <= -30000)
                    is_lyrics_bar = (
                        not _minimized and not title
                        and w >= 100 and 20 <= h <= 120 and w >= h * 3
                    )
                    if is_lyrics_bar:
                        pn = _win_process_name(hwnd)
                        parts = [p for p in (pn, cls) if p]
                        base = '·'.join(parts) or '歌词窗'
                        label = f'【歌词窗】{base} #{int(hwnd) & 0xFFFF}'
                        found.append((int(hwnd), label))
                        return True
                    if not visible or not title:
                        # V1.69 诊断：记录被"无标题"挡掉的窗口特征，真机若仍
                        # 找不到某个歌词窗，可直接看日志里的类名/进程/尺寸。
                        if len(_no_title_diag) < 20:
                            _pn = _win_process_name(hwnd)
                            _no_title_diag.append(
                                f'{cls[:18]}|{_pn[:18]}|{w}x{h}|vis={int(visible)}')
                        _skip('普通窗不可见或无标题')
                        return True
                    if title == 'Program Manager' or w < 60 or h < 40:
                        _skip('普通窗过小/桌面')
                        return True
                    found.append((int(hwnd), title))
            except Exception as e:
                _skip('回调异常:%s' % type(e).__name__)
            return True

        user32.EnumWindows(proc_type(_cb), 0)
    except Exception as e:
        _last = getattr(enumerate_windows, '_last', [])
        print(f'枚举应用窗体失败: {e}（保留上次 {len(_last)} 项）')
        return list(_last)

    if skipped:
        print(f'窗体枚举跳过统计: {skipped}')
    if _no_title_diag:
        print(f'无标题窗诊断(找歌词窗用,类|进程|尺寸|可见): {_no_title_diag}')

    seen, out = set(), []
    for hwnd, title in found:
        # V1.62: 按 hwnd 去重。旧版按标题去重，同名不同窗口只留第一个，
        # 用户刷新后在下拉里找不到刚打开的窗口。
        if hwnd in seen:
            _skip('同hwnd重复')
            continue
        seen.add(hwnd)
        out.append((hwnd, title))
        # V1.65: 上限 200 → 100。V1.64 为"找全窗体"提到 200，配合隐藏窗
        # 放宽导致下拉爆炸；收紧隐藏窗候选后 100 足够覆盖正常多窗口桌面。
        if len(out) >= 100:
            break
    if out:
        enumerate_windows._last = list(out)
    return list(out) if out else list(getattr(enumerate_windows, '_last', []))


def enumerate_capture_sources(mss_module=None, include_hidden=True):
    """统一枚举投屏源 -> [(source, label), ...]。

    source 为 dict(kind,index,hwnd,title,lyrics)；窗体分组前插入 source=None 的
    分隔行，UI 选择时跳过。下拉直接显示 label。

    V1.67: include_hidden 默认恢复 True——V1.66 改成 False 导致"显示不出透明
    的窗体程序"（eslyric 分层歌词窗等被挡在下拉之外），这是用户最早的核心
    需求。V1.65 的收紧逻辑仍保留：只有分层窗(WS_EX_LAYERED)/工具窗
    (WS_EX_TOOLWINDOW)且带标题或可识别进程名才算浮窗，匿名浮窗跳过、上限100，
    不会重现 V1.64 的浮窗暴增。普通窗体仍必须可见+有标题。
    """
    out = []
    try:
        for i, lab in enumerate_monitors(mss_module):
            out.append(({'kind': 'monitor', 'index': i, 'hwnd': 0, 'title': lab},
                        lab.split(' @')[0]))
    except Exception as e:
        print(f'枚举显示器失败: {e}')
        out = [({'kind': 'monitor', 'index': 0, 'hwnd': 0, 'title': '全部屏幕'}, '全部屏幕'),
               ({'kind': 'monitor', 'index': 1, 'hwnd': 0, 'title': '主屏'}, '主屏')]
    wins = enumerate_windows(include_hidden=include_hidden)
    if wins:
        # V1.61: 把隐藏/工具/分层窗体单独分组，标题以 【 开头识别
        normal = [(h, t) for h, t in wins if not t.startswith('【')]
        hidden = [(h, t) for h, t in wins if t.startswith('【')]
        if normal:
            out.append((None, '── 应用窗体 ──'))
            for hwnd, title in normal:
                short = title if len(title) <= 36 else title[:35] + '…'
                out.append(({'kind': 'window', 'index': 0, 'hwnd': hwnd,
                             'title': title, 'lyrics': False}, '窗体: ' + short))
        if hidden:
            out.append((None, '── 透明/工具窗体 ──'))
            for hwnd, title in hidden:
                short = title if len(title) <= 36 else title[:35] + '…'
                out.append(({'kind': 'window', 'index': 0, 'hwnd': hwnd,
                             'title': title, 'lyrics': True}, short))
    return out


def filter_capture_sources(sources, query):
    """V1.73: 按输入文本对投屏源做模糊过滤 -> [(source, label), ...]。

    规则：
      - 查询词按空白拆成多个关键词，全部命中才算匹配（AND 关系）。
      - 关键词不区分大小写，按子串匹配：显示标签 / 完整窗口标题 / hwnd / kind。
        窗体显示标签被截断到 36 字，匹配完整 title 才能搜到标题后半段。
      - 无查询词时原样返回（保留分组分隔行）；有查询词时剔除分隔行。
    """
    q = (query or '').strip().lower()
    if not q:
        return list(sources)
    terms = [t for t in q.split() if t]
    out = []
    for s, lab in sources:
        if s is None:                      # 分组分隔行：过滤时通常无意义
            continue
        hay = ' '.join((
            str(lab or ''),
            str(s.get('title') or ''),
            str(s.get('hwnd') or ''),
            str(s.get('kind') or ''),
        )).lower()
        if all(t in hay for t in terms):
            out.append((s, lab))
    return out


def bring_window_to_front(hwnd):
    """选中窗体投屏时把目标窗口置前，保证按矩形抓到的是该窗体本身。"""
    if sys.platform != 'win32':
        return False
    try:
        import ctypes
        u = ctypes.windll.user32
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, 9)       # SW_RESTORE
        u.SetForegroundWindow(hwnd)
        return True
    except Exception as e:
        print(f'窗体置前失败: {e}')
        return False


# ---- WGC(Windows Graphics Capture) 抗遮挡后端 ----
# 系统级窗口捕获：直接取窗口自身合成内容，被遮挡/硬件加速窗口都不黑屏，
# 且不需要置前、不抢焦点。依赖 windows-capture 2.0.1（Rust 绑定，约 534KB），
# 要求 Win10 1903+ / Win11。Wine 环境无 WGC API，无法在沙箱运行，需真机验证。
_WGC_LOCK = threading.Lock()
# V1.62: 首帧宽限期 1.5s → 3.0s。真机上部分窗口(尤其 eslyric 分层歌词窗)
# 的 WGC 会话初始化要 2s 以上，旧 1.5s 一到就判失败并永久拉黑，表现为
# "抗遮挡/歌词黑底有时不生效"。延长宽限期 + 退避重试双管齐下。
_WGC_FIRST_FRAME_GRACE = 3.0
# V1.64 频闪根治：WGC 帧源黏性时长。WGC 出过帧后，空窗期在这段时间内一律
# 复用上一帧、不切 PrintWindow（两者内容/尺寸不同会逐帧交替 = 频闪）。
# V1.68: 移除 V1.64/V1.66 的帧源锁定常量（黏性锁 / PW 锁定时长）——
# 真机日志证明"锁定"会饿死另一个帧源（PW 锁死 WGC / WGC 旧帧锁死 PW）。
# 新策略：每帧先试 WGC 新鲜帧，PW 仅兜底且不锁定，谁新鲜用谁。
_WGC_STATE = {
    'ctrl': None,            # CaptureControl
    'hwnd': 0,
    'frame': None,           # 最新 numpy RGB (H,W,3)
    'bgra': None,            # V1.61 最新 numpy BGRA (H,W,4)，供纯歌词黑底
    'ts': 0.0,               # 最新帧时间
    'start_ts': 0.0,
    'error': '',
    # fail_hwnds 保留为"曾失败过"的历史集合(兼容历史回归)，
    # 但能否重试由 fail_until 决定——不再永久拉黑。
    'fail_hwnds': set(),
    'fail_until': {},        # hwnd -> 允许再次启动 WGC 的时间戳
    'fail_count': {},        # hwnd -> 连续失败次数(指数退避)
}


def _wgc_mark_fail(hwnd):
    """V1.62: 记录一次 WGC 失败，返回带指数退避的下次可重试时间戳。

    退避序列 1.5s / 3s / 6s / 12s / 24s / 30s 封顶。
    与旧 fail_hwnds 永久黑名单的本质区别：退避期满后会自动重新尝试，
    偶发的一次启动失败不再让该窗口永远失去抗遮挡能力。
    """
    with _WGC_LOCK:
        n = int(_WGC_STATE.get('fail_count', {}).get(hwnd, 0)) + 1
        _WGC_STATE.setdefault('fail_count', {})[hwnd] = n
        _WGC_STATE.setdefault('fail_hwnds', set()).add(hwnd)
        delay = min(30.0, 1.5 * (2 ** min(n - 1, 4)))
        until = time.time() + delay
        _WGC_STATE.setdefault('fail_until', {})[hwnd] = until
    return until


def _wgc_clear_fail(hwnd):
    """V1.62: WGC 成功拿到首帧后清除退避记录（失败计数归零）。"""
    with _WGC_LOCK:
        _WGC_STATE.get('fail_until', {}).pop(hwnd, None)
        _WGC_STATE.get('fail_count', {}).pop(hwnd, None)
        _WGC_STATE.get('fail_hwnds', set()).discard(hwnd)


def wgc_stop():
    """停止 WGC 会话并释放最新帧。"""
    with _WGC_LOCK:
        ctrl = _WGC_STATE['ctrl']
        _WGC_STATE['ctrl'] = None
        _WGC_STATE['hwnd'] = 0
        _WGC_STATE['frame'] = None
        _WGC_STATE['bgra'] = None
        _WGC_STATE['ts'] = 0.0
    if ctrl is not None:
        try:
            ctrl.stop()
        except Exception:
            pass


def wgc_start(hwnd):
    """启动 WGC 捕获指定 hwnd（库内部后台线程）。成功返回 True。"""
    if sys.platform != 'win32':
        return False
    wgc_stop()
    try:
        from windows_capture import WindowsCapture
        cap = WindowsCapture(cursor_capture=False,
                             draw_border=False,   # Win11 可关黄框；Win10 系统强制
                             window_hwnd=hwnd)

        @cap.event
        def on_frame_arrived(frame, control):
            # frame.frame_buffer 为 numpy BGRA (H,W,4)；只保留最新帧
            # V1.61: 同时缓存 BGRA 原帧，供纯歌词黑底模式按 alpha 合成
            try:
                bgra = np.asarray(frame.frame_buffer).copy()
                rgb = bgra[:, :, [2, 1, 0]].copy()
                with _WGC_LOCK:
                    _WGC_STATE['frame'] = rgb
                    _WGC_STATE['bgra'] = bgra
                    _WGC_STATE['ts'] = time.time()
            except Exception:
                pass

        @cap.event
        def on_closed():
            with _WGC_LOCK:
                if _WGC_STATE['hwnd'] == hwnd:
                    _WGC_STATE['ctrl'] = None

        ctrl = cap.start_free_threaded()
        with _WGC_LOCK:
            _WGC_STATE['ctrl'] = ctrl
            _WGC_STATE['hwnd'] = hwnd
            _WGC_STATE['start_ts'] = time.time()
            _WGC_STATE['ts'] = 0.0
            _WGC_STATE['error'] = ''
        # V1.62: 会话已成功建立，清除该窗口的历史退避/失败记录
        _wgc_clear_fail(hwnd)
        print(f'WGC 抗遮挡已启动: hwnd={hwnd}')
        return True
    except Exception as e:
        with _WGC_LOCK:
            _WGC_STATE['error'] = str(e)
        print(f'WGC 启动失败: {e}（回退 PrintWindow/置前抓屏）')
        return False


def wgc_get_frame(max_age=1.0, allow_stale=False):
    """取最新 WGC 帧；超过 max_age 秒未更新视为失效。

    V1.61: 窗体移到屏幕外后往往静止，WGC 不推新帧。若因帧过期返回 None，
    会退化到矩形抓屏（屏幕外部分抓不到）。allow_stale=True 时，只要曾收到
    过帧就复用最后一帧，绝不因"静止"丢帧——这正是"移出屏幕外仍能显示"的关键。
    """
    with _WGC_LOCK:
        frm = _WGC_STATE['frame']
        ts = _WGC_STATE['ts']
    if frm is None or ts <= 0:
        return None
    if (time.time() - ts) > max_age and not allow_stale:
        return None
    return frm


def wgc_get_frame_bgra(max_age=1.0, allow_stale=False):
    """V1.61 取最新 WGC BGRA 原帧（含 alpha）；allow_stale=True 时过期也复用。"""
    with _WGC_LOCK:
        frm = _WGC_STATE['bgra']
        ts = _WGC_STATE['ts']
    if frm is None or ts <= 0:
        return None
    if (time.time() - ts) > max_age and not allow_stale:
        return None
    return frm


def compose_lyrics_black(frame):
    """V1.61 纯歌词黑底：把含 alpha 的窗体帧合成到纯黑底，返回 numpy RGB。

    输入 frame 可为 BGRA(H,W,4) 或 RGB(H,W,3)：
      1) BGRA 且 alpha 有效（存在 0<a<250 的半透明像素，或存在 a==0 全透明像素）
         → out = bgr * (a/255)，透明处直接归零成黑底，歌词文字原色保留。
         这是 eslyric 这类 WS_EX_LAYERED 歌词窗的标准路径。
      2) 其余（alpha 全 255 无效，或 RGB 三通道）
         → 亮度阈值提取：gray>阈值保留原色，暗像素归零。
         用于 WGC 返回已合成不透明帧、或 PrintWindow 兜底的情况。
    局限：WGC 对分层窗的 alpha 是否保留取决于 Windows 版本；Win10 早期版本
    可能返回已压平的不透明帧，此时走亮度阈值，深色背景可能残留弱噪点。
    """
    if frame is None:
        return None
    try:
        arr = np.asarray(frame)
        if arr.ndim != 3:
            return None
        if arr.shape[2] >= 4:
            bgr = arr[:, :, :3]
            a = arr[:, :, 3].astype(np.float32) / 255.0
            # alpha 有效性：只要有透明(a<8)或半透明(8<=a<=248)像素即认为有效
            semi_or_trans = np.any((a > 0.0) & (a < 0.98))
            if semi_or_trans:
                out = bgr.astype(np.float32) * a[:, :, None]
                return np.clip(out, 0, 255).astype(np.uint8)[:, :, [2, 1, 0]]
        # 退化路径：亮度阈值
        rgb = arr[:, :, :3] if arr.shape[2] >= 3 else None
        if rgb is None:
            return None
        gray = (rgb[:, :, 0].astype(np.float32) * 0.114 +
                rgb[:, :, 1].astype(np.float32) * 0.587 +
                rgb[:, :, 2].astype(np.float32) * 0.299)

        # V1.61 全白背景保护：歌词窗隐藏/切换应用瞬间，矩形抓屏或已压平
        # 的 WGC 帧会带入整片亮背景。若四角接近纯白且整体高亮占比过半，
        # 判为「空窗/背景帧」直接输出黑底，避免整屏白闪。
        # 用四角采样而非全局占比判定，防止白色歌词铺满小歌词窗被误伤。
        h, w = gray.shape[:2]
        if h > 4 and w > 4:
            corners = (float(gray[1, 1]), float(gray[1, w - 2]),
                       float(gray[h - 2, 1]), float(gray[h - 2, w - 2]))
            if min(corners) > 225 and float(np.mean(gray > 215)) > 0.5:
                return np.zeros_like(rgb)

        mask = gray > 48
        out = np.where(mask[:, :, None], rgb, 0).astype(np.uint8)
        return out
    except Exception as e:
        print(f'纯歌词黑底合成失败: {e}')
        return None


def lyrics_fallback_frame(last, black):
    """V1.62 歌词帧兜底：优先复用上一帧，消除 WGC 首帧窗口期闪黑。

    WGC 会话从启动到首帧有 1~3s 空窗，PrintWindow 对分层透明窗又常返回
    全黑。旧版此间隙直接返回黑帧，用户看到"歌词黑屏有时不能防遮盖"。
    有上一帧就复用（内容滞后一帧，视觉上远好过闪黑）；完全没帧才黑底。
    返回 (frame, tag)。
    """
    if last is not None:
        return last, 'lyrics-保留上一帧'
    return black, 'lyrics-黑帧(WGC/PW均无帧)'


def wgc_ensure(hwnd):
    """确保 WGC 正在抓该 hwnd。返回 'ready' | 'pending' | 'failed'。

    V1.61 关键修复（时好时坏根因）：
      旧版用硬编码 1.0s 判断帧新鲜度，歌词静止 / 窗口拖到屏幕边缘时 WGC
      不推新帧，超过 1s 就被判失败 → 加入 fail_hwnds + wgc_stop() → 永久
      降级矩形抓屏（拖到屏幕外的部分抓不到 = "遮罩部分不再显示"）。拖动时
      WGC 持续推帧就"好使"，静止就失效，这正是用户看到的时好时坏。
      新版改为：会话存活且曾收到过帧 → 始终 'ready'；过期与否由取帧函数
      wgc_get_frame(max_age) / wgc_get_frame_bgra(max_age) 自行判断，静止
      只复用最后一帧，绝不拉黑、绝不销毁会话。

    V1.62 间歇失效二次修复（用户反馈"抗遮挡/歌词黑屏有时不能防遮盖"）：
      1) fail_hwnds 永久黑名单 → fail_until 指数退避，偶发一次启动失败
         不再让该窗口永远失去抗遮挡能力；
      2) 首帧宽限期 1.5s → 3.0s，兼容真机上慢初始化的分层歌词窗；
      3) 退避期内直接 failed 而不调用 wgc_start，避免会话被反复 stop/start
         打断（多个窗口快速切换时互相踩踏）。
    """
    if sys.platform != 'win32':
        return 'failed'
    with _WGC_LOCK:
        cur = _WGC_STATE['hwnd']
        ctrl = _WGC_STATE['ctrl']
        frm = _WGC_STATE['frame']
        ts = _WGC_STATE['ts']
        start_ts = _WGC_STATE['start_ts']
        fail_until = float(_WGC_STATE.get('fail_until', {}).get(hwnd, 0.0))
    if cur == hwnd and ctrl is not None:
        # 会话存活且曾收到过帧：一律 ready，过期由取帧函数按 max_age 判断。
        # 歌词静止时不推帧是正常行为，不能当作失败（这正是旧版 bug）。
        if frm is not None and ts > 0:
            _wgc_clear_fail(hwnd)     # V1.62: 会话恢复，取消退避
            return 'ready'
        # 从未收到首帧：给宽限期（V1.62: 1.5s → 3.0s）
        if time.time() - start_ts < _WGC_FIRST_FRAME_GRACE:
            return 'pending'      # 等 WGC 首帧，调用方跳过该帧
        # 宽限期内始终无任何帧 = 真正失败，指数退避后允许重试
        _wgc_mark_fail(hwnd)
        wgc_stop()
        return 'failed'
    # V1.62: 退避期内不重复启动，避免会话被反复 wgc_stop() 打断
    if time.time() < fail_until:
        return 'failed'
    if not wgc_start(hwnd):
        _wgc_mark_fail(hwnd)
        return 'failed'
    return 'pending'


class FrameLimiter:
    """固定周期调度，避免 sleep(0.001) 满速空转；落后时重新对齐防止雪崩"""
    def __init__(self, fps):
        self.interval = 1.0 / fps
        self.next_t = time.perf_counter()

    def wait(self):
        now = time.perf_counter()
        if self.next_t > now:
            time.sleep(self.next_t - now)
        else:
            self.next_t = now
        self.next_t += self.interval


def bandwidth_stable_fps(state, frame_len):
    """V1.79 稳帧带宽决策：滑动平均 + 滞回 + 稳定期，替代逐帧突刺降帧。

    state 是调用方持有的可变 dict，字段：
        'window'    : 最近 BW_AVG_WINDOW 帧的帧长列表
        'fps'       : 当前帧率
        'hold'      : 剩余稳定期帧数（>0 时不调整，防锯齿）
        'avg_len'   : (输出) 当前滑动平均帧长，供诊断打印

    返回 (new_fps, changed, reason)：
        reason ∈ '' / 'down' / 'up'；单帧突刺被平均吸收时 changed=False。
    纯函数式设计（只读写 state），便于行为级回归测试脱离 GUI 验证。
    """
    win = state.setdefault('window', [])
    win.append(frame_len)
    if len(win) > BW_AVG_WINDOW:
        del win[0]
    avg_len = sum(win) / float(len(win))
    state['avg_len'] = avg_len

    hold = state.get('hold', 0)
    if hold > 0:
        state['hold'] = hold - 1
        return state['fps'], False, ''

    cur = state['fps']
    # 降帧：平均帧长持续高于上阈值；一次降到位并留余量，避免台阶式下滑
    if avg_len > MAX_FRAME_BYTES * BW_HYST_DOWN:
        safe = max(BW_MIN_FPS, int(USB_CDC_BW * BW_DOWN_MARGIN / max(1, avg_len)))
        if safe < cur:
            state['fps'] = safe
            state['hold'] = BW_HOLD_FRAMES
            return safe, True, 'down'
    # 升帧：平均帧长持续低于下阈值才缓慢回升（每稳定期 +1），杜绝 24↔55 横跳
    elif avg_len < MAX_FRAME_BYTES * BW_HYST_UP and cur < TARGET_FPS:
        state['fps'] = min(TARGET_FPS, cur + 1)
        state['hold'] = BW_HOLD_FRAMES
        return state['fps'], True, 'up'
    return cur, False, ''


def to_rgb565_fast(rgb):
    """numpy 向量化 RGB565：(r>>3)<<11 | (g>>2)<<5 | (b>>3)，输出 int 列表逐字节等价"""
    a = np.asarray(rgb, dtype=np.uint16)
    return (((a[:, :, 0] >> 3) << 11) |
            ((a[:, :, 1] >> 2) << 5) |
            (a[:, :, 2] >> 3)).ravel().tolist()


def resize_crop(rgb, target_w, target_h, size_mode=0):
    """缩放/裁剪到目标尺寸，与原 PIL 逻辑等价，输出 numpy RGB 数组"""
    h, w = rgb.shape[:2]
    im = Image.fromarray(rgb)
    if size_mode == 0:
        if w >= h * 2:
            return np.asarray(im.resize((target_w, target_h))).copy()
        nh = target_w * h // w
        im1 = im.resize((target_w, nh))
        y0 = (nh - target_h) // 2
        return np.asarray(im1.crop((0, y0, target_w, y0 + target_h))).copy()
    elif size_mode == 1:
        if h * 2 >= w:
            return np.asarray(im.resize((target_w, target_h))).copy()
        nw = target_h * w // h
        im1 = im.resize((nw, target_h))
        x0 = (nw - target_w) // 2
        return np.asarray(im1.crop((x0, 0, x0 + target_w, target_h))).copy()
    return np.asarray(im.resize((target_w, target_h))).copy()


def resize_lyrics_letterbox(rgb, target_w=160, target_h=80):
    """V1.61 歌词窗专用缩放：保持宽高比，居中贴到黑底画布。

    旧版 resize_crop(size_mode=0) 对歌词窗这类宽横条(w>=h*2)直接
    resize((160,80))，把 16:1 的歌词条强拉成 2:1 → 歌词横向压扁变形。
    这里按等比缩放后居中贴黑底，字不变形，上下留黑边。
    """
    h, w = rgb.shape[:2]
    canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
    if h <= 0 or w <= 0:
        return canvas
    im = Image.fromarray(rgb)
    scale = min(target_w / float(w), target_h / float(h))
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    im1 = im.resize((nw, nh))
    x0 = (target_w - nw) // 2
    y0 = (target_h - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = np.asarray(im1).copy()
    return canvas


def resize_window_fit(rgb, target_w=160, target_h=80):
    """V1.84: 竖屏窗体「完整显示+黑边」——整窗等比缩放居中贴黑底，绝不裁切内容。

    真机根因：ComicsViewer 是竖屏窗口(约 852×1180，高>宽)，而 LCD 是 160×80
    横屏。旧 resize_crop(size_mode=0) 对非宽横条(w<h*2)按宽度缩放到 160 后
    `nh = 160*1180//852 ≈ 221`，再垂直居中裁 `y0=(221-80)//2=70..150`，
    只保留中间 80/221 ≈ 36% 的内容 → 用户所见「只显示窗体的一部分」。
    且窗口高度随图片/拖动变化(1180→399→765)时 nh 与 y0 一起漂移 →
    「拖动窗口位置，显示范围也会变化」；nh<80 时 y0 甚至为负，裁切错乱。

    本函数整图等比缩放(scale=min)后居中贴黑底，内容 100% 可见、不变形，
    两侧留黑边。仅用于竖屏窗体(h>w)；横屏窗体/显示器仍走 resize_crop 铺满。
    与歌词 letterbox 同语义，独立命名以便回归定位。
    """
    h, w = rgb.shape[:2]
    canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
    if h <= 0 or w <= 0:
        return canvas
    im = Image.fromarray(rgb)
    scale = min(target_w / float(w), target_h / float(h))
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    im1 = im.resize((nw, nh))
    x0 = (target_w - nw) // 2
    y0 = (target_h - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = np.asarray(im1).copy()
    return canvas


def resize_lyrics_by_height(rgb, target_w=160, target_h=80, height_fill=1.0,
                            align='left'):
    """V1.61 歌词专用缩放：**按高度**等比放大，忽略歌词条整体宽度。

    用户反馈：歌词投屏应按高度显示，而不是被歌词条的整体长宽比控制。
    旧 resize_lyrics_letterbox 用 scale=min(160/w, 80/h)，对宽横条歌词
    (如 800×40) 宽度是瓶颈 → scale=0.2 → 歌词只有 8px 高，字太小看不清。
    本函数直接以高度为基准：scale = (target_h*height_fill)/h，字撑满整屏高度，
    放大后宽度按比例超出 target_w，按 align 裁切。

    参数:
      height_fill: 高度占 LCD 的比例(0<f<=1)，默认 1.0 撑满 80px。
      align: 'left'(默认,V1.61 改)/'center'/'right'。
             - 超宽时：left 取最左 target_w 段，center 取中间，right 取最右。
             - 不超宽时：left 贴左、center 居中、right 贴右放黑底画布。
    返回 numpy RGB (target_h, target_w, 3)。
    """
    h, w = rgb.shape[:2]
    canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
    if h <= 0 or w <= 0:
        return canvas
    f = max(0.05, min(1.0, float(height_fill)))
    scale = (target_h * f) / float(h)          # 只按高度算，不看宽度
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    im1 = Image.fromarray(rgb).resize((nw, nh))
    arr1 = np.asarray(im1)

    def _x0(total, visible):
        """在 total 宽度中放置 visible 宽内容的起点。"""
        if align == 'right':
            return total - visible
        if align == 'center':
            return (total - visible) // 2
        return 0                                # left(默认)：从左侧开始

    if nw <= target_w:
        # 放大后仍不超宽：按 align 贴到黑底画布
        px = _x0(target_w, nw)
        y0 = (target_h - nh) // 2
        canvas[y0:y0 + nh, px:px + nw] = arr1
        return canvas
    # 超宽：按 align 裁切，保留完整字高
    px = _x0(nw, target_w)
    return arr1[0:nh, px:px + target_w].copy()


def pick_resize_mode(src_kind, lyrics_on):
    """V1.61 缩放策略：仅歌词模式按高度，其他一律按长宽比例。

    返回 'height'（按高度等比放大，歌词专用）或 'aspect'（按窗体长宽比例，
    显示器/普通窗体/桌面默认）。
    判断只看两个明确信号，绝不读窗口样式——避免普通分层窗体被误伤。
      src_kind: 'window' / 'monitor'
      lyrics_on: get_lyrics_black() 的当前值（选中透明歌词窗时自动开启）
    """
    if src_kind == 'window' and lyrics_on:
        return 'height'
    return 'aspect'


def sanitize_lyrics_frame(rgb):
    """V1.61 歌词帧白屏净化：整片亮(无黑底)或近纯白铺满 → 全黑帧。

    切换应用瞬间 WGC/PrintWindow 可能返回整片亮背景，直接投 LCD 就是白屏。
    正常歌词黑底应含大量暗像素；暗像素 <8% 或近纯白 >70% 判为无效帧。
    """
    if rgb is None:
        return None
    try:
        gray = (rgb[:, :, 0].astype(np.float32) * 0.114 +
                rgb[:, :, 1].astype(np.float32) * 0.587 +
                rgb[:, :, 2].astype(np.float32) * 0.299)
        dark_ratio = float(np.mean(gray < 40))
        white_ratio = float(np.mean(gray > 230))
        if dark_ratio < 0.08 or white_ratio > 0.7:
            return np.zeros_like(rgb)
        return rgb
    except Exception:
        return rgb


def _is_blank(frm):
    """判断抓到的帧是否几乎全黑（纯黑，max<=8）。

    PrintWindow 对 Chrome/视频/游戏等硬件加速窗口常返回一片黑，这是最主要的
    失败特征；用整帧最大亮度 <=8 判定。纯黑主题但带文字的窗口 max 会很高，
    不会误判。frm 为 None 或空数组也视为 blank。
    """
    if frm is None or not hasattr(frm, 'size') or frm.size == 0:
        return True
    try:
        return bool(np.max(frm) <= 8)
    except Exception:
        return True


def _is_near_black_frame(frm, mean_th=12.0, bright_ratio_th=0.004):
    """V1.78: 识别 WGC 抓硬件加速视频偶发的"近黑合成表面"无效帧。

    背景（真机黑闪根因）：WGC 抓 DXVA 硬件加速视频窗，在转场/关键帧切换瞬间
    会推一帧"几乎全黑但零星亮点"的合成表面——max 可能到 20~80（光标、边框、
    解压残影等零星像素），故 `_is_blank` 的 `max<=8` 判不出，被当有效帧投到
    LCD → 整屏黑一下，下一帧 WGC 恢复又亮 → 视频播放中随机黑闪。

    判据（双条件同时满足才判近黑，尽量不误伤真实暗场视频）：
      1) 整帧灰度均值 < mean_th（默认 12/255）——真实夜景/暗场均值通常更高；
      2) 高亮像素占比(gray>=90) < bright_ratio_th（默认 0.4%）——真实暗场
         有灯光/字幕/人物轮廓，高亮占比远高于此；近黑残影只有零星几点。

    注：此函数只判"单帧像不像近黑残影"，是否拦截由调用方按连续帧计数决定
    （孤立 1~2 帧拦截复用上一帧，连续 >=3 帧视为真实暗场放行，避免夜景卡死）。
    """
    if frm is None or not hasattr(frm, 'size') or frm.size == 0:
        return True
    try:
        a = frm
        if getattr(a, 'ndim', 0) == 3 and a.shape[2] >= 3:
            gray = (a[:, :, 0].astype(np.float32) * 0.114 +
                    a[:, :, 1].astype(np.float32) * 0.587 +
                    a[:, :, 2].astype(np.float32) * 0.299)
        else:
            gray = a.astype(np.float32)
        mean_v = float(np.mean(gray))
        if mean_v >= mean_th:
            return False
        bright_ratio = float(np.mean(gray >= 90))
        return bright_ratio < bright_ratio_th
    except Exception:
        return False


class DisplayCapture:
    """封装 mss/dxcam，支持运行时切换投屏来源（显示器/窗体/热插拔虚拟屏）"""
    def __init__(self, backend='auto', mss_module=None):
        self.backend = backend
        self._mss_mod = mss_module
        self._sct = None
        self._dxcam = None
        self._dxcam_mod = None
        self._cur_output = None
        self._setup()

    def _setup(self):
        if self._mss_mod is None:
            import mss
            self._mss_mod = mss
        if self.backend in ('auto', 'dxcam'):
            try:
                import dxcam as dx
                self._dxcam_mod = dx
                self.backend = 'dxcam'
                return
            except Exception:
                pass
        self.backend = 'mss'
        self._sct = self._mss_mod.mss()

    def _ensure_dxcam(self, mss_index):
        out = max(0, mss_index - 1)   # dxcam output_idx 比 mss 索引小 1
        if self._cur_output != out or self._dxcam is None:
            try:
                self._dxcam = self._dxcam_mod.create(output_idx=out)
                self._cur_output = out
            except Exception as e:
                print(f'dxcam 切换显示器失败: {e}, 回退 mss')
                self.backend = 'mss'
                self._sct = self._mss_mod.mss()

    def grab(self, mss_index):
        """抓取指定显示器，返回 numpy RGB (H,W,3)。索引越界自动裁剪。"""
        if self.backend == 'dxcam':
            self._ensure_dxcam(mss_index)
            f = self._dxcam.grab()
            return f if f is not None else None
        mons = self._sct.monitors
        idx = max(0, min(len(mons) - 1, mss_index))
        raw = self._sct.grab(mons[idx])
        arr = np.frombuffer(raw.bgra, dtype=np.uint8).reshape(raw.height, raw.width, 4)
        return arr[:, :, [2, 1, 0]].copy()

    def refresh(self):
        """虚拟屏热插拔后重建句柄"""
        if self.backend == 'mss' and self._sct is not None:
            self._sct.close()
            self._sct = self._mss_mod.mss()
        elif self.backend == 'dxcam':
            self._dxcam = None
            self._cur_output = None

    def _ensure_mss(self):
        """dxcam 模式下也准备一个 mss 实例，供按窗口矩形抓屏使用。"""
        if self._sct is None:
            self._sct = self._mss_mod.mss()
        return self._sct

    def _window_rect(self, hwnd):
        """取窗体在屏幕上的矩形 -> (left, top, width, height)；失败返回 None。"""
        if sys.platform != 'win32':
            return None
        try:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r)):
                return None
            w, h = r.right - r.left, r.bottom - r.top
            if w <= 0 or h <= 0:
                return None
            return r.left, r.top, w, h
        except Exception:
            return None

    @staticmethod
    def _virtual_screen_bounds():
        """虚拟桌面边界 (left, top, right, bottom)；多显示器含负坐标。"""
        if sys.platform != 'win32':
            return None
        try:
            import ctypes
            u = ctypes.windll.user32
            x = u.GetSystemMetrics(76)    # SM_XVIRTUALSCREEN
            y = u.GetSystemMetrics(77)    # SM_YVIRTUALSCREEN
            cw = u.GetSystemMetrics(78)   # SM_CXVIRTUALSCREEN
            ch = u.GetSystemMetrics(79)   # SM_CYVIRTUALSCREEN
            if cw <= 0 or ch <= 0:
                return None
            return x, y, x + cw, y + ch
        except Exception:
            return None

    def rect_outside_screen(self, rect):
        """V1.61: 窗体矩形是否有任何部分超出虚拟桌面（含移到屏幕外）。

        矩形抓屏(mss)只能抓屏幕像素，窗口移出屏幕外的部分没有像素可抓。
        只要矩形超出虚拟桌面就返回 True，避免抓到黑边/错误画面。
        """
        bounds = self._virtual_screen_bounds()
        if bounds is None or rect is None:
            return False
        left, top, w, h = rect
        right, bottom = left + w, top + h
        vx, vy, vr, vb = bounds
        return left < vx or top < vy or right > vr or bottom > vb

    # V1.82: 超界判定滞回锁阈值——连续 N 帧 raw 与当前 sticky 不同才翻转。
    #   真机铁证: 窗口在屏幕边缘移动时 rect_outside_screen 逐帧 True/False 抖动,
    #   若直接分流, 帧源就在"未超界 WGC 主路径"↔"超界 PW 重绘"之间横跳 = 画面跳变
    #   (用户停在原地后单一帧源能抓全, 故画面完整)。12 帧约 0.2s@60fps ~ 0.6s@20fps。
    OUTSIDE_FLIP_FRAMES = 12

    def _stable_outside(self, hwnd, raw):
        """V1.82: 超界判定滞回锁——根治窗口在屏幕边缘移动时帧源 WGC↔PW 逐帧横跳。

        raw = rect_outside_screen() 的逐帧原始结果，边缘轻微移动时会 True/False 抖动。
        规则：raw 与当前 sticky 不同时不立即翻转，需连续 OUTSIDE_FLIP_FRAMES 帧一致
        才翻转，期间沿用旧 sticky；换窗口(hwnd)立即重置。这样：
          • 边缘抖动(streak 反复被打断)→ sticky 不变 → 帧源不横跳 → 画面不跳变；
          • 真正持续移出屏幕(连续 N 帧 raw=True)→ 翻转 sticky=True → 走 PW 主路径，
            完整保留 V1.72 "持续超界仍走 PW" 的核心行为；
          • 停在原地后 sticky 稳定在正确值 → 单一帧源抓全 → 画面完整。
        """
        try:
            _h = int(hwnd)
            if getattr(self, '_outside_hwnd', 0) != _h:
                self._outside_hwnd = _h
                self._outside_sticky = raw
                self._outside_streak = 0
                return raw
            sticky = getattr(self, '_outside_sticky', raw)
            if raw == sticky:
                self._outside_streak = 0
                return sticky
            streak = getattr(self, '_outside_streak', 0) + 1
            self._outside_streak = streak
            if streak >= self.OUTSIDE_FLIP_FRAMES:
                self._outside_sticky = raw
                self._outside_streak = 0
                return raw
            return sticky
        except Exception:
            return raw

    def _diag_capture(self, hwnd, path, detail=''):
        """V1.68 去抖抓屏路径诊断：同一(hwnd,path)每 3 秒最多一条，避免刷屏。

        V1.68 新增 WGC 帧状态（帧龄/是否有帧）——真机日志曾出现"WGC 启动成功
        但帧从未被取用"却看不出原因，加此字段后可一锤定音判断 WGC 推没推帧。
        """
        try:
            now = time.time()
            log = self.__dict__.setdefault('_diag_ts', {})
            key = (int(hwnd), path)
            if now - log.get(key, 0.0) < 3.0:
                return
            log[key] = now
            rect = self._window_rect(hwnd)
            out = self.rect_outside_screen(rect) if rect else None
            # WGC 帧状态：无帧 / 帧龄 X.Xs（帧龄大=WGC 停推，正解是转 PW）
            with _WGC_LOCK:
                _wfrm = _WGC_STATE.get('frame')
                _wts = _WGC_STATE.get('ts', 0.0)
            _wstat = ('WGC无帧' if _wfrm is None or _wts <= 0
                      else f'WGC帧龄={now - _wts:.1f}s')
            print(f'[抓屏诊断] hwnd={hwnd} 路径={path} 矩形={rect} 超界={out} '
                  f'{_wstat} {detail}')
        except Exception:
            pass

    def grab_rect(self, rect):
        """按屏幕矩形抓图 -> numpy RGB (H,W,3)。负坐标(副屏在左)由 mss 原生支持。"""
        left, top, w, h = rect
        region = {'left': int(left), 'top': int(top),
                  'width': int(w), 'height': int(h)}
        raw = self._ensure_mss().grab(region)
        arr = np.frombuffer(raw.bgra, dtype=np.uint8).reshape(raw.height, raw.width, 4)
        return arr[:, :, [2, 1, 0]].copy()

    def _grab_printwindow(self, hwnd):
        """用 PrintWindow(PW_RENDERFULLCONTENT) 抓窗体自身内容，不受遮挡影响。

        流程：GetWindowDC → 兼容 DC + 兼容位图 → PrintWindow → GetBitmapBits。
        对硬件加速窗口(Chrome/视频/游戏)可能返回全黑，由 grab_window 检测后回退。
        返回 numpy RGB (H,W,3)，失败返回 None。
        """
        if sys.platform != 'win32':
            return None
        try:
            import ctypes
            u = ctypes.windll.user32
            gdi = ctypes.windll.gdi32
            rect = self._window_rect(hwnd)
            if rect is None:
                return None
            _l, _t, w, h = rect
            hdc = u.GetWindowDC(hwnd)
            if not hdc:
                return None
            memdc = gdi.CreateCompatibleDC(hdc)
            bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
            old_bmp = gdi.SelectObject(memdc, bmp)
            try:
                if not u.PrintWindow(hwnd, memdc, 2):   # 2 = PW_RENDERFULLCONTENT
                    return None
                stride = ((w * 32 + 31) // 32) * 4     # GDI 位图行按 DWORD 对齐
                buf = ctypes.create_string_buffer(stride * h)
                if not gdi.GetBitmapBits(bmp, stride * h, buf):
                    return None
                arr = np.frombuffer(buf.raw, dtype=np.uint8).reshape(h, stride // 4, 4)
                return arr[:, :w, [2, 1, 0]].copy()    # BGRA -> RGB
            finally:
                gdi.SelectObject(memdc, old_bmp)
                gdi.DeleteObject(bmp)
                gdi.DeleteDC(memdc)
                u.ReleaseDC(hwnd, hdc)
        except Exception as e:
            print(f'PrintWindow 抓窗失败: {e}')
            return None

    @staticmethod
    def _black_frame():
        """V1.61 歌词窗隐藏/抓不到时的稳定全黑帧(160×80 RGB)。

        LCD 显示干净黑底，避免矩形抓屏把背后亮画面投成白闪。
        """
        return np.zeros((80, 160, 3), dtype=np.uint8)

    def grab_window(self, hwnd, anti_occlusion=False, lyrics_black=False):
        """抓取指定窗体内容 -> numpy RGB；窗体已关闭/失效返回 None。

        V1.61 核心修复（窗体移出屏幕外仍能显示）：
          真机日志推翻 V1.53 假设——WGC 抓的是 DWM 合成表面，窗口移出屏幕后
          那部分区域 DWM 不再合成，帧里是黑边；PrintWindow 让应用重绘整窗到
          内存 DC，与屏幕位置无关，才是屏幕外场景真正可靠的路径（日志证实对
          目标窗口有效）。故按是否超界反转抓屏优先级：
            • 超界(outside=True)：PrintWindow 优先(节流 0.12s) → WGC 回退；
            • 未超界：WGC 优先(抗遮挡) → PrintWindow 回退。
          WGC 取帧一律 allow_stale=True：会话存活且曾收到帧就复用最后一帧，
          绝不因"静止/过期"丢帧。矩形抓屏仅作最后兜底且检测超界，
          超界直接返回 None（让上层保留上一帧），不抓黑边。

        anti_occlusion=True(普通窗体)路径（V1.68 根治：WGC 新鲜帧主路径）：
            • 超界/未超界统一：1) WGC(allow_stale=False,max_age=2.5 新鲜帧) →
              2) PrintWindow(0.12/0.15s 兜底,不锁定) → 3) 复用上一帧/None
          矩形抓屏仅在 anti_occlusion=False 时使用；抗遮挡开启时抓矩形会抓到
          遮挡窗口的画面。历史两次"单一帧源饿死另一个"：V1.63/64 是 WGC 旧帧
          (allow_stale=True)+黏性锁饿死 PW；V1.65/66 反过来 PW 锁定 2s +
          _is_blank 判不出视频窗陈旧帧而饿死 WGC（真机日志铁证）。V1.68 回到
          WGC 主路径但禁用 allow_stale，PW 仅兜底且不锁定，每帧先试 WGC。

        lyrics_black=True(歌词专用)路径：动态读 GWL_EXSTYLE 识别分层窗强制进入。
            1) 窗口不可见/最小化 → 全黑帧
            2) WGC BGRA(allow_stale) → alpha 合成 + 白屏净化
            3) PrintWindow(节流) → 合成 + 净化；都失败 → 黑帧
        """
        if sys.platform != 'win32' or not hwnd:
            return None
        try:
            import ctypes
            u = ctypes.windll.user32
            if not u.IsWindow(hwnd):
                return None

            # ===== V1.61 动态分层检测：覆盖枚举标记 =====
            if _is_layered_hwnd(hwnd):
                lyrics_black = True

            # ---------- 歌词黑底专用路径 ----------
            if lyrics_black:
                # V1.67: 切后台/最小化不再直接黑帧。
                #   真机"切后台丢失画面"命中此分支——歌词窗切后台后 IsIconic
                #   或 IsWindowVisible=False 时旧版直接投全黑帧，画面丢失。
                #   改为先复用该窗上一帧（内容滞后但保持可见），完全没有帧才黑底。
                if not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
                    _last = self.__dict__.get('_last_lyrics_frame')
                    if _last is not None and self.__dict__.get('_last_lyrics_hwnd', 0) == int(hwnd):
                        self._diag_capture(hwnd, 'lyrics-隐藏复用上一帧')
                        return _last
                    self._diag_capture(hwnd, 'lyrics-隐藏黑帧(无上一帧)')
                    return self._black_frame()
                # 1) WGC：allow_stale——移出屏幕后静止也复用最后一帧，不黑屏
                if wgc_ensure(hwnd) == 'ready':
                    bgra = wgc_get_frame_bgra(max_age=6.0, allow_stale=True)
                    if bgra is not None:
                        composed = compose_lyrics_black(bgra)
                        if composed is not None:
                            self._last_lyrics_frame = sanitize_lyrics_frame(composed)
                            self._last_lyrics_hwnd = int(hwnd)
                            self._diag_capture(hwnd, 'lyrics-WGC-BGRA')
                            return self._last_lyrics_frame
                    frm = wgc_get_frame(max_age=6.0, allow_stale=True)
                    if frm is not None:
                        composed = compose_lyrics_black(frm)
                        if composed is not None:
                            self._last_lyrics_frame = sanitize_lyrics_frame(composed)
                            self._last_lyrics_hwnd = int(hwnd)
                            self._diag_capture(hwnd, 'lyrics-WGC-RGB')
                            return self._last_lyrics_frame
                # 2) PrintWindow：节流重试，不永久拉黑
                now = time.time()
                if now - self.__dict__.get('_lyrics_pw_ts', 0.0) >= 0.5:
                    self._lyrics_pw_ts = now
                    frm = self._grab_printwindow(hwnd)
                    if frm is not None and not _is_blank(frm):
                        composed = compose_lyrics_black(frm)
                        if composed is not None:
                            self._last_lyrics_frame = sanitize_lyrics_frame(composed)
                            self._last_lyrics_hwnd = int(hwnd)
                            self._diag_capture(hwnd, 'lyrics-PrintWindow')
                            return self._last_lyrics_frame
                # 3) 都拿不到：V1.62 先复用上一帧，绝不闪黑；完全没有才黑底
                fb, fb_tag = lyrics_fallback_frame(
                    self.__dict__.get('_last_lyrics_frame'), None)
                if fb is not None:
                    self._diag_capture(hwnd, fb_tag)
                    return fb
                self._diag_capture(hwnd, 'lyrics-黑帧(WGC/PW均无帧)')
                return self._black_frame()

            # ---------- 普通窗体路径（绝不置前）----------
            #
            # V1.63 根治「被遮挡无法正常显示」的真正根因：
            #   旧版在 WGC 未 ready(pending/failed) 且 PrintWindow 无帧/全黑时，
            #   会 fall through 到末尾的"矩形抓屏" grab_rect(rect)。矩形抓屏用
            #   mss 抓屏幕上该矩形区域——窗口被遮挡时抓到的就是遮挡它的窗口画面，
            #   于是"开了抗遮挡反而在被遮挡时显示遮挡物"。V1.62 的指数退避/
            #   首帧宽限/主动预热只降低进入此窗口的概率，没有堵住兜底漏洞。
            #   新版：抗遮挡模式下 WGC/PW 都无帧 → 复用该窗口上一帧；完全没有
            #   则返回 None 让上层保留 LCD 上一帧。绝不抓矩形（那是遮挡物）。
            #
            # 超界场景沿用 V1.61 结论：WGC 抓 DWM 合成表面，窗口移出屏幕后
            # 那部分是黑边；PrintWindow 让应用重绘整窗到内存 DC，与位置无关。
            # 故：超界 → PrintWindow 优先、WGC 回退；未超界 → WGC 优先。
            rect = self._window_rect(hwnd)
            # V1.82: 超界判定加滞回锁——raw 逐帧结果在屏幕边缘会抖动，直接用会让
            # 帧源在 WGC(未超界)↔PW(超界)逐帧横跳=画面跳变。_stable_outside 只在新
            # 状态连续 OUTSIDE_FLIP_FRAMES 帧稳定时才翻转，边缘抖动期间帧源保持不变。
            _raw_outside = self.rect_outside_screen(rect) if rect else False
            outside = self._stable_outside(hwnd, _raw_outside)
            now = time.time()

            def _cache(frm, path):
                """缓存成功帧供无帧期复用，并写抓屏诊断。"""
                self._last_window_hwnd = int(hwnd)
                self._last_window_frame = frm
                self._diag_capture(hwnd, path)
                return frm

            def _reuse_last(tag):
                """V1.64 帧源黏性：复用同一窗口上一帧，避免帧源跳变造成频闪。"""
                if (getattr(self, '_last_window_hwnd', 0) == int(hwnd) and
                        getattr(self, '_last_window_frame', None) is not None):
                    self._diag_capture(hwnd, tag)
                    return self._last_window_frame
                return None

            def _near_black_guard(frm):
                """V1.78: WGC 近黑帧拦截——返回 True 表示当前帧应被拦截复用上一帧。

                连续近黑帧计数 _near_black_streak：
                  • 1~2 帧（孤立黑闪）→ 拦截，调用方复用上一帧，不写缓存；
                  • >=3 帧（真实暗场/夜景）→ 放行，避免真实暗场永久卡在旧帧。
                正常帧清零计数。只对 WGC 帧调用（PW/歌词路径不经过此守卫）。
                """
                if not _is_near_black_frame(frm):
                    self._near_black_streak = 0
                    return False
                self._near_black_streak = getattr(self, '_near_black_streak', 0) + 1
                return self._near_black_streak < 3

            # V1.68 抗遮挡根治（真机日志铁证，推翻 V1.65/66 的 PW 主路径）：
            #
            # 用户投的是视频窗（「哪吒真人AI重制版」= 硬件加速 DXVA 窗口）。
            # 真机日志显示：
            #   "WGC 抗遮挡已启动: hwnd=133452"          ← WGC 会话启动成功
            #   抓屏路径全是 抗遮挡-PrintWindow主路径 / PW锁定-节流间隙复用
            #   ← 一条 "WGC新鲜帧兜底" 都没有，WGC 帧从未被取用！
            # 根因：V1.66 让 PW 主路径 + PW 锁定 2s 霸占帧源，而 _is_blank 只判
            #   max<=8（全黑），判不出视频窗"非全黑但陈旧/错误"的 PW 帧 → PW
            #   一直被当成有效，锁定态永远复用 PW 旧帧，WGC 兜底分支（仅 PW 失败
            #   ≥2s 才进）永远轮不到。这是第二次"单一帧源饿死另一个"（第一次是
            #   V1.63/64 的 WGC 旧帧饿死 PW）。真正能抓视频实时内容、抗遮挡的
            #   WGC（逆向档案第六十章结论）被彻底饿死 → 用户"还是不显示"。
            #
            # V1.68 新策略——回到 WGC 主路径，但绝不重蹈 V1.63/64 覆辙：
            #   1) WGC 新鲜帧主路径：allow_stale=False + max_age=2.5，只取真正在
            #      推的新帧；视频播放时 WGC 持续推帧 → 实时内容（也抗遮挡）；
            #      V1.63/64 的 bug 是 allow_stale=True 复用旧帧，这次明确禁用。
            #   2) PW 降为兜底：仅 WGC 无新鲜帧时用；不锁定、不饿死 WGC，每帧都
            #      先试 WGC。这样 WGC 恢复推帧立刻切回，不会永久卡在 PW。
            #   3) 都无帧 → 复用同一窗口上一帧，绝不抓矩形（那是遮挡物）。
            #
            # 新增 WGC 帧龄诊断：下次日志能直接看出 WGC 到底有没有在推帧，
            #   一锤定音，不再靠猜。
            if getattr(self, '_frame_kind_hwnd', 0) != int(hwnd):
                # 换窗口：重置帧源状态与 PW 计时
                self._frame_kind_hwnd = int(hwnd)
                self._frame_kind = ''
                self._frame_kind_ts = now
                self._pw_retry_ts = 0.0
                # V1.71: 换窗口必须清空 WGC 可信标记与 PW 帧缓存。
                # 否则新窗口会继承旧窗口的 trusted 凭据，空窗期复用旧窗末帧
                # 造成串窗（V1.63/64 教训）。
                self._wgc_trusted = False
                self._pw_has_frame = False
                # V1.78: 近黑帧连续计数清零（换窗口不继承上一窗口的黑闪判定）
                self._near_black_streak = 0

            if anti_occlusion:
                # V1.71 真机三修（"切后台显示上一个窗口 + 抖动"根治）：
                #   真机日志铁证——WGC 帧龄在 0.0s ↔ 14s 间反复横跳：
                #     帧龄 0.0s → 抗遮挡-WGC主路径（正确视频画面）
                #     帧龄 2.5~11.7s → 复用上一帧（WGC 间歇停帧，静止但正确）
                #     帧龄 14.2s → 抗遮挡-PrintWindow兜底  ← ★罪魁
                #   视频窗(硬件加速 DXVA)切后台后 WGC 间歇停帧，V1.68 的 PW 兜底
                #  趁虚而入：PrintWindow 对这类窗口返回的是"陈旧/错误合成表面"
                #   （非全黑，_is_blank 只判 max<=8 识别不出），被当成有效帧缓存，
                #   于是投到 LCD 的就是"上一个窗口/桌面残影"；下一帧 WGC 恢复又切回
                #   正确帧 → 帧源在 WGC/PW 间横跳 = 用户所见"显示上一个窗口 + 抖动"。
                #
                #   V1.71 核心：一旦某窗口 WGC 曾成功推过帧(_wgc_trusted=True)，
                #   就把 WGC 锁定为唯一可信帧源——空窗期只复用 WGC 自己的末帧，
                #   绝不退化到 PW。PW 仅在 WGC 从未成功过的窗口(如 foobar 那种
                #   "Failed to convert item to GraphicsCaptureItem")才当兜底。
                #   与 V1.64 黏性锁的本质区别：V1.64 用 allow_stale=True 复用旧帧
                #   饿死了 PW；本版 WGC 新鲜帧优先级不变，只在 WGC 自己停帧的空档
                #   复用 WGC 末帧(同源同尺寸，不闪不跳)，从不让 PW 污染缓存链。
                # V1.72: WGC 新鲜帧主路径仅用于【未超界】——超界时 WGC 抓 DWM
                # 合成表面是黑边/陈旧帧，必须在下方超界分支里让 PW 优先。
                if not outside and wgc_ensure(hwnd) == 'ready':
                    frm = wgc_get_frame(max_age=2.5, allow_stale=False)
                    if frm is not None and not _is_blank(frm):
                        # V1.78: 近黑合成表面拦截——孤立黑帧复用上一帧不投出。
                        if _near_black_guard(frm):
                            held = _reuse_last('抗遮挡-WGC近黑帧拦截复用上一帧(V1.78)')
                            if held is not None:
                                return held
                            # 无上一帧可复用：不投黑帧，返回 None 让上层保留 LCD 画面
                            self._diag_capture(hwnd, '抗遮挡-WGC近黑帧无缓存不投(V1.78)')
                            return None
                        self._frame_kind = 'wgc'
                        self._frame_kind_ts = now
                        # WGC 出过帧 → 该窗口锁定 WGC 为唯一可信源
                        self._wgc_trusted = True
                        self._pw_has_frame = False
                        return _cache(frm, '抗遮挡-WGC主路径')

                    # WGC 会话健康但暂时无新鲜帧：若本窗口已锁定 WGC，只复用
                    # WGC 自己的末帧（allow_stale=True，同源同尺寸，绝不碰 PW）。
                    if getattr(self, '_wgc_trusted', False):
                        stale = wgc_get_frame(max_age=1e9, allow_stale=True)
                        if stale is not None and not _is_blank(stale):
                            # V1.78: 停帧复用的末帧也可能是近黑残影，同样拦截
                            if _near_black_guard(stale):
                                held = _reuse_last('抗遮挡-WGC停帧近黑拦截复用(V1.78)')
                                if held is not None:
                                    return held
                                self._diag_capture(hwnd, '抗遮挡-WGC停帧近黑无缓存不投(V1.78)')
                                return None
                            self._frame_kind = 'wgc'
                            self._frame_kind_ts = now
                            return _cache(
                                stale,
                                '抗遮挡-WGC停帧复用WGC末帧(不碰PW·V1.71)')

                # V1.72 真机四修（"移到桌面外后冻结在移出前画面"根治）：
                #   真机日志铁证——窗口移到桌面外(超界=True)后路径全是
                #     "抗遮挡-WGC主路径(超界)" + "抗遮挡-WGC停帧复用WGC末帧(不碰PW·V1.71)"，
                #   帧龄 2.5→5.5→8.6s，画面冻结在移出去之前。
                #   根因：WGC 抓 DWM 合成表面，窗口移出屏幕后那部分 DWM 不再合成，
                #     WGC 帧是黑边/陈旧表面；V1.61 早就用真机日志证实"超界应 PW 优先
                #     (PrintWindow 让应用重绘整窗，与屏幕位置无关)"。V1.68 重构抗遮挡
                #     路径时丢了"超界反转优先级"，V1.71 又把 PW 全局锁死 → 超界只能
                #     复用 WGC 陈旧末帧 → 冻结。
                #   修复：按超界分流——超界走 PW 优先(不受 trusted 门禁)，
                #     未超界保持 V1.71 的 WGC trusted 锁定(防切后台 PW 抓错)。
                if outside:
                    # ===== 超界分支：PrintWindow 优先（V1.61 真机结论）=====
                    _pw_gap = 0.12
                    if now - self.__dict__.get('_pw_retry_ts', 0.0) >= _pw_gap:
                        self._pw_retry_ts = now
                        _p = self._grab_printwindow(hwnd)
                        if _p is not None and not _is_blank(_p):
                            self._frame_kind = 'pw'
                            self._frame_kind_ts = now
                            self._pw_has_frame = True
                            return _cache(_p, '抗遮挡-超界PW重绘主路径(V1.72)')
                    # V1.80 根治 ComicsViewer 轮播屏闪（真机日志铁证）：
                    #   旧版 PW 有 0.12s 节流，节流间隙直接掉到下方 WGC 回退；
                    #   而超界时 WGC 抓 DWM 合成表面是黑边/陈旧帧，于是帧源在
                    #   「抗遮挡-超界PW重绘主路径」↔「抗遮挡-WGC回退(超界)」
                    #   逐帧横跳 = 肉眼可见屏闪。
                    #   新规则：PW 曾成功出帧的窗口(_pw_has_frame=True)，节流间隙
                    #   复用 PW 自己的末帧（同帧源、不横跳）；PW 仍每 0.12s 持续
                    #   重试，成功即刷新缓存，故不会冻结。WGC 回退仅保留给
                    #   PW 从未成功过的窗口（与 V1.71 未超界 WGC trusted 对称）。
                    if getattr(self, '_pw_has_frame', False):
                        held = _reuse_last('抗遮挡-超界PW节流复用PW末帧(V1.80)')
                        if held is not None:
                            return held
                    # PW 从未成功过的窗口 → WGC 新鲜帧回退（超界时 WGC 可能是黑边，仅兜底）
                    if wgc_ensure(hwnd) == 'ready':
                        frm = wgc_get_frame(max_age=2.5, allow_stale=False)
                        if frm is not None and not _is_blank(frm):
                            self._frame_kind = 'wgc'
                            self._frame_kind_ts = now
                            return _cache(frm, '抗遮挡-WGC回退(超界)')
                    held = _reuse_last('抗遮挡-超界全路径失败复用上一帧')
                    if held is not None:
                        return held
                    self._diag_capture(hwnd, '抗遮挡-超界无帧无缓存')
                    return None

                # ===== 未超界分支：V1.71 WGC trusted 锁定 =====
                # 3) PrintWindow 兜底：仅 WGC 从未成功推过帧的窗口才启用。
                #    一旦 _wgc_trusted=True 本分支永久让位，杜绝 PW 错误帧污染。
                if not getattr(self, '_wgc_trusted', False):
                    _pw_gap = 0.15
                    if now - self.__dict__.get('_pw_retry_ts', 0.0) >= _pw_gap:
                        self._pw_retry_ts = now
                        _p = self._grab_printwindow(hwnd)
                        if _p is not None and not _is_blank(_p):
                            self._frame_kind = 'pw'
                            self._frame_kind_ts = now
                            self._pw_has_frame = True
                            return _cache(_p, '抗遮挡-PrintWindow兜底')

                # 4) 末路：复用同一窗口上一帧，绝不回退矩形抓屏（会抓到遮挡物）。
                #    注意此缓存链此时只会被 WGC 帧写入（PW 已被挡在门外），
                #    不会再出现 V1.71 之前 PW 错误帧污染"上一帧"的情况。
                held = _reuse_last('抗遮挡-复用上一帧(绝不抓遮挡物)')
                if held is not None:
                    return held
                self._diag_capture(hwnd, '抗遮挡-全路径失败无上一帧')
                return None

            # 3) 矩形抓屏兜底：仅"未开抗遮挡"时可用（遮挡由用户自行承担）
            if rect is None:
                return None
            if outside:
                # 窗体移到屏幕外且无帧：保留上一帧，不抓错误黑边
                self._diag_capture(hwnd, '超界-全路径失败保留上一帧')
                return None
            self._diag_capture(hwnd, '普通-矩形抓屏')
            return self.grab_rect(rect)
        except Exception as e:
            print(f'抓取窗体失败: {e}')
            return None


def init_display_capture(backend='auto'):
    global display_capture
    with _DISPLAY_INIT_LOCK:
        if display_capture is None:
            display_capture = DisplayCapture(backend=backend)
    return display_capture


def refresh_monitor_list():
    """UI 刷新按钮：重新枚举并重建采集句柄，保持当前选择合法"""
    if display_capture is None:
        return enumerate_monitors()
    opts = enumerate_monitors(display_capture._mss_mod)
    display_capture.refresh()
    cur = get_selected_monitor()
    if cur >= len(opts):
        set_selected_monitor(0, total=len(opts))
    return opts


def capture_loop_60fps():
    """最终截图线程：60fps 精确调度 + 投屏来源可选 + numpy 向量化 + 原差量压缩。

       处理链路与原字节码逐字节等价，仅"抓哪块屏"和"调度节奏"改变。"""
    global G_screnn0, G_screnn1, G_screnn0_OK, G_screnn1_OK
    global size_USE_X1, size_USE_Y1
    print('截图线程创建成功(60fps + 显示器/窗体投屏模式)')
    init_display_capture(CAPTURE_BACKEND)
    limiter = FrameLimiter(TARGET_FPS)
    cur_fps = TARGET_FPS
    # V1.79 稳帧带宽保护状态（滑动平均 + 滞回 + 稳定期）
    _bw_state = {'window': [], 'fps': TARGET_FPS, 'hold': 0, 'avg_len': 0.0}
    last_src = get_capture_source()
    _slow_warn_n = [0]   # 单帧超时警告去抖：前3次全打，之后每50次1条，避免刷屏淹没诊断日志
    _win_missing_n = [0] # 目标窗体失效提示去抖：每100帧1条，避免刷屏

    while not _CAPTURE_STOP.is_set():
        limiter.wait()
        if _CAPTURE_STOP.is_set():
            break

        src = get_capture_source()
        if src != last_src:
            last_src = src
            if src['kind'] == 'window':
                print(f'投屏源切换为应用窗体: {src["title"]}')
            else:
                print(f'投屏源切换为显示器索引 {src["index"]}')

        if G_screnn0_OK or G_screnn1_OK:
            continue   # 双缓冲都满：发送端未取走，背压跳过

        t0 = time.perf_counter()
        try:
            if src['kind'] == 'window':
                frm = display_capture.grab_window(src['hwnd'],
                                                  get_anti_occlusion(),
                                                  get_lyrics_black())
                if frm is None:
                    if _win_missing_n[0] % 100 == 0:
                        print(f'目标窗体「{src["title"]}」已关闭或不可见，请点「刷新」重新选择')
                    _win_missing_n[0] += 1
                    continue
                _win_missing_n[0] = 0
            else:
                frm = display_capture.grab(src['index'])
        except Exception as e:
            print(f'抓屏失败: {e}')
            continue
        if frm is None:
            continue

        # V1.61: 缩放策略严格二选一（由 pick_resize_mode 纯函数判定，可回归）——
        #   • 仅"歌词模式"按高度等比放大，超出宽度按 LYRICS_X_ALIGN 裁切；
        #   • 其他一切（显示器/普通窗体/桌面，即便带 WS_EX_LAYERED）按长宽比例。
        if pick_resize_mode(src['kind'], get_lyrics_black()) == 'height':
            small = resize_lyrics_by_height(frm, 160, 80,
                                            height_fill=LYRICS_HEIGHT_FILL,
                                            align=LYRICS_X_ALIGN)
        elif (src['kind'] == 'window' and not get_lyrics_black() and
              frm.shape[0] > frm.shape[1]):
            # V1.84: 竖屏窗体(h>w)完整显示——整窗等比缩放居中贴黑底，不裁切。
            #   根治 ComicsViewer 竖窗被 resize_crop 居中裁切只剩中间约36%、且
            #   窗口尺寸变化时裁切范围漂移的问题。横屏窗体/显示器保持铺满不变。
            small = resize_window_fit(frm, 160, 80)
        else:
            small = resize_crop(frm, 160, 80, size_mode=0)
        size_USE_X1 = 160
        size_USE_Y1 = 80
        hex_16RGB = to_rgb565_fast(small)

        if G_screnn0_OK == 0:
            frame_data = Screen_Date_Process(hex_16RGB)
            G_screnn0 = frame_data
            G_screnn0_OK = 1
        elif G_screnn1_OK == 0:
            frame_data = Screen_Date_Process(hex_16RGB)
            G_screnn1 = frame_data
            G_screnn1_OK = 1
        else:
            continue

        dt = (time.perf_counter() - t0) * 1000
        _budget_ms = 1000.0 / cur_fps   # V1.79: 预算随当前稳态帧率，降帧后不再误报超时
        if dt > _budget_ms:
            _slow_warn_n[0] += 1
            if _slow_warn_n[0] <= 3 or _slow_warn_n[0] % 50 == 0:
                print(f'警告: 单帧处理 {dt:.1f}ms 超出 {_budget_ms:.1f}ms 预算'
                      f'(稳态{cur_fps}fps·第{_slow_warn_n[0]}次, 已去抖)')

        # V1.79 稳帧带宽保护：滑动平均帧长 + 滞回双阈值 + 稳定期。
        # 旧逻辑对每个超预算帧立即改帧率，帧长 16KB↔37KB 突变时帧率在
        # 24↔55fps 横跳 → 屏幕随机闪/顿（真机日志铁证）。新逻辑只在平均
        # 帧长持续越过阈值且稳定期结束后才调整一次，杜绝帧率锯齿。
        new_fps, changed, reason = bandwidth_stable_fps(_bw_state, len(frame_data))
        if changed:
            cur_fps = new_fps
            limiter.interval = 1.0 / cur_fps
            if reason == 'down':
                print(f'带宽保护: 平均帧长{_bw_state["avg_len"]:.0f}B(单帧{len(frame_data)}B), '
                      f'降帧至{cur_fps}fps 稳定{BW_HOLD_FRAMES}帧(V1.79)')
            elif reason == 'up':
                print(f'带宽恢复: 平均帧长{_bw_state["avg_len"]:.0f}B, '
                      f'升帧至{cur_fps}fps 稳定{BW_HOLD_FRAMES}帧(V1.79)')


# ---- Get_Photo_Path1 ----
def Get_Photo_Path1():
    global photo_path1
    photo_path1 = tk.filedialog.askopenfilename(title = '选择文件', filetypes = [
        ('Image file', '*.jpg'),
        ('Image file', '*.jpeg'),
        ('Image file', '*.png'),
        ('Image file', '*.bmp')])
    Label3.config(text = photo_path1[-20:])


# ---- Get_Photo_Path2 ----
def Get_Photo_Path2():
    global photo_path2
    photo_path2 = tk.filedialog.askopenfilename(title = '选择文件', filetypes = [
        ('Bin file', '*.bin')])
    Label4.config(text = photo_path2[-20:])
    photo_path2 = photo_path2[:-4]


# ---- Get_Photo_Path3 ----
def Get_Photo_Path3():
    global photo_path3
    photo_path3 = tk.filedialog.askopenfilename(title = '选择文件', filetypes = [
        ('Image file', '*.jpg'),
        ('Image file', '*.jpeg'),
        ('Image file', '*.png'),
        ('Image file', '*.bmp')])
    Label5.config(text = photo_path3[-20:])


# ---- Get_Photo_Path4 ----
def Get_Photo_Path4():
    global photo_path4
    photo_path4 = tk.filedialog.askopenfilename(title = '选择文件', filetypes = [
        ('Image file', '*.jpg'),
        ('Image file', '*.jpeg'),
        ('Image file', '*.png'),
        ('Image file', '*.bmp')])
    Label6.config(text = photo_path4[-20:])


# ---- Writet_Photo_Path1 ----
def Writet_Photo_Path1():
    global Img_data_use, write_path1
    if write_path1 == 0:
        Text1.delete('1.0', END)
        Text1.insert(END, '图像格式转换...\n')
        im1 = Image.open(photo_path1)
        if im1.width >= im1.height * 2:
            im2 = im1.resize((int(80 * im1.width / im1.height), 80))
            Img_m = int(im2.width / 2)
            box = (Img_m - 80, 0, Img_m + 80, 80)
            im2 = im2.crop(box)
        else:
            im2 = im1.resize((160, int(160 * im1.height / im1.width)))
            Img_m = int(im2.height / 2)
            box = (0, Img_m - 40, 160, Img_m + 40)
            im2 = im2.crop(box)
        im2 = im2.convert('RGB')
        Img_data_use = bytearray()
        for y in range(0, 80):
            for x in range(0, 160):
                (r, g, b) = im2.getpixel((x, y))
                Img_data_use.append((r >> 3) << 3 | g >> 5)
                Img_data_use.append((g % 32 >> 2) << 5 | b >> 3)
    write_path1 = 1
    return None


# ---- Writet_Photo_Path2 ----
def Writet_Photo_Path2():
    global write_path2
    if write_path2 == 0:
        write_path2 = 1
        Text1.delete('1.0', END)
        Text1.insert(END, '准备烧写Flash固件...\n')
        return None


# ---- Writet_Photo_Path3 ----
def Writet_Photo_Path3():
    global Img_data_use, write_path3
    if write_path3 == 0:
        Text1.delete('1.0', END)
        Text1.insert(END, '图像格式转换...\n')
        im1 = Image.open(photo_path3)
        if im1.width >= im1.height * 2:
            im2 = im1.resize((int(80 * im1.width / im1.height), 80))
            Img_m = int(im2.width / 2)
            box = (Img_m - 80, 0, Img_m + 80, 80)
            im2 = im2.crop(box)
        else:
            im2 = im1.resize((160, int(160 * im1.height / im1.width)))
            Img_m = int(im2.height / 2)
            box = (0, Img_m - 40, 160, Img_m + 40)
            im2 = im2.crop(box)
        im2 = im2.convert('RGB')
        Img_data_use = bytearray()
        for y in range(0, 80):
            for x in range(0, 160):
                (r, g, b) = im2.getpixel((x, y))
                Img_data_use.append((r >> 3) << 3 | g >> 5)
                Img_data_use.append((g % 32 >> 2) << 5 | b >> 3)
    write_path3 = 1
    return None


# ---- Writet_Photo_Path4 ----
def Writet_Photo_Path4():
    global Img_data_use, write_path4
    if write_path4 == 0:
        Text1.delete('1.0', END)
        Text1.insert(END, '动图格式转换中...\n')
        time.sleep(0.1)
        Path_use = photo_path4
        if Path_use[-4] == '.':
            write_path4 = Path_use[-4:]
            Path_use = Path_use[:-5]
        elif Path_use[-5] == '.':
            write_path4 = Path_use[-5:]
            Path_use = Path_use[:-6]
        else:
            Text1.insert(END, '动图名称不符合要求！\n')
        Img_data_use = bytearray()
        u_time = time.time()
        for i in range(0, 36):
            im1 = Image.open(Path_use + str(i) + write_path4)
            if im1.width >= im1.height * 2:
                im2 = im1.resize((int(80 * im1.width / im1.height), 80))
                Img_m = int(im2.width / 2)
                box = (Img_m - 80, 0, Img_m + 80, 80)
                im2 = im2.crop(box)
            else:
                im2 = im1.resize((160, int(160 * im1.height / im1.width)))
                Img_m = int(im2.height / 2)
                box = (0, Img_m - 40, 160, Img_m + 40)
                im2 = im2.crop(box)
            im2 = im2.convert('RGB')
            for y in range(0, 80):
                for x in range(0, 160):
                    (r, g, b) = im2.getpixel((x, y))
                    Img_data_use.append((r >> 3) << 3 | g >> 5)
                    Img_data_use.append((g % 32 >> 2) << 5 | b >> 3)
    u_time = time.time() - u_time
    u_time = int(u_time * 1000)
    Text1.insert(END, '转换完成,耗时' + str(u_time) + 'ms\n')
    write_path4 = 1
    return None


# ---- V1.61: 资源路径（兼容 onefile 解压目录 _MEIPASS 与源码同目录）----
def _res_path(filename):
    import os as _os
    base = getattr(sys, '_MEIPASS', None)
    if base and _os.path.exists(_os.path.join(base, filename)):
        return _os.path.join(base, filename)
    return filename   # 回退到当前工作目录（源码运行时）


# ---- V1.61: PC状态底图行 —— 选择 / 烧写 / 恢复原图（与背景/固件/相册/动图行结构一致）----
def Get_BG_custom():
    """选择 PC 状态图 bin：只记录路径并显示，不烧写。点「烧写」才排队。"""
    global bg_file, bg_path
    import os as _os
    _p = tk.filedialog.askopenfilename(
        title='选择PC状态图 (160×80 单色 bin, 1600字节)',
        filetypes=[('底图 bin', '*.bin'), ('所有文件', '*.*')])
    if not _p:
        return None
    if not _os.path.exists(_p):
        return None
    _size = _os.path.getsize(_p)
    if _size < 1600:
        Text1.insert(END, '错误: bin 只有 %d 字节, 底图需 >= 1600 字节(160×80 单色)\n' % _size)
        return None
    bg_file = _os.path.splitext(_os.path.basename(_p))[0]
    bg_path = _p
    # 与 Get_Photo_Path1~4 一致：在路径 Label7 显示末尾 20 字符
    if Label7 is not None:
        ui_call(lambda: Label7.config(text=bg_path[-20:]))
    Text1.insert(END, '已选择PC状态图: ' + bg_path + ' (%d B), 点「烧写」生效\n' % _size)
    return None


def Writet_BG_selected():
    """烧写选中的 PC 状态图 bin 到 4038 页（手动，不可逆）。"""
    global write_bg_flag, bg_file, bg_path
    import os as _os
    if write_bg_flag == 1:
        Text1.insert(END, '提示: 上一次底图烧写尚未完成, 请稍候\n')
        return None
    if not bg_path or not _os.path.exists(bg_path):
        Text1.insert(END, '错误: 请先点「选择PC状态图」选中一个 bin 文件\n')
        return None
    _size = _os.path.getsize(bg_path)
    if _size < 1600:
        Text1.insert(END, '错误: bin 只有 %d 字节, 需 >= 1600 字节\n' % _size)
        return None
    bg_file = _os.path.splitext(_os.path.basename(bg_path))[0]
    write_bg_flag = 1
    Text1.insert(END, '警告: 烧写底图不可逆! 已排队 ' + bg_file + ' -> 4038页\n')
    return None


def Restore_BG_original():
    """恢复原图：把内置『默认底图.bin』排队烧到 4038 页（手动，不可逆）。"""
    global write_bg_flag, bg_file, bg_path
    import os as _os
    if write_bg_flag == 1:
        Text1.insert(END, '提示: 上一次底图烧写尚未完成, 请稍候\n')
        return None
    _p = _res_path('默认底图.bin')
    if not _os.path.exists(_p):
        Text1.insert(END, '错误: 未找到内置 默认底图.bin, 无法恢复原图\n')
        return None
    bg_file = '默认底图'
    bg_path = _p
    write_bg_flag = 1
    if Label7 is not None:
        ui_call(lambda: Label7.config(text=bg_path[-20:]))
    Text1.insert(END, '警告: 恢复原图不可逆! 已排队 默认底图.bin -> 4038页\n')
    return None


# ---- V1.61: 电子时钟控制回调 ----
def Set_show_seconds(on):
    """复选框联动：是否显示秒。on=True/False。"""
    global SHOW_SECONDS, State_change
    SHOW_SECONDS = bool(on)
    State_change = 1        # 切换后强制重绘时钟，清掉旧的一行/角落残留
    return None


# ---- V1.61: 电子计时核心（纯函数 + 状态机回调）----
def timer_hms_to_sec(h, m, s):
    """24 小时 HH:MM:SS -> 总秒数（钳制到 23:59:59）。"""
    h = max(0, min(23, int(h)))
    m = max(0, min(59, int(m)))
    s = max(0, min(59, int(s)))
    return h * 3600 + m * 60 + s


def timer_sec_to_hms(total):
    """总秒数 -> (H, M, S)；正计时超过 24h 回绕，倒计时钳制不为负。"""
    total = int(total)
    if total < 0:
        total = 0
    total %= 24 * 3600          # 24 小时回绕
    return total // 3600, (total % 3600) // 60, total % 60


def timer_now_sec():
    """读取当前计时的总秒数（读数时现算，暂停时返回冻结值）。

    正计时：base_sec + 已流逝秒；倒计时：base_sec - 已流逝秒，最低 0 并自动停。
    """
    st = TIMER_STATE
    if not st['running']:
        return st['frozen_sec']
    elapsed = int(time.monotonic() - st['start_ts'])
    if st['mode'] == 'down':
        val = st['base_sec'] - elapsed
        if val <= 0:
            st['running'] = False
            st['paused'] = False
            st['frozen_sec'] = 0
            return 0
        return val
    return st['base_sec'] + elapsed


def timer_start(h, m, s, countdown):
    """开始/恢复计时。h,m,s 为时间选择器当前值；countdown 决定方向。

    - 正计时：从选择器值向上累加（默认 00:00:00 即从 0 开始）。
    - 倒计时：从选择器值向下倒数到 00:00:00；记住 initial_sec 供重置。
    """
    global State_change
    st = TIMER_STATE
    sec = timer_hms_to_sec(h, m, s)
    st['mode'] = 'down' if countdown else 'up'
    # 暂停中"开始" = 从冻结值恢复；否则用选择器值起算
    if st['paused']:
        st['base_sec'] = st['frozen_sec']
    else:
        st['base_sec'] = sec
    st['initial_sec'] = sec if st['mode'] == 'down' else 0
    st['start_ts'] = time.monotonic()
    st['running'] = True
    st['paused'] = False
    State_change = 1
    return dict(st)


def timer_pause():
    """暂停：冻结当前秒数，停止计时。"""
    st = TIMER_STATE
    if st['running']:
        st['frozen_sec'] = timer_now_sec()
    st['running'] = False
    st['paused'] = True
    return dict(st)


def timer_reset():
    """重置：正计时回 00:00:00；倒计时回开始时的初始秒数。"""
    global State_change
    st = TIMER_STATE
    st['running'] = False
    st['paused'] = False
    st['frozen_sec'] = st['initial_sec'] if st['mode'] == 'down' else 0
    State_change = 1
    return dict(st)


def timer_set_countdown(on):
    """倒计时复选框联动：切换模式并重置计时。

    选中 -> 时间选择器默认 00:25:00；取消 -> 默认 00:00:00。
    返回新的 (H, M, S) 供 UI 时间选择器回填。
    """
    global State_change
    st = TIMER_STATE
    st['mode'] = 'down' if on else 'up'
    st['running'] = False
    st['paused'] = False
    default_sec = 25 * 60 if on else 0
    st['initial_sec'] = default_sec
    st['base_sec'] = default_sec
    st['frozen_sec'] = default_sec
    State_change = 1
    return timer_sec_to_hms(default_sec)


def _scan_font_files():
    """扫描本机字体文件，返回 {别名(小写): 文件路径}。

    Windows: 注册表显示名优先，再补 C:\\Windows\\Fonts 与
             %LOCALAPPDATA%\\Microsoft\\Windows\\Fonts 目录扫描。
    其他平台: 扫描 /usr/share/fonts 等常见字体目录。
    别名同时收录注册表显示名与文件名(去扩展名)，
    以便和 tkinter.font.families() 尽量一一对应。
    V1.61 性能：不做逐文件 PIL 解析，避免枚举卡顿。
    """
    alias = {}
    if sys.platform == 'win32':
        windir = os.environ.get('WINDIR', r'C:\Windows')
        fontdir = os.path.join(windir, 'Fonts')
        dirs = [fontdir]
        lad = os.environ.get('LOCALAPPDATA')
        if lad:
            dirs.append(os.path.join(lad, 'Microsoft', 'Windows', 'Fonts'))
        try:
            import winreg
            roots = (
                (winreg.HKEY_LOCAL_MACHINE,
                 r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'),
                (winreg.HKEY_CURRENT_USER,
                 r'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'),
            )
            for hive, sub in roots:
                try:
                    key = winreg.OpenKey(hive, sub)
                except Exception:
                    continue
                i = 0
                while True:
                    try:
                        name, value, _ = winreg.EnumValue(key, i)
                    except OSError:
                        break
                    i += 1
                    if not isinstance(value, str) or not value:
                        continue
                    p = value if ('\\' in value or '/' in value) else os.path.join(fontdir, value)
                    clean = name.rsplit('(', 1)[0].strip()
                    if clean:
                        alias.setdefault(clean.lower(), p)
                    alias.setdefault(name.lower(), p)
                    base = os.path.splitext(os.path.basename(value))[0].lower()
                    if base:
                        alias.setdefault(base, p)
                try:
                    winreg.CloseKey(key)
                except Exception:
                    pass
        except Exception:
            pass
    else:
        dirs = ['/usr/share/fonts', '/usr/local/share/fonts',
                os.path.expanduser('~/.fonts'), os.path.expanduser('~/.local/share/fonts')]
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for fn in files:
                if not fn.lower().endswith(('.ttf', '.otf', '.ttc')):
                    continue
                p = os.path.join(root, fn)
                # V1.61 性能：不逐个 PIL getname（每个字体文件都要打开解析，
                # 几百个字体时枚举会卡数秒）。族名以注册表显示名 + 文件名为准，
                # 规范族名由 tkinter.font.families() 提供（Tk 已加载，零开销）。
                alias.setdefault(os.path.splitext(fn)[0].lower(), p)
    return alias


def _build_font_items():
    """枚举本机所有字体族 -> [(族名, 字体文件路径)]。

    族名来自 tkinter.font.families()（Tk 已注册的系统字体，Windows 上
    即"本机所有字体"）；路径来自 _scan_font_files() 的目录/注册表扫描。
    下拉列表每个选项用对应族名直接渲染 "1234567890"。
    """
    import re as _re
    import tkinter.font as _tkfont
    alias = _scan_font_files()

    def _norm(s):
        return _re.sub(r'[\s\-_]', '', s.lower())

    items, seen = [], set()
    try:
        families = list(_tkfont.families())
    except Exception:
        families = []
    for fam in families:
        key = fam.strip()
        nk = _norm(key)
        if not nk or nk in seen:
            continue
        seen.add(nk)
        p = alias.get(key.lower())
        if not p:
            for a, ap in alias.items():
                if _norm(a) == nk:
                    p = ap
                    break
        items.append((key, p or ''))
    # 补充: PIL 扫到但 Tk 未列出的字体（.ttc 集合内其他字体等），按路径去重
    known_paths = set(p for _, p in items)
    for a, p in alias.items():
        nk = _norm(a)
        if nk in seen or (p and p in known_paths):
            continue
        seen.add(nk)
        items.append((a, p))
        if p:
            known_paths.add(p)
    return items


def Set_clock_font(family, path):
    """字体下拉选中：记录族名与文件路径，仅记录、不烧写。"""
    global font_path, font_family
    font_family = family
    font_path = path
    if Label8 is not None:
        ui_call(lambda: Label8.config(text=family))
    Text1.insert(END, '已选择字体: %s (%s)\n' %
                 (family, path if path else '未找到字体文件'))
    if path:
        Text1.insert(END, '点「烧写」将生成 三段式时钟字库(32×64/24×40/16×27)并写入 3651~3798 页\n')
    else:
        Text1.insert(END, '警告: 该字体未找到本地字体文件, 无法生成字库, 请换一个字体\n')
    return None


def gen_ascii_font_bin(font_file, size=56):
    """V1.61：按"字模尺寸 = 显示尺寸"生成三段点阵，既根治缩放变形又区分两种字号。

    依据 MSU2 开发指南第 22 章原文：
        "参数里面的图片的宽度和高度必须和所存储的单色图片的宽度和高度保持一致，
         否则将无法正确显示"
    即 LCD_Photo_wb_MIX 根本没有缩放能力。此前版本把 32×64 字模按 18×36/12×24
    显示，设备按错误宽度解读位图 → 字形错位、"缩在一起"。

    本函数生成三段字模，字模尺寸与各自的显示尺寸严格 1:1：
      段 A（页 0~127）  ：ASCII 0~127 的 32×64 字模 → 不显示秒时的原生大字
                          (LCD_ASCII_32X64_MIX 按 3651+ord(ch) 寻址)
      段 B（页 128~137）：数字 '0'~'9' 的 24×40 字模 → 显示秒时的时/分（大字）
      段 C（页 138~147）：数字 '0'~'9' 的 16×27 字模 → 秒（宽高均为时分的 2/3）
    每段每字符占满一个 256B 页（有效点阵在前，余下补 0）。返回 148*256=37888B。
    显示秒时同屏两种字号(24×40 时/分 + 16×27 秒)；不显示秒时整体 32×64 大字。
    """
    from PIL import ImageFont, ImageDraw
    out = bytearray()
    probe = Image.new('L', (1, 1), 0)
    pd = ImageDraw.Draw(probe)
    # 沿用 V1.37 修复：强制 BASIC 布局绕开新版 Pillow 的 raqm_layout() failed
    _BASIC = ImageFont.Layout.BASIC

    def _render(ch, w, h, cur):
        """把单字符渲染成 w×h 单色点阵（w 为 8 的整数倍），返回 w*h/8 字节。"""
        img = Image.new('L', (w, h), 0)          # 0=黑底, 255=白字
        draw = ImageDraw.Draw(img)
        try:
            fnt = ImageFont.truetype(font_file, cur, layout_engine=_BASIC)
            try:
                box = pd.textbbox((0, 0), ch, font=fnt)
                gw, gh = box[2] - box[0], box[3] - box[1]
                # 自适应：字号超出画布则等比缩小，避免字形被裁成竖条
                if gw > w - 2 or gh > h - 2:
                    scale = min((w - 2) / max(gw, 1), (h - 2) / max(gh, 1))
                    cur = max(6, int(cur * scale))
                    fnt = ImageFont.truetype(font_file, cur, layout_engine=_BASIC)
                    box = pd.textbbox((0, 0), ch, font=fnt)
                    gw, gh = box[2] - box[0], box[3] - box[1]
                x = (w - gw) // 2 - box[0]
                y = (h - gh) // 2 - box[1]
            except Exception:
                x, y = 0, 0
            draw.text((x, y), ch, font=fnt, fill=255, layout_engine=_BASIC)
        except Exception as e:
            print('[字库] 字符 %r 渲染失败, 留空: %s' % (ch, e))
        px = img.load()
        data = bytearray()
        # 水平扫描 MSB-first：每行 w bit = w/8 字节，bit7 为最左像素
        for row in range(h):
            for byte_i in range(w // 8):
                b = 0
                for bit in range(8):
                    if px[byte_i * 8 + bit, row] > 128:
                        b |= (1 << (7 - bit))
                data.append(b)
        return data

    def _append_page(data):
        out.extend(data)
        out.extend(bytes(256 - len(data)))        # 页内余下补 0，凑满 256B

    # --- 段 A：ASCII 0~127 → 32×64 字模（不显示秒时的原生大字） ---
    for code in range(128):
        if code < 32 or code == 127:              # 控制字符无字形，留空
            _append_page(bytearray())
            continue
        _append_page(_render(chr(code), 32, 64, size))

    # --- 段 B：数字 0~9 → 24×40 字模（显示秒时的时/分，大字） ---
    for d in range(10):
        _append_page(_render(str(d), 24, 40, size))

    # --- 段 C：数字 0~9 → 16×27 字模（秒，宽高均为时分的 2/3） ---
    for d in range(10):
        _append_page(_render(str(d), 16, 27, size))

    return out


def Writet_clock_font():
    """联动烧写：选中字体 → 即时生成 三段式时钟字库(32×64/24×40/16×27) → 排队写 Flash 3651~3798 页。"""
    global font_bin_data, write_font_flag
    import os as _os
    if write_font_flag == 1:
        Text1.insert(END, '提示: 上一次字库烧写尚未完成, 请稍候\n')
        return None
    if not font_path:
        Text1.insert(END, '错误: 请先从「字体」下拉列表中选择一个字体\n')
        return None
    if not _os.path.exists(font_path):
        Text1.insert(END, '错误: 字体文件不存在: %s\n' % font_path)
        return None
    Text1.insert(END, '正在生成 三段式时钟字库(32×64/24×40/16×27)...\n')
    try:
        font_bin_data = gen_ascii_font_bin(font_path)
    except Exception as e:
        Text1.insert(END, '字库生成失败: %s\n' % str(e))
        return None
    write_font_flag = 1
    Text1.insert(END, '警告: 字库烧写不可逆! 已排队 -> 3651~3798页 (电子时钟数字将换字体)\n')
    return None


# ---- Page_UP ----
def Page_UP():
    global State_change, State_machine
    State_machine = State_machine + 1
    State_change = 1
    if State_machine > 6:              # V1.61: 新增状态6电子计时
        State_machine = 0
        return None


# ---- Page_Down ----
def Page_Down():
    global State_change, State_machine
    State_machine = State_machine - 1
    State_change = 1
    if State_machine < 0:
        State_machine = 5
        return None


# ---- LCD_Change ----
def LCD_Change():
    global LCD_Change_use
    LCD_Change_use = LCD_Change_use + 1
    if LCD_Change_use > 1:
        LCD_Change_use = 0
        return None


# ---- 串口容错辅助 ----
def _ser_fail(tag, e):
    """记录一次串口失败。关键：绝不 close 句柄、绝不立刻置 Device_State=0。

    真机日志证明：切换显示模式时设备端 USB CDC 会瞬时无响应，
    pyserial 抛 ClearCommError(PermissionError 13)；旧代码立即 close()
    让句柄永久失效，随后上百次 OSError(9)/PortNotOpenError 是灾难放大。
    这里只累加连续失败计数，成功读写时由 _ser_ok() 清零。
    """
    global Device_State
    _SER_FAIL_STREAK[0] += 1
    _SER_LOG_COUNT[0] += 1
    # 日志去抖：前 3 次每次都打，之后每 25 次打一次，避免刷屏
    if _SER_LOG_COUNT[0] <= 3 or _SER_LOG_COUNT[0] % 25 == 0:
        try:
            _port = getattr(ser, 'name', _SER_LAST_PORT[0] or '?')
        except Exception:
            _port = _SER_LAST_PORT[0] or '?'
        print('[串口容错] %s连续失败%d次 port=%s %s: %s' % (
            tag, _SER_FAIL_STREAK[0], _port, type(e).__name__, e))
    if _SER_FAIL_STREAK[0] >= _SER_RECONN_THRESHOLD:
        _ser_try_reconnect()


def _ser_ok():
    """一次成功读写：清零连续失败计数。"""
    if _SER_FAIL_STREAK[0]:
        _SER_FAIL_STREAK[0] = 0
        _SER_LOG_COUNT[0] = 0


def _ser_try_reconnect():
    """连续失败达阈值：尝试重新打开同一 COM 口，恢复链路。

    不重新走完整 Get_MSN_Device（那会清空 UI/元数据、重复初始化），
    只重建串口对象并握手。失败则退回 Device_State=0 让主循环重新枚举。
    """
    global ser, Device_State
    _port = _SER_LAST_PORT[0]
    if not _port:
        Device_State = 0
        return False
    try:
        try:
            if ser is not None:
                ser.close()
        except Exception:
            pass
        time.sleep(0.15)
        ser = serial.Serial(_port, 19200, timeout=2)
        time.sleep(0.25)
        # 重新握手 \0MSNCN
        _h = (0).to_bytes(1, byteorder='little') + b'MSNCN'
        ser.write(_h)
        time.sleep(0.25)
        _recv = ser.read(ser.in_waiting)
        _SER_FAIL_STREAK[0] = 0
        _SER_LOG_COUNT[0] = 0
        print('[串口容错] 自动重连成功 port=%s 握手响应=%r' % (_port, _recv))
        return True
    except Exception as _e:
        print('[串口容错] 自动重连失败 port=%s %s: %s，退回重新枚举' % (
            _port, type(_e).__name__, _e))
        Device_State = 0
        _SER_FAIL_STREAK[0] = 0
        return False


def _close_stale_serial_for_rescan():
    """V1.74: 重新枚举前释放旧串口句柄，根治"COM5无法打开"死循环。

    真机日志铁证（恢复后）：
        [诊断] 探测端口 COM5
        COM5无法打开,请检查是否被其他程序占用
        [诊断] 枚举结束 当前ser=COM5      ← ser 仍指向旧对象，句柄从未释放
        [诊断] 未命中设备 Device_State=0
        （同一组 4 行重复上百次）
    旧句柄仍被本进程持有 → 再次 serial.Serial(COM5) 必然报端口占用 →
    Device_State 永远回不到 1。

    与 _ser_fail 的"绝不 close"铁律不冲突：那是单次读写瞬时失败（USB CDC
    切模式时 ClearCommError），close 会让句柄永久失效；这里是设备已判定
    断联、准备重新枚举，旧句柄已无价值，必须释放才能重新打开同一 COM 口。
    """
    global ser
    try:
        if ser is not None:
            _p = getattr(ser, 'name', _SER_LAST_PORT[0] or '?')
            try:
                ser.close()
            except Exception as _e:
                print('[串口容错] 重枚举前关闭旧句柄异常 port=%s %s: %s' % (
                    _p, type(_e).__name__, _e))
            ser = None
            print('[串口容错] 重枚举前已释放旧串口句柄 port=%s' % _p)
    except Exception:
        pass


# ---- SER_Write ----
def SER_Write(Data_U0):
    try:
        ser.write(Data_U0)
        _ser_ok()
        return None
    except Exception as _e:
        _ser_fail('SER_Write', _e)
        return None


# ---- SER_Read ----
def SER_Read():
    try:
        Data_U1 = ser.read(ser.in_waiting)
        _ser_ok()
        return Data_U1
    except Exception as _e:
        _ser_fail('SER_Read', _e)
        return 0


def _lcd_ack_check(hex_use):
    """LCD 命令：写串口 + 回读校验（V1.61 关键修复）。

    【根因】V1.17 把 10 个 LCD 函数的 "SER_Write → sleep(1ms) → SER_Read
    → 校验" 抽成本函数时，误把 SER_Write 漏掉，导致这 10 条命令全部
    只构造字节、从不发送：
      - LCD_Photo / LCD_ADD / LCD_State(显示方向) / LCD_Photo_wb /
        LCD_ASCII_32X64 / LCD_GB2312_16X16 / *_MIX / LCD_Color_set
    原始字节码核对：每个函数均 SER_Write=1, SER_Read=1（黄金基准）。
    现象解释：状态切换看似生效，是因为 LCD_Photo_wb 先调用
    LCD_Set_XY/Size/Color（这三个仍正常 SER_Write）让屏幕有反应；
    而"切换显示方向"是纯单条命令 LCD_State，前面无辅助写，整条未发
    → 方向怎么点都不动。
    修复：恢复 SER_Write(hex_use)，一次覆盖全部 10 处调用点。
    """
    global Device_State
    _tag = sys._getframe(1).f_code.co_name
    # 关键：先把命令写到设备（原始字节码 LCD_State offset 464-482）。
    SER_Write(hex_use)
    recv = b''
    # 温和读取：最多 3 次（原版只读 1 次）。V1.61 的 30 次重试在设备
    # 切换显示模式忙时会疯狂压串口，诱发 ClearCommError → 假性断联。
    for _retry in range(3):
        recv = SER_Read()
        if recv != 0 and len(recv) >= 2:
            break
        time.sleep(0.002)
    if recv == 0:
        return 0
    if len(recv) != 0:
        if recv[0] != hex_use[0] or recv[1] != hex_use[1]:
            # 响应不匹配（多为残留/半包）不再直接断联，只记录；
            # 真断联交给 SER 层的连续失败计数判断，避免单次误判。
            _SER_LOG_COUNT[0] += 1
            if _SER_LOG_COUNT[0] <= 3 or _SER_LOG_COUNT[0] % 25 == 0:
                try:
                    _cmd_s = bytes(hex_use).hex()
                    _rcv_s = bytes(recv).hex()
                except Exception:
                    _cmd_s, _rcv_s = repr(hex_use), repr(recv)
                print('[串口容错] %s响应不匹配 cmd=%s recv=%s (不立即断联)' % (
                    _tag, _cmd_s, _rcv_s))
        return None


# ---- Read_M_u8 ----
def Read_M_u8(add):
    # 原始字节码(offset 294~424)为 while 重试：空读 b'' 必须继续等，
    # 绝不能返回 None（否则 bytearray.append(None) 抛异常，识别后初始化中断）。
    # 这里加 100 次×5ms 超时保护，正常设备第 1~2 次即返回。
    hex_use = bytearray()
    hex_use.append(0)
    hex_use.append(48)
    hex_use.append(0)
    hex_use.append(add // 256)
    hex_use.append(add % 256)
    hex_use.append(0)
    SER_Write(hex_use)
    for _retry in range(100):
        recv = SER_Read()
        if recv == 0:
            return 0
        if len(recv) != 0:
            return recv[5]
        time.sleep(0.005)
    print('警告: Read_M_u8 地址 %d 读取超时(已跳过)' % add)
    return 0


# ---- Read_M_u16 ----
def Read_M_u16(add):
    # 同上：原始字节码为 while 重试，空读不得返回 None。
    hex_use = bytearray()
    hex_use.append(0)
    hex_use.append(48)
    hex_use.append(32)
    hex_use.append(add % 256)
    hex_use.append(0)
    hex_use.append(0)
    SER_Write(hex_use)
    for _retry in range(100):
        recv = SER_Read()
        if recv == 0:
            return 0
        if len(recv) != 0:
            return recv[4] * 256 + recv[5]
        time.sleep(0.005)
    print('警告: Read_M_u16 地址 %d 读取超时(已跳过)' % add)
    return 0


# ---- Write_M_u8 ----
def Write_M_u8(add, data_w):
    # 原始字节码(offset 328~418)同为 while 重试。
    hex_use = bytearray()
    hex_use.append(0)
    hex_use.append(48)
    hex_use.append(128)
    hex_use.append(add // 256)
    hex_use.append(add % 256)
    hex_use.append(data_w % 256)
    SER_Write(hex_use)
    for _retry in range(100):
        recv = SER_Read()
        if recv == 0:
            return 0
        if len(recv) != 0:
            return None
        time.sleep(0.005)
    print('警告: Write_M_u8 地址 %d 写入无响应' % add)
    return 0


# ---- Write_M_u16 ----
def Write_M_u16(add, data_w):
    # 同上：原始字节码为 while 重试。
    hex_use = bytearray()
    hex_use.append(0)
    hex_use.append(48)
    hex_use.append(32)
    hex_use.append(add % 256)
    hex_use.append(data_w // 256)
    hex_use.append(data_w % 256)
    SER_Write(hex_use)
    for _retry in range(100):
        recv = SER_Read()
        if recv == 0:
            return 0
        if len(recv) != 0:
            return None
        time.sleep(0.005)
    print('警告: Write_M_u16 地址 %d 写入无响应' % add)
    return 0


# ---- Read_ADC_CH ----
def Read_ADC_CH(ch):
    """读取 ADC 通道（V1.61 加固）。

    原始字节码(offset 363~436)：发 [8,ch,0,0,0,0]，while 读到非空即取
    [4][5]；空读返回 0。两个隐患：
      1) 空读返回 0 → `0 < ADC_det` 恒真 → 误判按键按下；
      2) 不校验帧头 → LCD 的 ACK(02 03...) 被当成 ADC 值。
    真机日志证据：LCD 命令回读读到 `080900000e1c`(3612)，而正常 ADC
    约 3933、ADC_det=3808。LCD/ADC 响应在串口缓冲区错位，读数在阈值
    附近抖动 → 边沿触发状态机反复 State_machine+1 → 状态自动跳到 PC
    状态、切方向也被 +1。
    修复：帧头校验（只接受 [8,ch,...]）+ 3 次中值滤波；超时返回
    65535(>ADC_det) 表示"未按下"，绝不误触发。
    """
    vals = []
    for _s in range(3):
        hex_use = bytearray([8, ch, 0, 0, 0, 0])
        SER_Write(hex_use)
        got = False
        for _retry in range(60):
            recv = SER_Read()
            if recv == 0 or len(recv) == 0:
                time.sleep(0.003)
                continue
            # 帧头校验：只接受本通道 ADC 响应帧 [8, ch, ...]，长度>=6
            if len(recv) >= 6 and recv[0] == 8 and recv[1] == ch:
                vals.append(recv[4] * 256 + recv[5])
                got = True
                break
            # 其他帧（LCD ACK / 错位帧 / 握手残留）一律丢弃继续读
            time.sleep(0.002)
        if not got:
            vals.append(65535)
    if not vals:
        return 65535
    vals.sort()
    return vals[len(vals) // 2]   # 中值：滤掉单次错位污染值


# ---- Read_M_SFR_Data ----
def Read_M_SFR_Data(add):
    # 按原始字节码(offset 62~1038)重建：两个阶段必须分开。
    # 反编译版错误地把解析循环塞进读取循环内部，第一次 i=1 即越界；
    # 且把字节码里的 data_type 判断误写成 State_machine，导致元数据解析失败。
    SFR_data = bytearray()
    for i in range(0, 256):
        SFR_data.append(Read_M_u8(add + i))
    data_type = 0
    data_num = 0
    data_len = 0
    data_use = bytearray()
    data_name = b''
    data_unit = b''
    data_family = b''
    data_data = b''
    for i in range(0, 256):
        if SFR_data[i] != 0 and data_type < 3:
            data_use.append(SFR_data[i])
            continue
        elif data_type < 3:
            if len(data_use) == 0:
                return None
            if data_type == 0:
                data_name = data_use
                data_type = 1
            elif data_type == 1:
                data_unit = data_use
                data_type = 2
            elif data_type == 2:
                data_family = data_use
                data_type = 3
                if int(ord(data_use) // 32) == 0:
                    data_len = 2
                elif int(ord(data_use) // 32) == 1:
                    data_len = 1
                elif int(ord(data_use) // 32) == 2:
                    data_len = 2
                elif int(ord(data_use) // 32) == 3:
                    data_len = data_family[0] % 32
            data_use = bytearray()
            continue
        if data_len > 0 and data_type == 3:
            data_use.append(SFR_data[i])
            data_len = data_len - 1
        if data_len == 0 and data_type == 3:
            data_data = data_use
            data_type = 0
            My_MSN_Data.append(MSN_Data(data_name, data_unit, data_family, data_data))
            data_use = bytearray()
    return None


# ---- Print_MSN_Data ----
def Print_MSN_Data():
    num = len(My_MSN_Data)
    data_str = ''
    print('MSN数据总数为：' + str(num))
    for i in range(0, num):
        data_str = data_str + '序号：' + str(i) + '    名称：' + str(My_MSN_Data[i].name) + '    单位:' + str(My_MSN_Data[i].unit)
        if ord(My_MSN_Data[i].family) // 32 == 0:
            data_str = data_str + '    类型：u8_SFR地址,长度' + str(ord(My_MSN_Data[i].family) % 32)
            data_str = data_str + '    地址：' + str(int(My_MSN_Data[i].data[0]) * 256 + int(My_MSN_Data[i].data[1]))
        elif ord(My_MSN_Data[i].family) // 32 == 1:
            data_str = data_str + '    类型：u16_SFR地址,长度' + str(ord(My_MSN_Data[i].family) % 32)
            data_str = data_str + '    地址：' + str(int(My_MSN_Data[i].data[0]))
        elif ord(My_MSN_Data[i].family) // 32 == 2:
            data_str = data_str + '    类型：u32_SFR地址,长度：' + str(ord(My_MSN_Data[i].family) % 32)
            data_str = data_str + '    地址：' + str(int(My_MSN_Data[i].data[0]) * 256 + int(My_MSN_Data[i].data[1]))
        elif ord(My_MSN_Data[i].family) // 32 == 3:
            data_str = data_str + '    类型：字符串,长度' + str(ord(My_MSN_Data[i].family) % 32)
            data_str = data_str + '    数据：' + str(My_MSN_Data[i].data)
        elif ord(My_MSN_Data[i].family) // 32 == 4:
            data_str = data_str + '    类型：u8数组数据,长度' + str(int(My_MSN_Data[i].family) % 32)
            data_str = data_str + '    数据：' + str(My_MSN_Data[i].data)
        print(data_str)
        data_str = ''
    return None


# ---- Read_MSN_Data ----
def Read_MSN_Data(name_use):
    num = len(My_MSN_Data)
    use_data = []
    for i in range(0, num):
        if My_MSN_Data[i].name == name_use:
            if ord(My_MSN_Data[i].family) // 32 == 0:
                sfr_add = int(My_MSN_Data[i].data[0]) * 256 + int(My_MSN_Data[i].data[1])
                for n in range(0, ord(My_MSN_Data[i].family) % 32):
                    use_data.append(Read_M_u8(sfr_add + n))
            if ord(My_MSN_Data[i].family) // 32 == 1:
                use_data = Read_M_u16(int(My_MSN_Data[i].data[0]))
            elif ord(My_MSN_Data[i].family) // 32 == 3:
                use_data = My_MSN_Data[i].data
            elif ord(My_MSN_Data[i].family) // 32 == 4:
                use_data = My_MSN_Data[i].data
            print(str(My_MSN_Data[i].name) + '=' + str(use_data))

            # 原始字节码 offset 1070：栈上两个值均为 use_data，
            # 反编译版误写成 None；调用方虽只取第二项，仍按字节码校正。
            return use_data, use_data
    # 原始字节码 offset 1082：该判断在 FOR_ITER 循环结束之后，
    # 反编译版错放进循环内，导致第一条不匹配就误报；bytes 名称还需 str() 兼容。
    if name_use != 0:
        print('"' + str(name_use) + '"' + '不存在,请检查名称是否正确')
    return 0


# ---- Write_MSN_Data ----
def Write_MSN_Data(name_use, data_w):
    num = len(My_MSN_Data)
    for i in range(0, num):
        if My_MSN_Data[i].name == name_use:
            if int(My_MSN_Data[i].family) // 32 == 0:
                Write_M_u8(int(My_MSN_Data[i].data[0]) * 256 + int(My_MSN_Data[i].data[1]), data_w)
                print('"' + str(name_use) + '"写入' + str(data_w) + '完成')
                return 0
            if int(My_MSN_Data[i].family) // 32 == 1:
                Write_M_u16(int(My_MSN_Data[i].data[0]), data_w)
                print('"' + str(name_use) + '"写入' + str(data_w) + '完成')
                return 0
    print('"' + str(name_use) + '"不存在,请检查名称是否正确')
    return None


# ---- Write_Flash_Page ----
# V1.61修复: 原反编译把 SER_Write/ACK 错放进 64 次循环内, 第一次迭代就 return,
# 导致每页只写 4 字节。按原始字节码恢复: 循环内只拼 64 组数据, 循环外追加命令头尾后一次写入。
def Write_Flash_Page(Page_add, data_w, Page_num):
    hex_use = bytearray()
    for i in range(0, 64):
        hex_use.append(4)
        hex_use.append(i)
        hex_use.append(data_w[i * 4 + 0])
        hex_use.append(data_w[i * 4 + 1])
        hex_use.append(data_w[i * 4 + 2])
        hex_use.append(data_w[i * 4 + 3])
    hex_use.append(3)
    hex_use.append(1)
    hex_use.append(Page_add // 65536)
    hex_use.append((Page_add % 65536) // 256)
    hex_use.append(Page_add % 65536 % 256)
    hex_use.append(Page_num % 256)
    SER_Write(hex_use)
    while True:
        recv = SER_Read()
        if recv == 0:
            return 0
        if len(recv) != 0:
            return None


# ---- Write_Flash_Page_fast ----
# V1.61修复: 同 Write_Flash_Page, 原反编译把 SER_Write/ACK/return 错放进循环内,
# 每页只烧 4 字节就返回。按原始字节码恢复为: 循环内拼数据, 循环外一次写入并等 ACK。
def Write_Flash_Page_fast(Page_add, data_w, Page_num):
    hex_use = b''
    for i in range(0, 64):
        hex_use = hex_use + int(4).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + int(i).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + data_w[i * 4 + 0].to_bytes(1, byteorder = 'little')
        hex_use = hex_use + data_w[i * 4 + 1].to_bytes(1, byteorder = 'little')
        hex_use = hex_use + data_w[i * 4 + 2].to_bytes(1, byteorder = 'little')
        hex_use = hex_use + data_w[i * 4 + 3].to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_add // 65536).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int((Page_add % 65536) // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_add % 65536 % 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_num).to_bytes(1, byteorder = 'little')
    SER_Write(hex_use)
    while True:
        recv = SER_Read()
        if recv == 0:
            return 0
        if len(recv) != 0:
            return None


# ---- Erase_Flash_page ----
def Erase_Flash_page(add, size):
    hex_use = bytearray()
    hex_use.append(3)
    hex_use.append(2)
    hex_use.append((add % 65536) // 256)
    hex_use.append(add % 65536 % 256)
    hex_use.append((size % 65536) // 256)
    hex_use.append(size % 65536 % 256)
    SER_Write(hex_use)
    recv = SER_Read()
    if recv == 0:
        return 0
    if len(recv) != 0:
        return None


# ---- Read_Flash_byte ----
def Read_Flash_byte(add):
    hex_use = bytearray()
    hex_use.append(3)
    hex_use.append(0)
    hex_use.append(add // 65536)
    hex_use.append((add % 65536) // 256)
    hex_use.append(add % 65536 % 256)
    hex_use.append(0)
    SER_Write(hex_use)
    recv = SER_Read()
    if recv == 0:
        return 0
    if len(recv) != 0:
        print(recv[5])
        return recv[5]


# ---- Write_Flash_Photo_fast ----
# V1.61修复: 原反编译把残余页处理嵌在主循环内部, 且 Write_Flash_Page_fast 在
# 补 0xFF 的循环里被调用, 第一次迭代就 return —— 只写第0页+残余页就结束。
# 按原始字节码恢复: 主循环写全部整页, 循环外单独处理尾页(先补齐256字节再写一次)。
def Write_Flash_Photo_fast(Page_add, Photo_name, filepath=None):
    # V1.61: filepath 可选，用于烧写打包在 exe 内的底图(_MEIPASS 绝对路径)。
    # 不传时保持原行为：Photo_name + '.bin'（相对当前目录）。
    if filepath is None:
        filepath = Photo_name + '.bin'

    try:
        binfile = open(filepath, 'rb')
    except:
        print('找不到“' + filepath + '”文件,请检查其位置是否位于当前目录下')
        print('文件路径或格式出错!')
        return 0

    Fsize = os.path.getsize(filepath)
    print('找到“' + filepath + '”文件,大小：' + str(Fsize) + ' B')
    print('大小' + str(Fsize) + 'B,烧录中...')
    u_time = time.time()
    if Fsize % 256 != 0:
        Erase_Flash_page(Page_add, Fsize // 256 + 1)
    else:
        Erase_Flash_page(Page_add, Fsize // 256)
    for i in range(0, Fsize // 256):
        Fdata = binfile.read(256)
        Write_Flash_Page_fast(Page_add + i, Fdata, 1)
    if Fsize % 256 != 0:
        Fdata = binfile.read(Fsize % 256)
        for i in range(Fsize % 256, 256):
            Fdata = Fdata + int(255).to_bytes(1, byteorder = 'little')
        Write_Flash_Page_fast(Page_add + Fsize // 256, Fdata, 1)
    u_time = time.time() - u_time
    print(filepath + ' 烧写完成,耗时' + str(u_time) + '秒')
    print('烧写完成,耗时' + str(int(u_time * 1000)) + 'ms')
    return None


# ---- Write_Flash_hex_fast ----
# V1.61修复: 同 Write_Flash_Photo_fast, 残余页块移出主循环, 补齐256字节后只写一次。
def Write_Flash_hex_fast(Page_add, img_use):
    Fsize = len(img_use)
    print('大小' + str(Fsize) + 'B,烧录中...')
    u_time = time.time()
    if Fsize % 256 != 0:
        Erase_Flash_page(Page_add, Fsize // 256 + 1)
    else:
        Erase_Flash_page(Page_add, Fsize // 256)
    for i in range(0, Fsize // 256):
        Fdata = img_use[:256]
        img_use = img_use[256:]
        Write_Flash_Page_fast(Page_add + i, Fdata, 1)
    if Fsize % 256 != 0:
        Fdata = img_use
        for i in range(Fsize % 256, 256):
            Fdata = Fdata + int(255).to_bytes(1, byteorder = 'little')
        Write_Flash_Page_fast(Page_add + Fsize // 256, Fdata, 1)
    u_time = time.time() - u_time
    print('烧写完成,耗时' + str(int(u_time * 1000)) + 'ms')
    return None


# ---- Write_Flash_ZK ----
# V1.61修复: 残余页块移出主循环, 补齐256字节后只写一次, 完成打印统一放最后。
def Write_Flash_ZK(Page_add, ZK_name):
    filepath = ZK_name + '.bin'

    try:
        binfile = open(filepath, 'rb')
    except:
        print('找不到“' + filepath + '”文件,请检查其位置是否位于当前目录下')
        return 0

    Fsize = os.path.getsize(filepath) - 6
    print('找到“' + filepath + '”文件,大小：' + str(Fsize) + ' B')
    for i in range(0, Fsize // 256):
        Fdata = binfile.read(256)
        Write_Flash_Page(Page_add + i, Fdata, 1)
    if Fsize % 256 != 0:
        Fdata = binfile.read(Fsize % 256)
        for i in range(Fsize % 256, 256):
            Fdata = Fdata + int(255).to_bytes(1, byteorder = 'little')
        Write_Flash_Page(Page_add + Fsize // 256, Fdata, 1)
    print(filepath + ' 烧写完成')
    return None


# ---- LCD_Set_XY ----
def LCD_Set_XY(LCD_D0, LCD_D1):
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D0 // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D0 % 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D1 // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D1 % 256).to_bytes(1, byteorder = 'little')
    SER_Write(hex_use)


# ---- LCD_Set_Size ----
def LCD_Set_Size(LCD_D0, LCD_D1):
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(1).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D0 // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D0 % 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D1 // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D1 % 256).to_bytes(1, byteorder = 'little')
    SER_Write(hex_use)


# ---- LCD_Set_Color ----
def LCD_Set_Color(LCD_D0, LCD_D1):
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D0 // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D0 % 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D1 // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_D1 % 256).to_bytes(1, byteorder = 'little')
    SER_Write(hex_use)


# ---- LCD_Photo ----
def LCD_Photo(LCD_X, LCD_Y, LCD_X_Size, LCD_Y_Size, Page_Add):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Size(LCD_X_Size, LCD_Y_Size)
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_Add // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_Add % 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_ADD ----
def LCD_ADD(LCD_X, LCD_Y, LCD_X_Size, LCD_Y_Size):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Size(LCD_X_Size, LCD_Y_Size)
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(7).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_State ----
def LCD_State(LCD_S):
    global Device_State
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(10).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(LCD_S).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_DATA ----
def LCD_DATA(data_w, size):
    hex_use = b''
    for i in range(0, 64):
        hex_use = hex_use + int(4).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + int(i).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + data_w[i * 4 + 0].to_bytes(1, byteorder = 'little')
        hex_use = hex_use + data_w[i * 4 + 1].to_bytes(1, byteorder = 'little')
        hex_use = hex_use + data_w[i * 4 + 2].to_bytes(1, byteorder = 'little')
        hex_use = hex_use + data_w[i * 4 + 3].to_bytes(1, byteorder = 'little')
        hex_use = hex_use + int(2).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + int(8).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + int(size // 256).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + int(size % 256).to_bytes(1, byteorder = 'little')
        hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
        SER_Write(hex_use)
        return None


# ---- Write_LCD_Photo_fast ----
def Write_LCD_Photo_fast(x_star, y_star, x_size, y_size, Photo_name):
    filepath = Photo_name + '.bin'

    try:
        binfile = open(filepath, 'rb')
    except:
        print('找不到“' + filepath + '”文件,请检查其位置是否位于当前目录下')
        return 0

    Fsize = os.path.getsize(filepath)
    print('找到“' + filepath + '”文件,大小：' + str(Fsize) + ' B')
    u_time = time.time()
    LCD_ADD(x_star, y_star, x_size, y_size)
    for i in range(0, Fsize // 256):
        Fdata = binfile.read(256)
        LCD_DATA(Fdata, 256)
        if Fsize % 256 != 0:
            Fdata = binfile.read(Fsize % 256)
            for i in range(Fsize % 256, 256):
                Fdata = Fdata + int(255).to_bytes(1, byteorder = 'little')
                LCD_DATA(Fdata, Fsize % 256)
                u_time = time.time() - u_time
                print(filepath + ' 显示完成,耗时' + str(u_time) + '秒')
                return None


# ---- Write_LCD_Photo_fast1 ----
def Write_LCD_Photo_fast1(x_star, y_star, x_size, y_size, Photo_name):
    filepath = Photo_name + '.bin'

    try:
        binfile = open(filepath, 'rb')
    except:
        print('找不到“' + filepath + '”文件,请检查其位置是否位于当前目录下')
        return 0

    Fsize = os.path.getsize(filepath)
    print('找到“' + filepath + '”文件,大小：' + str(Fsize) + ' B')
    u_time = time.time()
    LCD_ADD(x_star, y_star, x_size, y_size)
    hex_use = bytearray()
    for j in range(0, Fsize // 256):
        data_w = binfile.read(256)
        for i in range(0, 64):
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i * 4 + 0])
            hex_use.append(data_w[i * 4 + 1])
            hex_use.append(data_w[i * 4 + 2])
            hex_use.append(data_w[i * 4 + 3])
            hex_use.append(2)
            hex_use.append(3)
            hex_use.append(8)
            hex_use.append(1)
            hex_use.append(0)
            hex_use.append(0)
            if Fsize % 256 != 0:
                data_w = binfile.read(Fsize % 256)
                for i in range(Fsize % 256, 256):
                    data_w = data_w + int(255).to_bytes(1, byteorder = 'little')
                    for i in range(0, 64):
                        hex_use.append(4)
                        hex_use.append(i)
                        hex_use.append(data_w[i * 4 + 0])
                        hex_use.append(data_w[i * 4 + 1])
                        hex_use.append(data_w[i * 4 + 2])
                        hex_use.append(data_w[i * 4 + 3])
                        hex_use.append(2)
                        hex_use.append(3)
                        hex_use.append(8)
                        hex_use.append(0)
                        hex_use.append(Fsize % 256)
                        hex_use.append(0)
                        hex_use.append(2)
                        hex_use.append(3)
                        hex_use.append(9)
                        hex_use.append(0)
                        hex_use.append(0)
                        hex_use.append(0)
                        SER_Write(hex_use)
                        u_time = time.time() - u_time
                        print(filepath + ' 显示完成,耗时' + str(u_time) + '秒')
                        return None


# ---- Write_LCD_Screen_fast ----
def Write_LCD_Screen_fast(x_star, y_star, x_size, y_size, Photo_data):
    LCD_ADD(x_star, y_star, x_size, y_size)
    Photo_data_use = Photo_data
    hex_use = bytearray()
    for j in range(0, x_size * y_size * 2 // 256):
        data_w = Photo_data_use[:256]
        Photo_data_use = Photo_data_use[256:]
        cmp_use = []
        for i in range(0, 64):
            cmp_use.append(data_w[i * 4 + 0] * 256 * 256 * 256 + data_w[i * 4 + 1] * 256 * 256 + data_w[i * 4 + 2] * 256 + data_w[i * 4 + 3])
            result = max(set(cmp_use), key = cmp_use.count)
            hex_use.append(2)
            hex_use.append(4)
            color_ram = result
            hex_use.append(color_ram // 16777216)
            color_ram = color_ram % 16777216
            hex_use.append(color_ram // 65536)
            color_ram = color_ram % 65536
            hex_use.append(color_ram // 256)
            hex_use.append(color_ram % 256)
            for i in range(0, 64):
                if data_w[i * 4 + 0] * 256 * 256 * 256 + data_w[i * 4 + 1] * 256 * 256 + data_w[i * 4 + 2] * 256 + data_w[i * 4 + 3] != result:
                    hex_use.append(4)
                    hex_use.append(i)
                    hex_use.append(data_w[i * 4 + 0])
                    hex_use.append(data_w[i * 4 + 1])
                    hex_use.append(data_w[i * 4 + 2])
                    hex_use.append(data_w[i * 4 + 3])
                hex_use.append(2)
                hex_use.append(3)
                hex_use.append(8)
                hex_use.append(1)
                hex_use.append(0)
                hex_use.append(0)
                if x_size * y_size * 2 % 256 != 0:
                    data_w = Photo_data_use
                    for i in range(x_size * y_size * 2 % 256, 256):
                        data_w.append(255)
                        for i in range(0, 64):
                            hex_use.append(4)
                            hex_use.append(i)
                            hex_use.append(data_w[i * 4 + 0])
                            hex_use.append(data_w[i * 4 + 1])
                            hex_use.append(data_w[i * 4 + 2])
                            hex_use.append(data_w[i * 4 + 3])
                            hex_use.append(2)
                            hex_use.append(3)
                            hex_use.append(8)
                            hex_use.append(0)
                            hex_use.append(x_size * y_size * 2 % 256)
                            hex_use.append(0)
                            SER_Write(hex_use)
                            return None


# ---- Write_LCD_Screen_fast1 ----
def Write_LCD_Screen_fast1(x_star, y_star, x_size, y_size, Photo_data):
    LCD_ADD(x_star, y_star, x_size, y_size)
    Photo_data_use = Photo_data
    hex_use = bytearray()
    for j in range(0, x_size * y_size * 2 // 256):
        data_w = Photo_data_use[:256]
        Photo_data_use = Photo_data_use[256:]
        for i in range(0, 64):
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i * 4 + 0])
            hex_use.append(data_w[i * 4 + 1])
            hex_use.append(data_w[i * 4 + 2])
            hex_use.append(data_w[i * 4 + 3])
            hex_use.append(2)
            hex_use.append(3)
            hex_use.append(8)
            hex_use.append(1)
            hex_use.append(0)
            hex_use.append(0)
            if x_size * y_size * 2 % 256 != 0:
                data_w = Photo_data_use
                for i in range(x_size * y_size * 2 % 256, 256):
                    data_w.append(255)
                    for i in range(0, 64):
                        hex_use.append(4)
                        hex_use.append(i)
                        hex_use.append(data_w[i * 4 + 0])
                        hex_use.append(data_w[i * 4 + 1])
                        hex_use.append(data_w[i * 4 + 2])
                        hex_use.append(data_w[i * 4 + 3])
                        hex_use.append(2)
                        hex_use.append(3)
                        hex_use.append(8)
                        hex_use.append(0)
                        hex_use.append(x_size * y_size * 2 % 256)
                        hex_use.append(0)
                        hex_use.append(2)
                        hex_use.append(3)
                        hex_use.append(9)
                        hex_use.append(0)
                        hex_use.append(0)
                        hex_use.append(0)
                        SER_Write(hex_use)
                        return None


# ---- LCD_Photo_wb ----
def LCD_Photo_wb(LCD_X, LCD_Y, LCD_X_Size, LCD_Y_Size, Page_Add, LCD_FC, LCD_BC):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Size(LCD_X_Size, LCD_Y_Size)
    LCD_Set_Color(LCD_FC, LCD_BC)
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(1).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_Add // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_Add % 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_ASCII_32X64 ----
def LCD_ASCII_32X64(LCD_X, LCD_Y, Txt, LCD_FC, LCD_BC, Num_Page):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Color(LCD_FC, LCD_BC)
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(ord(Txt)).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Num_Page // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Num_Page % 256).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_GB2312_16X16 ----
def LCD_GB2312_16X16(LCD_X, LCD_Y, Txt, LCD_FC, LCD_BC):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Color(LCD_FC, LCD_BC)
    Txt_Data = Txt.encode('gb2312')
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Txt_Data[0]).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Txt_Data[1]).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_Photo_wb_MIX ----
def LCD_Photo_wb_MIX(LCD_X, LCD_Y, LCD_X_Size, LCD_Y_Size, Page_Add, LCD_FC, BG_Page):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Size(LCD_X_Size, LCD_Y_Size)
    LCD_Set_Color(LCD_FC, BG_Page)
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(4).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_Add // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Page_Add % 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_ASCII_32X64_MIX ----
def LCD_ASCII_32X64_MIX(LCD_X, LCD_Y, Txt, LCD_FC, BG_Page, Num_Page):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Color(LCD_FC, BG_Page)
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(5).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(ord(Txt)).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Num_Page // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Num_Page % 256).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_GB2312_16X16_MIX ----
def LCD_GB2312_16X16_MIX(LCD_X, LCD_Y, Txt, LCD_FC, BG_Page):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Color(LCD_FC, BG_Page)
    Txt_Data = Txt.encode('gb2312')
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(6).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Txt_Data[0]).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(Txt_Data[1]).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- LCD_Color_set ----
def LCD_Color_set(LCD_X, LCD_Y, LCD_X_Size, LCD_Y_Size, F_Color):
    global Device_State
    LCD_Set_XY(LCD_X, LCD_Y)
    LCD_Set_Size(LCD_X_Size, LCD_Y_Size)
    hex_use = int(2).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(3).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(11).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(F_Color // 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(F_Color % 256).to_bytes(1, byteorder = 'little')
    hex_use = hex_use + int(0).to_bytes(1, byteorder = 'little')
    return _lcd_ack_check(hex_use)


# ---- TIM1 ----
def TIM1():
    global time_out
    # 修复：程序退出时停止递归，避免非 daemon 定时器链阻塞进程退出
    if not _APP_RUNNING[0]:
        return
    time_out = 1
    timer1 = threading.Timer(0.2, TIM1)
    timer1.daemon = True     # 保险：即使来不及停止，也不阻塞解释器退出
    timer1.start()


# ---- show_gif ----
def show_gif():
    global State_change, gif_num
    if State_change == 1:
        State_change = 0
        gif_num = 0
    if State_change == 0:
        LCD_Photo(0, 0, 160, 80, gif_num * 100)
        gif_num = gif_num + 1
        if gif_num > 35:
            gif_num = 0
    time.sleep(0.05)


# ---- V1.61: 实时网速采样 ----
def get_net_speed_mbps():
    """返回当前实时网速(Mbps, 收发合计)。用 net_io_counters 累计字节差分。

    首次调用只建立基准返回 0；之后按两次采样的字节差 / 时间差计算。
    异常(取不到网卡计数)时返回上次值或 0，绝不让主线程崩溃。
    """
    global _net_sample
    try:
        cnt = psutil.net_io_counters()
        total = cnt.bytes_sent + cnt.bytes_recv
        now = time.time()
        prev_t, prev_b = _net_sample[0], _net_sample[1]
        _net_sample[0], _net_sample[1] = now, total
        if prev_t is None:
            return 0.0
        dt = now - prev_t
        if dt <= 0:
            return 0.0
        delta = total - prev_b
        if delta < 0:      # 网卡计数回绕/重置，跳过本次
            return 0.0
        return delta * 8.0 / dt / 1000000.0   # bytes -> bits -> Mbps
    except Exception:
        return 0.0


# ---- V1.61: 磁盘读写速率采样（改用字节差分，Windows/Linux 都可靠）----
def get_disk_busy_percent():
    """返回磁盘读写活动指数 0~99，基于 read_bytes+write_bytes 差分速率(MB/s)。

    【为什么改】原实现用 busy_time / (read_time+write_time) 差分：Windows 上
    psutil.disk_io_counters() 没有 busy_time 字段，read_time/write_time 又是
    累计毫秒级、增长极慢，差分常为 0 → 屏幕恒显 0。改用 read_bytes+write_bytes
    差分是真实现代系统上最可靠的磁盘活动量，任何读写都会立刻体现。

    速率(MB/s) ×3 放大，让轻量读写也能到个位数可见；封顶 99。
    首次调用只建立基准返回 0；异常返回 0，绝不让主线程崩溃。
    """
    global _disk_sample
    try:
        d = psutil.disk_io_counters()
        if d is None:
            return 0.0
        now = time.time()
        total = int(d.read_bytes) + int(d.write_bytes)
        pt, ptotal = _disk_sample[0], _disk_sample[2]
        # 沿用状态数组：[时间戳, 保留, 上次总字节, 保留]
        _disk_sample[0], _disk_sample[2] = now, total
        if pt is None:
            return 0.0
        dt = now - pt
        if dt <= 0:
            return 0.0
        delta = total - ptotal
        if delta < 0:                         # 计数回绕/重置
            return 0.0
        mbps = delta / dt / 1000000.0         # 字节/秒 -> MB/s
        return max(0.0, min(99.0, mbps * 3.0))  # ×3 放大可见度
    except Exception:
        return 0.0


# ---- V1.61: 可视化封装：EMA 平滑 + 峰值保持衰减 ----
def _vis_hold(vis, instant, decay=0.72):
    """把瞬时指标(0~99)变成可视数值。

    - 上升：立即跟随瞬时值（peak = max(瞬时, 峰值*decay)），有活动立刻跳起；
    - 下降：峰值按 decay 每帧衰减，约 4~5 帧(≈3 秒)回落到 0，不会瞬间消失；
    - EMA：平滑瞬时抖动，显示更稳。
    vis = [EMA值, 保持峰值]，原地更新，返回 0~99 整数。
    """
    ema = vis[0] * 0.4 + instant * 0.6
    peak = instant if instant > vis[1] * decay else vis[1] * decay
    vis[0], vis[1] = ema, peak
    val = int(max(ema, peak) + 0.5)
    return max(0, min(99, val))


# ---- V1.61: Wifi 带宽占用率采样 ----
def _find_wifi_nic():
    """返回 (网卡名, 链路速率Mbps)。优先名字含 Wi-Fi/WLAN/无线 且 UP 的网卡；
    找不到时退回速率最大的 UP 网卡（台式机仅以太网也有读数），再不行返回 (None,0)。"""
    try:
        stats = psutil.net_if_stats()
        keys = ('wi-fi', 'wifi', 'wlan', 'wireless', '无线', '802.11')
        wifi = []
        any_up = []
        for name, s in stats.items():
            if not s.isup or s.speed <= 0:
                continue
            any_up.append((name, s.speed))
            low = name.lower()
            if any(k in low for k in keys):
                wifi.append((name, s.speed))
        if wifi:
            return max(wifi, key=lambda x: x[1])
        if any_up:
            return max(any_up, key=lambda x: x[1])
    except Exception:
        pass
    return (None, 0)


def get_wifi_util_percent():
    """返回 Wifi 带宽占用率 0~99（百分比）= 该网卡实时吞吐 / 链路速率 * 100。

    net_io_counters(pernic=True) 取该网卡收发字节差分，net_if_stats().speed 取链路速率。
    首次调用/切换网卡只建立基准返回 0；异常返回 0，绝不让主线程崩溃。
    """
    global _wifi_sample
    try:
        name, link_mbps = _find_wifi_nic()
        if not name or link_mbps <= 0:
            return 0.0
        c = psutil.net_io_counters(pernic=True).get(name)
        if c is None:
            return 0.0
        total = int(c.bytes_sent) + int(c.bytes_recv)
        now = time.time()
        pt, pb, pname = _wifi_sample[0], _wifi_sample[1], _wifi_sample[2]
        _wifi_sample[0], _wifi_sample[1], _wifi_sample[2] = now, total, name
        if pt is None or pname != name:      # 首次 / 网卡切换 → 重建基准
            return 0.0
        dt = now - pt
        if dt <= 0:
            return 0.0
        delta = total - pb
        if delta < 0:                        # 计数回绕/重置
            return 0.0
        mbps = delta * 8.0 / dt / 1000000.0
        pct = mbps / float(link_mbps) * 100.0
        return max(0.0, min(99.0, pct))
    except Exception:
        return 0.0


# ---- show_PC_state ----
def show_PC_state(FC, BC):
    global State_change
    photo_add = 4038
    num_add = 4026
    if State_change == 1:
        State_change = 0
        LCD_Photo_wb(0, 0, 160, 80, photo_add, FC, BC)
    if State_change == 0:
        CPU = int(psutil.cpu_percent(interval = 0.5))
        mem = psutil.virtual_memory()
        RAM = int(mem.percent)
        # V1.61: 右下 -> 实时网速(收发合计 Mbps, 不÷10, 1Mbps 即显示1)；
        #        左下 -> 磁盘读写活动指数(MB/s×3)。两者都过 _vis_hold 做
        #        EMA 平滑 + 峰值保持：有活动立即跳起，停止后≈3秒回落到0。
        # 上面 cpu_percent(interval=0.5) 已阻塞约 0.5s，正好作为采样间隔。
        WIFI = _vis_hold(_net_vis, get_net_speed_mbps())      # 右下(104,47): 网速 Mbps
        DISK = _vis_hold(_disk_vis, get_disk_busy_percent())  # 左下(24,47): 磁盘活动
        if CPU >= 100:
            LCD_Photo_wb(24, 0, 8, 33, 10 + num_add, FC, BC)
            CPU = CPU % 100
        else:
            LCD_Photo_wb(24, 0, 8, 33, 11 + num_add, FC, BC)
        LCD_Photo_wb(32, 0, 24, 33, CPU // 10 + num_add, FC, BC)
        LCD_Photo_wb(56, 0, 24, 33, CPU % 10 + num_add, FC, BC)
        if RAM >= 100:
            LCD_Photo_wb(104, 0, 8, 33, 10 + num_add, FC, BC)
            RAM = RAM % 100
        else:
            LCD_Photo_wb(104, 0, 8, 33, 11 + num_add, FC, BC)
        LCD_Photo_wb(112, 0, 24, 33, RAM // 10 + num_add, FC, BC)
        LCD_Photo_wb(136, 0, 24, 33, RAM % 10 + num_add, FC, BC)
        # V1.61: 右下 -> 实时网速(收发合计)÷10
        if WIFI >= 100:
            LCD_Photo_wb(104, 47, 8, 33, 10 + num_add, FC, BC)
            WIFI = WIFI % 100
        else:
            LCD_Photo_wb(104, 47, 8, 33, 11 + num_add, FC, BC)
        LCD_Photo_wb(112, 47, 24, 33, WIFI // 10 + num_add, FC, BC)
        LCD_Photo_wb(136, 47, 24, 33, WIFI % 10 + num_add, FC, BC)
        # V1.61: 左下 -> 磁盘读写活动率
        if DISK >= 100:
            LCD_Photo_wb(24, 47, 8, 33, 10 + num_add, FC, BC)
            DISK = DISK % 100
        else:
            LCD_Photo_wb(24, 47, 8, 33, 11 + num_add, FC, BC)
        LCD_Photo_wb(32, 47, 24, 33, DISK // 10 + num_add, FC, BC)
        LCD_Photo_wb(56, 47, 24, 33, DISK % 10 + num_add, FC, BC)
        return None


# ---- show_Photo1 ----
def show_Photo1():
    global State_change
    FC = BLUE
    BC = BLACK
    if State_change == 1:
        State_change = 0
        LCD_Photo(0, 0, 160, 80, 3926)
    if State_change == 0:
        time.sleep(0.2)
        return None


# ---- show_PC_time ----
# V1.61: 7 段数码管（纯色块绘制，零字库依赖），用于角落小秒
# 数字 5×9 像素；段 a~g 的 (dx,dy,w,h)：
_SEG_COORD = {
    'a': (1, 0, 3, 1), 'b': (4, 1, 1, 3), 'c': (4, 5, 1, 3),
    'd': (1, 8, 3, 1), 'e': (0, 5, 1, 3), 'f': (0, 1, 1, 3),
    'g': (1, 4, 3, 1),
}
_SEG_MAP = {
    0: 'abcdef', 1: 'bc', 2: 'abged', 3: 'abgcd', 4: 'fgbc',
    5: 'afgcd', 6: 'afgecd', 7: 'abc', 8: 'abcdefg', 9: 'abfgcd',
}


def _draw_7seg(x, y, digit, color, bg):
    """用 LCD_Color_set 画一个 5×9 的 7 段数字。先画背景块覆盖旧值，再点亮段。"""
    LCD_Color_set(x, y, 5, 9, bg)
    for seg in _SEG_MAP.get(digit, ''):
        dx, dy, w, h = _SEG_COORD[seg]
        LCD_Color_set(x + dx, y + dy, w, h, color)


def _draw_clock_hms(h, m, s, FC, bg_page, num_add, pure_black=False):
    """V1.61：显示秒时同屏两种字号——时/分大字 24×40，秒 16×27（宽高均为 2/3）。

    依据 MSU2 开发指南第 22 章：LCD_Photo_wb_MIX 传入的宽高必须与所存
    单色字模的实际尺寸一致，否则设备按错误宽度解读位图 → 字形错位变形。

    三段字模（由 gen_ascii_font_bin 生成，尺寸与这里严格对应，均 1:1 显示）：
      段B 页 3651+128+digit : 24×40 → 时/分（大字）
      段C 页 3651+138+digit : 16×27 → 秒（宽高均为时分的 2/3）
    时/分上移一行；秒在下一行、右缘对齐分钟右缘。MIX 自动恢复背景，无残留。
    """
    _DW, _DH = 24, 40          # 时/分：字模与显示同为 24×40（1:1，大字）
    _SW, _SH = 16, 27          # 秒：字模与显示同为 16×27（宽高均为时分 2/3）
    _CW = 6                    # 冒号宽（纯色块）
    _GAP = 2                   # 字符间距
    _y = 4                     # 时/分上移（顶部留白）

    def _digit_big(_x, _y, _d):
        # 段B：24×40 字模 1:1 显示，宽高与字模一致 → 不变形
        # V1.83: 纯黑背景模式逐笔自带黑底，不读烧入的背景图片页
        if pure_black:
            LCD_Photo_wb(_x, _y, _DW, _DH, num_add + 128 + _d, FC, BLACK)
        else:
            LCD_Photo_wb_MIX(_x, _y, _DW, _DH, num_add + 128 + _d, FC, bg_page)

    def _digit_sec(_x, _y, _d):
        # 段C：16×27 字模 1:1 显示，数字 0~9 顺序存放
        if pure_black:
            LCD_Photo_wb(_x, _y, _SW, _SH, num_add + 138 + _d, FC, BLACK)
        else:
            LCD_Photo_wb_MIX(_x, _y, _SW, _SH, num_add + 138 + _d, FC, bg_page)

    def _colon(_x, _y, _h):
        # 上下两个方点，落在数字高度的上 1/3 与下 1/3
        LCD_Color_set(_x, _y + _h // 3, _CW, _CW, FC)
        LCD_Color_set(_x, _y + _h * 2 // 3 - _CW, _CW, _CW, FC)

    # --- 时:分 一行，居中 ---
    _row_w = 4 * _DW + _CW + 5 * _GAP
    x = (160 - _row_w) // 2
    _digit_big(x, _y, h // 10); x += _DW + _GAP
    _digit_big(x, _y, h % 10);  x += _DW + _GAP
    _colon(x, _y, _DH);         x += _CW + _GAP
    _digit_big(x, _y, m // 10); x += _DW + _GAP
    _digit_big(x, _y, m % 10)
    _min_right = x + _DW             # 分钟最右数字右缘

    # --- 秒：下一行，右缘对齐分钟右缘，宽高均为时分 2/3 ---
    _ys = _y + _DH + 2
    _sw_row = 2 * _SW + _GAP
    sx = _min_right - _sw_row
    _digit_sec(sx, _ys, s // 10)
    _digit_sec(sx + _SW + _GAP, _ys, s % 10)


def show_PC_time():
    global State_change, SHOW_SECONDS, CLOCK_PURE_BLACK
    # 时钟颜色跟随颜色选择器；color_use 为 0(未初始化)时回退蓝色
    FC = color_use if color_use else BLUE
    photo_add = 3826
    num_add = 3651
    if State_change == 1:
        State_change = 0
        # V1.83 纯黑背景：勾选后整屏铺黑(不读 Flash 3826 烧入图片)；
        #   取消后恢复原行为——显示当前烧入的时钟背景图。
        if CLOCK_PURE_BLACK:
            LCD_Color_set(0, 0, 160, 80, BLACK)
        else:
            LCD_Photo(0, 0, 160, 80, photo_add)
    if State_change == 0:
        now = datetime.now()
        time_h = int(now.hour)
        time_m = int(now.minute)
        time_S = int(now.second)
        if SHOW_SECONDS:
            # V1.61: 同屏两种字号，时/分大字 24×40 + 秒 16×27
            # V1.83: 透传纯黑背景开关，数字逐笔自带黑底
            _draw_clock_hms(time_h, time_m, time_S, FC, photo_add, num_add,
                            pure_black=CLOCK_PURE_BLACK)
        else:
            # 不显示秒：32×64 原生大字（段A），整体居中。
            # 修复":"遮盖：原布局 x=8,40,64,88,120 中":"与相邻数字间距仅
            # 24px < 字宽 32px，":"字符会覆盖时/分数字右缘。改为冒号用色块、
            # 4 个数字间距严格 32px(=字宽)不重叠：4*32+冒号16=144, 居中 x0=8。
            _DX, _COLON_W = 32, 16
            _x0 = (160 - (4 * _DX + _COLON_W)) // 2   # = 8
            # V1.83: 封装 32×64 数字绘制——纯黑模式用带黑底的 LCD_ASCII_32X64
            #   (BC=BLACK)，否则用恢复烧入背景图的 MIX 版本。
            def _big32(_x, _d):
                _ch = chr(_d + 48)
                if CLOCK_PURE_BLACK:
                    LCD_ASCII_32X64(_x, 8, _ch, FC, BLACK, num_add)
                else:
                    LCD_ASCII_32X64_MIX(_x, 8, _ch, FC, photo_add, num_add)
            _big32(_x0, time_h // 10)
            _big32(_x0 + _DX, time_h % 10)
            # 冒号：上下两个色块，落在数字高度上 1/3 与下 1/3（不占 32px 字宽）
            _cxs = _x0 + 2 * _DX + (_COLON_W - 6) // 2
            LCD_Color_set(_cxs, 8 + 64 // 3, 6, 6, FC)
            LCD_Color_set(_cxs, 8 + 64 * 2 // 3 - 6, 6, 6, FC)
            _big32(_x0 + 2 * _DX + _COLON_W, time_m // 10)
            _big32(_x0 + 3 * _DX + _COLON_W, time_m % 10)
        time.sleep(0.2)
        return None


# ---- V1.61: 电子计时显示（黑底 + 秒级 + 3色可调）----
def _draw_timer_hms(h, m, s, FC, num_add):
    """画计时值 HH:MM:SS：时/分 24×40 大字 + 秒 16×27 小字，纯黑底。

    与电子时钟 _draw_clock_hms 同款布局，但用 LCD_Photo_wb（单色字模带
    前景 FC/背景 BLACK）逐笔自带黑底，不依赖 Flash 背景页，确保纯黑底色；
    冒号是色块，位于数字槽位间，间隙保持黑。
    """
    _DW, _DH = 24, 40          # 时/分大字（段B 24×40，1:1）
    _SW, _SH = 16, 27          # 秒小字（段C 16×27，1:1）
    _CW = 6                    # 冒号宽（色块）
    _GAP = 2
    _y = 4

    def _big(_x, _d):
        LCD_Photo_wb(_x, _y, _DW, _DH, num_add + 128 + _d, FC, BLACK)

    def _sec(_x, _y0, _d):
        LCD_Photo_wb(_x, _y0, _SW, _SH, num_add + 138 + _d, FC, BLACK)

    def _colon(_x, _y0):
        LCD_Color_set(_x, _y0 + _DH // 3, _CW, _CW, FC)
        LCD_Color_set(_x, _y0 + _DH * 2 // 3 - _CW, _CW, _CW, FC)

    _row_w = 4 * _DW + _CW + 5 * _GAP
    x = (160 - _row_w) // 2
    _big(x, h // 10); x += _DW + _GAP
    _big(x, h % 10);  x += _DW + _GAP
    _colon(x, _y);    x += _CW + _GAP
    _big(x, m // 10); x += _DW + _GAP
    _big(x, m % 10)
    _min_right = x + _DW
    _ys = _y + _DH + 2
    _sw_row = 2 * _SW + _GAP
    sx = _min_right - _sw_row
    _sec(sx, _ys, s // 10)
    _sec(sx + _SW + _GAP, _ys, s % 10)


def show_PC_timer():
    """V1.61 电子计时状态显示：黑底 + 秒级时钟，颜色跟随颜色选择器。"""
    global State_change
    FC = color_use if color_use else WHITE   # 未初始化回退白色（黑底上最清晰）
    num_add = 3651
    if State_change == 1:
        State_change = 0
        LCD_Color_set(0, 0, 160, 80, BLACK)  # 整屏铺黑底
    sec = timer_now_sec()
    h, m, s = timer_sec_to_hms(sec)
    _draw_timer_hms(h, m, s, FC, num_add)
    time.sleep(0.2)
    return None


# ---- Screen_Date_Process ----  (按原始字节码逐条重建; 已通过等价性验证 T3/T3b)
def Screen_Date_Process(Photo_data):
    Photo_data_use = Photo_data
    hex_use = bytearray()
    for j in range(0, size_USE_X1 * size_USE_Y1 // 128):
        data_w = Photo_data_use[:128]
        Photo_data_use = Photo_data_use[128:]
        cmp_use = []
        for i in range(0, 64):
            cmp_use.append(data_w[i * 2 + 0] * 65536 + data_w[i * 2 + 1])
        result = max(set(cmp_use), key=cmp_use.count)   # 块内众数 = 背景色(32位)
        hex_use.append(2)
        hex_use.append(4)
        color_ram = result
        hex_use.append(color_ram >> 24)
        color_ram %= 16777216
        hex_use.append(color_ram >> 16)
        color_ram %= 65536
        hex_use.append(color_ram >> 8)
        hex_use.append(color_ram % 256)
        for i in range(0, 64):
            if data_w[i * 2 + 0] * 65536 + data_w[i * 2 + 1] != result:
                hex_use.append(4)
                hex_use.append(i)
                hex_use.append(data_w[i * 2 + 0] >> 8)
                hex_use.append(data_w[i * 2 + 0] % 256)
                hex_use.append(data_w[i * 2 + 1] >> 8)
                hex_use.append(data_w[i * 2 + 1] % 256)
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(1)
        hex_use.append(0)
        hex_use.append(0)
    if size_USE_X1 * size_USE_Y1 * 2 % 256 != 0:
        data_w = Photo_data_use[:]
        for i in range(size_USE_X1 * size_USE_Y1 * 2 % 256, 256):
            data_w.append(65535)
        for i in range(0, 64):
            hex_use.append(4)
            hex_use.append(i)
            hex_use.append(data_w[i * 2 + 0] >> 8)
            hex_use.append(data_w[i * 2 + 0] % 256)
            hex_use.append(data_w[i * 2 + 1] >> 8)
            hex_use.append(data_w[i * 2 + 1] % 256)
        hex_use.append(2)
        hex_use.append(3)
        hex_use.append(8)
        hex_use.append(0)
        hex_use.append(size_USE_X1 * size_USE_Y1 * 2 % 256)
        hex_use.append(0)
    return hex_use

# ---- Screen_Date_get ----  (按字节码 offset 300/1494 校正: while True 外层, 压缩在双循环外)
def Screen_Date_get():
    global G_screnn0, G_screnn0_OK, G_screnn1, G_screnn1_OK, size_USE_X1, size_USE_Y1
    print('截图线程创建成功')
    size_PC = pyautogui.size()
    size_mode = 0
    if size_mode == 0:
        if size_PC.width >= size_PC.height * 2:
            size_USE_X1 = 160
            size_USE_Y1 = 160 * size_PC.height // size_PC.width
        else:
            size_USE_X1 = 160
            size_USE_Y1 = 80
    elif size_mode == 1:
        if size_PC.height * 2 >= size_PC.width:
            size_USE_X1 = 80 * size_PC.width // size_PC.height
            size_USE_Y1 = 80
        else:
            size_USE_X1 = 160
            size_USE_Y1 = 80
    elif size_mode == 2:
        size_USE_X1 = 160
        size_USE_Y1 = 80
    while True:
        if G_screnn0_OK == 0 or G_screnn1_OK == 0:
            u_time1 = time.time()
            hex_16RGB = []
            im = pyautogui.screenshot()
            if size_mode == 0:
                if size_PC.width >= size_PC.height * 2:
                    im1 = im.resize((size_USE_X1, size_USE_Y1))
                else:
                    im1 = im.resize((160, 160 * size_PC.height // size_PC.width))
                    im1 = im1.crop((0, (160 * size_PC.height // size_PC.width - 80) // 2, 160, (160 * size_PC.height // size_PC.width - 80) // 2 + 80))
            elif size_mode == 1:
                if size_PC.height * 2 >= size_PC.width:
                    im1 = im.resize((size_USE_X1, size_USE_Y1))
                else:
                    im1 = im.resize((80 * size_PC.width // size_PC.height, 80))
                    im1 = im1.crop(((80 * size_PC.width // size_PC.height - 160) // 2, 0, (80 * size_PC.width // size_PC.height - 160) // 2 + 160, 80))
            elif size_mode == 2:
                im1 = im.resize((size_USE_X1, size_USE_Y1))
            im2 = im1.load()
            for y in range(0, size_USE_Y1):
                for x in range(0, size_USE_X1):
                    hex_16RGB.append((im2[(x, y)][0] >> 3) << 11 | (im2[(x, y)][1] >> 2) << 5 | im2[(x, y)][2] >> 3)
            # 双循环结束后, 只调用一次差量压缩 (字节码 offset 1494)
            if G_screnn0_OK == 0:
                G_screnn0 = Screen_Date_Process(hex_16RGB)
                G_screnn0_OK = 1
            elif G_screnn1_OK == 0:
                G_screnn1 = Screen_Date_Process(hex_16RGB)
                G_screnn1_OK = 1
            u_time1 = time.time() - u_time1
            print('截屏耗时' + str(u_time1))
        time.sleep(0.001)

# ---- show_PC_Screen ----
def show_PC_Screen():
    global Device_State, G_screnn0_OK, G_screnn1_OK, Screen_Error, State_change
    if State_change == 1:
        State_change = 0
        Screen_Error = 0
        LCD_ADD((160 - size_USE_X1) // 2, (80 - size_USE_Y1) // 2, size_USE_X1, size_USE_Y1)
    if State_change == 0:
        if G_screnn0_OK == 1 or G_screnn1_OK == 1:
            u_time = time.time()
            if G_screnn0_OK == 1:
                SER_Write(G_screnn0)
                G_screnn0_OK = 0
            elif G_screnn1_OK == 1:
                SER_Write(G_screnn1)
                G_screnn1_OK = 0
            u_time = time.time() - u_time
            Screen_Error = 0
        else:
            # V1.80 根治「切换视频源后设备丢失」：
            # 抓屏线程没产出帧（目标窗体关闭/超界无帧/WGC 停帧）是【投屏源问题】，
            # 与 USB 串口设备是否在线完全无关。旧版累加 Screen_Error>1000 就执行
            #   Device_State=0 → _CAPTURE_STOP.set() → Thread1.start() 三连：
            #   ① 把 LCD 设备误判为断联 → 主循环进 Get_MSN_Device 重枚举 → COM5 反复丢失；
            #   ② 抓屏线程早在 Get_MSN_Device 里启动过，这里再 start() 必然 RuntimeError
            #      → 日志「警告,无法创建截图线程」；
            #   ③ 重枚举打断设备握手窗口 → 签名残留 \x00MSN01 → 「无法连接」。
            # 新规则：无帧只记数 + 低频提示；设备链路健康完全交给串口自身的
            #   _ser_fail/_ser_try_reconnect 负责，投屏源与设备链路彻底解耦。
            Screen_Error = Screen_Error + 1
            if Screen_Error == 1000 or Screen_Error % 2000 == 0:
                print('[投屏提示] 抓屏线程暂未产出帧(投屏源问题,不影响设备链路) 计数=%d'
                      % Screen_Error)
            return None


# ---- UI_Page ----
def UI_Page():
    """设计图版界面：顶部紧凑信息区 + 中部大日志区 + 底部烧写区。

    顶部两行：设备状态/显示状态下拉/确认；设备当前状态【】/切换显示方向；
             RGB 三滑杆横排 + 颜色预览；设置/投屏来源/刷新。
    交互逻辑保持不变：状态下拉直选 + 确认切换 + 当前状态【】标识 +
            设置显隐烧写区；颜色滑杆仅『PC状态自选色』可用；
            投屏来源(显示器或应用窗体)仅『PC投屏』可用。
    """
    global s1, s2, s3, Label1, Label2, Label3, Label4, Label5, Label6, Label7, Label8, Text1
    global UI_STATE_COMBO, UI_STATE_LABEL, UI_CONFIRM_BTN, UI_SETTINGS_BTN
    global UI_BURN_WIDGETS, UI_BURN_VISIBLE, _SOURCE_COMBO, _SOURCE_BTN
    global UI_ROOT, _UI_RUNNING, Show_W, Show_H, TIMER_WIDGETS
    root = tk.Tk()
    # V1.77: 标题显示当前重构批次数，标记重构进度（r12=V1.72 … r24=V1.84）
    root.title('USB屏幕助手 V1.61 (重构%d次)  ·  60fps  ·  状态可选' % REBUILD_COUNT)
    size_show = pyautogui.size()
    Show_X = int(size_show.width / 2) - int(Show_W / 2)
    Show_Y = int(size_show.height / 2) - int(Show_H / 2)
    root.geometry(str(Show_W) + 'x' + str(Show_H) + '+' + str(Show_X) + '+' + str(Show_Y))
    root.resizable(False, False)
    root.configure(bg='#F4F5F7')

    # UI 线程基础设施：暴露根窗口 + 存活标志 + 关闭协议
    UI_ROOT = root

    def _on_window_close():
        # V1.61: 二次确认后才真正退出；点「否」直接返回，窗口保持打开
        request_app_exit('关闭窗口')
    root.protocol('WM_DELETE_WINDOW', _on_window_close)
    tray_start()    # V1.61: 启动系统托盘（隐藏界面后可恢复/退出）

    FONT = ('Microsoft YaHei', 9)
    FONT_B = ('Microsoft YaHei', 10, 'bold')
    SEL_BTN = dict(height=1, width=14, font=FONT, relief='groove',
                   bg='#FFFFFF', activebackground='#E6EEF9')
    ACT_BTN = dict(height=1, width=12, font=FONT, relief='groove',
                   bg='#FFFFFF', activebackground='#E6EEF9')
    LBL = dict(font=FONT, bg='#F4F5F7', anchor='w')

    # ===== 布局：基于 Show_W/Show_H 动态计算，控件横向/纵向撑满窗口 =====
    M = 16                              # 外边距
    CW = Show_W - 2 * M                 # 内容宽度 = 768
    RIGHT_BTN_X = Show_W - M - 110      # 右列按钮统一右对齐

    # ---------- 第 1 行：设备状态 / 显示状态下拉 / 确认 ----------
    # 标签固定宽度 + 下拉框右移，避免 Windows 微软雅黑较宽时文字被遮盖
    Label1 = tk.Label(root, text='设备未连接', bg='Red', fg='white',
                      font=('Microsoft YaHei', 9, 'bold'), width=12)
    Label1.place(x=M, y=10, width=120, height=28, anchor='w')
    tk.Label(root, text='显示状态', **LBL).place(x=M + 130, y=17, width=110, anchor='w')
    UI_STATE_COMBO = ttk.Combobox(root, values=STATE_NAMES, state='readonly',
                                  width=18, font=FONT)
    UI_STATE_COMBO.place(x=M + 290, y=10, width=220, height=28, anchor='w')
    UI_STATE_COMBO.current(0)

    def _on_confirm():
        global State_machine, State_change
        sel = UI_STATE_COMBO.current()
        if sel < 0:
            sel = 0
        State_machine = sel
        State_change = 1
        print(f'确认切换显示状态 => 【{STATE_NAMES[sel]}】')

    UI_CONFIRM_BTN = tk.Button(root, text='确认', command=_on_confirm, **ACT_BTN)
    UI_CONFIRM_BTN.place(x=RIGHT_BTN_X, y=12, width=110, height=28, anchor='w')

    # ---------- 第 2 行：设备当前状态 / 隐藏界面 / 切换显示方向 ----------
    UI_STATE_LABEL = tk.Label(root, text='设备当前：【动图屏保】',
                              font=FONT_B, fg='#1B5E20', bg='#F4F5F7', anchor='w')
    UI_STATE_LABEL.place(x=M, y=52, anchor='w')
    # V1.61: 隐藏界面按钮（切换显示方向之前）——从任务栏隐藏，缩到托盘
    tk.Button(root, text='隐藏界面', command=hide_ui_to_tray,
              height=1, width=12, font=FONT, relief='groove',
              bg='#FFFFFF', activebackground='#E6EEF9').place(
                  x=Show_W - M - 268, y=52, width=120, height=28, anchor='w')
    tk.Button(root, text='切换显示方向', command=LCD_Change,
              height=1, width=15, font=FONT, relief='groove',
              bg='#FFFFFF', activebackground='#E6EEF9').place(
                  x=Show_W - M - 140, y=52, width=140, height=28, anchor='w')

    # ---------- 第 3 行：RGB 三滑杆横排 + 颜色预览 ----------
    _scale_y = 90
    _scale_len = 180
    s1 = Scale(root, from_=0, to=31, resolution=1, troughcolor='Red',
               orient=HORIZONTAL, length=_scale_len, bg='#F4F5F7')
    s1.place(x=M, y=_scale_y, anchor='w'); s1.set(31)
    s2 = Scale(root, from_=0, to=63, resolution=1, troughcolor='Green',
               orient=HORIZONTAL, length=_scale_len, bg='#F4F5F7')
    s2.place(x=M + 200, y=_scale_y, anchor='w'); s2.set(0)
    s3 = Scale(root, from_=0, to=31, resolution=1, troughcolor='Blue',
               orient=HORIZONTAL, length=_scale_len, bg='#F4F5F7')
    s3.place(x=M + 400, y=_scale_y, anchor='w'); s3.set(0)
    Label2 = tk.Label(root, text='', bg='Red', width=4, relief='ridge')
    Label2.place(x=M + 590, y=100, width=60, height=42, anchor='w')

    # ---------- V1.61 新增行：电子计时配置（时间选择器/开始/倒计时/暂停/重置）----------
    # 24 小时制 HH:MM:SS，三个 Spinbox 组合成时间选择器。默认 00:00:00。
    _timer_y = 138
    # V1.61: 标签宽度对齐「设置」按钮列（120），整行与设置行上下对照
    tk.Label(root, text='电子计时', **LBL).place(x=M, y=_timer_y + 5, width=120, anchor='w')

    # V1.61: 时间选择器放宽：宽度 38->46、字体 9 号（11 号时 00 显示不全，已调回 9）；
    # 三个 spinner + 两个冒号恰好填满 M+130~M+288（160px），不与「开始」按钮重叠。
    _SPIN_FONT = ('Microsoft YaHei', 9)
    _COLON_FONT = ('Microsoft YaHei', 9, 'bold')

    def _spin(parent, x, to):
        sp = tk.Spinbox(parent, from_=0, to=to, format='%02.0f', width=3,
                        font=_SPIN_FONT, justify='center', state='normal')
        sp.place(x=x, y=_timer_y, width=46, height=28, anchor='w')
        sp.delete(0, END); sp.insert(0, '00')
        return sp

    def _colon(x):
        tk.Label(root, text=':', font=_COLON_FONT, bg='#F4F5F7',
                 anchor='center').place(x=x, y=_timer_y + 3, width=8, height=22, anchor='w')

    # V1.61: 时间选择器整体对齐「投屏来源」列（M+130 起，占约 158px）
    _sp_h = _spin(root, M + 130, 23)    # 时 00~23
    _colon(M + 178)
    _sp_m = _spin(root, M + 186, 59)    # 分 00~59
    _colon(M + 234)
    _sp_s = _spin(root, M + 242, 59)    # 秒 00~59

    def _timer_read():
        try:
            h = int(_sp_h.get()) if _sp_h.get().strip() else 0
            m = int(_sp_m.get()) if _sp_m.get().strip() else 0
            s = int(_sp_s.get()) if _sp_s.get().strip() else 0
        except Exception:
            h = m = s = 0
        return timer_hms_to_sec(h, m, s)

    def _timer_show(sec):
        _h, _m, _s = timer_sec_to_hms(sec)
        for _sp, _v in ((_sp_h, _h), (_sp_m, _m), (_sp_s, _s)):
            try:
                _sp.delete(0, END); _sp.insert(0, '%02d' % _v)
            except Exception:
                pass

    _COUNT_VAR = tk.IntVar(value=0)

    def _on_timer_countdown():
        h, m, s = timer_set_countdown(_COUNT_VAR.get())
        _timer_show(timer_hms_to_sec(h, m, s))
        print('电子计时模式: %s，选择器=%02d:%02d:%02d' % (
            '倒计时' if _COUNT_VAR.get() else '正计时', h, m, s))

    def _on_timer_start():
        # 正计时：需求"点击开始从0开始自动计时" -> 强制归 0 起算并回填选择器
        # 倒计时：从选择器设定值（默认 00:25:00）倒数
        if _COUNT_VAR.get():
            h, m, s = timer_sec_to_hms(_timer_read())
        else:
            h, m, s = 0, 0, 0
            _timer_show(0)
        timer_start(h, m, s, bool(_COUNT_VAR.get()))
        try:
            for _tw in _timer_btns + [_count_cb]:
                _tw.config(state='normal')
        except Exception:
            pass
        print('电子计时开始: %02d:%02d:%02d (%s)' % (
            h, m, s, '倒计时' if _COUNT_VAR.get() else '正计时'))

    def _on_timer_pause():
        timer_pause()
        print('电子计时暂停: %02d:%02d:%02d' % timer_sec_to_hms(timer_now_sec()))

    def _on_timer_reset():
        timer_reset()
        _timer_show(timer_now_sec())
        print('电子计时重置: %02d:%02d:%02d' % timer_sec_to_hms(timer_now_sec()))

    _timer_btns = [
        tk.Button(root, text='开始', command=_on_timer_start, **ACT_BTN),
        tk.Button(root, text='暂停', command=_on_timer_pause, **ACT_BTN),
        tk.Button(root, text='重置', command=_on_timer_reset, **ACT_BTN),
    ]
    # V1.61a 列对齐（与设置行「起点 AND 宽度」完全重合，上下边界对齐）：
    #   标签↔设置(M,120)  时间选择器↔投屏来源标签区(M+130)  开始↔投屏下拉(M+290,150)
    #   倒计时↔抗遮挡(M+450,88)  暂停↔歌词黑底(M+542,100)  重置↔刷新(RIGHT_BTN_X,110)
    # 需求顺序仍为：时间选择器 → 开始 → 倒计时复选框 → 暂停 → 重置
    _timer_btns[0].place(x=M + 290, y=_timer_y, width=150, height=28, anchor='w')     # 开始 ↔ 投屏下拉
    _timer_btns[1].place(x=M + 542, y=_timer_y, width=100, height=28, anchor='w')     # 暂停 ↔ 歌词黑底
    _timer_btns[2].place(x=RIGHT_BTN_X, y=_timer_y, width=110, height=28, anchor='w') # 重置 ↔ 刷新
    _count_cb = tk.Checkbutton(root, text='倒计时', variable=_COUNT_VAR,
                               command=_on_timer_countdown, font=FONT, bg='#F4F5F7',
                               activebackground='#F4F5F7', anchor='w')
    _count_cb.place(x=M + 450, y=_timer_y, width=88, height=28, anchor='w')           # 倒计时 ↔ 抗遮挡

    # 计时控件（供 _sync_ui 按状态只读联动）
    TIMER_WIDGETS = [_sp_h, _sp_m, _sp_s] + _timer_btns + [_count_cb]

    # ---------- 第 4 行：设置 / 投屏来源 / 刷新（显示器 + 应用窗体） ----------
    UI_SETTINGS_BTN = tk.Button(root, text='设置 ▾', command=lambda: _toggle_burn(), **ACT_BTN)
    UI_SETTINGS_BTN.place(x=M, y=176, width=120, height=28, anchor='w')
    tk.Label(root, text='投屏来源', **LBL).place(x=M + 130, y=183, width=110, anchor='w')
    try:
        init_display_capture(CAPTURE_BACKEND)
        _sources = enumerate_capture_sources(display_capture._mss_mod)
        _labels = [lab for _, lab in _sources]
    except Exception as e:
        print(f'投屏来源枚举失败: {e}')
        _sources = [({'kind': 'monitor', 'index': 0, 'hwnd': 0, 'title': '全部屏幕'}, '全部屏幕'),
                    ({'kind': 'monitor', 'index': 1, 'hwnd': 0, 'title': '主屏'}, '主屏')]
        _labels = [lab for _, lab in _sources]

    _var = tk.StringVar()
    # V1.73: 改为可编辑(state='normal')——用户可在框内输入文本模糊过滤视频源，
    # 输入后候选列表实时收窄，点击候选项或回车即切换投屏源（见下方过滤链）。
    _SOURCE_COMBO = ttk.Combobox(root, textvariable=_var, values=_labels,
                                 state='normal', width=18, font=FONT)
    _SOURCE_COMBO.place(x=M + 290, y=176, width=150, height=28, anchor='w')

    # V1.61: 投屏来源下拉展开列表优化。
    #  1) 高度：popdown 列表默认只显示 10 行，窗体一多要反复滚动 → 设为 20 行。
    #  2) 宽度：窗口标题很长时下拉项文字被截断。ttk 的 PlacePopdown 用
    #     `wm geometry $popdown ${w}x${H}` 强制 popdown 宽度 = combobox 的实际
    #     像素宽度；而 postcommand 在 PlacePopdown 之前执行，所以这里在
    #     postcommand 里把 combobox 的 place 宽度临时放大到 3 倍(150→450px)，
    #     让 PlacePopdown 据此创建宽 popdown，再用 after 异步把 combobox 恢复
    #     到 150px（popdown 是独立 Toplevel，geometry 已定不受恢复影响）。
    #     这样收起时界面布局不变，展开时却能显示完整视频源名称。
    _SOURCE_POPDOWN_ROWS = 20
    _SOURCE_COMBO_W = 150              # 收起时的显示宽度（布局用）
    _SOURCE_POPDOWN_W = _SOURCE_COMBO_W * 3   # 展开时的列表宽度（3 倍）

    def _set_source_popdown_height(rows=_SOURCE_POPDOWN_ROWS):
        try:
            popdown = _SOURCE_COMBO.tk.call('ttk::combobox::PopdownWindow',
                                            _SOURCE_COMBO)
            _SOURCE_COMBO.tk.call(popdown + '.f.l', 'configure', '-height', rows)
        except Exception as _e:
            print(f'投屏来源下拉高度设置失败: {_e}')

    def _source_popdown_post():
        """展开前：设高度 + 临时放大宽度为 3 倍；展开后异步恢复显示宽度。"""
        _set_source_popdown_height()
        try:
            _SOURCE_COMBO.place(width=_SOURCE_POPDOWN_W)
            root.update_idletasks()
            # popdown 定位完成后恢复收起宽度（不影响已生成的 popdown geometry）
            root.after(30, lambda: _SOURCE_COMBO.place(width=_SOURCE_COMBO_W))
        except Exception as _e:
            print(f'投屏来源下拉宽度设置失败: {_e}')

    _SOURCE_COMBO.configure(postcommand=_source_popdown_post)
    _set_source_popdown_height()

    # V1.73: 投屏来源输入文本模糊过滤链。
    #   输入文字 → filter_capture_sources() 收窄候选 values；
    #   点击候选项 / 回车 → 切换投屏源后恢复完整列表与完整标签；
    #   失焦且未选中 → 恢复当前投屏源完整标签，避免过滤词残留在框内误导。
    _shown_sources = list(_sources)
    _filt_guard = [False]          # V1.76: 重置/程序设值时禁止 trace 递归触发过滤

    def _reset_source_filter(label=None):
        nonlocal _shown_sources
        _filt_guard[0] = True
        try:
            _shown_sources = list(_sources)
            _SOURCE_COMBO['values'] = [lab for _, lab in _shown_sources]
            if label is not None:
                _var.set(label)
        finally:
            _filt_guard[0] = False

    def _apply_source_filter():
        nonlocal _shown_sources
        _query = _var.get()
        # V1.82: "仅手动输入才过滤，无输入默认显示全部"。
        #   根因：程序设值(选中投屏源后的 _reset_source_filter，或刷新后的整标签回填)
        #   会触发 StringVar trace → root.after(10,_apply_source_filter)，若该延迟
        #   过滤在设值后才执行，读到的就是完整标签(如"窗体: ComicsViewer")，于是把
        #   候选列表收窄到 1 项 —— 真机日志 [投屏过滤] 查询='窗体: …' 命中=1/86 即此。
        #   判定：完整标签 = 当前选中态，不是用户搜索词 → 恢复完整列表、不过滤。
        #   用户手动输入的关键词不会恰好等于某完整标签，故不影响正常过滤。
        _full_labels = [lab for _s, lab in _sources]
        if (_query or '') in _full_labels:
            _reset_source_filter(_query)
            return len(_sources)
        _shown_sources = filter_capture_sources(_sources, _query)
        _SOURCE_COMBO['values'] = [lab for _, lab in _shown_sources]
        # V1.76: 诊断日志（仅查询非空时打印，限频靠用户输入节奏）——真机可确认
        # 中文输入是否真正触发了过滤，根治 V1.73 "输入没反应"的排查盲区。
        if (_query or '').strip():
            print('[投屏过滤] 查询=%r 命中=%d/%d' %
                  (_query, len(_shown_sources), len(_sources)))
        return len(_shown_sources)

    def _on_source_var_write(*_args):
        """V1.76: 监听 StringVar 变化触发过滤——中文输入法上屏必然修改变量，
        不受 keycode==229 影响（V1.73 只绑 <KeyRelease> 且跳过 229，导致中文
        标题的投屏源永远无法过滤）。程序设值由 _filt_guard 屏蔽，避免递归。"""
        if _filt_guard[0]:
            return
        root.after(10, _apply_source_filter)

    def _on_source_key(event=None):
        # V1.76: 不再跳过 keycode 229——中文输入法按键全是 229，旧版一刀切
        # 跳过等于禁用中文过滤。真正的"组合中"判断交给 StringVar trace：
        # 拼音未上屏时变量不变(不触发)，上屏后变量变化(触发)，天然正确。
        # 这里仅作 30ms 延迟兜底，与 trace 双保险。
        root.after(30, _apply_source_filter)

    def _on_source_return(event=None):
        _apply_source_filter()
        if _shown_sources:
            _SOURCE_COMBO.current(0)
            _on_source_select()
        else:
            print('投屏来源过滤：无匹配项')
        return 'break'

    def _do_source_focusout():
        cur = get_capture_source()
        full = next((lab for s, lab in _sources
                     if s and s['kind'] == cur['kind'] and
                     ((s['kind'] == 'window' and s['hwnd'] == cur['hwnd']) or
                      (s['kind'] == 'monitor' and s['index'] == cur['index']))), None)
        if full and _var.get() != full:
            _reset_source_filter(full)
        else:
            _reset_source_filter()

    def _on_source_focusout(event=None):
        # 延迟：点击候选项时 FocusOut 可能先于 <<ComboboxSelected>> 触发，
        # 过早恢复 values 会打乱 current() 索引导致选不中。
        root.after(150, _do_source_focusout)

    _SOURCE_COMBO.bind('<KeyRelease>', _on_source_key)
    _SOURCE_COMBO.bind('<Return>', _on_source_return)
    _SOURCE_COMBO.bind('<FocusOut>', _on_source_focusout)
    # V1.76: StringVar 变化监听——中文输入法过滤的主触发源。
    # 必须在 _var 创建且过滤链函数定义之后注册。
    _var.trace_add('write', _on_source_var_write)

    # 抗遮挡开关：默认关闭；开启后 WGC(系统级,不受遮挡) → PrintWindow → 置前抓屏
    _ANTI_VAR = tk.IntVar(value=0)

    def _on_anti_toggle():
        on = _ANTI_VAR.get()
        set_anti_occlusion(on)
        if not on:
            wgc_stop()          # 关闭抗遮挡时立即释放 WGC 会话
        print('窗体投屏抗遮挡: %s' % ('开启(WGC优先)' if on else '关闭(按矩形抓屏)'))

    tk.Checkbutton(root, text='抗遮挡', variable=_ANTI_VAR,
                   command=_on_anti_toggle,
                   font=FONT, bg='#F4F5F7', activebackground='#F4F5F7',
                   anchor='w').place(x=M + 450, y=178, width=88, height=28, anchor='w')
    set_anti_occlusion(_ANTI_VAR.get())
    print('窗体投屏抗遮挡: 关闭(按矩形抓屏)')

    # V1.61 纯歌词黑底：透明歌词窗(eslyric 等)按 alpha 合成到黑底，去掉背后画面
    _LYRICS_VAR = tk.IntVar(value=0)

    def _on_lyrics_toggle():
        on = _LYRICS_VAR.get()
        set_lyrics_black(on)
        print('纯歌词黑底: %s' % ('开启(透明处归黑底)' if on else '关闭(保留原画面)'))

    tk.Checkbutton(root, text='歌词黑底', variable=_LYRICS_VAR,
                   command=_on_lyrics_toggle,
                   font=FONT, bg='#F4F5F7', activebackground='#F4F5F7',
                   anchor='w').place(x=M + 542, y=178, width=100, height=28, anchor='w')
    set_lyrics_black(_LYRICS_VAR.get())

    def _on_source_select(event=None):
        sel = _SOURCE_COMBO.current()
        # V1.73: 过滤后 values 是子集，必须用 _shown_sources 映射而非 _sources
        if 0 <= sel < len(_shown_sources):
            s, label = _shown_sources[sel]
            if s is None:                 # 分组分隔行：忽略
                return
            set_capture_source(s['kind'], s['index'], s['hwnd'], s['title'])
            print(f'投屏源切换为 {label}')
            # V1.73: 选中后恢复完整列表与完整标签，便于下一次输入过滤
            _reset_source_filter(label)
            # V1.62: 主动预热 WGC——会话启动到首帧需 1~3s，若等采集线程首次
            # grab_window 才启动，切换后头几秒走 PrintWindow/矩形抓屏(被遮就黑)。
            if s['kind'] == 'window':
                try:
                    if display_capture is not None:
                        display_capture.__dict__.pop('_last_lyrics_frame', None)
                        display_capture.__dict__.pop('_last_lyrics_hwnd', None)
                        # V1.64: 切换窗口必须重置帧源黏性，否则沿用上一窗口的
                        # WGC/PW 源类型会在新窗口空窗期误锁源或误复用旧帧。
                        display_capture.__dict__.pop('_frame_kind', None)
                        display_capture.__dict__.pop('_frame_kind_hwnd', 0)
                        display_capture.__dict__.pop('_frame_kind_ts', None)
                        display_capture.__dict__.pop('_last_window_frame', None)
                    wgc_ensure(s['hwnd'])
                except Exception as e:
                    print(f'WGC 预热失败(仍按回退链抓屏): {e}')
            if s['kind'] == 'window':
                # V1.61: 窗体投屏自动开启抗遮挡(WGC)，被遮盖也能继续显示。
                if not get_anti_occlusion():
                    _ANTI_VAR.set(1)
                    set_anti_occlusion(True)
                    print('窗体投屏已自动开启抗遮挡(WGC)：被遮盖仍可正常显示')
                else:
                    print('抗遮挡已开启(WGC优先)：被遮盖仍可正常显示')
                # V1.61: 透明/工具窗体(eslyric 歌词窗等)自动开启纯歌词黑底，
                # 去掉背后画面；普通应用窗体关闭，保留原样。
                is_lyrics = bool(s.get('lyrics'))
                if is_lyrics and not get_lyrics_black():
                    _LYRICS_VAR.set(1)
                    set_lyrics_black(True)
                    print('透明歌词窗已自动开启纯歌词黑底：透明处归黑底')
                elif not is_lyrics and get_lyrics_black():
                    _LYRICS_VAR.set(0)
                    set_lyrics_black(False)
                    print('普通窗体已关闭纯歌词黑底：保留原画面')
                # V1.61: 选中投屏源绝不置前。旧版对普通窗体置前，用户切换应用后
                # 目标窗口会跳回最前（"永在最前"）；歌词窗置前还会破坏 eslyric
                # 的自动隐藏。WGC/PrintWindow 都不需要置前，矩形抓屏兜底也不置前。
                print('投屏源已选中：不置前、不抢焦点（窗体保持原有 Z 序）')
            else:
                # 切回显示器：WGC 只对窗体有用，主动释放会话；歌词黑底只用于窗体
                wgc_stop()
                if display_capture is not None:
                    display_capture.__dict__.pop('_last_lyrics_frame', None)
                    display_capture.__dict__.pop('_last_lyrics_hwnd', None)
                    display_capture.__dict__.pop('_frame_kind', None)
                    display_capture.__dict__.pop('_frame_kind_hwnd', 0)
                    display_capture.__dict__.pop('_frame_kind_ts', None)
                    display_capture.__dict__.pop('_last_window_frame', None)
                if get_lyrics_black():
                    _LYRICS_VAR.set(0)
                    set_lyrics_black(False)

    def _on_refresh(_retry=False):
        """V1.62 刷新间歇失效修复：拆分异常域 + 空结果延迟重试。

        旧版把 display_capture.refresh()、显示器枚举、窗体枚举全塞进一个
        try，任一环节抛异常就整体失败，下拉列表不变/为空。且刷新恰逢窗口
        正在创建或销毁时 EnumWindows 会漏项。改为：
          1) 采集句柄刷新失败不阻断窗体枚举；
          2) 枚举异常时保留上次成功列表，不清空；
          3) 一个窗口都没枚举到时 200ms 后自动重试一次。
        """
        nonlocal _sources, _labels
        old = get_capture_source()
        try:
            if display_capture is not None:
                display_capture.refresh()
        except Exception as e:
            print(f'采集句柄刷新失败(不阻断窗体枚举): {e}')
        try:
            _mss_mod = display_capture._mss_mod if display_capture else None
        except Exception:
            _mss_mod = None
        try:
            new_sources = enumerate_capture_sources(_mss_mod)
        except Exception as e:
            print(f'投屏来源枚举失败: {e}')
            new_sources = []
        if not new_sources:
            if _sources:
                print('枚举结果为空，保留上次来源列表')
                new_sources = _sources
            else:
                new_sources = [(
                    {'kind': 'monitor', 'index': 0, 'hwnd': 0, 'title': '全部屏幕'},
                    '全部屏幕')]
        _sources = new_sources
        _labels = [lab for _, lab in _sources]
        # V1.73: 刷新后过滤词失效，恢复完整候选列表（再按原选择定位）
        _reset_source_filter()
        # 保留原选择：kind + hwnd/index 精确匹配
        keep = next((i for i, (s, _) in enumerate(_sources)
                     if s and s['kind'] == old['kind'] and
                     ((s['kind'] == 'window' and s['hwnd'] == old['hwnd']) or
                      (s['kind'] == 'monitor' and s['index'] == old['index']))), -1)
        if keep < 0 and old['kind'] == 'window':
            # V1.64: hwnd 变了(窗口重建)但标题相同 → 按标题找回，别直接回退主屏。
            # 真机上刷新后应用进程重启会换新 hwnd，旧逻辑导致"投屏目标跳回主屏"。
            _old_title = (old.get('title') or '').strip()
            _by_title = next(
                (i for i, (s, _) in enumerate(_sources)
                 if s and s['kind'] == 'window' and
                 (s.get('title') or '').strip() == _old_title and _old_title), -1)
            if _by_title >= 0:
                keep = _by_title
                print(f'原窗口 hwnd 已变更，按标题「{_old_title}」重新匹配')
        if keep < 0:
            # 原目标确实消失：回退到主屏
            keep = next((i for i, (s, _) in enumerate(_sources)
                         if s and s['kind'] == 'monitor' and s['index'] == 1),
                        next((i for i, (s, _) in enumerate(_sources) if s), 0))
        s = _sources[keep][0]
        _SOURCE_COMBO.current(keep)
        set_capture_source(s['kind'], s['index'], s['hwnd'], s['title'])
        _nwin = sum(1 for s, _ in _sources if s and s['kind'] == 'window')
        print(f'投屏来源已刷新：显示器 + {_nwin} 个应用窗体')
        if _nwin == 0 and not _retry:
            print('本次未枚举到任何窗体，200ms 后自动重试一次')
            try:
                root.after(200, lambda: _on_refresh(True))
            except Exception:
                pass

    _SOURCE_COMBO.bind('<<ComboboxSelected>>', _on_source_select)
    _init_idx = next((i for i, (s, _) in enumerate(_sources)
                      if s and s['kind'] == 'monitor' and s['index'] == 1),
                     next((i for i, (s, _) in enumerate(_sources) if s), 0))
    _SOURCE_COMBO.current(_init_idx)
    _s0 = _sources[_init_idx][0]
    set_capture_source(_s0['kind'], _s0['index'], _s0['hwnd'], _s0['title'])
    _SOURCE_BTN = tk.Button(root, text='刷新', command=_on_refresh, **ACT_BTN)
    _SOURCE_BTN.place(x=RIGHT_BTN_X, y=176, width=110, height=28, anchor='w')

    # ---------- 中部：日志区（横向撑满，整体下移拉开与第4行间距） ----------
    tk.Label(root, text='日志输出', **LBL).place(x=M, y=220, anchor='w')
    # 清除日志按钮与标题同行，右对齐，避免占用正文区
    tk.Button(root, text='清除日志', command=lambda: Text1.delete(1.0, END),
              **ACT_BTN).place(x=Show_W - M - 88, y=216, width=84, height=24, anchor='w')
    # V1.61: 日志框下方为烧写配置区。原日志框高 178(y=242~420) 与配置行
    #   y=430 仅 10px 间距，真机上视觉贴边。缩短日志高度并上移，留出间距。
    _log_h = 158
    _log_y = 242
    Text1 = tk.Text(root, font=('Consolas', 9), relief='sunken', bg='white', wrap='word')
    Text1.place(x=M, y=_log_y, width=CW - 20, height=_log_h)
    _scroll = tk.Scrollbar(root, command=Text1.yview)
    _scroll.place(x=M + CW - 16, y=_log_y, width=16, height=_log_h)
    Text1.config(yscrollcommand=_scroll.set)
    Text1.delete(1.0, END)
    # 控件就绪后安装日志桥：此后所有 print 同步显示在日志区
    _install_gui_log()

    # ---------- 底部：烧写功能区（设置按钮显隐，四行纵向均匀分布） ----------
    UI_BURN_WIDGETS = []

    def _burn(w, **kw):
        w._msu2_place = dict(kw)
        if UI_BURN_VISIBLE:
            w.place(**kw)
        else:
            w.place_forget()
        UI_BURN_WIDGETS.append(w)
        return w

    def _toggle_burn():
        global UI_BURN_VISIBLE
        UI_BURN_VISIBLE = not UI_BURN_VISIBLE
        for w in UI_BURN_WIDGETS:
            if UI_BURN_VISIBLE:
                w.place(**w._msu2_place)
            else:
                w.place_forget()
        UI_SETTINGS_BTN.config(text='设置 ▴' if UI_BURN_VISIBLE else '设置 ▾')

    _burn_y0 = 430
    _burn_row_h = 32

    # 通用「文件浏览行」：左侧路径显示 | 中间选择按钮 | 右侧烧写按钮
    # V1.61: 配置控件宽度适配——路径 Label 240→300、选择按钮 140→170，
    #   整体铺满日志框宽度，避免控件过于狭窄。
    def _file_row(_y, _name, _pick, _write, _lblname):
        _lab = tk.Label(root, width=25, font=FONT, bg='white', anchor='w')
        _burn(_lab, x=M, y=_y, width=300, height=26, anchor='w')
        globals()[_lblname] = _lab
        _burn(tk.Button(root, text='选择' + _name, command=_pick, **SEL_BTN),
              x=M + 310, y=_y, width=170, height=26, anchor='w')
        _burn(tk.Button(root, text='烧写', command=_write, **ACT_BTN),
              x=RIGHT_BTN_X, y=_y, width=110, height=26, anchor='w')

    # ---- 行0：时钟背景 ----
    _file_row(_burn_y0 + 0 * _burn_row_h, '时钟背景',
              Get_Photo_Path1, Writet_Photo_Path1, 'Label3')

    # V1.83: 时钟背景行右侧「纯黑背景」复选——
    #   勾选 → 电子时钟(状态4)整屏纯黑底+彩色字，不读烧入的时钟背景图；
    #   取消 → 恢复显示当前烧入图片(Flash 3826 页)。仅作用于电子时钟。
    #   放在选择按钮(x=M+310,w=170 → 到 M+480)与烧写按钮(x=RIGHT_BTN_X)之间空隙。
    _CLOCK_BLACK_VAR = tk.IntVar(value=1 if CLOCK_PURE_BLACK else 0)

    def _on_clock_black_toggle():
        global CLOCK_PURE_BLACK, State_change
        CLOCK_PURE_BLACK = bool(_CLOCK_BLACK_VAR.get())
        State_change = 1   # 强制下一帧重绘时钟，立即看到纯黑/图片切换
        print('电子时钟纯黑背景: %s (V1.83)' %
              ('开启(纯黑底+彩色字)' if CLOCK_PURE_BLACK else '关闭(显示烧入图片)'))

    _burn(tk.Checkbutton(root, text='纯黑背景', variable=_CLOCK_BLACK_VAR,
                         command=_on_clock_black_toggle, font=FONT, bg='#F4F5F7',
                         activebackground='#F4F5F7', anchor='w'),
          x=M + 500, y=_burn_y0 + 0 * _burn_row_h, width=150, height=26, anchor='w')

    # ---- 行1：电子时钟字体选择（紧跟时钟背景行下方，与其他行同栏同款）----
    #   Label8 显示当前字体名 | 「选择字体」按钮 | 秒数单选 | 「烧写」
    _yf = _burn_y0 + 1 * _burn_row_h
    Label8 = tk.Label(root, text='', width=25, font=FONT, bg='white', anchor='w')
    _burn(Label8, x=M, y=_yf, width=300, height=26, anchor='w')

    _font_popup = [None]

    def _close_font_popup():
        if _font_popup[0] is not None:
            try:
                _font_popup[0].destroy()
            except Exception:
                pass
            _font_popup[0] = None

    def _open_font_popup():
        global FONT_ITEMS
        if _font_popup[0] is not None:
            _close_font_popup()
            return
        if not FONT_ITEMS:
            FONT_ITEMS = _build_font_items()   # 懒加载：打开下拉时才枚举本机字体
        top = tk.Toplevel(root)
        top.overrideredirect(True)
        top.attributes('-topmost', True)
        top.geometry('+%d+%d' % (root.winfo_rootx() + M + 310,
                                 root.winfo_rooty() + _yf + 26))
        _font_popup[0] = top
        _fw, _row_h, _vis = 420, 30, 11
        _total = len(FONT_ITEMS)
        _h = _vis * _row_h if _total else 34
        c = tk.Canvas(top, width=_fw, height=_h, bg='white', highlightthickness=1,
                      highlightbackground='#C9CDD4')
        c.pack(side='left', fill='y')
        _sb = tk.Scrollbar(top, command=c.yview)
        _sb.pack(side='right', fill='y')
        # V1.61 性能核心：下拉列表只创建"可见行"的画布项（约 11 行），
        # 滚动时复用这些项刷新内容。旧版一次创建全部 334 项并给每项指定
        # 不同字体，Tk 需同时加载数百个字体 -> 卡死数秒。
        _slots = []
        for _j in range(_vis):
            _bg = c.create_rectangle(0, 0, _fw, _row_h, fill='white', outline='')
            _pre = c.create_text(8, _row_h // 2, text='', font=FONT,
                                 anchor='w', fill='#222')
            _nm = c.create_text(_fw - 8, _row_h // 2, text='',
                                font=('Microsoft YaHei', 8), anchor='e', fill='#888')
            _slots.append((_bg, _pre, _nm))

        def _refresh():
            _top = int(c.canvasy(0)) // _row_h
            for _j, (_bg, _pre, _nm) in enumerate(_slots):
                _idx = _top + _j
                _y = _idx * _row_h
                c.coords(_bg, 0, _y, _fw, _y + _row_h)
                c.coords(_pre, 8, _y + _row_h // 2)
                c.coords(_nm, _fw - 8, _y + _row_h // 2)
                c.itemconfig(_bg, fill=('#F7F8FA' if _idx % 2 else 'white'))
                if 0 <= _idx < _total:
                    _fam, _path = FONT_ITEMS[_idx]
                    # 每个可见选项直接用该字体显示 1234567890
                    c.itemconfig(_pre, text='1234567890', font=(_fam, 14))
                    c.itemconfig(_nm, text=(_fam + ('' if _path else '  (无)'))[:22])
                    for _it in (_bg, _pre, _nm):
                        c.itemconfig(_it, state='normal')
                else:
                    c.itemconfig(_pre, text='')
                    c.itemconfig(_nm, text='')
                    for _it in (_bg, _pre, _nm):
                        c.itemconfig(_it, state='hidden')

        c.configure(scrollregion=(0, 0, _fw, max(_row_h, _total * _row_h)))
        c.configure(yscrollcommand=lambda a, b: (_sb.set(a, b), _refresh()))
        if _total:
            _refresh()
        else:
            c.itemconfig(_slots[0][1], text='未找到本机字体')

        def _pick_font(event):
            _idx = int(c.canvasy(event.y)) // _row_h
            if 0 <= _idx < _total:
                _fam, _path = FONT_ITEMS[_idx]
                Set_clock_font(_fam, _path)
                _close_font_popup()

        c.bind('<Button-1>', _pick_font)
        c.bind('<MouseWheel>', lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, 'units'))
        c.bind('<Button-4>', lambda e: c.yview_scroll(-1, 'units'))
        c.bind('<Button-5>', lambda e: c.yview_scroll(1, 'units'))

        def _dismiss_root_click(event):
            _close_font_popup()
            root.unbind('<Button-1>', _dismiss_id)

        _dismiss_id = root.bind('<Button-1>', _dismiss_root_click)
        top.bind('<FocusOut>', lambda e: root.after(120, _close_font_popup))

    # 正常样式的「选择字体」按钮（与其他文件浏览按钮同款，不再灰色不可选）
    _burn(tk.Button(root, text='选择字体', command=_open_font_popup, **SEL_BTN),
          x=M + 310, y=_yf, width=170, height=26, anchor='w')
    # V1.61: radio 改为单个复选框「显示秒数」，默认不选中
    _sec_var = tk.IntVar(value=0)
    _burn(tk.Checkbutton(root, text='显示秒数', variable=_sec_var,
                         command=lambda: Set_show_seconds(_sec_var.get()),
                         font=FONT, bg='#F4F5F7', anchor='w'),
          x=M + 495, y=_yf, width=110, height=26, anchor='w')
    _burn(tk.Button(root, text='烧写', command=Writet_clock_font, **ACT_BTN),
          x=RIGHT_BTN_X, y=_yf, width=110, height=26, anchor='w')

    # ---- 行2~4：闪存固件 / 相册图像 / 动图文件 ----
    _file_row(_burn_y0 + 2 * _burn_row_h, '闪存固件',
              Get_Photo_Path2, Writet_Photo_Path2, 'Label4')
    _file_row(_burn_y0 + 3 * _burn_row_h, '相册图像',
              Get_Photo_Path3, Writet_Photo_Path3, 'Label5')
    _file_row(_burn_y0 + 4 * _burn_row_h, '动图文件',
              Get_Photo_Path4, Writet_Photo_Path4, 'Label6')

    # ---- 行5：PC状态底图行 ----
    _yb = _burn_y0 + 5 * _burn_row_h
    Label7 = tk.Label(root, text='', width=25, font=FONT, bg='white', anchor='w')
    _burn(Label7, x=M, y=_yb, width=300, height=26, anchor='w')
    _burn(tk.Button(root, text='选择PC状态图', command=Get_BG_custom, **SEL_BTN),
          x=M + 310, y=_yb, width=170, height=26, anchor='w')
    _burn(tk.Button(root, text='恢复原图', command=Restore_BG_original, **ACT_BTN),
          x=RIGHT_BTN_X - 118, y=_yb, width=110, height=26, anchor='w')
    _burn(tk.Button(root, text='烧写', command=Writet_BG_selected, **ACT_BTN),
          x=RIGHT_BTN_X, y=_yb, width=110, height=26, anchor='w')

    # ---------- 主线程轮询：当前状态【】标识 + 条件可用 ----------
    def _sync_ui():
        # 4a. 执行主线程投递过来的控件更新任务（全部在 UI 线程内运行）
        try:
            while True:
                _fn, _a, _kw = UI_JOB_QUEUE.get_nowait()
                try:
                    _fn(*_a, **_kw)
                except Exception:
                    pass
        except queue.Empty:
            pass
        # 4a-2. 依据真实 Device_State 主动纠正设备连接指示。
        # 修复「新程序无法识别设备」：ui_call 在 UI 线程就绪前投递的
        # "设备已连接"会被静默丢弃（_UI_RUNNING=False 时直接 return False），
        # 导致设备实际已识别成功、界面却长期停留红色"设备未连接"。
        # 此处每 150ms 以 Device_State 为准自愈，即使一次性投递丢失也能纠正。
        try:
            _want = '设备已连接' if Device_State == 1 else '设备未连接'
            if Label1 is not None and Label1.cget('text') != _want:
                Label1.config(text=_want, bg=('GREEN' if Device_State == 1 else 'RED'))
        except Exception:
            pass
        try:
            cur = State_machine if 0 <= State_machine < len(STATE_NAMES) else 0
            UI_STATE_LABEL.config(text='设备当前：【%s】' % STATE_NAMES[cur])
            # V1.61: 颜色选择器仅在「PC状态自选色(2)」「电子时钟(4)」「电子计时(6)」可用，
            # 其余状态(动图/默认色/相册/投屏)一律不可用。
            color_state = 'normal' if cur in (2, 4, 6) else 'disabled'
            for _sc in (s1, s2, s3):
                if str(_sc.cget('state')) != color_state:
                    _sc.config(state=color_state)
            # V1.61: 刚进入状态2/4/6时设默认色：
            #   PC状态自选色(2) -> 红(31,0,0)；电子时钟(4) -> 蓝(0,0,31)
            #   电子计时(6)     -> 蓝(0,0,31)（黑底上蓝色清晰）
            if cur != _last_color_state[0]:
                _last_color_state[0] = cur
                if cur == 2:
                    s1.set(31); s2.set(0); s3.set(0)
                elif cur in (4, 6):
                    s1.set(0); s2.set(0); s3.set(31)
            try:
                _r, _g, _b = int(s1.get()), int(s2.get()), int(s3.get())
                color_La = '#{:02x}{:02x}{:02x}'.format(_r * 8, _g * 4, _b * 8)
                Label2.config(bg=color_La)
                # 缓存 RGB565 合成值供主线程状态机读取（不再跨线程 get 控件）
                global color_use, State_change
                _new_color = _r * 2048 + _g * 32 + _b
                if _new_color != color_use:
                    color_use = _new_color
                    State_change = 1   # 颜色变化触发刷新（原主线程逻辑移至此）
            except Exception:
                pass
            # V1.81: 投屏来源框在 PC投屏 状态改为可输入(normal)——
            # 旧版 readonly 只读导致用户无法在框内打字过滤，V1.73 的过滤链
            # (StringVar.trace + <KeyRelease>) 形同虚设；日志里的 [投屏过滤]
            # 全是程序切源设值触发的假象。改为 normal 后用户可直接输入关键词
            # 收窄候选，点击/回车切换源，失焦自动恢复完整标签。非投屏状态仍禁用。
            src_state = 'normal' if cur == 5 else 'disabled'
            if str(_SOURCE_COMBO.cget('state')) != src_state:
                _SOURCE_COMBO.config(state=src_state)
            btn_state = 'normal' if cur == 5 else 'disabled'
            if str(_SOURCE_BTN.cget('state')) != btn_state:
                _SOURCE_BTN.config(state=btn_state)
            # V1.61: 电子计时控件只有状态6(电子计时)才可操作，否则只读/禁用
            _timer_editable = (cur == 6)
            for _tw in TIMER_WIDGETS:
                try:
                    if isinstance(_tw, tk.Spinbox):
                        _want = 'normal' if _timer_editable else 'readonly'
                    elif isinstance(_tw, tk.Checkbutton):
                        _want = 'normal' if _timer_editable else 'disabled'
                    else:
                        _want = 'normal' if _timer_editable else 'disabled'
                    if str(_tw.cget('state')) != _want:
                        _tw.config(state=_want)
                except Exception:
                    pass
            # 计时运行中：把当前计时值回填到时间选择器（每 150ms 刷新显示）
            if _timer_editable and TIMER_STATE['running']:
                _h, _m, _s = timer_sec_to_hms(timer_now_sec())
                for _sp, _v in ((_sp_h, _h), (_sp_m, _m), (_sp_s, _s)):
                    try:
                        if _sp.get() != '%02d' % _v:
                            _sp.delete(0, END); _sp.insert(0, '%02d' % _v)
                    except Exception:
                        pass
        except Exception:
            pass
        root.after(150, _sync_ui)
    root.after(150, _sync_ui)

    # 窗口尺寸固定为 800x600（居中显示）。
    # 保留控件边界测量仅用于日志参考，不再覆盖窗口尺寸。
    try:
        root.update_idletasks()
        _max_r = _max_b = 0
        for _w in root.winfo_children():
            try:
                if _w.winfo_manager() == 'place':
                    _max_r = max(_max_r, _w.winfo_x() + _w.winfo_width())
                    _max_b = max(_max_b, _w.winfo_y() + _w.winfo_height())
            except Exception:
                pass
        print('窗口固定 %dx%d (控件边界 %dx%d)' % (Show_W, Show_H, _max_r, _max_b))
    except Exception as _e:
        print('控件边界测量失败: %s' % _e)
    _nx = int(size_show.width / 2) - int(Show_W / 2)
    _ny = int(size_show.height / 2) - int(Show_H / 2)
    root.geometry('%dx%d+%d+%d' % (Show_W, Show_H, _nx, _ny))

    # 所有控件已创建完毕，此时才允许主线程投递 UI 更新任务
    _UI_RUNNING = True

    root.mainloop()

# ---- Get_MSN_Device ----  (按反汇编逐条校正)
def Get_MSN_Device():
    global ADC_det, Device_State, LCD_Change_now, My_MSN_Data, My_MSN_Device, Screen_Error, State_change, Thread1, hex_code, ser
    # V1.74: 重枚举前释放旧句柄——否则旧 ser 仍占用同一 COM 口，
    # serial.Serial() 必然失败，Device_State 永远回不到 1（真机日志铁证）。
    _close_stale_serial_for_rescan()
    port_list = list(serial.tools.list_ports.comports())
    Thread1 = threading.Thread(target=capture_loop_60fps, daemon=True)
    if len(port_list) == 0:
        if not _NO_DEV_WARNED[0]:
            print('未检测到串口,请确保设备已连接到电脑')
            _NO_DEV_WARNED[0] = True
        ui_call(lambda: Label1.config(text='设备未连接', bg='RED') if Label1 else None)
        Device_State = 0
        _CAPTURE_STOP.set()
        # 关键: 恢复原始程序的无设备等待(原始字节码 time.sleep(1))。
        # 改造版曾删除此 sleep，导致主循环 1ms 高频调用 comports()/反复开关串口，
        # 不断重置 USB CDC 设备(MSN/CH32X033)，使其签名广播窗口被反复打断 →
        # 设备永远无法被识别。sleep(1) 给设备稳定期，插入后下一次枚举即可抓到广播。
        time.sleep(1)
        return
    My_MSN_Device = []
    My_MSN_Data = []
    # 诊断日志：严格保持原版遍历行为（外层无 break，不主动关闭探测端口）。
    # V1.61 曾加"命中即 break + 关闭其他端口"，真机仍断联，故回退到原版行为。
    print('[诊断] 开始枚举串口 共%d个: %s' % (
        len(port_list), ','.join(p.name for p in port_list)))
    for i in range(0, len(port_list)):
        print('[诊断] 探测端口 %s' % port_list[i].name)
        try:
            ser = serial.Serial(port_list[i].name, 19200, timeout=2)
        except Exception as _e:
            # V1.74: 保留原文案（回归断言依赖），追加异常类型/错误码定位占用源
            print(port_list[i].name + '无法打开,请检查是否被其他程序占用'
                  + ' [%s: %s]' % (type(_e).__name__, _e))
            time.sleep(0.1)
            continue
        # 记住端口名，串口瞬时失效时 _ser_try_reconnect() 用它原地重连
        _SER_LAST_PORT[0] = port_list[i].name
        _ser_ok()
        time.sleep(0.25)
        recv = SER_Read()
        if recv == 0:
            continue
        try:
            recv = recv.decode('gbk')
        except Exception:
            continue
        # 在数据中搜索 "\0MSNxy" 设备签名 (xy 为两个数字字符=版本号)
        if len(recv) > 5:
            for n in range(0, len(recv) - 5):
                if (ord(recv[n]) == 0 and recv[n+1] == 'M' and recv[n+2] == 'S' and recv[n+3] == 'N'
                        and '0' <= recv[n+4] <= '9' and '0' <= recv[n+5] <= '9'):
                    version = (ord(recv[n+4]) - 48) * 10 + (ord(recv[n+5]) - 48)
                    My_MSN_Device.append(MSN_Device(port_list[i].name, version))
                    print('[诊断] %s 发现MSN签名 v%d' % (port_list[i].name, version))
                    # 握手: 广播 \0 + b'MSNCN'
                    hex_code = (0).to_bytes(1, byteorder='little') + b'MSNCN'
                    SER_Write(hex_code)
                    time.sleep(0.25)
                    recv_raw = SER_Read()
                    print('[诊断] 握手响应 raw=%r' % (recv_raw,))
                    if recv_raw == 0:
                        print('MSN设备' + str(len(My_MSN_Device)) + '——' + port_list[i].name + '握手无响应')
                    else:
                        try:
                            recv2 = recv_raw.decode('gbk')
                        except Exception:
                            recv2 = ''
                        # V1.80: 握手响应改为子串搜索，容忍缓冲区残留的上轮广播字节。
                        ## 真机日志铁证：recv_raw=b'\x00MSN01\x00MSNCN'——旧版严格要求
                        ## recv2[0]==0 且 recv2[1:6]=='MSNCN'，残留 \x00MSN01 在前导致
                        ## 误判「MSN设备1无法连接」。只要数据里出现 \x00MSNCN 即握手成功。
                        if '\x00MSNCN' in recv2:
                            print('MSN设备' + str(len(My_MSN_Device)) + '——' + port_list[i].name + '连接完成')
                        else:
                            print('MSN设备' + str(len(My_MSN_Device)) + '无法连接,请检查连接是否正常')
                    break
    print('[诊断] 枚举结束 当前ser=%s' % getattr(ser, 'name', 'None'))
    print('MSN设备数量为' + str(len(My_MSN_Device)) + '个')
    if len(My_MSN_Device) >= 1:
        print('[诊断] 设备命中 ser=%s 开始初始化' % getattr(ser, 'name', '?'))
        _CAPTURE_STOP.clear()
        _NO_DEV_WARNED[0] = False
        Device_State = 1
        State_change = 1
        Screen_Error = 0
        Read_M_SFR_Data(256)
        print('[诊断] 元数据读取完成 条目=%d' % len(My_MSN_Data))
        Print_MSN_Data()
        Read_MSN_Data(b'MSN_Status')
        UID = Read_MSN_Data(b'MSN_UID')
        try:
            Thread1.start()
            print('[诊断] 截图线程已启动')
        except Exception:
            _CAPTURE_STOP.set()
            print('警告,无法创建截图线程')
        ADC_det = Read_ADC_CH(9)
        ADC_det = (ADC_det + Read_ADC_CH(9)) / 2
        ADC_det = ADC_det - 125
        print('[诊断] ADC_det=%.1f 初始化完成 Device_State=1' % ADC_det)
        ui_call(lambda: Label1.config(text='设备已连接', bg='GREEN') if Label1 else None)
        LCD_Change_now = 0
        # V1.61: 底图改为手动选择/烧写，不再自动回写（与背景/固件/相册/动图一致）
        # 关键：原版此处清空 Text1，会把诊断日志全部抹掉。
        # 改为保留日志并打印分隔线，真机才能看到完整识别链路。
        print('[诊断] ===== 进入状态机，后续断联日志将实时显示 =====')
    else:
        print('[诊断] 未命中设备 Device_State=0')
        Device_State = 0
        # V1.74: 端口存在但全部探测失败时也必须 sleep(1)。旧版只有
        # "端口数=0"分支有 sleep(1)，COM5 打不开时主循环以 0.1s 周期
        # 疯狂枚举——日志刷屏、反复重置 USB CDC，设备永远没有稳定握手窗口。
        time.sleep(1)

# ---- MSN_Device_1_State_machine ----
def MSN_Device_1_State_machine():
    global LCD_Change_now, State_change, State_machine, color_use, key_eff, key_on, time_out, write_path1, write_path2, write_path3, write_path4, write_bg_flag, bg_file, bg_path, write_font_flag, font_bin_data
    # V1.83 根治「切换投屏源后下位机画面停在旧内容」：
    #   set_capture_source()/set_selected_monitor() 切源时会置 _display_dirty=True，
    #   但旧版 consume_display_change() 定义了却全文件无调用点 —— 抓屏线程照常产出
    #   新帧(帧龄0.0s)，下位机却没收到新的图像流窗口设置(LCD_ADD)，会话仍指向旧源，
    #   于是画面冻结在切源前。进入 PC投屏时靠 State_change=1→show_PC_Screen→LCD_ADD
    #   重建会话才能显示；切源属于同类"显示窗口变更"，必须同样触发一次 State_change。
    #   放在状态机最前，仅消费一次标志，不影响其它状态的刷新逻辑。
    if consume_display_change():
        State_change = 1
        print('[切源同步] 投屏源已变更，重建下位机图像流会话(V1.83)')
    if LCD_Change_now != LCD_Change_use:
        LCD_Change_now = LCD_Change_use
        LCD_State(LCD_Change_now)
        State_change = 1
    if write_path1 == 1:
        Write_Flash_hex_fast(3826, Img_data_use)
        write_path1 = 0
        State_change = 1
    if write_path2 == 1:
        Write_Flash_Photo_fast(0, photo_path2)
        write_path2 = 0
        State_change = 1
    if write_path3 == 1:
        Write_Flash_hex_fast(3926, Img_data_use)
        write_path3 = 0
        State_change = 1
    if write_path4 == 1:
        Write_Flash_hex_fast(0, Img_data_use)
        write_path4 = 0
        State_change = 1
    if write_bg_flag == 1:
        # V1.61: 烧写 PC 状态底图到 4038 页（7 页 / 1600B），随后强制刷新重绘
        print('[底图回写] 开始烧写 ' + bg_file + ' -> 4038页 ...')
        Write_Flash_Photo_fast(4038, bg_file, filepath=bg_path)
        write_bg_flag = 0
        State_change = 1
        print('[底图回写] 烧写完成，切换到 PC状态 即可看到新底图')
    if write_font_flag == 1:
        # V1.61: 把生成的三段式时钟字库写到 3651~3798 页（148 页 / 37888B）
        # 段A 3651~3778=32×64 大字；段B 3779~3788=24×40 时/分；段C 3789~3798=16×27 秒
        print('[字库烧写] 开始写 三段式时钟字库(32×64/24×40/16×27) -> 3651~3798页 ...')
        if font_bin_data is not None:
            for _i in range(len(font_bin_data) // 256):
                Write_Flash_Page(3651 + _i, font_bin_data[_i * 256:_i * 256 + 256], 1)
            print('[字库烧写] 完成 %d 页，切到电子时钟即可见新字体' % (len(font_bin_data) // 256))
        write_font_flag = 0
        State_change = 1
    if time_out == 1:
        time_out = 0
        # V1.61 按键去抖：原始是"单次低于阈值即 key_on"，串口错位噪声
        # 会误触发。改为连续 3 次（0.6s）低于阈值才算真正按下，
        # 且高电平需连续 2 次才认定松开，杜绝状态自动乱跳。
        _adc_now = Read_ADC_CH(9)
        if _adc_now < ADC_det:
            _ADC_LOW_N[0] = _ADC_LOW_N[0] + 1
            _ADC_HIGH_N[0] = 0
        else:
            _ADC_HIGH_N[0] = _ADC_HIGH_N[0] + 1
            _ADC_LOW_N[0] = 0
        if _ADC_LOW_N[0] >= 3:
            if key_on == 0:
                key_eff = 1
            key_on = 1
        elif _ADC_HIGH_N[0] >= 2 and key_on == 1:
            key_on = 0
        if key_eff == 1:
            key_eff = 0
            State_machine = State_machine + 1
            if State_machine > 6:          # V1.61: 新增状态6电子计时
                State_machine = 0
            _ADC_LOW_N[0] = 0
            _ADC_HIGH_N[0] = 0
            print('[诊断] 按键切换状态 => 【%s】' % STATE_NAMES[State_machine])
            State_change = 1
            return None
        return None
    if State_machine == 0:
        show_gif()
        return None
    if State_machine == 1:
        show_PC_state(BLUE, BLACK)
        return None
    if State_machine == 2:
        # color_use / State_change 由 UI 线程的 _sync_ui 检测滑杆变化后更新
        show_PC_state(color_use, BLACK)
        return None
    if State_machine == 3:
        show_Photo1()
        return None
    if State_machine == 4:
        show_PC_time()
        return None
    if State_machine == 5:
        show_PC_Screen()
        return None
    if State_machine == 6:
        show_PC_timer()
        return None


# ==================== 模块入口 / 主循环 (按反汇编重建) ====================
def _main():
    global ADC_det, D, Device_State, Screen_Error, State_change, State_machine, Thread1, ser
    Device_State = 0
    State_change = 0
    State_machine = 0
    Screen_Error = 0
    D = 0
    ADC_det = 125
    # 各类运行标志初始化 (见常量区)
    Thread1 = threading.Thread(target=capture_loop_60fps, daemon=True)
    Thread2 = threading.Thread(target=UI_Page, daemon=True)
    TIM1()                      # 启动 0.2s 周期定时器 (time_out 翻转)
    try:
        Thread2.start()
    except:
        print('警告,无法创建用户界面')
    while True:
        D = D + 1
        if Thread2.is_alive() == False:
            _APP_RUNNING[0] = False
            _CAPTURE_STOP.set()
            sys.exit(0)
        # 兜底：设备逻辑任何未预见异常都不得终止主线程，
        # 否则状态机停摆、界面看似"无响应"（点按钮只改全局变量无人处理）。
        try:
            if Device_State == 0:
                Get_MSN_Device()
            elif Device_State == 1:
                MSN_Device_1_State_machine()
        except Exception as _e:
            import traceback
            # 完整堆栈写入日志区：真机断联时可精确定位到哪一行、哪个函数。
            print('[断联诊断] 设备逻辑异常 %s: %s\n%s' % (
                type(_e).__name__, _e, traceback.format_exc()))
            time.sleep(0.05)
        time.sleep(0.001)

if __name__ == '__main__':
    # 健壮性：某些环境（无头/Wine/非 UTF-8 终端）下 stdout 编码为 cp1252/ascii，
    # 中文日志 print 会抛 UnicodeEncodeError 导致程序崩溃。统一改为 UTF-8 并容错。
    try:
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        if hasattr(sys.stderr, 'reconfigure'):
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    # V1.61：必须在任何抓屏/窗口创建之前声明 DPI 感知，
    # 否则 ParsecVDisplay 虚拟屏分辨率会被 DPI 虚拟化、抓屏坐标偏移。
    _dpi_mode = _set_dpi_awareness()
    print('[DPI诊断] DPI感知模式=%s' % _dpi_mode)
    _log_dpi_info()
    _main()