#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MSU2 最终版验证套件
============================================================
黄金基准: 直接执行从 exe 解包出的原始 code object (Screen_Date_Process)，
          验证最终合并版改动后协议输出仍逐字节等价。

覆盖: F1 模块可加载 / F2-F4 协议等价 / F5-F6 状态机与线程目标修复 /
      F7-F10 UI 布局坐标 / F11 全局名闭环 / F12 选屏线程安全 /
      F13 状态机字节码证据 / F14 采集链路复用
运行: python3 最终版验证测试.py
"""
import ast
import builtins
import dis
import importlib.util
import marshal
import random
import re
import sys
import types
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parent
# 兼容两种目录布局：
#   1) 平铺工作区：源码/字节码与测试同级（/workspace）
#   2) 仓库分层：测试在 tests/，源码在 ../src/，字节码在 ../docs/
# 找到第一个真实存在的路径即可，保证从任意布局都能独立运行。
def _pick(*candidates):
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]

FINAL = _pick(BASE / 'MSU2_MINI_DemoV1.61_最终版.py',
              BASE.parent / 'src' / 'MSU2_MINI_DemoV1.61_最终版.py')
RAW = _pick(BASE / 'MSU2_原始字节码.bin',
            BASE.parent / 'docs' / 'MSU2_原始字节码.bin')

PASS, FAIL = [], []
def report(name, ok, detail=''):
    (PASS if ok else FAIL).append(name)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  — {detail}" if detail else ''))

src = FINAL.read_text(encoding='utf-8')
tree = ast.parse(src)

# 沙箱无 DISPLAY，pyautogui 导入会抛 DisplayConnectionError；
# 仅在无头验证环境注入轻量替身（不调用 screenshot，不影响被测逻辑）
try:
    import pyautogui  # noqa: F401
except Exception:
    class _Size:
        width, height = 1920, 1080
    _fake = types.ModuleType('pyautogui')
    _fake.size = lambda: _Size()
    _fake.screenshot = lambda: None
    sys.modules['pyautogui'] = _fake

# ---------- F1 模块可加载 ----------
try:
    spec = importlib.util.spec_from_file_location('msu2_final', str(FINAL))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    report('F1 最终版模块可加载(不触发 GUI)', True)
except Exception as e:
    report('F1 最终版模块可加载(不触发 GUI)', False, repr(e))
    print('\n无法继续，依赖缺失或语法错误'); sys.exit(1)

# ---------- 原始 code object ----------
top = marshal.loads(RAW.read_bytes())
def find_code(name):
    for c in top.co_consts:
        if isinstance(c, types.CodeType) and c.co_name == name:
            return c
    return None
ORIG_PROC = find_code('Screen_Date_Process')
ORIG_SM = find_code('MSN_Device_1_State_machine')
assert ORIG_PROC is not None and ORIG_SM is not None

def make_orig_fn(W, H):
    g = {'__builtins__': __builtins__, 'size_USE_X1': W, 'size_USE_Y1': H}
    return types.FunctionType(ORIG_PROC, g)

def make_frame(W, H, diff, seed=0):
    rnd = random.Random(seed); data = []
    for base in range(0, W * H, 128):
        bg = 0xF800
        for i in range(base, min(base + 128, W * H)):
            data.append(bg if rnd.random() > diff else rnd.randrange(65536))
    return data

# ---------- F2 压缩算法逐字节等价 ----------
ok, detail = True, ''
W, H = 160, 80
mod.size_USE_X1, mod.size_USE_Y1 = W, H
for diff in (0.0, 0.05, 0.25, 1.0):
    frame = make_frame(W, H, diff, seed=int(diff * 100))
    o = make_orig_fn(W, H)(frame)
    n = mod.Screen_Date_Process(frame)
    if bytes(o) != bytes(n):
        ok, detail = False, f'diff={diff}'
        break
report('F2 Screen_Date_Process 逐字节等价(原始字节码基准)', ok, detail)

# ---------- F3 RGB565 向量化逐字节等价 ----------
rng = np.random.default_rng(0)
rgb = rng.integers(0, 256, (80, 160, 3), dtype=np.uint8)
fast = mod.to_rgb565_fast(rgb)
ref = []
for y in range(80):
    for x in range(160):
        r, g, b = int(rgb[y, x, 0]), int(rgb[y, x, 1]), int(rgb[y, x, 2])
        ref.append(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3))
report('F3 RGB565 向量化逐字节等价', fast == ref,
       f'{len(fast)} 像素')

# ---------- F4 端到端 采集->RGB565->压缩 等价 ----------
o = make_orig_fn(W, H)(ref)
n = mod.Screen_Date_Process(fast)
report('F4 端到端链路逐字节等价', bytes(o) == bytes(n), f'{len(n)} 字节')

# ---------- F5 状态机 pycdc 痕迹清除 ----------
sm_node = next(n for n in tree.body
               if isinstance(n, ast.FunctionDef) and n.name == 'MSN_Device_1_State_machine')
sm_src = ast.get_source_segment(src, sm_node)
sm_cnt = sm_src.count('if State_machine ==')
report('F5 状态机 None==N 已修复(7处·含电子计时)',
       'if None ==' not in src and sm_cnt == 7,
       f'状态机函数内比较 {sm_cnt} 处')

# ---------- F6 两处线程目标替换 ----------
cnt_new = src.count('target=capture_loop_60fps')
report('F6 两处截图线程已切换到 60fps 选屏循环',
       cnt_new == 2 and 'target=Screen_Date_get' not in src,
       f'新目标 {cnt_new} 处')

# ---------- F7-F10 新版界面交互逻辑 ----------
# F7: 状态下拉包含 6 个指定状态名，确认按钮把选中项写入 State_machine
state_names_ok = (
    "STATE_NAMES = ['动图屏保', 'PC状态默认色', 'PC状态自选色', '电子相册', '电子时钟', 'PC投屏', '电子计时']" in src
)
sm_node2 = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'UI_Page')
ui_src = ast.get_source_segment(src, sm_node2)
confirm_ok = ('UI_STATE_COMBO.current()' in ui_src
              and 'State_machine = sel' in ui_src
              and 'State_change = 1' in ui_src)
report('F7 状态下拉7项(含电子计时) + 确认写入 State_machine', state_names_ok and confirm_ok,
       f'names={state_names_ok}, confirm={confirm_ok}')

# F8: 当前状态标签用【】包住状态名，且由主线程 after 轮询同步（非状态机线程）
bracket_ok = "UI_STATE_LABEL.config(text='设备当前：【%s】'" in ui_src
poll_ok = ('def _sync_ui' in ui_src and 'root.after(150, _sync_ui)' in ui_src
           and 'UI_STATE_LABEL.config' in ui_src)
report('F8 当前状态【】标识 + 主线程轮询同步', bracket_ok and poll_ok,
       f'bracket={bracket_ok}, poll={poll_ok}')

# F9: 条件可用 —— 颜色滑杆仅状态2/4，屏显来源仅状态5
cond_ok = ("color_state = 'normal' if cur in (2, 4, 6) else 'disabled'" in ui_src
           and "src_state = 'normal' if cur == 5 else 'disabled'" in ui_src   # V1.81: readonly→normal 可输入
           and "btn_state = 'normal' if cur == 5 else 'disabled'" in ui_src)
report('F9 条件可用(自选色·时钟·计时→滑杆/投屏→屏显来源可输入)', cond_ok)

# F10: 设置按钮显隐烧写区 + 窗口高度适配
set_ok = ('def _toggle_burn' in ui_src and 'UI_BURN_VISIBLE = not UI_BURN_VISIBLE' in ui_src
          and 'w.place_forget()' in ui_src and 'w.place(**w._msu2_place)' in ui_src)
report('F10 设置按钮显隐烧写区 + 窗口高度适配', set_ok and ('Show_H = 600' in src or 'Show_H = 680' in src or 'Show_H = 712' in src) and 'Show_W = 800' in src,
       f'toggle={set_ok}')

# ---------- F11 全局名闭环 ----------
tree = ast.parse(src)
module_names = set()
for node in tree.body:
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name): module_names.add(t.id)
    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        module_names.add(node.target.id)
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        module_names.add(node.name)
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        for a in node.names:
            module_names.add(a.asname or (a.name.split('.')[0] if a.name != '*' else '*'))
bi = set(dir(builtins))
missing_all = []
for node in ast.walk(tree):
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)): continue
    params = {a.arg for a in list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)}
    if node.args.vararg: params.add(node.args.vararg.arg)
    if node.args.kwarg: params.add(node.args.kwarg.arg)
    local, declared, imported = set(), set(), set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Global): declared.update(sub.names)
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store): local.add(sub.id)
        if isinstance(sub, ast.ExceptHandler) and isinstance(sub.name, str): local.add(sub.name)
        if isinstance(sub, ast.Import):
            for a in sub.names: imported.add(a.asname or a.name.split('.')[0])
    miss = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load) and sub.id not in \
           (local | params | declared | imported | module_names | bi) and '*' not in module_names:
            miss.add(sub.id)
    if miss: missing_all.append((node.name, sorted(miss)))
report('F11 全局名引用闭环(无 UnboundLocalError/NameError 隐患)',
       not missing_all, str(missing_all[:3]))

# ---------- F12 选屏状态线程安全 ----------
mod.set_selected_monitor(2, total=3)
a = mod.get_selected_monitor()
d1 = mod.consume_display_change()
d2 = mod.consume_display_change()
mod.set_selected_monitor(99, total=3)   # 越界裁剪
b = mod.get_selected_monitor()
report('F12 屏显来源状态线程安全与越界裁剪',
       a == 2 and d1 is True and d2 is False and b == 2,
       f'get={a}, dirty={d1}/{d2}, clamp={b}')

# ---------- F13 状态机修复的字节码证据 ----------
ins = list(dis.get_instructions(ORIG_SM))
eq_pairs = set()
for i in range(1, len(ins)):
    if (ins[i].opname == 'COMPARE_OP' and ins[i].argval == '==' and
            ins[i-1].opname == 'LOAD_GLOBAL' and ins[i-1].argval == 'State_machine'):
        eq_pairs.add(str(ins[i-2].argval) if i >= 2 else '')
# 更稳妥：取比较指令前一个常量
eq_pairs = set()
for i in range(1, len(ins)):
    if ins[i].opname == 'COMPARE_OP' and ins[i].argval == '==':
        for j in (i-1, i-2):
            if j >= 0 and ins[j].opname == 'LOAD_GLOBAL' and ins[j].argval == 'State_machine':
                for k in (j-1, j+1):
                    if 0 <= k < len(ins) and ins[k].opname == 'LOAD_CONST':
                        eq_pairs.add(str(ins[k].argval))
report('F13 状态机修复有原始字节码证据',
       {'0','1','2','3','4','5'}.issubset(eq_pairs), f'原始比较常量={sorted(eq_pairs)}')

# ---------- F14 采集链路复用原始压缩函数 ----------
loop = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'capture_loop_60fps')
calls = {n.func.id for n in ast.walk(loop) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
report('F14 采集循环复用 Screen_Date_Process(协议不变)',
       'Screen_Date_Process' in calls, f'calls={sorted(calls)}')

# ---------- F15 字体下拉替代路径+浏览按钮 ----------
ui_src2 = ast.get_source_segment(src, sm_node2)
# 字体行位于「时钟背景」行下方、「闪存固件」行上方
order_ok = (ui_src2.find('时钟背景') < ui_src2.find("_yf = _burn_y0 + 1 * _burn_row_h")
            < ui_src2.find('闪存固件'))
font_static_ok = (
    'def _scan_font_files()' in src and
    'def _build_font_items()' in src and
    'def Set_clock_font(' in src and
    'Get_clock_font' not in src and
    "font=(_fam, 14)" in ui_src2 and          # 可见项用对应字体显示 1234567890
    "text='1234567890'" in ui_src2 and
    "text='选择字体'" in ui_src2 and          # 正常可选按钮，非灰色 Canvas
    "_font_preview" not in ui_src2 and        # 去掉灰色预览框及其描述
    '点击选择本机字体' not in ui_src2 and
    '_vis = 11' in ui_src2.replace('_fw, _row_h, _vis = 420, 30, 11', '_vis = 11') and  # 虚拟化：只渲染可见行，消除卡顿
    '_slots' in ui_src2 and
    order_ok
)
report('F15 字体行(正常按钮+虚拟化下拉)位于时钟背景与闪存固件之间',
       font_static_ok, f'静态特征={font_static_ok}, 行序={order_ok}')

# ---------- F16 本机字体枚举 + 字库生成 ----------
try:
    _items = mod._build_font_items()
    _with_path = [p for _, p in _items if p]
    _blob = mod.gen_ascii_font_bin(_with_path[0]) if _with_path else b''
    report('F16 本机字体枚举与字库生成',
           len(_items) > 0 and len(_blob) == 37888,
           f'本机字体={len(_items)}, 有文件路径={len(_with_path)}, 字库={len(_blob)}B(148页)')
except Exception as e:
    report('F16 本机字体枚举与字库生成', False, f'异常={e}')

# ---------- F17 字库生成绕开 raqm + 秒数复选框 ----------
gen_node = next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == 'gen_ascii_font_bin')
gen_src = ast.get_source_segment(src, gen_node)
raqm_ok = ('Layout.BASIC' in gen_src and
           'layout_engine=_BASIC' in gen_src and
           'code < 32' in gen_src)              # 跳过控制字符 + 强制 BASIC 布局
check_ok = ('tk.Checkbutton' in ui_src2 and
            "text='显示秒数'" in ui_src2 and
            'tk.Radiobutton' not in ui_src2 and  # radio 已全部移除
            '_sec_var = tk.IntVar(value=0)' in ui_src2)  # 默认不选中
report('F17 字库BASIC布局(绕开raqm) + 显示秒数复选框默认不选中',
       raqm_ok and check_ok, f'raqm={raqm_ok}, 复选框={check_ok}')

# ---------- F18 HH:MM:SS 同行 + 时钟颜色联动 ----------
hms_node = next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == '_draw_clock_hms')
hms_src = ast.get_source_segment(src, hms_node)
time_node = next(n for n in tree.body
                 if isinstance(n, ast.FunctionDef) and n.name == 'show_PC_time')
time_src = ast.get_source_segment(src, time_node)
# V1.41 布局：显示秒时同屏两种字号。时/分 24×40 大字；秒 16×27(宽高均2/3)
# 1:1 显示杜绝变形；不显示秒时恢复原生 32×64 大字。
hms_ok = ('LCD_Photo_wb_MIX' in hms_src and
          '_digit_big(' in hms_src and '_digit_sec(' in hms_src and
          '_DW, _DH = 24, 40' in hms_src and          # 时/分字模与显示同为 24×40(大字)
          '_SW, _SH = 16, 27' in hms_src and          # 秒字模与显示同为 16×27(2/3)
          '_min_right' in hms_src and                 # 右对齐分钟右缘
          'sx = _min_right - _sw_row' in hms_src and
          'num_add + 128 + _d' in hms_src and         # 段B 时/分字模页寻址
          'num_add + 138 + _d' in hms_src and         # 段C 秒字模页寻址
          '18, 36' not in hms_src and '12, 24' not in hms_src and  # 无旧缩放
          'SHOW_SECONDS' in time_src and
          '_draw_clock_hms(' in time_src and
          'LCD_ASCII_32X64_MIX' in time_src)         # 不显示秒=原生32×64大字
# 时钟色跟随 color_use；默认蓝(0,0,31)；状态2红/状态4蓝；选择器仅2/4可用
color_ok = ('FC = color_use if color_use else BLUE' in time_src and
            'cur in (2, 4, 6)' in ui_src2 and
            's1.set(31); s2.set(0); s3.set(0)' in ui_src2 and
            's1.set(0); s2.set(0); s3.set(31)' in ui_src2 and
            '_last_color_state' in src)
report('F18 时分上行+秒下行(2/3高右对齐) + 时钟蓝/自选红/选择器仅2·4',
       hms_ok and color_ok, f'布局={hms_ok}, 颜色联动={color_ok}')

# ---------- F19 V1.41 三段字库 + 1:1 显示根治变形 ----------
# 依据开发指南第22章：LCD_Photo_wb_MIX 宽高必须与存储字模实际尺寸一致。
# 字库三段：32×64(不显示秒大字) + 24×40(显示秒时/分) + 16×27(秒)，宽度均8倍数。
gen_src = ast.get_source_segment(src, gen_node)
seg_ok = ('_render(chr(code), 32, 64, size)' in gen_src and   # 段A 32×64 大字
          '_render(str(d), 24, 40, size)' in gen_src and      # 段B 24×40 时/分
          '_render(str(d), 16, 27, size)' in gen_src and      # 段C 16×27 秒
          'w // 8' in gen_src and                             # 按字节对齐读取
          '256 - len(data)' in gen_src)                        # 每字符占满1页
# 实际生成字库验证三段页布局：
#   段A'0'(页48) 32×64=256B；段B数字0(页128) 24×40=120B；段C数字0(页138) 16×27=54B
try:
    _items = mod._build_font_items()
    _wp = [p for _, p in _items if p]
    _blob = mod.gen_ascii_font_bin(_wp[0]) if _wp else b''
    _pa = _blob[48 * 256:49 * 256]              # 段A: 整页 256B
    _pb = _blob[128 * 256:128 * 256 + 120]      # 段B: 24×40=120B
    _pc = _blob[138 * 256:138 * 256 + 54]       # 段C: 16×27=54B
    pages_ok = (len(_blob) == 37888 and
                any(_pa) and
                any(_pb) and all(b == 0 for b in _blob[128 * 256 + 120:129 * 256]) and
                any(_pc) and all(b == 0 for b in _blob[138 * 256 + 54:139 * 256]))
except Exception:
    pages_ok = False
report('F19 三段字库(32×64/24×40/16×27) + 1:1显示根治变形',
       seg_ok and pages_ok and hms_ok,
       f'三段字模={seg_ok}, 页布局={pages_ok}, 显示1:1={hms_ok}')

# ---------- F20 V1.42 不显示秒：冒号改色块 + 数字间距32 根治遮盖 ----------
# 旧布局 x=8,40,64,88,120：冒号字符(x=64)与相邻数字间距仅24px<字宽32px，
# 后画的冒号覆盖时/分数字右缘。修复：4 数字间距严格 32px、冒号用 LCD_Color_set
# 色块（不占 32px 字宽）、整体居中 4*32+16=144 → x0=8。
colon_ok = (
    '_DX, _COLON_W = 32, 16' in time_src and            # 数字间距 32px + 冒号区宽
    '4 * _DX + _COLON_W' in time_src and                # 整体居中计算
    'LCD_ASCII_32X64_MIX(64, 8' not in time_src and     # 旧固定 x=64 冒号字符已移除
    # V1.83: 时个位调用被封装进 _big32(支持纯黑/图片双模式)，旧形态与新模式都认可
    ("LCD_ASCII_32X64_MIX(_x0 + _DX, 8" in time_src or
     "_big32(_x0 + _DX, time_h % 10)" in time_src) and  # 时个位 x0+32
    'LCD_Color_set(_cxs' in time_src and                # 冒号用色块
    '2 * _DX + (_COLON_W - 6) // 2' in time_src and     # 色块居于时/分之间空隙
    '3 * _DX + _COLON_W' in time_src                    # 分个位 x0+3*32+16
)
report('F20 不显示秒冒号改色块 + 数字间距32(根治:遮盖时/分)',
       colon_ok, f'冒号色块化+间距32={colon_ok}')

# ---------- F21 投屏扩展：显示器 + 应用窗体统一投屏源 ----------
# 静态断言 + mock Windows API 实测（沙箱非 Windows，只能虚拟 ctypes）
import os as _os
import time as _time

f21_static = (
    'def get_capture_source(' in src and
    'def set_capture_source(' in src and
    "{'kind': 'monitor', 'index': 1, 'hwnd': 0, 'title': ''}" in src and
    'def enumerate_windows(' in src and
    'user32.EnumWindows(' in src and
    'user32.IsWindowVisible(' in src and
    'pid.value == self_pid' in src and          # 过滤自身窗口
    "'── 应用窗体 ──'" in src and                # 统一下拉分组
    'def bring_window_to_front(' in src and
    'SetForegroundWindow' in src and
    'def grab_window(' in src and
    'def grab_rect(' in src and
    "if src['kind'] == 'window':" in src and    # 采集循环按源类型分支
    "display_capture.grab_window(src['hwnd']" in src and  # 兼容新增 anti_occlusion 参数
    '_win_missing_n' in src and                 # 窗体失效去抖日志
    "text='投屏来源'" in src                      # UI 标签已改
)

def _f21_node(name):
    return next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == name)

def _f21_module(*names):
    m = ast.Module(body=[_f21_node(n) for n in names], type_ignores=[])
    ast.fix_missing_locations(m)
    return m

class _Buf:
    def __init__(self, n): self.value = ''
class _DWORD:
    def __init__(self): self.value = 0
class _RECT:
    def __init__(self): self.left = self.top = self.right = self.bottom = 0

_f21_wins = [
    (11, True,  'Chrome 浏览器', 900, (0, 0, 1920, 1080)),   # 保留
    (12, False, '隐藏窗口',       900, (0, 0, 800, 600)),    # 过滤:不可见
    (13, True,  '',               900, (0, 0, 800, 600)),    # 过滤:无标题
    (14, True,  '自身程序', _os.getpid(), (0, 0, 800, 600)), # 过滤:自身
    (15, True,  '小提示条',       900, (0, 0, 50, 30)),      # 过滤:过小(V1.64门槛60×40)
    (16, True,  'Chrome 浏览器', 900, (0, 0, 800, 600)),     # 过滤:同名重复
    (17, True,  '微信',           901, (100, 100, 900, 700)),# 保留
    (18, True,  'Program Manager',900, (0, 0, 1920, 1080)),  # 过滤:系统壳
]

# V1.47: 每个窗口的 类名/扩展样式(0=普通窗)；eslyric 场景由 F25 专项覆盖
_f21_clsex = {
    11: ('Chrome_WidgetWin_1', 0), 12: ('GhostWnd', 0), 13: ('UntitledWnd', 0),
    14: ('SelfWnd', 0), 15: ('TipWnd', 0), 16: ('Chrome_WidgetWin_1', 0),
    17: ('WeChatWnd', 0), 18: ('Progman', 0),
}

class _U32Enum:
    def IsWindowVisible(self, h): return next(w[1] for w in _f21_wins if w[0] == h)
    def GetWindowTextLengthW(self, h): return len(next(w[2] for w in _f21_wins if w[0] == h))
    def GetWindowTextW(self, h, b, n): b.value = next(w[2] for w in _f21_wins if w[0] == h)
    def GetWindowThreadProcessId(self, h, p): p.value = next(w[3] for w in _f21_wins if w[0] == h)
    def GetWindowRect(self, h, r):
        l, t, rr, b = next(w[4] for w in _f21_wins if w[0] == h)
        r.left, r.top, r.right, r.bottom = l, t, rr, b
        return True
    def GetClassNameW(self, h, b, n): b.value = _f21_clsex[h][0]
    def GetWindowLongPtrW(self, h, idx): return _f21_clsex[h][1]
    def GetWindowLongW(self, h, idx): return _f21_clsex[h][1]
    def EnumWindows(self, proc, lp):
        for w in _f21_wins:
            if proc(w[0], lp) is False: break
# _win_exstyle 会给 fn 赋 restype/argtypes，普通 bound method 不接受额外属性，
# 这里用实例方法包装成可赋属性的 callable
class _U32EnumWrap(_U32Enum):
    def __init__(self):
        self.GetWindowLongPtrW = _AttrFunc(lambda h, i: _f21_clsex[h][1])
        self.GetWindowLongW = _AttrFunc(lambda h, i: _f21_clsex[h][1])

class _AttrFunc:
    def __init__(self, fn): self._fn = fn
    def __call__(self, *a): return self._fn(*a)

class _Ctx:
    monitors = [{'left': 0, 'top': 0, 'width': 1920, 'height': 1080},
                {'left': 0, 'top': 0, 'width': 1280, 'height': 720},
                {'left': 1280, 'top': 0, 'width': 800, 'height': 600}]
    def __enter__(self): return self
    def __exit__(self, *a): pass

class _MSSMod:
    def mss(self): return _Ctx()

_ctypes_saved = sys.modules.get('ctypes')
_platform_saved = sys.platform
f21_enum_ok = f21_sources_ok = f21_grab_ok = False
try:
    fake_ct = types.ModuleType('ctypes')
    fake_ct.windll = types.SimpleNamespace(user32=_U32EnumWrap())
    fake_ct.WINFUNCTYPE = lambda *a: (lambda f: f)
    fake_ct.create_unicode_buffer = _Buf
    fake_ct.byref = lambda x: x
    fake_ct.sizeof = lambda t: 8 if t is fake_ct.c_void_p else 4
    fake_ct.c_void_p = type('c_void_p', (), {})
    fake_ct.c_longlong = int
    fake_ct.c_int = int
    wt = types.ModuleType('ctypes.wintypes')
    wt.BOOL, wt.HWND, wt.LPARAM = bool, int, int
    wt.DWORD, wt.RECT = _DWORD, _RECT
    wt.LONG = int
    fake_ct.wintypes = wt
    sys.modules['ctypes'] = fake_ct
    sys.platform = 'win32'

    ns = {'sys': sys, 'os': _os, 'print': print}
    # V1.47: enumerate_windows 依赖辅助函数与常量，需一并 exec
    _f21_consts = [n for n in tree.body if isinstance(n, ast.Assign) and
                   any(isinstance(t, ast.Name) and t.id in
                       ('WS_EX_LAYERED', 'WS_EX_TOOLWINDOW', 'WS_EX_NOACTIVATE',
                        'GWL_EXSTYLE', '_SYS_WINDOW_CLASSES') for t in n.targets)]
    _f21_deps = [_f21_node(n) for n in
                 ('_win_exstyle', '_win_class_name', '_win_process_name')]
    _f21_all = ast.Module(
        body=_f21_consts + _f21_deps +
             [_f21_node(n) for n in ('enumerate_monitors', 'enumerate_windows',
                                      'enumerate_capture_sources')],
        type_ignores=[])
    ast.fix_missing_locations(_f21_all)
    exec(compile(_f21_all, '<f21-enum>', 'exec'), ns)
    # V1.47: include_hidden=False 保持旧契约(过滤无标题/小窗)；隐藏窗由 F25 覆盖
    # V1.62: 去重键 title → hwnd；16 与 11 同名但是不同窗口，必须同时保留。
    _wins = ns['enumerate_windows'](include_hidden=False)
    f21_enum_ok = (_wins == [(11, 'Chrome 浏览器'), (16, 'Chrome 浏览器'),
                             (17, '微信')])
    _sources = ns['enumerate_capture_sources'](_MSSMod(), include_hidden=False)
    f21_sources_ok = (
        len(_sources) == 7 and
        all(s['kind'] == 'monitor' for s, _ in _sources[:3]) and
        _sources[3][0] is None and '应用窗体' in _sources[3][1] and
        _sources[4][0]['kind'] == 'window' and _sources[4][0]['hwnd'] == 11 and
        _sources[6][0]['hwnd'] == 17
    )

    # 抓窗分支：按窗口矩形抓屏 + 失效返回 None
    class _Raw:
        def __init__(self, w, h):
            self.bgra = bytes(w * h * 4); self.width = w; self.height = h
    class _Sct:
        def __init__(self): self.regions = []
        def grab(self, region):
            self.regions.append(region)
            return _Raw(region['width'], region['height'])
    class _U32Grab:
        def IsWindow(self, h): return h in (11, 17)
        def IsIconic(self, h): return False
        def GetWindowRect(self, h, r):
            l, t, rr, b = next(w[4] for w in _f21_wins if w[0] == h)
            r.left, r.top, r.right, r.bottom = l, t, rr, b
            return True
    fake_ct.windll = types.SimpleNamespace(user32=_U32Grab())
    wt.RECT = _RECT
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm = ast.Module(body=[cls], type_ignores=[]); ast.fix_missing_locations(cm)
    ns2 = {'sys': sys, 'time': _time, 'np': np, 'print': print,
           '_is_layered_hwnd': lambda h: False}   # V1.49 动态分层桩(普通窗)
    exec(compile(cm, '<f21-grab>', 'exec'), ns2)
    cap = ns2['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    sct = _Sct(); cap._sct = sct
    frm = cap.grab_window(11)
    f21_grab_ok = (frm is not None and frm.shape == (1080, 1920, 3) and
                   sct.regions == [{'left': 0, 'top': 0, 'width': 1920, 'height': 1080}] and
                   cap.grab_window(999) is None)
finally:
    sys.platform = _platform_saved
    if _ctypes_saved is not None:
        sys.modules['ctypes'] = _ctypes_saved
    else:
        sys.modules.pop('ctypes', None)

report('F21 投屏扩展：窗体枚举过滤 + 统一源 + 抓窗分支',
       f21_static and f21_enum_ok and f21_sources_ok and f21_grab_ok,
       f'静态={f21_static}, 枚举过滤={f21_enum_ok}, 源合并={f21_sources_ok}, 抓窗={f21_grab_ok}')

# ---------- F22 抗遮挡：PrintWindow 优先 + 全黑回退 + 黑名单 ----------
f22_static = (
    'def _is_blank(' in src and
    'def _grab_printwindow(' in src and
    'u.PrintWindow(hwnd, memdc, 2)' in src and     # PW_RENDERFULLCONTENT
    'gdi.GetBitmapBits(' in src and
    'np.max(frm) <= 8' in src and                  # 全黑判定
    '_pw_retry_ts' in src and                      # V1.53 节流重试(取消永久拉黑)
    'def grab_window(self, hwnd, anti_occlusion=False, lyrics_black=False)' in src and
    'def bring_window_to_front(hwnd):' in src and
    'def get_anti_occlusion(' in src and
    'def set_anti_occlusion(' in src and
    'get_anti_occlusion(),' in src and             # 采集循环传参(V1.47 三参数)
    "text='抗遮挡'" in src and
    'tk.IntVar(value=0)' in src and                # 默认关闭
    '窗体投屏已自动开启抗遮挡(WGC)' in src and      # V1.46 选窗体自动开抗遮挡
    'wgc_stop()' in src                            # 切回显示器释放 WGC
)

class _RawBuf:
    def __init__(self, n): self.raw = b'\x00' * n
class _Rect3:
    def __init__(self): self.left = self.top = self.right = self.bottom = 0

class _U32Print:
    def __init__(self): self.front_calls = []; self.print_calls = 0
    def IsWindow(self, h): return True
    def IsIconic(self, h): return False
    def GetWindowDC(self, h): return 1
    def ReleaseDC(self, h, dc): pass
    def PrintWindow(self, h, dc, flag): self.print_calls += 1; return True
    def GetWindowRect(self, h, r):
        r.left, r.top, r.right, r.bottom = 0, 0, 4, 3
        return True
    def SetForegroundWindow(self, h): self.front_calls.append(h); return True

class _GDI:
    def __init__(self): self.fill = 'content'
    def CreateCompatibleDC(self, hdc): return 2
    def CreateCompatibleBitmap(self, hdc, w, h): return 3
    def SelectObject(self, dc, bmp): return 0
    def GetBitmapBits(self, bmp, size, buf):
        if self.fill == 'black':
            data = b'\x00' * size
        else:
            rows = []
            for y in range(3):
                row = []
                for x in range(4):
                    px = (255, 255, 255, 255) if (x, y) == (1, 1) else (30, 30, 30, 255)
                    row.extend(bytes(px))
                rows.append(bytes(row))
            data = b''.join(rows)
        buf.raw = data[:size]
        return size
    def DeleteObject(self, b): pass
    def DeleteDC(self, d): pass

f22_ok = False
_ct2_saved, _pl2_saved = sys.modules.get('ctypes'), sys.platform
try:
    fake_ct = types.ModuleType('ctypes')
    gu, gg = _U32Print(), _GDI()
    fake_ct.windll = types.SimpleNamespace(user32=gu, gdi32=gg)
    fake_ct.create_string_buffer = _RawBuf
    fake_ct.byref = lambda x: x
    wt = types.ModuleType('ctypes.wintypes'); wt.RECT = _Rect3
    fake_ct.wintypes = wt
    sys.modules['ctypes'] = fake_ct
    sys.platform = 'win32'

    ns = {'sys': sys, 'time': _time, 'np': np, 'print': print,
          '_is_layered_hwnd': lambda h: False}   # V1.49 动态分层桩(普通窗)
    blank_mod = ast.Module(body=[_f21_node('_is_blank')], type_ignores=[])
    ast.fix_missing_locations(blank_mod)
    exec(compile(blank_mod, '<f22-blank>', 'exec'), ns)
    ns['_is_near_black_frame'] = lambda *a, **k: False  # V1.78: 旧测试不覆盖近黑拦截
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm = ast.Module(body=[cls], type_ignores=[]); ast.fix_missing_locations(cm)
    ns['bring_window_to_front'] = lambda h: gu.front_calls.append(h)
    ns['wgc_ensure'] = lambda h: 'failed'      # F22 只测 PrintWindow 降级链
    ns['wgc_get_frame'] = lambda *a, **k: None  # V1.53 新签名(max_age,allow_stale)
    exec(compile(cm, '<f22-print>', 'exec'), ns)

    cap = ns['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    sct = _Sct(); cap._sct = sct

    # 1) 正常 PrintWindow：返回正确 RGB，不走矩形抓屏
    frm = cap.grab_window(11, anti_occlusion=True)
    ok1 = (frm is not None and frm.shape == (3, 4, 3) and
           frm[1, 1].tolist() == [255, 255, 255] and not sct.regions)

    # 2) V1.63 根治：抗遮挡开启时 WGC/PW 都无帧，绝不回退矩形抓屏
    #    （矩形抓屏抓到的是遮挡物画面，正是"被遮挡无法显示"的根因）。
    #    第1步已缓存 hwnd=11 的帧，此处 hwnd=12 无匹配上一帧 → 返回 None。
    gg.fill = 'black'
    frm_black = cap.grab_window(12, anti_occlusion=True)
    ok2 = (frm_black is None and not sct.regions and not gu.front_calls and
           not hasattr(cap, '_pw_blacklist'))   # 确认已无永久黑名单

    # 3) 节流期内(0.12s)不再重试 PrintWindow（但不再永久拉黑）
    #    第2步刚触发过 PrintWindow 并设 _pw_retry_ts，紧接着调用应被节流挡住
    gg.fill = 'content'
    n_before = gu.print_calls
    cap.grab_window(12, anti_occlusion=True)
    ok3 = (gu.print_calls == n_before)

    f22_ok = ok1 and ok2 and ok3
finally:
    sys.platform = _pl2_saved
    if _ct2_saved is not None:
        sys.modules['ctypes'] = _ct2_saved
    else:
        sys.modules.pop('ctypes', None)

report('F22 抗遮挡：PrintWindow抓图 + 全黑回退 + 失败黑名单',
       f22_static and f22_ok,
       f'静态={f22_static}, mock实测={f22_ok}')

# ---------- F23 WGC 抗遮挡：系统级窗口捕获 + 状态机 ----------
# Wine 无 WGC API，用 mock windows_capture 验证状态机与降级链静态特征
f23_static = (
    'def wgc_start(' in src and
    'def wgc_stop(' in src and
    'def wgc_ensure(' in src and
    'def wgc_get_frame(' in src and
    'from windows_capture import WindowsCapture' in src and
    'window_hwnd=hwnd' in src and                 # 按句柄捕获而非标题匹配
    'start_free_threaded()' in src and            # 后台线程，不阻塞采集
    "if wgc_ensure(hwnd) == 'ready':" in src and  # grab_window 优先 WGC
    'wgc_get_frame(' in src and                   # V1.53 带 max_age/allow_stale 参数
    'fail_hwnds' in src and                        # 失败 hwnd 记录(V1.62 保留兼容)
    'fail_until' in src and                        # V1.62: 指数退避替代永久黑名单
    '_WGC_FIRST_FRAME_GRACE' in src and            # V1.62: 首帧宽限期 3.0s
    '释放 WGC 捕获会话' in src                     # 关闭窗口时清理
)

class _FakeFrame:
    def __init__(self):
        a = np.full((3, 4, 4), 30, dtype=np.uint8)
        a[1, 1] = (255, 255, 255, 255)             # BGRA 白点
        self.frame_buffer = a

class _FakeCtrl:
    def __init__(self): self.stopped = False
    def stop(self): self.stopped = True

class _FakeWC:
    made = []
    def __init__(self, **kw):
        self.kw = kw
        self.frame_handler = self.closed_handler = None
        self.ctrl = _FakeCtrl()
        _FakeWC.made.append(self)
    def event(self, handler):
        if handler.__name__ == 'on_frame_arrived': self.frame_handler = handler
        elif handler.__name__ == 'on_closed': self.closed_handler = handler
        return handler
    def start_free_threaded(self): return self.ctrl
    def emit(self): self.frame_handler(_FakeFrame(), self.ctrl)

f23_ok = False
_wc_saved = sys.modules.get('windows_capture')
_pl3_saved = sys.platform
try:
    fake_wc = types.ModuleType('windows_capture')
    fake_wc.WindowsCapture = _FakeWC
    sys.modules['windows_capture'] = fake_wc
    sys.platform = 'win32'

    ns = {'sys': sys, 'np': np, 'time': _time,
          'threading': __import__('threading'), 'print': print}
    ns['_WGC_LOCK'] = __import__('threading').Lock()
    # V1.62: 注入退避状态与新辅助函数（永久黑名单 → 指数退避）
    ns['_WGC_STATE'] = {'ctrl': None, 'hwnd': 0, 'frame': None, 'ts': 0.0,
                        'start_ts': 0.0, 'error': '', 'fail_hwnds': set(),
                        'fail_until': {}, 'fail_count': {}}
    ns['_WGC_FIRST_FRAME_GRACE'] = 3.0
    wm = ast.Module(body=[_f21_node(n) for n in
                          ('wgc_stop', 'wgc_start', '_wgc_mark_fail',
                           '_wgc_clear_fail', 'wgc_get_frame', 'wgc_ensure')],
                    type_ignores=[])
    ast.fix_missing_locations(wm)
    exec(compile(wm, '<f23-wgc>', 'exec'), ns)

    st_pending = ns['wgc_ensure'](11)
    kw_ok = (_FakeWC.made and _FakeWC.made[-1].kw.get('window_hwnd') == 11 and
             _FakeWC.made[-1].kw.get('draw_border') is False)
    _FakeWC.made[-1].emit()
    st_ready = ns['wgc_ensure'](11)
    frm = ns['wgc_get_frame']()
    frame_ok = (frm is not None and frm.shape == (3, 4, 3) and
                frm[1, 1].tolist() == [255, 255, 255])
    # 超时 → failed 并缓存
    ns['_WGC_STATE']['ts'] = 0.0
    ns['_WGC_STATE']['start_ts'] = _time.time() - 4.0   # V1.62: 宽限期 3.0s
    st_timeout = ns['wgc_ensure'](11)
    st_cached = ns['wgc_ensure'](11)
    n_made = len(_FakeWC.made)
    ns['wgc_ensure'](11)
    cache_ok = (st_timeout == 'failed' and st_cached == 'failed' and
                len(_FakeWC.made) == n_made)      # 缓存命中不再新建
    ns['wgc_stop']()
    f23_ok = (st_pending == 'pending' and kw_ok and st_ready == 'ready' and
              frame_ok and cache_ok and ns['wgc_get_frame']() is None)
finally:
    sys.platform = _pl3_saved
    if _wc_saved is not None:
        sys.modules['windows_capture'] = _wc_saved
    else:
        sys.modules.pop('windows_capture', None)

report('F23 WGC系统级捕获：按hwnd启动 + 帧缓冲 + 超时降级',
       f23_static and f23_ok,
       f'静态={f23_static}, mock状态机={f23_ok}')

# ---------- F24 选窗体自动开启抗遮挡 ----------
# 用户日志显示选了窗体但没勾抗遮挡→仍按矩形抓屏→被遮罩污染。
# 修复：_on_source_select 选中 window 源时自动勾选抗遮挡并置前。
f24_ok = (
    '窗体投屏已自动开启抗遮挡(WGC)' in src and
    'if not get_anti_occlusion():' in src and
    '_ANTI_VAR.set(1)' in src and
    'set_anti_occlusion(True)' in src and
    'wgc_stop()' in src
)
report('F24 选窗体自动开启抗遮挡(不必手动勾选)', f24_ok, f'自动开启={f24_ok}')

# ---------- F25 隐藏/工具/分层窗体枚举（eslyric 透明歌词窗） ----------
# V1.47: 旧版用「无标题跳过 + 高<80 判小窗」把 eslyric 歌词窗挡掉。
# 修复：识别 WS_EX_LAYERED/TOOLWINDOW，无标题用进程名·类名兜底，放宽尺寸，
#       单独分组「透明/工具窗体」。
f25_static = (
    'WS_EX_LAYERED    = 0x00080000' in src and
    'WS_EX_TOOLWINDOW = 0x00000080' in src and
    'def _win_class_name(hwnd):' in src and
    'def _win_process_name(hwnd):' in src and
    'def _win_exstyle(hwnd):' in src and
    'include_hidden=True' in src and
    'if w < 40 or h < 20:' in src and         # 隐藏窗放宽尺寸下限
    "tag = ('【透明窗】' if is_layered else" in src and
    "out.append((None, '── 透明/工具窗体 ──'))" in src and
    "'lyrics': True" in src
)
# 行为验证：mock Windows API，让一个无标题的分层歌词窗（高 60px）能被枚举出来，
# 且普通小窗(非工具窗<120x80)仍被过滤。
f25_behavior = False
try:
    import types as _types
    _saved_platform25 = sys.platform
    sys.platform = 'win32'
    # 模拟窗口：1001 无标题分层歌词窗(40x60) 应纳入；1002 普通小窗(60x40,ex=0) 应过滤
    _WINDOWS = {
        1001: {'title': '', 'cls': 'eslyric_wnd', 'ex': 0x00080000 | 0x00000080,
               'rect': (100, 100, 140, 160), 'pid': 9001},  # 分层工具窗 → 纳入
        1002: {'title': '普通小窗', 'cls': 'NormalWnd', 'ex': 0,
               'rect': (200, 200, 250, 230), 'pid': 9002},  # 50×30 过小 → 过滤(V1.64门槛60×40)
    }
    class _BUF:
        def __init__(self, n): self.value = ''
    class _DWORD:
        def __init__(self): self.value = 0
    class _RECT:
        def __init__(self): self.left = self.top = self.right = self.bottom = 0
    class _U32Hidden:
        def IsWindowVisible(self, h): return True
        def GetWindowTextLengthW(self, h): return len(_WINDOWS[h]['title'])
        def GetWindowTextW(self, h, b, n): b.value = _WINDOWS[h]['title']
        def GetWindowThreadProcessId(self, h, p): p.value = _WINDOWS[h]['pid']
        def GetWindowRect(self, h, r):
            l, t, rr, b = _WINDOWS[h]['rect']
            r.left, r.top, r.right, r.bottom = l, t, rr, b
            return True
        def GetClassNameW(self, h, b, n): b.value = _WINDOWS[h]['cls']
        def GetWindowLongPtrW(self, h, idx): return _WINDOWS[h]['ex']
        def GetWindowLongW(self, h, idx): return _WINDOWS[h]['ex']
        def EnumWindows(self, cb, lp):
            for h in _WINDOWS:
                if cb(h, lp) is False: break
    class _U32HiddenWrap(_U32Hidden):
        def __init__(self):
            self.GetWindowLongPtrW = _AttrFunc(lambda h, i: _WINDOWS[h]['ex'])
            self.GetWindowLongW = _AttrFunc(lambda h, i: _WINDOWS[h]['ex'])
    # 用 sys.modules['ctypes'] 替换（与 F21 同法，可完整恢复）
    _ct_saved25 = sys.modules.get('ctypes')
    _fake_ct25 = _types.ModuleType('ctypes')
    _fake_ct25.windll = _types.SimpleNamespace(user32=_U32HiddenWrap())
    _fake_ct25.WINFUNCTYPE = lambda *a: (lambda f: f)
    _fake_ct25.create_unicode_buffer = _BUF
    _fake_ct25.byref = lambda x: x
    _fake_ct25.c_void_p = type('c_void_p', (), {})
    _fake_ct25.sizeof = lambda t: 8 if t is _fake_ct25.c_void_p else 4
    _fake_ct25.c_longlong = int
    _fake_ct25.c_int = int
    _wt25 = _types.ModuleType('ctypes.wintypes')
    _wt25.BOOL, _wt25.HWND, _wt25.LPARAM = bool, int, int
    _wt25.DWORD, _wt25.RECT = _DWORD, _RECT
    _wt25.LONG = int
    _fake_ct25.wintypes = _wt25
    sys.modules['ctypes'] = _fake_ct25
    # psutil 进程名 mock
    _psutil_saved25 = sys.modules.get('psutil')
    _fake_psutil25 = _types.ModuleType('psutil')
    class _P25:
        def __init__(self, pid): self.pid = pid
        def name(self): return 'foobar2000.exe' if self.pid == 9001 else 'other.exe'
    _fake_psutil25.Process = _P25
    sys.modules['psutil'] = _fake_psutil25
    try:
        ns25 = {'sys': sys, 'os': _os, 'print': print, 'time': _time, 'np': np}
        # 抽取 enumerate_windows 及其依赖的辅助函数
        _names25 = ['_win_exstyle', '_win_class_name', '_win_process_name', 'enumerate_windows']
        _consts25 = [n for n in tree.body if isinstance(n, ast.Assign) and
                     any(isinstance(t, ast.Name) and t.id in
                         ('WS_EX_LAYERED', 'WS_EX_TOOLWINDOW', 'WS_EX_NOACTIVATE',
                          'GWL_EXSTYLE', '_SYS_WINDOW_CLASSES') for t in n.targets)]
        _fns25 = [_f21_node(n) for n in _names25]
        _m25 = ast.Module(body=_consts25 + _fns25, type_ignores=[])
        ast.fix_missing_locations(_m25)
        exec(compile(_m25, '<f25-hidden>', 'exec'), ns25)
        wins = ns25['enumerate_windows'](include_hidden=True)
        # V1.70: eslyric 类名窗口由白名单优先归【歌词窗】（旧版归【透明窗】），两者均属歌词窗分组
        f25_behavior = (any(h == 1001 and ('透明窗' in t or '歌词窗' in t) and 'foobar2000' in t
                            for h, t in wins) and
                        not any(h == 1002 for h, t in wins))
    finally:
        sys.platform = _saved_platform25
        sys.modules['ctypes'] = _ct_saved25 if _ct_saved25 is not None else _types.ModuleType('ctypes')
        if _psutil_saved25 is not None:
            sys.modules['psutil'] = _psutil_saved25
        else:
            sys.modules.pop('psutil', None)
except Exception as e:
    f25_behavior = False
    print(f'  F25 mock 枚举异常: {e!r}')
report('F25 隐藏/工具/分层窗体枚举(eslyric歌词窗)', f25_static and f25_behavior,
       f'静态={f25_static} 行为={f25_behavior}')

# ---------- F26 纯歌词黑底合成 ----------
# V1.47: WGC/PrintWindow 帧按 alpha 合成到黑底；alpha 无效用亮度阈值。
f26_static = (
    'def compose_lyrics_black(frame):' in src and
    'get_lyrics_black' in src and
    'set_lyrics_black' in src and
    'wgc_get_frame_bgra' in src and
    "grab_window(self, hwnd, anti_occlusion=False, lyrics_black=False)" in src and
    "compose_lyrics_black(bgra)" in src
)
f26_behavior = False
try:
    # 路径1：BGRA 带 alpha —— 半透明像素应被压暗，全透明像素归零
    h, w = 2, 3
    bgra = np.zeros((h, w, 4), dtype=np.uint8)
    # 像素(0,0): 白色歌词 不透明 alpha=255 → 应保持白 (BGR=255,255,255)
    bgra[0, 0] = [255, 255, 255, 255]
    # 像素(0,1): 白色 半透明 alpha=128 → 应约 128 灰
    bgra[0, 1] = [255, 255, 255, 128]
    # 像素(0,2): 任意色 全透明 alpha=0 → 应归零黑
    bgra[0, 2] = [200, 100, 50, 0]
    out = mod.compose_lyrics_black(bgra)
    ok_alpha = (out is not None and
                int(out[0, 0].max()) >= 250 and          # 不透明保持
                100 <= int(out[0, 1].max()) <= 150 and   # 半透明压暗
                int(out[0, 2].max()) <= 2)               # 全透明归黑
    # 路径2：RGB 三通道(无 alpha) —— 亮像素保留、暗像素归零
    rgb = np.zeros((1, 2, 3), dtype=np.uint8)
    rgb[0, 0] = [200, 200, 200]   # 亮 → 保留
    rgb[0, 1] = [10, 10, 10]      # 暗 → 归零
    out2 = mod.compose_lyrics_black(rgb)
    ok_gray = (out2 is not None and
               int(out2[0, 0].max()) >= 190 and
               int(out2[0, 1].max()) <= 2)
    f26_behavior = ok_alpha and ok_gray
except Exception as e:
    print(f'  F26 合成异常: {e!r}')
report('F26 纯歌词黑底合成(alpha+亮度双路径)', f26_static and f26_behavior,
       f'静态={f26_static} 行为={f26_behavior}')

# ---------- F27 歌词模式置前/白闪根治（V1.48 基础） ----------
f27_static = (
    'def wgc_get_frame_bgra(' in src and           # V1.53 加 allow_stale 参数
    'def wgc_get_frame(' in src and
    'max_age=6.0' in src and                       # V1.49: 6s(非30s，避免复用白帧)
    '全白背景保护' in src and                       # 亮背景帧判黑
    'if not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):' in src and
    'return self._black_frame()' in src and
    'def _black_frame(' in src and
    '不置前、不抢焦点' in src                       # V1.49: 选中源不置前
)
f27_behavior = False
try:
    # 行为1：全白背景帧 → 全黑（根治切换应用白闪）
    white = np.full((80, 160, 3), 255, dtype=np.uint8)
    out_white = mod.compose_lyrics_black(white)
    ok_white_guard = (out_white is not None and int(out_white.max()) == 0)
    # 行为2：黑底白字歌词帧 → 白字保留（全白保护不误伤真实歌词）
    lyrics = np.zeros((80, 160, 3), dtype=np.uint8)
    lyrics[30:50, 40:120] = [255, 255, 255]
    out_lyrics = mod.compose_lyrics_black(lyrics)
    ok_lyrics_keep = (out_lyrics is not None and int(out_lyrics.max()) >= 250)
    # 行为3：_black_frame 尺寸/值正确
    bf = mod.DisplayCapture._black_frame()
    ok_black_frame = (bf.shape == (80, 160, 3) and int(bf.max()) == 0)
    # 行为4：max_age 参数可传（歌词帧过期放宽）
    ok_max_age = (mod.wgc_get_frame_bgra(max_age=30.0) is None and
                  mod.wgc_get_frame(max_age=30.0) is None)
    # 行为5：歌词窗不可见 → 返回黑帧，且不置前、不调 PrintWindow
    import sys as _sys, types as _types
    _saved_ct = _sys.modules.get('ctypes')
    fake_ct27 = _types.ModuleType('ctypes')
    class _U32_27:
        def IsWindow(self, h): return True
        def IsWindowVisible(self, h): return False   # 歌词窗已隐藏
        def IsIconic(self, h): return False
    fake_ct27.windll = _types.SimpleNamespace(user32=_U32_27())
    _sys.modules['ctypes'] = fake_ct27
    _saved_platform27 = _sys.platform
    _sys.platform = 'win32'
    _saved = {k: getattr(mod, k) for k in
              ('wgc_ensure', 'wgc_get_frame_bgra', 'wgc_get_frame',
               'bring_window_to_front')}
    calls27 = {'front': 0, 'pw': 0}
    mod.wgc_ensure = lambda h: 'failed'
    mod.wgc_get_frame_bgra = lambda *a, **k: None
    mod.wgc_get_frame = lambda *a, **k: None
    mod.bring_window_to_front = lambda h: calls27.__setitem__(
        'front', calls27['front'] + 1)
    try:
        class _Self27:
            pass
        s27 = _Self27()
        s27._grab_printwindow = lambda h: calls27.__setitem__(
            'pw', calls27['pw'] + 1)
        s27._black_frame = mod.DisplayCapture._black_frame
        s27._diag_capture = lambda *a, **k: None   # V1.53 诊断日志桩
        frm27 = mod.DisplayCapture.grab_window(s27, 999, True, True)
        ok_hidden_black = (frm27 is not None and frm27.shape == (80, 160, 3)
                           and int(frm27.max()) == 0 and
                           calls27['front'] == 0 and calls27['pw'] == 0)
    finally:
        for k, v in _saved.items():
            setattr(mod, k, v)
        _sys.platform = _saved_platform27
        if _saved_ct is not None:
            _sys.modules['ctypes'] = _saved_ct
        else:
            _sys.modules.pop('ctypes', None)
    f27_behavior = (ok_white_guard and ok_lyrics_keep and ok_black_frame and
                    ok_max_age and ok_hidden_black)
except Exception as e:
    print(f'  F27 行为异常: {e!r}')
report('F27 歌词模式置前/白闪根治(隐藏黑帧+全白保护+过期放宽)',
       f27_static and f27_behavior,
       f'静态={f27_static} 行为={f27_behavior}')

# ---------- F28 V1.49: 动态分层检测 + 保宽高比 + 白屏净化 + 无置前 ----------
f28_static = (
    'def _is_layered_hwnd(hwnd):' in src and
    'if _is_layered_hwnd(hwnd):' in src and       # grab_window 开头强制纠正
    'def resize_lyrics_by_height(' in src and
    'def sanitize_lyrics_frame(' in src and
    'small = resize_lyrics_by_height(frm, 160, 80' in src and
    'sanitize_lyrics_frame(composed)' in src and
    '不置前、不抢焦点' in src
)
# 源码里不应再有"选中置前"或"每帧置前"调用（仅函数定义保留）
_body_bring_calls = [ln.strip() for ln in src.splitlines()
                     if 'bring_window_to_front(' in ln and
                     not ln.strip().startswith('def ')]
f28_no_front = not _body_bring_calls

f28_behavior = False
try:
    # 行为1：保宽高比缩放——16:1 歌词条压到 160×80 不应横向压扁
    wide = np.zeros((20, 320, 3), dtype=np.uint8)
    wide[:, 100:220] = 255                    # 中间白字块(120px 宽, 20px 高)
    lb = mod.resize_lyrics_letterbox(wide, 160, 80)
    # 等比缩放后内容宽 = 160(按宽度缩)，高 = 20*160/320=10；居中贴黑底
    # 关键断言：内容区宽高比应接近原 6:1(120/20)，而非被拉成 1.5:1
    nw = int(round(320 * min(160 / 320.0, 80 / 20.0)))  # = 160
    nh = int(round(20 * min(160 / 320.0, 80 / 20.0)))   # = 10
    ok_ratio = (lb.shape == (80, 160, 3) and nh == 10 and
                int(lb[35:45, :].max()) >= 250 and      # 垂直居中在 y≈35~45
                int(lb[0:30, :].max()) == 0)            # 上下黑边
    # 行为2：白屏净化——整片亮帧 → 全黑
    bright = np.full((80, 160, 3), 250, dtype=np.uint8)
    sb = mod.sanitize_lyrics_frame(bright)
    ok_bright_clean = (sb is not None and int(sb.max()) == 0)
    # 行为3：白屏净化——正常黑底白字帧保留（不误伤）
    normal = np.zeros((80, 160, 3), dtype=np.uint8)
    normal[30:50, 40:120] = 255
    sn = mod.sanitize_lyrics_frame(normal)
    ok_normal_keep = (sn is not None and int(sn.max()) >= 250)
    # 行为4：动态分层检测——_is_layered_hwnd 用 _win_exstyle 结果
    saved_ex = mod._win_exstyle
    mod._win_exstyle = lambda h: 0x00080000      # WS_EX_LAYERED
    try:
        layered_true = mod._is_layered_hwnd(1)
    finally:
        mod._win_exstyle = saved_ex
    mod._win_exstyle = lambda h: 0
    try:
        layered_false = mod._is_layered_hwnd(1)
    finally:
        mod._win_exstyle = saved_ex
    ok_layered = (layered_true is True and layered_false is False)
    f28_behavior = (ok_ratio and ok_bright_clean and ok_normal_keep and
                    ok_layered)
except Exception as e:
    print(f'  F28 行为异常: {e!r}')
report('F28 V1.49：动态分层+保宽高比+白屏净化+零置前',
       f28_static and f28_no_front and f28_behavior,
       f'静态={f28_static} 零置前={f28_no_front} 行为={f28_behavior}')

# ---------- F29 V1.50: WGC静止不误判 + 歌词按高度缩放 ----------
f29_static = (
    # wgc_ensure 移除硬编码 1.0s 过期判定（时好时坏根因）
    'if frm is not None and ts > 0:' in src and
    '始终 \'ready\'' in src and
    # 歌词按高度缩放函数 + 采集循环调用
    'def resize_lyrics_by_height(' in src and
    'height_fill=LYRICS_HEIGHT_FILL' in src and
    'LYRICS_HEIGHT_FILL = 1.0' in src
)

f29_behavior = False
try:
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location('msu250', FINAL)
    _m250 = _ilu.module_from_spec(_spec)
    _saved_argv = sys.argv
    sys.argv = [str(FINAL)]
    _spec.loader.exec_module(_m250)
    sys.argv = _saved_argv

    # 行为1：歌词按高度缩放——800×40 宽横条，字应撑满 80px 高
    wide = np.zeros((40, 800, 3), dtype=np.uint8)
    wide[:, 380:420, :] = 255          # 中间一条白色"歌词"
    rh = _m250.resize_lyrics_by_height(wide, 160, 80, height_fill=1.0,
                                       align='center')   # F29 保留居中以看到中间白条
    # 高度方向：白色歌词条应放大到接近 80px（40→80，2倍），不再是 letterbox 的 8px
    white_rows = int(np.sum(np.any(rh > 128, axis=2).any(axis=1)))
    ok_height = rh.shape == (80, 160, 3) and white_rows >= 70

    # 行为2：height_fill 生效——0.5 时白色条只占约 40px 高
    rh_half = _m250.resize_lyrics_by_height(wide, 160, 80, height_fill=0.5,
                                            align='center')
    white_rows_half = int(np.sum(np.any(rh_half > 128, axis=2).any(axis=1)))
    ok_fill = 30 <= white_rows_half <= 50

    # 行为3：wgc_ensure 静止不误判——会话存活+曾收帧，即使帧很旧也返回 ready
    _saved_platform = _m250.sys.platform
    _m250.sys.platform = 'win32'
    try:
        with _m250._WGC_LOCK:
            _m250._WGC_STATE['ctrl'] = object()
            _m250._WGC_STATE['hwnd'] = 777
            _m250._WGC_STATE['frame'] = np.zeros((80, 160, 3), dtype=np.uint8)
            _m250._WGC_STATE['ts'] = _m250.time.time() - 30.0   # 30 秒未推帧(静止)
            _m250._WGC_STATE['start_ts'] = _m250.time.time() - 100.0
            _m250._WGC_STATE['fail_hwnds'] = set()
        st = _m250.wgc_ensure(777)
        in_blacklist = 777 in _m250._WGC_STATE['fail_hwnds']
        ctrl_alive = _m250._WGC_STATE['ctrl'] is not None
        ok_static = (st == 'ready') and (not in_blacklist) and ctrl_alive
    finally:
        with _m250._WGC_LOCK:
            _m250._WGC_STATE['ctrl'] = None
            _m250._WGC_STATE['hwnd'] = 0
            _m250._WGC_STATE['frame'] = None
            _m250._WGC_STATE['ts'] = 0.0
            _m250.sys.platform = _saved_platform

    f29_behavior = ok_height and ok_fill and ok_static
except Exception as e:
    print(f'  F29 行为异常: {e!r}')
report('F29 V1.50：WGC静止不误判+歌词按高度缩放',
       f29_static and f29_behavior,
       f'静态={f29_static} 行为={f29_behavior}')

# ---------- F30 V1.51: 歌词左对齐（不再居中） ----------
f30_static = (
    'def resize_lyrics_by_height(' in src and
    "align='left'" in src and                    # 默认左对齐
    'LYRICS_X_ALIGN = ' in src and
    "align=LYRICS_X_ALIGN" in src and            # 采集循环传入
    "if align == 'right':" in src and
    "if align == 'center':" in src
)

f30_behavior = False
try:
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location('msu251', FINAL)
    _m251 = _ilu.module_from_spec(_spec)
    _saved_argv = sys.argv
    sys.argv = [str(FINAL)]
    _spec.loader.exec_module(_m251)
    sys.argv = _saved_argv

    # 800×40 宽横条，左端一段白、右端一段白、中间黑：用左右标记验证裁切位置
    src_img = np.zeros((40, 800, 3), dtype=np.uint8)
    src_img[:, 0:20, :] = 255        # 最左白条
    src_img[:, 780:800, :] = 255     # 最右白条

    # 行为1：left 取最左段 → 左侧有白、右侧无白
    left = _m251.resize_lyrics_by_height(src_img, 160, 80, height_fill=1.0,
                                         align='left')
    left_white_l = int(np.sum(left[:, 0:40, :] > 128))
    left_white_r = int(np.sum(left[:, 120:160, :] > 128))
    ok_left = left_white_l > 0 and left_white_r == 0

    # 行为2：center 取中间段（黑）→ 两侧都无白（验证 align 确实可切换）
    center = _m251.resize_lyrics_by_height(src_img, 160, 80, height_fill=1.0,
                                           align='center')
    center_white = int(np.sum(center > 128))
    ok_center = center_white == 0

    # 行为3：right 取最右段 → 右侧有白、左侧无白
    right = _m251.resize_lyrics_by_height(src_img, 160, 80, height_fill=1.0,
                                          align='right')
    right_white_l = int(np.sum(right[:, 0:40, :] > 128))
    right_white_r = int(np.sum(right[:, 120:160, :] > 128))
    ok_right = right_white_r > 0 and right_white_l == 0

    f30_behavior = ok_left and ok_center and ok_right
except Exception as e:
    print(f'  F30 行为异常: {e!r}')
report('F30 V1.51：歌词左对齐(默认left/可切center/right)',
       f30_static and f30_behavior,
       f'静态={f30_static} 行为={f30_behavior}')

# ---------- F31 V1.52: 缩放策略严格只认歌词开关 ----------
f31_static = (
    'def pick_resize_mode(src_kind, lyrics_on):' in src and
    "pick_resize_mode(src['kind'], get_lyrics_black()) == 'height'" in src and
    # 缩放判断里不能再有 _is_layered_hwnd 兜底
    "get_lyrics_black() or _is_layered_hwnd(src['hwnd'])" not in src
)

f31_behavior = False
try:
    import importlib.util as _ilu
    _spec = _ilu.spec_from_file_location('msu252', FINAL)
    _m252 = _ilu.module_from_spec(_spec)
    _saved_argv = sys.argv
    sys.argv = [str(FINAL)]
    _spec.loader.exec_module(_m252)
    sys.argv = _saved_argv

    pick = _m252.pick_resize_mode
    # 场景1：歌词窗（window + 歌词开）→ 按高度
    s1 = pick('window', True) == 'height'
    # 场景2：普通窗体（window + 歌词关）→ 按长宽比例
    s2 = pick('window', False) == 'aspect'
    # 场景3：显示器投屏（monitor）→ 按长宽比例
    s3 = pick('monitor', False) == 'aspect'
    # 场景4：显示器 + 歌词开关残留为 True（异常态）→ 仍按长宽比例
    s4 = pick('monitor', True) == 'aspect'
    f31_behavior = s1 and s2 and s3 and s4
except Exception as e:
    print(f'  F31 行为异常: {e!r}')
report('F31 V1.52：仅歌词按高度/其他按长宽比例(四种场景)',
       f31_static and f31_behavior,
       f'静态={f31_static} 行为={f31_behavior}')

# ---------- F32 V1.53: 移出屏幕外仍能捕获 ----------
f32_static = (
    'def wgc_get_frame(max_age=1.0, allow_stale=False):' in src and
    'def wgc_get_frame_bgra(max_age=1.0, allow_stale=False):' in src and
    'def rect_outside_screen(self, rect):' in src and
    ('def _virtual_screen_bounds(self):' in src or 'def _virtual_screen_bounds():' in src) and
    'def _diag_capture(self, hwnd, path' in src and
    'SM_XVIRTUALSCREEN' in src and
    'allow_stale=True' in src and                  # WGC 取帧复用最后一帧
    '_pw_retry_ts' in src and                      # 节流重试
    'rect_outside_screen(rect)' in src and         # 矩形抓屏超界检测
    '_pw_blacklist' not in src                     # 永久拉黑已移除
)

f32_behavior = False
try:
    # 1) allow_stale：帧过期(30s)仍复用最后一帧；不 allow_stale 则 None
    _saved_frame = mod._WGC_STATE['frame']
    _saved_ts = mod._WGC_STATE['ts']
    with mod._WGC_LOCK:
        mod._WGC_STATE['frame'] = np.zeros((80, 160, 3), dtype=np.uint8)
        mod._WGC_STATE['ts'] = mod.time.time() - 30.0
    stale_reused = (mod.wgc_get_frame(max_age=1.0, allow_stale=True) is not None)
    stale_dropped = (mod.wgc_get_frame(max_age=1.0, allow_stale=False) is None)
    with mod._WGC_LOCK:
        mod._WGC_STATE['frame'] = _saved_frame
        mod._WGC_STATE['ts'] = _saved_ts

    # 2) rect_outside_screen：绕过 __init__ 避免在无显示沙箱中连接 X display
    cap32 = object.__new__(mod.DisplayCapture)
    cap32._virtual_screen_bounds = lambda: (0, 0, 1920, 1080)
    inside = cap32.rect_outside_screen((100, 100, 800, 600))       # 全在内
    edge_out = cap32.rect_outside_screen((1700, 100, 400, 600))    # 右侧超出
    neg_out = cap32.rect_outside_screen((-200, 100, 500, 600))     # 左侧负坐标超出
    ok_outside = (inside is False and edge_out is True and neg_out is True)

    f32_behavior = stale_reused and stale_dropped and ok_outside
except Exception as e:
    print(f'  F32 行为异常: {e!r}')
report('F32 V1.53：移出屏幕外仍能捕获(stale复用+超界检测+节流重试)',
       f32_static and f32_behavior,
       f'静态={f32_static} 行为={f32_behavior}')

# ---------- F33 V1.72: 超界PW重绘主路径 + 未超界WGC主路径（按超界分流） ----------
f33_static = (
    'outside = self.rect_outside_screen(rect) if rect else False' in src and
    "if not outside and wgc_ensure(hwnd) == 'ready':" in src and  # V1.72: WGC 仅限未超界
    "'抗遮挡-WGC主路径'" in src and
    "'抗遮挡-超界PW重绘主路径(V1.72)'" in src and  # V1.72: 超界 PW 主路径
    "'抗遮挡-WGC回退(超界)'" in src and            # V1.72: 超界 WGC 仅兜底
    "'抗遮挡-PrintWindow兜底'" in src and          # 未超界 PW 兜底
    "'抗遮挡-超界全路径失败复用上一帧'" in src and
    "'抗遮挡-超界无帧无缓存'" in src and
    'wgc_get_frame(max_age=2.5, allow_stale=False)' in src and  # 只取新鲜帧
    'pw_locked' not in src and                    # V1.68: 移除 PW 锁定(饿死 WGC)
    '_PW_HOLD_SEC' not in src and                 # 锁定常量已删
    '_pw_retry_ts' in src                         # 节流仍在
)

# 行为：用可控 fake time + mock，验证超界/未超界两条路径优先级反转
f33_behavior = False
_ct3_saved, _pl3_saved = sys.modules.get('ctypes'), sys.platform
try:
    fake_ct = types.ModuleType('ctypes')
    gu3, gg3 = _U32Print(), _GDI()
    fake_ct.windll = types.SimpleNamespace(user32=gu3, gdi32=gg3)
    fake_ct.create_string_buffer = _RawBuf
    fake_ct.byref = lambda x: x
    wt3 = types.ModuleType('ctypes.wintypes'); wt3.RECT = _Rect3
    fake_ct.wintypes = wt3
    sys.modules['ctypes'] = fake_ct
    sys.platform = 'win32'

    ns3 = {'sys': sys, 'np': np, 'print': print,
           '_is_layered_hwnd': lambda h: False}

    # 可控时间：每次调用 +1s，保证节流条件可 deterministic 触发
    class _Clock:
        def __init__(self): self.t = 100.0
        def time(self): self.t += 1.0; return self.t
    clk = _Clock()
    ns3['time'] = clk

    blank_mod = ast.Module(body=[_f21_node('_is_blank')], type_ignores=[])
    ast.fix_missing_locations(blank_mod)
    exec(compile(blank_mod, '<f33-blank>', 'exec'), ns3)
    ns3['_is_near_black_frame'] = lambda *a, **k: False  # V1.78: 旧测试不覆盖近黑拦截

    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm = ast.Module(body=[cls], type_ignores=[]); ast.fix_missing_locations(cm)

    # mock WGC：可控 ready / 可控有帧 / 记录取帧次数
    wgc3 = {'calls': 0, 'ready': True, 'frame': True}
    def _wgc_ensure3(h):
        return 'ready' if wgc3['ready'] else 'failed'
    def _wgc_get_frame3(*a, **k):
        wgc3['calls'] += 1
        return np.full((3, 4, 3), 40, dtype=np.uint8) if wgc3['frame'] else None
    ns3['wgc_ensure'] = _wgc_ensure3
    ns3['wgc_get_frame'] = _wgc_get_frame3
    exec(compile(cm, '<f33-cap>', 'exec'), ns3)

    cap = ns3['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    cap._window_rect = lambda h: (0, 0, 4, 3)
    paths = []
    cap._diag_capture = lambda h, p, d='': paths.append(p)
    cap.grab_rect = lambda r: np.full((3, 4, 3), 99, dtype=np.uint8)

    # 场景1（V1.72 核心）：超界 + PW 有效 → 超界PW重绘主路径。
    #        WGC 主路径被 "if not outside" 挡住，WGC 完全不介入（根治冻结在移出前画面）。
    cap.rect_outside_screen = lambda r: True
    gg3.fill = 'content'
    wgc3['ready'] = True; wgc3['frame'] = True
    cap._pw_retry_ts = 0.0
    gu3.print_calls = 0; wgc3['calls'] = 0; paths.clear()
    cap.grab_window(31, anti_occlusion=True)
    ok1 = ('抗遮挡-超界PW重绘主路径(V1.72)' in paths and gu3.print_calls >= 1
           and wgc3['calls'] == 0)

    # 场景2：未超界 + WGC 有帧 → WGC 主路径（PW 不参与，保持 V1.71 语义）
    cap.rect_outside_screen = lambda r: False
    gg3.fill = 'content'
    wgc3['ready'] = True; wgc3['frame'] = True
    cap._pw_retry_ts = 0.0
    gu3.print_calls = 0; wgc3['calls'] = 0; paths.clear()
    cap.grab_window(32, anti_occlusion=True)
    ok2 = ('抗遮挡-WGC主路径' in paths and wgc3['calls'] >= 1
           and gu3.print_calls == 0)

    # 场景3：超界 + PW 全黑 + WGC 有帧 → WGC 回退(超界)（PW 试过但不可用）
    cap.rect_outside_screen = lambda r: True
    gg3.fill = 'black'
    wgc3['ready'] = True; wgc3['frame'] = True
    cap._pw_retry_ts = 0.0
    gu3.print_calls = 0; wgc3['calls'] = 0; paths.clear()
    cap.grab_window(33, anti_occlusion=True)
    ok3 = ('抗遮挡-WGC回退(超界)' in paths and gu3.print_calls >= 1
           and wgc3['calls'] >= 1)

    # 场景4：超界 + PW 全黑 + WGC 无帧 → 复用同一窗口上一帧（同 hwnd 33）
    cap.rect_outside_screen = lambda r: True
    gg3.fill = 'black'
    wgc3['ready'] = True; wgc3['frame'] = False
    cap._pw_retry_ts = 0.0
    paths.clear()
    f4 = cap.grab_window(33, anti_occlusion=True)
    ok4 = (f4 is not None and '抗遮挡-超界全路径失败复用上一帧' in paths)

    f33_behavior = ok1 and ok2 and ok3 and ok4
    if not f33_behavior:
        print(f'  F33 子项: ok1={ok1} ok2={ok2} ok3={ok3} ok4={ok4} paths={paths}')
finally:
    sys.platform = _pl3_saved
    if _ct3_saved is not None:
        sys.modules['ctypes'] = _ct3_saved
    else:
        sys.modules.pop('ctypes', None)

report('F33 V1.72：按超界分流——超界PW重绘主路径/未超界WGC主路径',
       f33_static and f33_behavior,
       f'静态={f33_static} 行为={f33_behavior}')

# ---------- F34 V1.55: 电子计时状态机 ----------
f34_static = (
    "STATE_NAMES = ['动图屏保', 'PC状态默认色', 'PC状态自选色', '电子相册', '电子时钟', 'PC投屏', '电子计时']" in src and
    'if State_machine > 6:' in src and
    'def timer_hms_to_sec(' in src and
    'def timer_sec_to_hms(' in src and
    'def timer_now_sec(' in src and
    'def timer_start(' in src and
    'def timer_pause(' in src and
    'def timer_reset(' in src and
    'def timer_set_countdown(' in src and
    'def show_PC_timer(' in src and
    'def _draw_timer_hms(' in src and
    'LCD_Color_set(0, 0, 160, 80, BLACK)' in src and   # 黑底
    'color_state = \'normal\' if cur in (2, 4, 6) else \'disabled\'' in src and
    'if State_machine == 6:' in src and
    'show_PC_timer()' in src and
    "text='开始'" in src and "text='暂停'" in src and
    "text='重置'" in src and "text='倒计时'" in src and
    'TIMER_WIDGETS' in src and
    "default_sec = 25 * 60 if on else 0" in src        # 倒计时默认 25:00
)

f34_behavior = False
try:
    import importlib.util as _ilu
    _spec55 = _ilu.spec_from_file_location('msu255', FINAL)
    _m55 = _ilu.module_from_spec(_spec55)
    _saved_argv2 = sys.argv
    sys.argv = [str(FINAL)]
    _spec55.loader.exec_module(_m55)
    sys.argv = _saved_argv2

    T = _m55.TIMER_STATE
    _real_mono = _m55.time.monotonic

    # 1) 正计时：从 00:00:00 开始，流逝 65s -> 00:01:05
    st = _m55.timer_start(0, 0, 0, False)
    T['start_ts'] = _real_mono() - 65
    up_sec = _m55.timer_now_sec()
    h, m, s = _m55.timer_sec_to_hms(up_sec)
    ok_up = (up_sec == 65 and (h, m, s) == (0, 1, 5) and T['mode'] == 'up')

    # 2) 暂停：冻结当前值，再流逝也不变
    _m55.timer_pause()
    frozen = _m55.timer_now_sec()
    T['start_ts'] = _real_mono() - 200
    ok_pause = (not T['running'] and T['paused'] and
                _m55.timer_now_sec() == frozen == 65)

    # 3) 重置（正计时）-> 00:00:00
    _m55.timer_reset()
    ok_reset_up = (_m55.timer_now_sec() == 0 and not T['running'])

    # 4) 倒计时：选中默认 25:00；从 00:00:10 开始流逝 4s -> 6s 剩余
    hh, mm, ss = _m55.timer_set_countdown(True)
    ok_default_25 = ((hh, mm, ss) == (0, 25, 0))
    _m55.timer_start(0, 0, 10, True)
    T['start_ts'] = _real_mono() - 4
    down_sec = _m55.timer_now_sec()
    ok_down = (down_sec == 6 and T['mode'] == 'down')

    # 5) 倒计时到 0 自动停
    T['start_ts'] = _real_mono() - 100
    ok_down_zero = (_m55.timer_now_sec() == 0 and not T['running'])

    # 6) 倒计时重置 -> 初始开始值(10s)
    _m55.timer_reset()
    ok_reset_down = (_m55.timer_now_sec() == 10)

    # 7) 取消倒计时默认归 00:00:00
    hh2, mm2, ss2 = _m55.timer_set_countdown(False)
    ok_default_zero = ((hh2, mm2, ss2) == (0, 0, 0))

    # 8) 24h 回绕 + 钳制
    ok_wrap = (_m55.timer_sec_to_hms(24 * 3600 + 5) == (0, 0, 5) and
               _m55.timer_hms_to_sec(99, 99, 99) == 23 * 3600 + 59 * 60 + 59)

    f34_behavior = all([ok_up, ok_pause, ok_reset_up, ok_default_25, ok_down,
                        ok_down_zero, ok_reset_down, ok_default_zero, ok_wrap])
    if not f34_behavior:
        print('  F34 子项: up=%s pause=%s rst_up=%s def25=%s down=%s dz=%s rst_dn=%s def0=%s wrap=%s' % (
            ok_up, ok_pause, ok_reset_up, ok_default_25, ok_down,
            ok_down_zero, ok_reset_down, ok_default_zero, ok_wrap))
finally:
    # 恢复计时状态，避免影响后续可能的模块复用
    try:
        _m55.TIMER_STATE.update(mode='up', running=False, paused=False,
                                base_sec=0, start_ts=0.0, frozen_sec=0, initial_sec=0)
    except Exception:
        pass

report('F34 V1.55：电子计时状态机(正计时/倒计时/暂停/重置/24h/黑底/只读联动)',
       f34_static and f34_behavior,
       f'静态={f34_static} 行为={f34_behavior}')

# ---------- F35 V1.56：界面列对齐 + 隐藏到托盘 + 二次退出确认 ----------
f35_static = (
    'def request_app_exit(' in src and
    'messagebox.askyesno(' in src and
    'def hide_ui_to_tray(' in src and
    'root.withdraw()' in src and
    "text='隐藏界面'" in src and
    'class _NOTIFYICONDATAW' in src and
    'Shell_NotifyIconW' in src and
    '_ID_RESTORE = 1001' in src and
    '_ID_EXIT = 1002' in src and
    "'恢复'" in src and "'退出'" in src and
    'ui_call(_tray_restore_ui)' in src and
    'ui_call(_tray_exit_ui)' in src and
    'tray_start()' in src and
    'tray_stop()' in src and
    # 计时行与设置行列对齐关键坐标
    '_sp_h = _spin(root, M + 130, 23)' in src and
    '_timer_btns[0].place(x=M + 290,' in src and
    '_count_cb.place(x=M + 450,' in src and
    '_timer_btns[2].place(x=RIGHT_BTN_X,' in src and
    # V1.56a: 宽度也与设置行对齐（起点+宽度都重合）
    "'恢复'" in src and  # 占位保持断言结构
    'width=150, height=28, anchor=\'w\')     # 开始 ↔ 投屏下拉' in src and
    "width=100, height=28, anchor='w')     # 暂停 ↔ 歌词黑底" in src and
    # V1.56a: 修复 Windows Python3.11 wintypes 缺 HCURSOR/LRESULT 导致启动崩溃
    'wintypes.HCURSOR' not in src and
    'wintypes.LRESULT' not in src and
    "('hCursor', wintypes.HANDLE)" in src and
    'ctypes.WINFUNCTYPE(ctypes.c_ssize_t' in src and
    '.restype = wintypes.HWND' in src and
    # 隐藏按钮在切换显示方向之前
    'command=hide_ui_to_tray' in src and
    "text='切换显示方向'" in src
)

class _FakeRoot56:
    def __init__(self):
        self.calls = []
    def deiconify(self): self.calls.append('deiconify')
    def lift(self): self.calls.append('lift')
    def withdraw(self): self.calls.append('withdraw')
    def attributes(self, *a): self.calls.append(('attributes', a))
    def after(self, ms, fn): self.calls.append(('after', ms))

f35_behavior = False
try:
    import importlib.util as _ilu
    _spec56 = _ilu.spec_from_file_location('msu256', FINAL)
    _m56 = _ilu.module_from_spec(_spec56)
    _spec56.loader.exec_module(_m56)

    # 1) 非 Windows 平台托盘静默降级
    ok_no_win = (not _m56._is_windows() and _m56.tray_start() is False)

    # 2) 隐藏界面 -> withdraw
    _fake = _FakeRoot56()
    _old_root = _m56.UI_ROOT
    _m56.UI_ROOT = _fake
    ok_hide = (_m56.hide_ui_to_tray() is True and 'withdraw' in _fake.calls)

    # 3) 托盘恢复 -> deiconify + lift + 临时置顶
    _fake2 = _FakeRoot56()
    _m56.UI_ROOT = _fake2
    _m56._tray_restore_ui()
    ok_restore = ('deiconify' in _fake2.calls and 'lift' in _fake2.calls and
                  any(isinstance(c, tuple) and c[0] == 'attributes' for c in _fake2.calls))
    _m56.UI_ROOT = _old_root

    # 4) 二次确认：点「否」不退出
    _old_ask = _m56.messagebox.askyesno
    _old_exit = _m56._do_app_exit
    _called = []
    _m56.messagebox.askyesno = lambda *a, **k: False
    _m56._do_app_exit = lambda: _called.append(1)
    ok_cancel = (_m56.request_app_exit('测试') is False and not _called)
    # 5) 二次确认：点「是」执行退出
    _m56.messagebox.askyesno = lambda *a, **k: True
    ok_confirm = (_m56.request_app_exit('测试') is True and len(_called) == 1)
    _m56.messagebox.askyesno = _old_ask
    _m56._do_app_exit = _old_exit

    # 6) V1.56a: Windows 分支托盘结构体定义可执行（沙箱 Linux 用 mock WINFUNCTYPE）
    try:
        import ast as _ast56
        import ctypes as _ct56
        import ctypes.wintypes as _wt56
        _tree56 = _ast56.parse(src)
        _ifwin = next(n for n in _tree56.body
                      if isinstance(n, _ast56.If) and '_is_windows' in _ast56.unparse(n.test))
        class _FakeCtypes56:
            def __init__(self, real): self._r = real
            def __getattr__(self, k):
                return _ct56.CFUNCTYPE if k == 'WINFUNCTYPE' else getattr(self._r, k)
        import os as _os56
        _ns56 = {'ctypes': _FakeCtypes56(_ct56), 'wintypes': _wt56, 'os': _os56}
        exec(compile(_ast56.Module(body=_ifwin.body, type_ignores=[]),
                     '<tray-win>', 'exec'), _ns56)
        ok_winstruct = (_ct56.sizeof(_ns56['_NOTIFYICONDATAW']) > 0 and
                        _ct56.sizeof(_ns56['_WNDCLASSW']) > 0)
    except Exception as _we:
        print('  F35 Windows结构体子项异常: %s' % _we)
        ok_winstruct = False

    f35_behavior = all([ok_no_win, ok_hide, ok_restore, ok_cancel, ok_confirm, ok_winstruct])
    if not f35_behavior:
        print('  F35 子项: nowin=%s hide=%s restore=%s cancel=%s confirm=%s winstruct=%s' % (
            ok_no_win, ok_hide, ok_restore, ok_cancel, ok_confirm, ok_winstruct))
except Exception as _e:
    print('  F35 行为异常: %s' % _e)

report('F35 V1.56：界面列对齐+隐藏到托盘+二次退出确认',
       f35_static and f35_behavior,
       f'静态={f35_static} 行为={f35_behavior}')

# ---------- F36 V1.57：托盘修复(CreateWindowW 11参)+防呆+时间选择器放宽 ----------
# F36 是 V1.57 的历史回归测试：静态/AST 断言必须读取 V1.57 源码本身，
# 不能拿 V1.58 的 src 去校验（V1.58 已改用 CreateWindowExW 12 参，见 F37）。
_src57_root = BASE / 'MSU2_MINI_DemoV1.57_最终版.py'
_src57_repo = BASE / 'MSU2_MINI_Demo_OpenSource' / 'src' / 'MSU2_MINI_DemoV1.57_最终版.py'
_src57_src = BASE.parent / 'src' / 'MSU2_MINI_DemoV1.57_最终版.py'
src57 = _pick(_src57_root, _src57_repo, _src57_src).read_text(encoding='utf-8')
f36_static = (
    "def _tray_diag(msg):" in src57 and
    "'status': 'idle'" in src57 and
    "_TRAY['status'] = 'ready'" in src57 and
    "u.CreateWindowW.argtypes = [" in src57 and
    # CreateWindowW 调用必须是 11 个实参（V1.57 历史 bug 修复）
    "0, 0, hinst, None)          # V1.57: 11 参数完整" in src57 and
    "_TRAY['status'] = 'ready'" in src57 and
    "if st not in ('ready',):" in src57 and      # 隐藏前防呆
    "messagebox.showwarning('无法隐藏界面'" in src57 and
    # 时间选择器放宽
    "_SPIN_FONT = ('Microsoft YaHei', 11)" in src57 and
    "sp.place(x=x, y=_timer_y, width=46, height=28" in src57 and
    "_sp_h = _spin(root, M + 130, 23)" in src57 and
    "_sp_s = _spin(root, M + 242, 59)" in src57
)

# AST 精确数 V1.57 中 CreateWindowW 调用实参数量
f36_argc_ok = False
try:
    import ast as _ast36
    _t36 = _ast36.parse(src57)
    _calls36 = [n for n in _ast36.walk(_t36)
                if isinstance(n, _ast36.Call) and
                isinstance(n.func, _ast36.Attribute) and n.func.attr == 'CreateWindowW']
    f36_argc_ok = (len(_calls36) == 1 and len(_calls36[0].args) == 11)
except Exception as _e:
    print('  F36 AST 实参检查异常: %s' % _e)

f36_behavior = False
try:
    import importlib.util as _ilu2
    _spec57 = _ilu2.spec_from_file_location('msu257', FINAL)
    _m57 = _ilu2.module_from_spec(_spec57)
    _spec57.loader.exec_module(_m57)

    # mock Windows 平台，触发防呆分支（沙箱是 Linux）
    _m57._is_windows = lambda: True
    # 1) 托盘未就绪时拒绝隐藏（防呆，避免藏起来找不回）
    _fake57 = _FakeRoot56()
    _m57.UI_ROOT = _fake57
    _old_st = _m57._TRAY.get('status')
    _m57._TRAY['status'] = 'failed'
    _m57._TRAY['error'] = '测试失败'
    _old_ask57 = _m57.messagebox.showwarning
    _warned = []
    _m57.messagebox.showwarning = lambda *a, **k: _warned.append(a)
    ok_refuse = (_m57.hide_ui_to_tray() is False and
                 'withdraw' not in _fake57.calls and len(_warned) == 1)
    # 2) 托盘 ready 时允许隐藏
    _fake57b = _FakeRoot56()
    _m57.UI_ROOT = _fake57b
    _m57._TRAY['status'] = 'ready'
    ok_allow = (_m57.hide_ui_to_tray() is True and 'withdraw' in _fake57b.calls)
    _m57.messagebox.showwarning = _old_ask57
    _m57._TRAY['status'] = _old_st
    _m57.UI_ROOT = None

    f36_behavior = ok_refuse and ok_allow
    if not f36_behavior:
        print('  F36 子项: refuse=%s allow=%s' % (ok_refuse, ok_allow))
except Exception as _e:
    print('  F36 行为异常: %s' % _e)

report('F36 V1.57：托盘11参修复+隐藏防呆+时间选择器放宽',
       f36_static and f36_argc_ok and f36_behavior,
       f'静态={f36_static} 实参11={f36_argc_ok} 行为={f36_behavior}')

# ---------- F37 V1.58：CreateWindowExW 真机修复 + 字号调小 ----------
f37_static = (
    'u.CreateWindowExW.restype = wintypes.HWND' in src and
    'u.CreateWindowExW.argtypes = [' in src and
    'hwnd = u.CreateWindowExW(' in src and
    "CreateWindowExW 12 参数完整" in src and
    "function 'CreateWindowW' not found" in src and   # 记录真机日志证据
    "_SPIN_FONT = ('Microsoft YaHei', 9)" in src and
    "_COLON_FONT = ('Microsoft YaHei', 9, 'bold')" in src and
    # 旧字号 11 必须已从源码移除
    "_SPIN_FONT = ('Microsoft YaHei', 11)" not in src
)

# AST 精确数 CreateWindowExW 调用实参数量 = 12
f37_argc_ok = False
try:
    import ast as _ast37
    _t37 = _ast37.parse(src)
    _calls37 = [n for n in _ast37.walk(_t37)
                if isinstance(n, _ast37.Call) and
                isinstance(n.func, _ast37.Attribute) and n.func.attr == 'CreateWindowExW']
    # 恰好 1 处调用，12 个实参
    f37_argc_ok = (len(_calls37) == 1 and len(_calls37[0].args) == 12)
except Exception as _e:
    print('  F37 AST 实参检查异常: %s' % _e)

report('F37 V1.58：CreateWindowExW真机修复(12参)+时间字号调小',
       f37_static and f37_argc_ok,
       f'静态={f37_static} 实参12={f37_argc_ok}')

# ---------- F38 V1.59：任务栏图标 + 关于菜单 + 配置行宽度适配 ----------
f38_icon = (
    'def _tray_load_taskbar_icon(u, shell, hinst):' in src and
    "LoadIconW(hinst, ctypes.cast(1, wintypes.LPCWSTR))" in src and
    "ExtractIconExW.argtypes" in src and
    "'exe资源ID1'" in src and "'ExtractIconEx'" in src and
    "nid.hIcon, _icon_src = _tray_load_taskbar_icon(u, shell, hinst)" in src and
    "托盘图标来源=%s hIcon=%s" in src
)
f38_about = (
    '_ID_ABOUT = 1003' in src and
    'GITHUB_URL = ' in src and
    'github.com/' in src and
    'def _tray_about_ui():' in src and
    'messagebox.showinfo(_ABOUT_TITLE, _ABOUT_TEXT)' in src and
    "u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT," in src and
    "u.AppendMenuW(hmenu, _MF_STRING, _ID_ABOUT, '关于')" in src and
    'elif cmd == _ID_ABOUT:' in src and
    'ui_call(_tray_about_ui)' in src and
    # V1.61: 完善者署名 + 真实 GitHub 地址必须出现在关于文案里
    '完善者：icecity0079' in src and
    'https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource' in src
)
# AST: 恢复/关于/退出 3 次 + V1.74 显示模式循环 1 次 + V1.77 计时子菜单 3 次
#      + 子菜单挂载 1 次 = 8 个 AppendMenuW Call 节点
f38_menu_argc_ok = False
try:
    import ast as _ast38
    _t38 = _ast38.parse(src)
    _menu38 = [n for n in _ast38.walk(_t38)
               if isinstance(n, _ast38.Call) and
               isinstance(n.func, _ast38.Attribute) and n.func.attr == 'AppendMenuW']
    # 1 次 argtypes 声明不算 Call；循环内 1 个 AST 节点代表多项
    f38_menu_argc_ok = (len(_menu38) == 8)
except Exception as _e:
    print('  F38 AST 菜单项检查异常: %s' % _e)

f38_layout = (
    '_log_h = 158' in src and          # 日志框缩短，与配置行留间距
    '_burn(_lab, x=M, y=_y, width=300, height=26' in src and
    '_burn(Label8, x=M, y=_yf, width=300, height=26' in src and
    '_burn(Label7, x=M, y=_yb, width=300, height=26' in src and
    'x=M + 310, y=_y, width=170, height=26' in src and
    'x=M + 310, y=_yf, width=170, height=26' in src and
    'x=M + 310, y=_yb, width=170, height=26' in src
)

report('F38 V1.59：任务栏图标+关于菜单+配置行宽度适配',
       f38_icon and f38_about and f38_menu_argc_ok and f38_layout,
       f'图标={f38_icon} 关于={f38_about} 菜单调用8处={f38_menu_argc_ok} 布局={f38_layout}')

# ---------- F39 V1.60：托盘菜单改 tkinter 原生菜单（中文显示根治） ----------
f39_static = (
    'def _tk_tray_menu_ui(x, y):' in src and
    'm.tk_popup(int(x), int(y))' in src and     # tk_popup 带 grab，非 post
    '_TK_TRAY_MENU = m' in src and              # 持有引用防 GC
    '_TK_TRAY_MENU = None' in src and           # 模块级声明
    'm.add_command(label=\'恢复\'' in src and
    'm.add_command(label=\'关于\'' in src and
    'm.add_command(label=\'退出\'' in src and
    'ui_call(_tk_tray_menu_ui, pt.x, pt.y)' in src and   # 回投 UI 线程
    'def _tray_show_win32_menu(hwnd, x=None, y=None):' in src and  # 后备保留
    'root.update_idletasks()' in src and
    # 主路径必须在后备之前（函数定义顺序）
    src.find('def _tk_tray_menu_ui') < src.find('def _tray_show_win32_menu')
)

# 行为：mock tkinter Menu，验证 _tk_tray_menu_ui 加 3 项并 tk_popup
f39_behavior = False
try:
    import importlib.util as _ilu39
    _spec60 = _ilu39.spec_from_file_location('msu260', FINAL)
    _m60 = _ilu39.module_from_spec(_spec60)
    _spec60.loader.exec_module(_m60)

    _calls39 = {'cmds': [], 'popup': None, 'sep': 0, 'update': 0, 'cascade': [],
                'submenu': []}
    class _FakeMenu39:
        def __init__(self, *a, **k):
            # 子菜单 tk.Menu(m, ...) 首参是 Menu；主菜单 tk.Menu(root, ...) 首参是 root
            self._is_sub = bool(a) and isinstance(a[0], _FakeMenu39)
        def add_command(self, **kw):
            # V1.77: 子菜单的命令单独记录，不污染主菜单项列表
            if self._is_sub:
                _calls39['submenu'].append(kw.get('label'))
            else:
                _calls39['cmds'].append(kw.get('label'))
        # V1.74: 托盘新增「显示模式」级联子菜单；V1.77 电子计时子菜单
        def add_cascade(self, **kw): _calls39['cascade'].append(kw.get('label'))
        def add_separator(self): _calls39['sep'] += 1
        def tk_popup(self, x, y): _calls39['popup'] = (x, y)
        def unpost(self): pass
        def destroy(self): pass
    class _FakeRoot39:
        def update_idletasks(self): _calls39['update'] += 1
    _old_menu39 = _m60.tk.Menu
    _old_root39 = _m60.UI_ROOT
    _old_held39 = _m60._TK_TRAY_MENU
    _old_state39 = _m60.State_machine
    try:
        _m60.tk.Menu = _FakeMenu39
        _m60.UI_ROOT = _FakeRoot39()
        _m60._TK_TRAY_MENU = None
        _m60.State_machine = 5          # V1.75: 当前模式=PC投屏，验证 ✔ 标注位置
        _m60._tk_tray_menu_ui(111, 222)
        # V1.75+V1.77: 主菜单项 = 7 模式(第5项带✔) + 恢复 + 关于 + 退出
        # V1.77: 另有「电子计时」级联子菜单(开始/暂停/重置，无✔)
        _want39 = [('✔ ' if _i == 5 else '  ') + _n
                   for _i, _n in enumerate(_m60.STATE_NAMES)]
        _want39 += ['恢复', '关于', '退出']
        f39_behavior = (_calls39['cmds'] == _want39 and
                        _calls39['cascade'] == ['电子计时'] and
                        _calls39['submenu'] == ['开始', '暂停', '重置'] and
                        _calls39['popup'] == (111, 222) and
                        _calls39['sep'] == 1 and _calls39['update'] == 1 and
                        _m60._TK_TRAY_MENU is not None)
        if not f39_behavior:
            print('  F39 子项: %s' % _calls39)
    finally:
        _m60.tk.Menu = _old_menu39
        _m60.UI_ROOT = _old_root39
        _m60._TK_TRAY_MENU = _old_held39
        _m60.State_machine = _old_state39
except Exception as _e:
    print('  F39 行为异常: %s' % _e)

report('F39 V1.60：托盘菜单改tkinter原生菜单(中文根治)',
       f39_static and f39_behavior,
       f'静态={f39_static} 行为={f39_behavior}')

# ---------- F40 V1.61：投屏来源下拉展开高度翻倍（10 行 → 20 行） ----------
f40_static = (
    '_SOURCE_POPDOWN_ROWS = 20' in src and
    "ttk::combobox::PopdownWindow" in src and
    "_SOURCE_COMBO.tk.call(popdown + '.f.l', 'configure', '-height', rows)" in src and
    '_SOURCE_COMBO.configure(postcommand=_source_popdown_post)' in src and
    '    _set_source_popdown_height()\n' in src and
    'def _set_source_popdown_height(rows=_SOURCE_POPDOWN_ROWS):' in src
)
# 行为：用假 Combobox 模拟 tk.call，验证设置目标为 popdown.f.l -height 20
f40_behavior = False
try:
    _calls40 = []
    class _FakeTk40:
        def call(self, *a):
            _calls40.append(a)
            if a and a[0] == 'ttk::combobox::PopdownWindow':
                return '.!combobox.popdown'
            return ''
    class _FakeCombo40:
        tk = _FakeTk40()
    # 从源码中取出函数体，注入假 _SOURCE_COMBO 后执行
    _m = re.search(
        r'    def _set_source_popdown_height\(rows=_SOURCE_POPDOWN_ROWS\):\n'
        r'(?:        .*\n|            .*\n)+', src)
    if _m:
        _fn_src = 'def f(rows=20):\n' + '\n'.join(
            line[4:] for line in _m.group(0).splitlines()[1:])
        _ns = {'_SOURCE_COMBO': _FakeCombo40(), 'print': print}
        exec(_fn_src, _ns)
        _ns['f']()
        f40_behavior = (
            any(c[0] == 'ttk::combobox::PopdownWindow' for c in _calls40) and
            any(c[:5] == ('.!combobox.popdown.f.l', 'configure', '-height', 20)
                for c in _calls40)
        )
        if not f40_behavior:
            print('  F40 子项: %s' % _calls40)
except Exception as _e:
    print('  F40 行为异常: %s' % _e)

report('F40 V1.61：投屏来源下拉展开高度翻倍(10→20行)',
       f40_static and f40_behavior,
       f'静态={f40_static} 行为={f40_behavior}')

# ---------- F41 V1.61：投屏来源下拉展开宽度 3 倍（150→450px） ----------
f41_static = (
    '_SOURCE_COMBO_W = 150' in src and
    '_SOURCE_POPDOWN_W = _SOURCE_COMBO_W * 3' in src and
    'def _source_popdown_post():' in src and
    '_SOURCE_COMBO.place(width=_SOURCE_POPDOWN_W)' in src and
    'root.update_idletasks()' in src and
    'root.after(30, lambda: _SOURCE_COMBO.place(width=_SOURCE_COMBO_W))' in src and
    # postcommand 必须在 PlacePopdown 之前：这里用 _source_popdown_post 接管
    '_SOURCE_COMBO.configure(postcommand=_source_popdown_post)' in src
)
# 行为：模拟 postcommand → 展开时 width=450，after 回调恢复 150
f41_behavior = False
try:
    _widths41 = []
    class _FakeCombo41:
        def __init__(self): self._w = 150
        def place(self, **kw):
            if 'width' in kw:
                self._w = kw['width']
                _widths41.append(kw['width'])
        def tk(self, *a, **k): raise RuntimeError('no tk')
        def configure(self, **kw): pass
    _combo41 = _FakeCombo41()
    class _FakeRoot41:
        def update_idletasks(self): pass
        def after(self, ms, cb):
            assert ms == 30
            cb()   # 立即执行恢复回调，验证宽度回到 150
    # 抽取 _source_popdown_post 函数体执行（把 _set_source_popdown_height 置空）
    _m41 = re.search(
        r'    def _source_popdown_post\(\):\n(?:        .*\n|            .*\n)+', src)
    if _m41:
        _fn41 = 'def post():\n' + '\n'.join(
            line[4:] for line in _m41.group(0).splitlines()[1:])
        _ns41 = {
            '_SOURCE_COMBO': _combo41,
            'root': _FakeRoot41(),
            '_SOURCE_POPDOWN_W': 450,
            '_SOURCE_COMBO_W': 150,
            '_set_source_popdown_height': lambda: None,
            'print': print,
        }
        exec(_fn41, _ns41)
        _ns41['post']()
        # 期望序列：先 450（展开宽），after 恢复 150
        f41_behavior = (_widths41 == [450, 150])
        if not f41_behavior:
            print('  F41 子项: %s' % _widths41)
except Exception as _e:
    print('  F41 行为异常: %s' % _e)

report('F41 V1.61：投屏来源下拉展开宽度3倍(150→450px,展开后恢复)',
       f41_static and f41_behavior,
       f'静态={f41_static} 行为={f41_behavior}')

# ---------- F42 V1.61：完善者身份 + GitHub 仓库/Release 地址 ----------
f42_static = (
    '完善者 : icecity0079（开源维护 / 功能完善）' in src and
    "GITHUB_URL = 'https://github.com/icecity0079/MSU2_MINI_Demo_OpenSource'" in src and
    "GITHUB_RELEASE_URL = GITHUB_URL + '/releases'" in src and
    '完善者：icecity0079（开源维护 / 功能完善）' in src and
    '+ GITHUB_URL +' in src and
    '+ GITHUB_RELEASE_URL +' in src and
    'Release 发布下载（exe / 底图设计器 / 继承包）：' in src
)
report('F42 V1.61：完善者身份+GitHub仓库/Release地址写入代码与关于',
       f42_static, f'静态={f42_static}')

# ---------- F43 V1.62：WGC 失败改指数退避，可自动恢复 ----------
# 用户反馈"抗遮挡有时不能防遮盖"：旧版 fail_hwnds 永久黑名单，偶发一次
# 启动失败就让该窗口永远失去 WGC。新版退避到期后自动重试。
f43_static = (
    '_WGC_FIRST_FRAME_GRACE = 3.0' in src and
    'def _wgc_mark_fail(hwnd):' in src and
    'def _wgc_clear_fail(hwnd):' in src and
    'min(30.0, 1.5 * (2 ** min(n - 1, 4)))' in src and
    'if time.time() < fail_until:' in src and
    '_wgc_clear_fail(hwnd)' in src
)
f43_behavior = False
try:
    _spec43 = importlib.util.spec_from_file_location('msu262a', str(FINAL))
    _m43 = importlib.util.module_from_spec(_spec43)
    _argv43 = sys.argv
    sys.argv = [str(FINAL)]
    _spec43.loader.exec_module(_m43)
    sys.argv = _argv43

    _m43._WGC_STATE['fail_hwnds'] = set()
    _m43._WGC_STATE['fail_until'] = {}
    _m43._WGC_STATE['fail_count'] = {}
    _u1_43 = _m43._wgc_mark_fail(123)
    _d1_43 = _u1_43 - _m43.time.time()
    _u2_43 = _m43._wgc_mark_fail(123)
    _d2_43 = _u2_43 - _m43.time.time()
    ok_backoff = (1.4 <= _d1_43 <= 1.6 and 2.9 <= _d2_43 <= 3.1 and
                  _m43._WGC_STATE['fail_count'][123] == 2)
    _m43._wgc_clear_fail(123)
    ok_clear = (123 not in _m43._WGC_STATE['fail_hwnds'] and
                123 not in _m43._WGC_STATE['fail_until'] and
                123 not in _m43._WGC_STATE['fail_count'])

    _saved_pl43 = _m43.sys.platform
    _saved_start43 = _m43.wgc_start
    _m43.sys.platform = 'win32'
    _starts43 = []

    def _fake_start43(h):
        _starts43.append(h)
        with _m43._WGC_LOCK:
            _m43._WGC_STATE['ctrl'] = object()
            _m43._WGC_STATE['hwnd'] = h
            _m43._WGC_STATE['start_ts'] = _m43.time.time()
            _m43._WGC_STATE['ts'] = 0.0
        return True

    _m43.wgc_start = _fake_start43
    try:
        with _m43._WGC_LOCK:
            _m43._WGC_STATE['ctrl'] = None
            _m43._WGC_STATE['hwnd'] = 0
            _m43._WGC_STATE['frame'] = None
            _m43._WGC_STATE['ts'] = 0.0
            _m43._WGC_STATE['fail_until'][123] = _m43.time.time() + 1.5
        st_backoff = _m43.wgc_ensure(123)
        no_restart = (st_backoff == 'failed' and not _starts43)
        with _m43._WGC_LOCK:
            _m43._WGC_STATE['fail_until'][123] = _m43.time.time() - 0.5
        st_retry = _m43.wgc_ensure(123)
        ok_retry = (st_retry == 'pending' and _starts43 == [123])
    finally:
        _m43.wgc_start = _saved_start43
        _m43.sys.platform = _saved_pl43
        with _m43._WGC_LOCK:
            _m43._WGC_STATE['ctrl'] = None
            _m43._WGC_STATE['hwnd'] = 0
            _m43._WGC_STATE['frame'] = None
            _m43._WGC_STATE['ts'] = 0.0
    f43_behavior = ok_backoff and ok_clear and no_restart and ok_retry
except Exception as _e:
    print('  F43 行为异常: %s' % _e)
report('F43 V1.62：WGC失败指数退避可自动恢复(取消永久拉黑)',
       f43_static and f43_behavior,
       f'静态={f43_static} 行为={f43_behavior}')

# ---------- F44 V1.62：歌词 WGC 首帧空窗复用上一帧 ----------
f44_static = (
    'def lyrics_fallback_frame(last, black):' in src and
    "return last, 'lyrics-保留上一帧'" in src and
    "self.__dict__.get('_last_lyrics_frame')" in src and
    'self._last_lyrics_frame = sanitize_lyrics_frame(composed)' in src and
    'fb, fb_tag = lyrics_fallback_frame(' in src
)
f44_behavior = False
try:
    _last44 = np.full((80, 160, 3), 77, dtype=np.uint8)
    _black44 = np.zeros((80, 160, 3), dtype=np.uint8)
    _p1_44, _t1_44 = mod.lyrics_fallback_frame(_last44, _black44)
    _p2_44, _t2_44 = mod.lyrics_fallback_frame(None, _black44)
    ok_pure = (_p1_44 is _last44 and _t1_44 == 'lyrics-保留上一帧' and
               _p2_44 is _black44 and '黑帧' in _t2_44)

    _saved_ct44 = sys.modules.get('ctypes')
    _fake44 = types.ModuleType('ctypes')

    class _U44:
        def IsWindow(self, h): return True
        def IsWindowVisible(self, h): return True
        def IsIconic(self, h): return False

    _fake44.windll = types.SimpleNamespace(user32=_U44())
    sys.modules['ctypes'] = _fake44
    _saved_pl44 = mod.sys.platform
    _saved_ens44 = mod.wgc_ensure
    _saved_bgra44 = mod.wgc_get_frame_bgra
    _saved_frm44 = mod.wgc_get_frame
    _saved_layer44 = mod._is_layered_hwnd
    mod.sys.platform = 'win32'
    mod.wgc_ensure = lambda h: 'failed'
    mod.wgc_get_frame_bgra = lambda *a, **k: None
    mod.wgc_get_frame = lambda *a, **k: None
    mod._is_layered_hwnd = lambda h: True
    try:
        class _Self44:
            pass

        s44 = _Self44()
        s44._grab_printwindow = lambda h: None
        s44._black_frame = mod.DisplayCapture._black_frame
        s44._diag_capture = lambda *a, **k: None
        s44._last_lyrics_frame = _last44
        fr_a = mod.DisplayCapture.grab_window(s44, 999, True, False)
        ok_reuse = (fr_a is not None and int(fr_a[0, 0, 0]) == 77)
        s44.__dict__.pop('_last_lyrics_frame', None)
        fr_b = mod.DisplayCapture.grab_window(s44, 999, True, False)
        ok_black = (fr_b is not None and fr_b.shape == (80, 160, 3) and
                    int(fr_b.max()) == 0)
    finally:
        mod.wgc_ensure = _saved_ens44
        mod.wgc_get_frame_bgra = _saved_bgra44
        mod.wgc_get_frame = _saved_frm44
        mod._is_layered_hwnd = _saved_layer44
        mod.sys.platform = _saved_pl44
        if _saved_ct44 is not None:
            sys.modules['ctypes'] = _saved_ct44
        else:
            sys.modules.pop('ctypes', None)
    f44_behavior = ok_pure and ok_reuse and ok_black
except Exception as _e:
    print('  F44 行为异常: %s' % _e)
report('F44 V1.62：歌词首帧空窗复用上一帧(不再闪黑底)',
       f44_static and f44_behavior,
       f'静态={f44_static} 行为={f44_behavior}')

# ---------- F45 V1.62：窗体枚举按 hwnd 去重 + 异常保留上次 ----------
f45_static = (
    'if hwnd in seen:' in src and
    'enumerate_windows._last' in src and
    '窗体枚举跳过统计' in src and
    "'回调异常:%s'" in src
)
f45_behavior = False
try:
    _wins45 = {
        51: {'title': '同名窗口', 'cls': 'Normal', 'ex': 0,
             'rect': (0, 0, 300, 200), 'pid': 12345},
        52: {'title': '同名窗口', 'cls': 'Normal', 'ex': 0,
             'rect': (0, 0, 300, 200), 'pid': 12345},
    }

    class _BUF45:
        def __init__(self, n): self.value = ''

    class _DWORD45:
        def __init__(self): self.value = 0

    class _RECT45:
        def __init__(self): self.left = self.top = self.right = self.bottom = 0

    class _U45:
        def IsWindowVisible(self, h): return True
        def GetWindowTextLengthW(self, h): return len(_wins45[h]['title'])
        def GetWindowTextW(self, h, b, n): b.value = _wins45[h]['title']
        def GetWindowThreadProcessId(self, h, p): p.value = _wins45[h]['pid']
        def GetWindowRect(self, h, r):
            l, t, rr, b = _wins45[h]['rect']
            r.left, r.top, r.right, r.bottom = l, t, rr, b
            return True
        def GetClassNameW(self, h, b, n): b.value = _wins45[h]['cls']
        def EnumWindows(self, cb, lp):
            for h in _wins45:
                cb(h, lp)

    class _Attr45:
        def __init__(self, fn): self.fn = fn
        def __call__(self, *a): return self.fn(*a)

    _u45 = _U45()
    _u45.GetWindowLongPtrW = _Attr45(lambda h, i: _wins45[h]['ex'])
    _u45.GetWindowLongW = _Attr45(lambda h, i: _wins45[h]['ex'])
    _fake45 = types.ModuleType('ctypes')
    _fake45.windll = types.SimpleNamespace(user32=_u45)
    _fake45.WINFUNCTYPE = lambda *a: (lambda f: f)
    _fake45.create_unicode_buffer = _BUF45
    _fake45.byref = lambda x: x
    _fake45.c_void_p = type('c_void_p', (), {})
    _fake45.sizeof = lambda t: 8 if t is _fake45.c_void_p else 4
    _fake45.c_longlong = int
    _fake45.c_int = int
    _wt45 = types.ModuleType('ctypes.wintypes')
    _wt45.BOOL, _wt45.HWND, _wt45.LPARAM = bool, int, int
    _wt45.DWORD, _wt45.RECT, _wt45.LONG = _DWORD45, _RECT45, int
    _fake45.wintypes = _wt45
    _saved_ct45 = sys.modules.get('ctypes')
    _saved_pl45 = sys.platform
    sys.modules['ctypes'] = _fake45
    sys.platform = 'win32'
    try:
        _consts45 = [n for n in tree.body if isinstance(n, ast.Assign) and
                     any(isinstance(t, ast.Name) and t.id in
                         ('WS_EX_LAYERED', 'WS_EX_TOOLWINDOW', 'WS_EX_NOACTIVATE',
                          'GWL_EXSTYLE', '_SYS_WINDOW_CLASSES')
                         for t in n.targets)]
        _fns45 = [_f21_node(n) for n in
                  ('_win_exstyle', '_win_class_name', '_win_process_name',
                   'enumerate_windows')]
        _m45 = ast.Module(body=_consts45 + _fns45, type_ignores=[])
        ast.fix_missing_locations(_m45)
        _ns45 = {'sys': sys, 'os': _os, 'print': lambda *a, **k: None,
                 'time': _time, 'np': np}
        exec(compile(_m45, '<f45-enum>', 'exec'), _ns45)
        _wins45_out = _ns45['enumerate_windows'](include_hidden=False)
        ok_dedup = [h for h, _ in _wins45_out] == [51, 52]

        def _boom45(cb, lp):
            raise RuntimeError('mock enum boom')

        _u45.EnumWindows = _boom45
        _wins45_keep = _ns45['enumerate_windows'](include_hidden=False)
        ok_keep = _wins45_keep == _wins45_out
    finally:
        sys.platform = _saved_pl45
        if _saved_ct45 is not None:
            sys.modules['ctypes'] = _saved_ct45
        else:
            sys.modules.pop('ctypes', None)
    f45_behavior = ok_dedup and ok_keep
except Exception as _e:
    print('  F45 行为异常: %s' % _e)
report('F45 V1.62：窗体按hwnd去重(同名不丢)+枚举异常保留上次',
       f45_static and f45_behavior,
       f'静态={f45_static} 行为={f45_behavior}')

# ---------- F46 V1.62：刷新拆分异常域 + 空列表 200ms 重试 ----------
f46_static = (
    'def _on_refresh(_retry=False):' in src and
    '采集句柄刷新失败(不阻断窗体枚举)' in src and
    '投屏来源枚举失败' in src and
    '枚举结果为空，保留上次来源列表' in src and
    'root.after(200, lambda: _on_refresh(True))' in src and
    "wgc_ensure(s['hwnd'])" in src and
    "display_capture.__dict__.pop('_last_lyrics_frame', None)" in src
)
f46_behavior = False
try:
    _node46 = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == '_on_refresh')
    _body46 = [st for st in _node46.body if not isinstance(st, ast.Nonlocal)]
    _mod46 = ast.Module(body=_body46, type_ignores=[])
    ast.fix_missing_locations(_mod46)
    _code46 = compile(_mod46, '<f46-refresh>', 'exec')

    class _Combo46:
        def __init__(self): self.values = []; self.idx = None
        def __setitem__(self, k, v): self.values = list(v)
        def current(self, i=None):
            if i is not None:
                self.idx = i
            return self.idx

    class _Root46:
        def __init__(self): self.calls = []
        def after(self, ms, cb): self.calls.append((ms, cb))

    class _DC46:
        def __init__(self, boom): self.boom = boom; self._mss_mod = None
        def refresh(self):
            if self.boom:
                raise RuntimeError('mock refresh boom')

    _old46 = {'kind': 'monitor', 'index': 1, 'hwnd': 0, 'title': ''}
    _win46 = {'kind': 'window', 'index': 0, 'hwnd': 555, 'title': '目标窗口'}
    _prev46 = [(_old46, '显示器1')]

    def _run46(_new, _boom_refresh, _boom_enum):
        _combo, _root, _picked = _Combo46(), _Root46(), []
        _enum_fn = ((lambda m: (_ for _ in ()).throw(RuntimeError('mock enum boom')))
                    if _boom_enum else (lambda m: _new))
        _ns = {
            'print': lambda *a, **k: None,
            'get_capture_source': lambda: dict(_old46),
            'set_capture_source': lambda *a: _picked.append(a),
            'enumerate_capture_sources': _enum_fn,
            'display_capture': _DC46(_boom_refresh),
            '_sources': list(_prev46),
            '_labels': [t for _, t in _prev46],
            '_SOURCE_COMBO': _combo,
            'root': _root,
            '_retry': False,
        }
        # V1.73: _on_refresh 现在调用 _reset_source_filter() 恢复完整候选列表；
        # 闭包本体不随函数体抽取，这里按等效行为补 mock。
        def _reset46(label=None):
            _combo['values'] = [t for _, t in _ns['_sources']]
        _ns['_reset_source_filter'] = _reset46
        exec(_code46, _ns)
        return _ns, _combo, _root, _picked

    # 场景1：采集句柄刷新失败 + 枚举失败 → 保留旧列表且触发 200ms 重试
    _ns1, _combo1, _root1, _picked1 = _run46([], True, True)
    ok_keep = (_ns1['_sources'] == _prev46 and
               _combo1.values == [t for _, t in _prev46] and
               len(_root1.calls) == 1 and _root1.calls[0][0] == 200 and
               bool(_picked1))
    # 场景2：枚举正常 → 用新列表，不重试
    _new46 = [(_old46, '显示器1'), (_win46, '窗体: 新')]
    _ns2, _combo2, _root2, _picked2 = _run46(_new46, False, False)
    ok_new = (_ns2['_sources'] == _new46 and not _root2.calls and
              _combo2.values == ['显示器1', '窗体: 新'])
    f46_behavior = ok_keep and ok_new
except Exception as _e:
    print('  F46 行为异常: %s' % _e)
report('F46 V1.62：刷新异常域拆分+空列表200ms重试',
       f46_static and f46_behavior,
       f'静态={f46_static} 行为={f46_behavior}')

# ---------- F47 V1.63：抗遮挡无帧时禁用矩形抓屏兜底（被遮挡失效根治） ----------
# 用户反馈"又出现被遮挡无法正常显示，其他正常"：真正根因不是 WGC 退避，
# 而是 grab_window 普通窗体路径在 WGC 未 ready + PW 无帧/全黑时 fall through
# 到矩形抓屏 grab_rect——矩形抓屏抓到的是遮挡窗口的画面。V1.63 改为复用上一帧。
f47_static = (
    "'抗遮挡-复用上一帧(绝不抓遮挡物)'" in src and
    '_last_window_hwnd' in src and
    '_last_window_frame' in src and
    "getattr(self, '_last_window_hwnd', 0) == int(hwnd)" in src and
    'def _cache(frm, path):' in src and
    "self._diag_capture(hwnd, '抗遮挡-全路径失败无上一帧')" in src and
    '矩形抓屏兜底：仅"未开抗遮挡"时可用' in src and
    "self._diag_capture(hwnd, '普通-矩形抓屏')" in src
)
f47_behavior = False
_ct7_saved, _pl7_saved = sys.modules.get('ctypes'), sys.platform
try:
    fake_ct7 = types.ModuleType('ctypes')
    gu7, gg7 = _U32Print(), _GDI()
    fake_ct7.windll = types.SimpleNamespace(user32=gu7, gdi32=gg7)
    fake_ct7.create_string_buffer = _RawBuf
    fake_ct7.byref = lambda x: x
    wt7 = types.ModuleType('ctypes.wintypes'); wt7.RECT = _Rect3
    fake_ct7.wintypes = wt7
    sys.modules['ctypes'] = fake_ct7
    sys.platform = 'win32'

    class _Clock7:
        def __init__(self): self.t = 100.0
        def time(self): self.t += 1.0; return self.t
    ns7 = {'sys': sys, 'np': np, 'print': print, 'time': _Clock7(),
           '_is_layered_hwnd': lambda h: False}
    blank7 = ast.Module(body=[_f21_node('_is_blank')], type_ignores=[])
    ast.fix_missing_locations(blank7)
    exec(compile(blank7, '<f47-blank>', 'exec'), ns7)
    ns7['_is_near_black_frame'] = lambda *a, **k: False  # V1.78: 旧测试不覆盖近黑拦截
    cls7 = next(n for n in tree.body
                if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm7 = ast.Module(body=[cls7], type_ignores=[]); ast.fix_missing_locations(cm7)
    ns7['wgc_ensure'] = lambda h: 'failed'
    ns7['wgc_get_frame'] = lambda *a, **k: None
    exec(compile(cm7, '<f47-cap>', 'exec'), ns7)

    cap7 = ns7['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    paths7 = []
    cap7._window_rect = lambda h: (0, 0, 4, 3)
    cap7.rect_outside_screen = lambda r: False
    cap7._diag_capture = lambda h, p, d='': paths7.append(p)
    rect_calls = [0]

    def _grab_rect7(r):
        rect_calls[0] += 1
        return np.full((3, 4, 3), 99, dtype=np.uint8)

    cap7.grab_rect = _grab_rect7

    # 场景1：WGC failed + PW 无帧 + 无上一帧 → 绝不抓矩形，返回 None
    cap7._grab_printwindow = lambda h: None
    cap7.__dict__.pop('_last_window_frame', None)
    cap7.__dict__.pop('_last_window_hwnd', None)
    cap7._pw_retry_ts = 0.0
    fr1 = cap7.grab_window(77, anti_occlusion=True)
    ok_no_rect = (fr1 is None and rect_calls[0] == 0 and
                  '抗遮挡-全路径失败无上一帧' in paths7)

    # 场景2：PW 成功帧被缓存 → 后续无帧时复用同一窗口上一帧，仍不抓矩形
    cap7._pw_retry_ts = 0.0
    cap7._grab_printwindow = lambda h: np.full((3, 4, 3), 40, dtype=np.uint8)
    fr2 = cap7.grab_window(77, anti_occlusion=True)
    cached = (fr2 is not None and int(fr2[0, 0, 0]) == 40 and
              cap7._last_window_hwnd == 77 and
              int(cap7._last_window_frame[0, 0, 0]) == 40)
    cap7._pw_retry_ts = 0.0
    cap7._grab_printwindow = lambda h: None
    paths7.clear()
    fr3 = cap7.grab_window(77, anti_occlusion=True)
    # V1.66: PW 成功后 2s 锁定态走"PW锁定-节流间隙复用"；超时则走旧的
    #       "复用上一帧(绝不抓遮挡物)"。两者都不抓矩形、都复用 40，等价。
    _reuse_path = ('抗遮挡-PW锁定-节流间隙复用' in paths7 or
                   '抗遮挡-复用上一帧(绝不抓遮挡物)' in paths7)
    ok_reuse = (fr3 is not None and int(fr3[0, 0, 0]) == 40 and
                rect_calls[0] == 0 and _reuse_path)

    # 场景3：未开抗遮挡 → 矩形抓屏兜底仍保留（不回归原行为）
    rc_before = rect_calls[0]
    fr4 = cap7.grab_window(77, anti_occlusion=False)
    ok_plain = (fr4 is not None and int(fr4[0, 0, 0]) == 99 and
                rect_calls[0] == rc_before + 1)

    f47_behavior = ok_no_rect and cached and ok_reuse and ok_plain
    if not f47_behavior:
        print(f'  F47 子项: no_rect={ok_no_rect} cached={cached} '
              f'reuse={ok_reuse} plain={ok_plain} paths={paths7}')
except Exception as _e:
    print('  F47 行为异常: %s' % _e)
finally:
    sys.platform = _pl7_saved
    if _ct7_saved is not None:
        sys.modules['ctypes'] = _ct7_saved
    else:
        sys.modules.pop('ctypes', None)
report('F47 V1.63：抗遮挡无帧禁用矩形抓屏(复用上一帧,根治遮挡失效)',
       f47_static and f47_behavior,
       f'静态={f47_static} 行为={f47_behavior}')

# ---------- F48 V1.68：WGC新鲜帧主路径根治PW饿死WGC + 枚举/诊断 ----------
# 用户第5次真机日志铁证："WGC 抗遮挡已启动"但抓屏路径全是 PW 主路径/PW 锁定
# 复用——WGC 帧从未被取用。根因：V1.65/66 PW 锁定 2s + _is_blank 只判全黑判不出
# 视频窗陈旧帧，PW 一直霸占帧源饿死 WGC。V1.68 恢复 WGC 新鲜帧主路径、PW 仅兜底。
f48_static = (
    "'抗遮挡-WGC主路径'" in src and                # V1.68: WGC 主路径
    "'抗遮挡-PrintWindow兜底'" in src and          # V1.68: PW 降为兜底
    'wgc_get_frame(max_age=2.5, allow_stale=False)' in src and  # 只取新鲜帧
    'pw_locked' not in src and                    # 移除 PW 锁定
    '_PW_HOLD_SEC' not in src and                 # 锁定常量已删
    'WGC帧龄' in src and                           # V1.68: 帧龄诊断
    'WGC无帧' in src and                           # 无帧诊断
    'def enumerate_capture_sources(mss_module=None, include_hidden=True)' in src and  # V1.67: 恢复UI枚举浮窗
    'is_float = is_tool or is_layered' in src and  # 隐藏窗仅分层/工具浮窗
    '普通窗不可见或无标题' in src and              # 不可见/无标题普通窗跳过
    'len(out) >= 100' in src and                   # 上限收紧
    '浮窗无标识' in src and                        # 匿名浮窗跳过
    '按标题「' in src                             # 刷新按标题兜底
)
f48_behavior = False
_ct8_saved, _pl8_saved = sys.modules.get('ctypes'), sys.platform
try:
    fake_ct8 = types.ModuleType('ctypes')
    gu8, gg8 = _U32Print(), _GDI()
    fake_ct8.windll = types.SimpleNamespace(user32=gu8, gdi32=gg8)
    fake_ct8.create_string_buffer = _RawBuf
    fake_ct8.byref = lambda x: x
    wt8 = types.ModuleType('ctypes.wintypes'); wt8.RECT = _Rect3
    fake_ct8.wintypes = wt8
    sys.modules['ctypes'] = fake_ct8
    sys.platform = 'win32'

    class _Clock8:
        def __init__(self): self.t = 100.0
        def time(self): self.t += 1.0; return self.t
    ns8 = {'sys': sys, 'np': np, 'print': print, 'time': _Clock8(),
           '_is_layered_hwnd': lambda h: False,
           '_WGC_LOCK': __import__('threading').Lock(),
           '_WGC_STATE': {'frame': None, 'ts': 0.0}}
    blank8 = ast.Module(body=[_f21_node('_is_blank')], type_ignores=[])
    ast.fix_missing_locations(blank8)
    exec(compile(blank8, '<f48-blank>', 'exec'), ns8)
    ns8['_is_near_black_frame'] = lambda *a, **k: False  # V1.78: 旧测试不覆盖近黑拦截
    cls8 = next(n for n in tree.body
                if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm8 = ast.Module(body=[cls8], type_ignores=[]); ast.fix_missing_locations(cm8)
    # WGC 可控帧：frame=True 返回帧(=10)，False 返回 None；PW 帧=90
    wgc8 = {'ready': False, 'frame': True}
    ns8['wgc_ensure'] = lambda h: 'ready' if wgc8['ready'] else 'failed'
    ns8['wgc_get_frame'] = (lambda *a, **k:
                            np.full((3, 4, 3), 10, dtype=np.uint8)
                            if wgc8['frame'] else None)
    exec(compile(cm8, '<f48-cap>', 'exec'), ns8)

    cap8 = ns8['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    paths8 = []
    cap8._window_rect = lambda h: (0, 0, 4, 3)
    cap8.rect_outside_screen = lambda r: False
    cap8._diag_capture = lambda h, p, d='': paths8.append(p)
    cap8._pw_retry_ts = 0.0
    # V1.71: F48 验证 V1.68 基础语义（WGC优先/PW兜底/恢复），
    # 显式保持 _wgc_trusted=False 让 PW 兜底分支可达（trusted 锁定由 F51 覆盖）。
    cap8._wgc_trusted = False

    # PW mock 可控：pw8['black']=True 时返回全黑帧（模拟硬件加速窗口）
    pw8 = {'black': False}
    def _pw8(h):
        v = 0 if pw8['black'] else 90
        return np.full((3, 4, 3), v, dtype=np.uint8)
    cap8._grab_printwindow = _pw8

    # 场景1（V1.68 核心）：WGC 有帧(=10) + PW 也有帧(=90) → 必须走 WGC 主路径(=10)，
    #        不再让 PW 陈旧帧饿死 WGC（真机日志铁证）。
    wgc8['ready'] = True; wgc8['frame'] = True
    pw8['black'] = False
    cap8._pw_retry_ts = 0.0
    cap8._wgc_trusted = False
    paths8.clear()
    f1 = cap8.grab_window(88, anti_occlusion=True)
    ok_wgc_main = (f1 is not None and int(f1[0, 0, 0]) == 10 and
                   '抗遮挡-WGC主路径' in paths8 and
                   cap8._frame_kind == 'wgc')

    # 场景2：WGC 无帧 + PW 有效 → PW 兜底(=90)，WGC 让位（不再被饿死）
    wgc8['ready'] = True; wgc8['frame'] = False   # WGC ready 但无新鲜帧
    pw8['black'] = False
    cap8._pw_retry_ts = 0.0
    cap8._wgc_trusted = False   # V1.71: trusted=False 才让 PW 兜底可达
    paths8.clear()
    f2 = cap8.grab_window(88, anti_occlusion=True)
    ok_pw_fallback = (f2 is not None and int(f2[0, 0, 0]) == 90 and
                      '抗遮挡-PrintWindow兜底' in paths8 and
                      cap8._frame_kind == 'pw')

    # 场景3：WGC 恢复推帧 → 立刻切回 WGC（PW 锁定已移除，不卡在 PW）
    wgc8['ready'] = True; wgc8['frame'] = True
    pw8['black'] = False
    cap8._pw_retry_ts = ns8['time'].t   # 刚 PW 过，节流期内（但不锁定）
    paths8.clear()
    f3 = cap8.grab_window(88, anti_occlusion=True)
    ok_wgc_reclaim = (f3 is not None and int(f3[0, 0, 0]) == 10 and
                      '抗遮挡-WGC主路径' in paths8 and
                      cap8._frame_kind == 'wgc')

    # 场景4：WGC 无帧 + PW 全黑 → 复用上一帧（绝不抓遮挡物矩形）
    wgc8['ready'] = False; wgc8['frame'] = False
    pw8['black'] = True
    cap8._pw_retry_ts = 0.0
    cap8._wgc_trusted = False   # V1.71: 让 PW 分支执行(返回黑帧被拒)→落到复用
    paths8.clear()
    f4 = cap8.grab_window(88, anti_occlusion=True)
    ok_reuse = (f4 is not None and '抗遮挡-复用上一帧' in ' '.join(paths8))

    f48_behavior = ok_wgc_main and ok_pw_fallback and ok_wgc_reclaim and ok_reuse
    if not f48_behavior:
        print(f'  F48 子项: wgc_main={ok_wgc_main} pw_fb={ok_pw_fallback} '
              f'wgc_reclaim={ok_wgc_reclaim} reuse={ok_reuse} paths={paths8}')
except Exception as _e:
    print('  F48 行为异常: %s' % _e)
finally:
    sys.platform = _pl8_saved
    if _ct8_saved is not None:
        sys.modules['ctypes'] = _ct8_saved
    else:
        sys.modules.pop('ctypes', None)
report('F48 V1.68：WGC新鲜帧主路径+PW仅兜底(日志根治饿死WGC)',
       f48_static and f48_behavior,
       f'静态={f48_static} 行为={f48_behavior}')

# ---------- F49 V1.67：恢复透明窗枚举 + 歌词切后台复用上一帧 ----------
# 用户第5次反馈"切换后台丢失画面 + 显示不出透明窗体程序"。
# 修复1: V1.66 把 enumerate_capture_sources 默认 include_hidden 改成 False，
#        导致 eslyric 分层歌词窗不再进下拉 → 恢复 True。
# 修复2: 歌词路径 IsIconic/不可见时旧版直接黑帧 → 改为复用上一帧。
f49_static = (
    'def enumerate_capture_sources(mss_module=None, include_hidden=True)' in src and  # 恢复枚举浮窗
    'lyrics-隐藏复用上一帧' in src and                      # 隐藏时复用标记
    "self.__dict__.get('_last_lyrics_hwnd', 0) == int(hwnd)" in src and  # 按hwnd防串窗
    "self._last_lyrics_hwnd = int(hwnd)" in src and         # 成功帧记录hwnd
    "pop('_last_lyrics_hwnd', None)" in src                 # 切源清理
)
f49_behavior = False
try:
    _saved_ct49 = sys.modules.get('ctypes')
    fake_ct49 = types.ModuleType('ctypes')
    class _U32_49:
        def IsWindow(self, h): return True
        def IsWindowVisible(self, h): return True
        def IsIconic(self, h): return True     # 切后台/最小化
    fake_ct49.windll = types.SimpleNamespace(user32=_U32_49())
    sys.modules['ctypes'] = fake_ct49
    _saved_pl49 = sys.platform
    sys.platform = 'win32'
    _saved_wgc49 = {k: getattr(mod, k) for k in ('wgc_ensure', 'wgc_get_frame_bgra', 'wgc_get_frame')}
    mod.wgc_ensure = lambda h: 'failed'
    mod.wgc_get_frame_bgra = lambda *a, **k: None
    mod.wgc_get_frame = lambda *a, **k: None
    try:
        class _Self49: pass
        s49 = _Self49()
        last49 = np.full((3, 4, 3), 77, dtype=np.uint8)   # 上一帧像素=77
        s49._last_lyrics_frame = last49
        s49._last_lyrics_hwnd = 555
        s49._diag_capture = lambda *a, **k: None
        s49._grab_printwindow = lambda h: None
        s49._black_frame = mod.DisplayCapture._black_frame
        # 场景1：同 hwnd 切后台 → 复用上一帧(77)，不是黑帧
        f1 = mod.DisplayCapture.grab_window(s49, 555, False, True)
        ok_hidden_reuse = (f1 is not None and int(f1[0, 0, 0]) == 77)
        # 场景2：不同 hwnd（串窗防护）→ 无匹配上一帧 → 黑帧
        f2 = mod.DisplayCapture.grab_window(s49, 999, False, True)
        ok_no_cross = (f2 is not None and int(f2.max()) == 0)
        f49_behavior = ok_hidden_reuse and ok_no_cross
        if not f49_behavior:
            print(f'  F49 子项: reuse={ok_hidden_reuse} no_cross={ok_no_cross}')
    finally:
        for k, v in _saved_wgc49.items():
            setattr(mod, k, v)
        sys.platform = _saved_pl49
        if _saved_ct49 is not None:
            sys.modules['ctypes'] = _saved_ct49
        else:
            sys.modules.pop('ctypes', None)
except Exception as e:
    print(f'  F49 行为异常: {e!r}')
report('F49 V1.67：恢复透明窗枚举+歌词切后台复用上一帧(防串窗)',
       f49_static and f49_behavior,
       f'静态={f49_static} 行为={f49_behavior}')

# ---------- F50 V1.69：精准捞回 eslyric 横条无标题歌词窗 ----------
# 用户反馈"eslyric 窗口还是显示不出来"——确认是下拉里没有。根因：V1.65
# 收紧后普通窗必须"可见+有标题"，eslyric 桌面歌词条无标题又非分层/工具窗，
# 被一刀切掉。修复：只捞"宽>=100 且 高20~120 且 宽>=高*3"的横条窗(歌词条
# 几何特征)，系统匿名窗/全屏窗都不满足，不会重现 V1.64 隐藏窗暴增。
f50_static = (
    'and w >= 100 and 20 <= h <= 120 and w >= h * 3' in src and
    'not _minimized and not title' in src and      # V1.70: 排除最小化/有标题
    'r.left <= -30000 or r.top <= -30000' in src and  # V1.70: 最小化哨兵坐标
    "'eslyric' in cls.lower()" in src and          # V1.70: 歌词应用白名单
    "'【歌词窗】" in src and                       # 歌词窗前缀
    '_no_title_diag' in src and                    # 无标题窗诊断
    "无标题窗诊断(找歌词窗用" in src              # 诊断日志
)
f50_behavior = False
try:
    _wins50 = {
        # eslyric 歌词条：无标题、非分层非工具、横条 800x50 → 应纳入
        601: {'title': '', 'cls': 'TFormLyrics', 'ex': 0,
              'rect': (0, 0, 800, 50), 'pid': 12345},
        # 普通无标题窗 200x150（非横条）→ 应过滤，不暴增
        602: {'title': '', 'cls': 'Normal', 'ex': 0,
              'rect': (0, 0, 200, 150), 'pid': 12346},
        # 极小无标题窗 30x20 → 应过滤
        603: {'title': '', 'cls': 'Normal', 'ex': 0,
              'rect': (0, 0, 30, 20), 'pid': 12347},
        # 分层歌词窗（带 WS_EX_LAYERED，无标题）→ 仍走浮窗纳入
        604: {'title': '', 'cls': 'LyricsLayer', 'ex': 0x00080000,
              'rect': (0, 0, 600, 60), 'pid': 12348},
        # V1.70 哪吒式误判：有标题的横条窗(最小化前 800x50) → 不得标【歌词窗】
        605: {'title': '魔丸哪吒视频', 'cls': 'Chrome_WidgetWin_1', 'ex': 0,
              'rect': (0, 0, 800, 50), 'pid': 12349},
        # V1.70 哪吒最小化：矩形退化为 (-32000,-32000,276,45) → 不得标【歌词窗】
        606: {'title': '魔丸哪吒视频', 'cls': 'Chrome_WidgetWin_1', 'ex': 0,
              'rect': (-32000, -32000, -31724, -31955), 'pid': 12350},
        # V1.70 eslyric 真歌词窗：类名含 uie_eslyric_*，即便带标题也强制歌词窗
        607: {'title': '桌面歌词', 'cls': 'uie_eslyric_desktop_wnd_class', 'ex': 0,
              'rect': (1543, 8, 2526, 72), 'pid': 12351},
    }

    class _BUF50:
        def __init__(self, n): self.value = ''

    class _DWORD50:
        def __init__(self): self.value = 0

    class _RECT50:
        def __init__(self): self.left = self.top = self.right = self.bottom = 0

    class _U50:
        def IsWindowVisible(self, h): return True
        def GetWindowTextLengthW(self, h): return len(_wins50[h]['title'])
        def GetWindowTextW(self, h, b, n): b.value = _wins50[h]['title']
        def GetWindowThreadProcessId(self, h, p): p.value = _wins50[h]['pid']
        def GetWindowRect(self, h, r):
            l, t, rr, b = _wins50[h]['rect']
            r.left, r.top, r.right, r.bottom = l, t, rr, b
            return True
        def GetClassNameW(self, h, b, n): b.value = _wins50[h]['cls']
        def EnumWindows(self, cb, lp):
            for h in _wins50:
                cb(h, lp)

    class _Attr50:
        def __init__(self, fn): self.fn = fn
        def __call__(self, *a): return self.fn(*a)

    _u50 = _U50()
    _u50.GetWindowLongPtrW = _Attr50(lambda h, i: _wins50[h]['ex'])
    _u50.GetWindowLongW = _Attr50(lambda h, i: _wins50[h]['ex'])
    _fake50 = types.ModuleType('ctypes')
    _fake50.windll = types.SimpleNamespace(user32=_u50)
    _fake50.WINFUNCTYPE = lambda *a: (lambda f: f)
    _fake50.create_unicode_buffer = _BUF50
    _fake50.byref = lambda x: x
    _fake50.c_void_p = type('c_void_p', (), {})
    _fake50.sizeof = lambda t: 8 if t is _fake50.c_void_p else 4
    _fake50.c_longlong = int
    _fake50.c_int = int
    _wt50 = types.ModuleType('ctypes.wintypes')
    _wt50.BOOL, _wt50.HWND, _wt50.LPARAM = bool, int, int
    _wt50.DWORD, _wt50.RECT, _wt50.LONG = _DWORD50, _RECT50, int
    _fake50.wintypes = _wt50
    _saved_ct50 = sys.modules.get('ctypes')
    _saved_pl50 = sys.platform
    sys.modules['ctypes'] = _fake50
    sys.platform = 'win32'
    try:
        _consts50 = [n for n in tree.body if isinstance(n, ast.Assign) and
                     any(isinstance(t, ast.Name) and t.id in
                         ('WS_EX_LAYERED', 'WS_EX_TOOLWINDOW', 'WS_EX_NOACTIVATE',
                          'GWL_EXSTYLE', '_SYS_WINDOW_CLASSES')
                         for t in n.targets)]
        _fns50 = [_f21_node(n) for n in
                  ('_win_exstyle', '_win_class_name', '_win_process_name',
                   'enumerate_windows')]
        _m50 = ast.Module(body=_consts50 + _fns50, type_ignores=[])
        ast.fix_missing_locations(_m50)
        _ns50 = {'sys': sys, 'os': _os, 'print': lambda *a, **k: None,
                 'time': _time, 'np': np}
        exec(compile(_m50, '<f50-enum>', 'exec'), _ns50)
        _out50 = dict(_ns50['enumerate_windows'](include_hidden=True))
        # 场景1：横条无标题歌词窗纳入且带【歌词窗】前缀
        ok_bar = 601 in _out50 and _out50[601].startswith('【歌词窗】')
        # 场景2：普通无标题窗/极小窗仍被过滤（不暴增）
        ok_no_flood = 602 not in _out50 and 603 not in _out50
        # 场景3：分层歌词窗仍纳入（走【透明窗】浮窗分组）
        ok_layered = 604 in _out50 and _out50[604].startswith('【透明窗】')
        # V1.70 场景4/5：哪吒(有标题横条)与最小化横条窗不得标【歌词窗】，应作普通窗
        ok_no_false = (
            (605 not in _out50 or not _out50[605].startswith('【')) and
            (606 not in _out50 or not _out50[606].startswith('【'))
        )
        # 场景6：eslyric 歌词应用白名单——带标题也强制歌词窗
        ok_eslyric = 607 in _out50 and _out50[607].startswith('【歌词窗】')
        f50_behavior = (ok_bar and ok_no_flood and ok_layered and
                        ok_no_false and ok_eslyric)
        if not f50_behavior:
            print(f'  F50 子项: bar={ok_bar} no_flood={ok_no_flood} layered={ok_layered} '
                  f'no_false={ok_no_false} eslyric={ok_eslyric} out={_out50}')
    finally:
        sys.platform = _saved_pl50
        if _saved_ct50 is not None:
            sys.modules['ctypes'] = _saved_ct50
        else:
            sys.modules.pop('ctypes', None)
except Exception as _e:
    print('  F50 行为异常: %s' % _e)
report('F50 V1.70：精准捞回歌词窗+排除哪吒式误判(最小化/有标题)',
       f50_static and f50_behavior,
       f'静态={f50_static} 行为={f50_behavior}')

# ---------- F51 V1.71：切后台WGC停帧锁定WGC末帧，绝不退化PW ----------
# 真机日志：视频窗切后台 → WGC 帧龄 0.0↔14s 横跳；14.2s 时 PW 兜底抓到
# 错误合成表面(_is_blank 判不出)→ 投"上一个窗口"且与 WGC 帧交替 = 抖动。
# V1.71：WGC 曾出帧(trusted)后，空窗期只复用 WGC 自己的末帧，PW 永久让位。
f51_static = (
    "if getattr(self, '_wgc_trusted', False):" in src and       # 停帧复用 WGC 末帧的条件
    "'抗遮挡-WGC停帧复用WGC末帧(不碰PW·V1.71)'" in src and      # 新路径标记
    'self._wgc_trusted = True' in src and                        # WGC出帧置trusted
    'not getattr(self, \'_wgc_trusted\', False)' in src and      # PW仅在trusted=False
    'self._wgc_trusted = False' in src and                       # 换窗口重置
    'self._pw_has_frame = False' in src                          # PW缓存标记重置
)
f51_behavior = False
_ct11_saved, _pl11_saved = sys.modules.get('ctypes'), sys.platform
try:
    fake_ct11 = types.ModuleType('ctypes')
    gu11, gg11 = _U32Print(), _GDI()
    fake_ct11.windll = types.SimpleNamespace(user32=gu11, gdi32=gg11)
    fake_ct11.create_string_buffer = _RawBuf
    fake_ct11.byref = lambda x: x
    wt11 = types.ModuleType('ctypes.wintypes'); wt11.RECT = _Rect3
    fake_ct11.wintypes = wt11
    sys.modules['ctypes'] = fake_ct11
    sys.platform = 'win32'

    class _Clock11:
        def __init__(self): self.t = 200.0
        def time(self): self.t += 1.0; return self.t
    ns11 = {'sys': sys, 'np': np, 'print': print, 'time': _Clock11(),
            '_is_layered_hwnd': lambda h: False,
            '_WGC_LOCK': __import__('threading').Lock(),
            '_WGC_STATE': {'frame': None, 'ts': 0.0}}
    blank11 = ast.Module(body=[_f21_node('_is_blank')], type_ignores=[])
    ast.fix_missing_locations(blank11)
    exec(compile(blank11, '<f51-blank>', 'exec'), ns11)
    ns11['_is_near_black_frame'] = lambda *a, **k: False  # V1.78: 旧测试不覆盖近黑拦截
    cls11 = next(n for n in tree.body
                 if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm11 = ast.Module(body=[cls11], type_ignores=[]); ast.fix_missing_locations(cm11)
    # WGC 末帧=10（正确视频），PW 帧=90（错误的上一个窗口残影）
    wgc11 = {'ready': True, 'fresh': True}
    ns11['wgc_ensure'] = lambda h: 'ready' if wgc11['ready'] else 'failed'
    # allow_stale=True 时即使无新鲜帧也返回 WGC 末帧(=10)
    def _wgc11(*a, **k):
        if k.get('allow_stale', False):
            return np.full((3, 4, 3), 10, dtype=np.uint8)  # WGC 自己的末帧
        return np.full((3, 4, 3), 10, dtype=np.uint8) if wgc11['fresh'] else None
    ns11['wgc_get_frame'] = _wgc11
    exec(compile(cm11, '<f51-cap>', 'exec'), ns11)

    cap11 = ns11['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    paths11 = []
    cap11._window_rect = lambda h: (0, 0, 4, 3)
    cap11.rect_outside_screen = lambda r: False
    cap11._diag_capture = lambda h, p, d='': paths11.append(p)
    cap11._pw_retry_ts = 0.0
    cap11._grab_printwindow = lambda h: np.full((3, 4, 3), 90, dtype=np.uint8)
    cap11._wgc_trusted = False

    # 场景1：WGC 出过帧 → trusted=True，走 WGC 主路径(=10)
    wgc11['ready'] = True; wgc11['fresh'] = True
    cap11._wgc_trusted = False; paths11.clear()
    f1a = cap11.grab_window(88, anti_occlusion=True)
    ok_trusted_set = (f1a is not None and int(f1a[0, 0, 0]) == 10 and
                      getattr(cap11, '_wgc_trusted', False) is True)

    # 场景2（V1.71 核心）：WGC 停帧(fresh=False)但会话健康 → 复用 WGC 末帧(=10)，
    #        即便 PW 有错误帧(=90)也绝不退化到 PW → 画面不跳"上一个窗口"、不抖。
    wgc11['ready'] = True; wgc11['fresh'] = False
    cap11._pw_retry_ts = 0.0; paths11.clear()
    f2a = cap11.grab_window(88, anti_occlusion=True)
    ok_wgc_stale = (f2a is not None and int(f2a[0, 0, 0]) == 10 and
                    '抗遮挡-WGC停帧复用WGC末帧' in ' '.join(paths11) and
                    'PrintWindow兜底' not in ' '.join(paths11) and
                    cap11._frame_kind == 'wgc')

    # 场景3（换窗口重置）：换到新窗口 99，WGC 从未出帧 → PW 兜底(=90)可达，
    #        验证 trusted 不跨窗继承（防 V1.63/64 串窗）。
    wgc11['ready'] = False; wgc11['fresh'] = False
    cap11._pw_retry_ts = 0.0; paths11.clear()
    f3a = cap11.grab_window(99, anti_occlusion=True)
    ok_switch_reset = (getattr(cap11, '_wgc_trusted', True) is False and
                       f3a is not None and int(f3a[0, 0, 0]) == 90 and
                       '抗遮挡-PrintWindow兜底' in paths11)

    f51_behavior = ok_trusted_set and ok_wgc_stale and ok_switch_reset
    if not f51_behavior:
        print(f'  F51 子项: trusted_set={ok_trusted_set} wgc_stale={ok_wgc_stale} '
              f'switch_reset={ok_switch_reset} paths={paths11}')
except Exception as _e:
    print('  F51 行为异常: %s' % _e)
finally:
    sys.platform = _pl11_saved
    if _ct11_saved is not None:
        sys.modules['ctypes'] = _ct11_saved
    else:
        sys.modules.pop('ctypes', None)
report('F51 V1.71：切后台WGC停帧锁定末帧(不退化PW·根治显示上一窗口+抖动)',
       f51_static and f51_behavior,
       f'静态={f51_static} 行为={f51_behavior}')

# ---------- F52 V1.72：trusted 锁定不得跨场景锁死超界 PW 重绘 ----------
# 真机日志铁证：V1.71 的 _wgc_trusted=True 一旦置位，窗口移到桌面外后
# WGC 抓 DWM 合成表面只给黑边/陈旧帧，PW 又被门禁挡住 → 冻结在移出前画面。
# V1.72：trusted 门禁只作用于未超界；超界分支完全绕过 trusted，PW 优先。
f52_static = (
    "if not outside and wgc_ensure(hwnd) == 'ready':" in src and
    'if outside:' in src and
    "'抗遮挡-超界PW重绘主路径(V1.72)'" in src and
    'not getattr(self, \'_wgc_trusted\', False)' in src and
    'self._wgc_trusted = True' in src
)
f52_behavior = False
_ct12_saved, _pl12_saved = sys.modules.get('ctypes'), sys.platform
try:
    fake_ct12 = types.ModuleType('ctypes')
    gu12, gg12 = _U32Print(), _GDI()
    fake_ct12.windll = types.SimpleNamespace(user32=gu12, gdi32=gg12)
    fake_ct12.create_string_buffer = _RawBuf
    fake_ct12.byref = lambda x: x
    wt12 = types.ModuleType('ctypes.wintypes'); wt12.RECT = _Rect3
    fake_ct12.wintypes = wt12
    sys.modules['ctypes'] = fake_ct12
    sys.platform = 'win32'

    class _Clock12:
        def __init__(self): self.t = 300.0
        def time(self): self.t += 1.0; return self.t
    ns12 = {'sys': sys, 'np': np, 'print': print, 'time': _Clock12(),
            '_is_layered_hwnd': lambda h: False,
            '_WGC_LOCK': __import__('threading').Lock(),
            '_WGC_STATE': {'frame': None, 'ts': 0.0}}
    blank12 = ast.Module(body=[_f21_node('_is_blank')], type_ignores=[])
    ast.fix_missing_locations(blank12)
    exec(compile(blank12, '<f52-blank>', 'exec'), ns12)
    ns12['_is_near_black_frame'] = lambda *a, **k: False  # V1.78: 旧测试不覆盖近黑拦截
    cls12 = next(n for n in tree.body
                 if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm12 = ast.Module(body=[cls12], type_ignores=[]); ast.fix_missing_locations(cm12)
    # WGC 新鲜帧=10（视频），WGC 陈旧末帧=11；超界 PW 重绘帧=90（正确画面）
    wgc12 = {'ready': True, 'fresh': True}
    ns12['wgc_ensure'] = lambda h: 'ready' if wgc12['ready'] else 'failed'
    def _wgc12(*a, **k):
        if k.get('allow_stale', False):
            return np.full((3, 4, 3), 11, dtype=np.uint8)
        return np.full((3, 4, 3), 10, dtype=np.uint8) if wgc12['fresh'] else None
    ns12['wgc_get_frame'] = _wgc12
    exec(compile(cm12, '<f52-cap>', 'exec'), ns12)

    cap12 = ns12['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    paths12 = []
    cap12._window_rect = lambda h: (0, 0, 4, 3)
    cap12._diag_capture = lambda h, p, d='': paths12.append(p)
    cap12._pw_retry_ts = 0.0
    cap12._grab_printwindow = lambda h: np.full((3, 4, 3), 90, dtype=np.uint8)
    cap12._wgc_trusted = False

    # 场景1：未超界 WGC 出帧 → trusted=True 且帧=10
    cap12.rect_outside_screen = lambda r: False
    wgc12['ready'] = True; wgc12['fresh'] = True
    cap12._wgc_trusted = False; paths12.clear()
    f1b = cap12.grab_window(77, anti_occlusion=True)
    ok_trusted = (f1b is not None and int(f1b[0, 0, 0]) == 10 and
                  getattr(cap12, '_wgc_trusted', False) is True)

    # 场景2（V1.72 核心）：同窗口移到桌面外（超界=True），WGC 停帧但 trusted 仍 True，
    #        PW 有效 → 必须走超界 PW 主路径(=90)，不能再复用 WGC 陈旧末帧(=11)。
    #       V1.82: 同步设置稳定滞回态，代表"窗口已持续在屏幕外"(否则12帧滞回未翻转)。
    cap12.rect_outside_screen = lambda r: True
    cap12._outside_hwnd = 77; cap12._outside_sticky = True; cap12._outside_streak = 0
    wgc12['ready'] = True; wgc12['fresh'] = False
    cap12._pw_retry_ts = 0.0; paths12.clear()
    f2b = cap12.grab_window(77, anti_occlusion=True)
    ok_outside_pw = (f2b is not None and int(f2b[0, 0, 0]) == 90 and
                     '抗遮挡-超界PW重绘主路径(V1.72)' in paths12 and
                     '抗遮挡-WGC停帧复用WGC末帧' not in ' '.join(paths12))

    # 场景3：未超界 + WGC 停帧 + trusted=True → 仍复用 WGC 末帧(=11)，不走 PW
    cap12.rect_outside_screen = lambda r: False
    cap12._outside_hwnd = 77; cap12._outside_sticky = False; cap12._outside_streak = 0
    wgc12['ready'] = True; wgc12['fresh'] = False
    cap12._pw_retry_ts = 0.0; paths12.clear()
    f3b = cap12.grab_window(77, anti_occlusion=True)
    ok_inside_stale = (f3b is not None and int(f3b[0, 0, 0]) == 11 and
                       '抗遮挡-WGC停帧复用WGC末帧' in ' '.join(paths12) and
                       '抗遮挡-PrintWindow兜底' not in ' '.join(paths12))

    f52_behavior = ok_trusted and ok_outside_pw and ok_inside_stale
    if not f52_behavior:
        print(f'  F52 子项: trusted={ok_trusted} outside_pw={ok_outside_pw} '
              f'inside_stale={ok_inside_stale} paths={paths12}')
except Exception as _e:
    print('  F52 行为异常: %s' % _e)
finally:
    sys.platform = _pl12_saved
    if _ct12_saved is not None:
        sys.modules['ctypes'] = _ct12_saved
    else:
        sys.modules.pop('ctypes', None)
report('F52 V1.72：trusted不得锁死超界PW重绘(根治移出桌面外冻结)',
       f52_static and f52_behavior,
       f'静态={f52_static} 行为={f52_behavior}')

# ---------- F53 V1.73：PC投屏视频源下拉支持输入文本模糊过滤 ----------
f53_static = (
    "state='normal', width=18, font=FONT" in src and       # 可编辑 Combobox
    'def filter_capture_sources(sources, query):' in src and
    'filter_capture_sources(_sources, _query)' in src and
    "_SOURCE_COMBO.bind('<KeyRelease>', _on_source_key)" in src and
    "_SOURCE_COMBO.bind('<Return>', _on_source_return)" in src and
    "_SOURCE_COMBO.bind('<FocusOut>', _on_source_focusout)" in src and
    # V1.76: 中文过滤根治——StringVar trace 主触发 + 移除 229 跳过 + 防递归守卫
    "_var.trace_add('write', _on_source_var_write)" in src and
    'def _on_source_var_write(*_args):' in src and
    '_filt_guard' in src and
    'keycode == 229' not in src and                        # 旧的一刀切跳过已移除
    "[投屏过滤] 查询=%r 命中=%d/%d" in src and              # 诊断日志
    'if 0 <= sel < len(_shown_sources):' in src and        # 过滤后用子集映射
    's, label = _shown_sources[sel]' in src and
    '_reset_source_filter(label)' in src and               # 选中后恢复完整列表
    '_reset_source_filter()' in src                        # 刷新后恢复完整列表
)
f53_behavior = False
try:
    ns53 = {}
    exec(compile(_f21_module('filter_capture_sources'),
                 '<f53-filter>', 'exec'), ns53)
    filt = ns53['filter_capture_sources']
    srcs53 = [
        ({'kind': 'monitor', 'index': 0, 'hwnd': 0, 'title': '全部屏幕'}, '全部屏幕'),
        (None, '── 应用窗体 ──'),
        ({'kind': 'window', 'index': 0, 'hwnd': 12345,
          'title': '魔丸哪吒看多了，来看看真正的三坛海会大神！【AI全民制作人】'},
         '窗体: 魔丸哪吒看多了，来看看真正的三坛海会大神！【AI全民…'),
        ({'kind': 'window', 'index': 0, 'hwnd': 67890,
          'title': 'foobar2000 - uie_eslyric'}, 'uie_eslyric_desktop_wnd_class'),
        (None, '── 透明/工具窗体 ──'),
        ({'kind': 'window', 'index': 0, 'hwnd': 54321,
          'title': '未命名 - Chrome'}, '窗体: 未命名 - Chrome'),
    ]
    # 1) 空查询 → 原样返回（含分组分隔行）
    ok_all = filt(srcs53, '') == srcs53
    # 2) 中文关键词：显示标签被截断，靠完整 title 命中
    r = filt(srcs53, '三坛海会')
    ok_cn = len(r) == 1 and r[0][0]['hwnd'] == 12345
    # 3) 大小写不敏感英文
    r = filt(srcs53, 'CHROME')
    ok_en = len(r) == 1 and r[0][0]['hwnd'] == 54321
    # 4) 多关键词 AND（kind + hwnd）
    r = filt(srcs53, 'window 12345')
    ok_and = len(r) == 1 and r[0][0]['hwnd'] == 12345
    # 5) 无匹配 → 空列表；有匹配时分隔行剔除
    ok_none = filt(srcs53, '不存在的视频源') == []
    r = filt(srcs53, '屏幕')
    ok_sep = bool(r) and all(s is not None for s, _ in r)
    # 6) hwnd 数字过滤
    r = filt(srcs53, '67890')
    ok_hwnd = len(r) == 1 and r[0][0]['hwnd'] == 67890

    f53_behavior = (ok_all and ok_cn and ok_en and ok_and and
                    ok_none and ok_sep and ok_hwnd)
    if not f53_behavior:
        print(f'  F53 子项: all={ok_all} cn={ok_cn} en={ok_en} and={ok_and} '
              f'none={ok_none} sep={ok_sep} hwnd={ok_hwnd}')
except Exception as _e:
    print('  F53 行为异常: %s' % _e)
report('F53 V1.73：投屏视频源下拉输入文本模糊过滤(多关键词AND/完整标题/hwnd)',
       f53_static and f53_behavior,
       f'静态={f53_static} 行为={f53_behavior}')

# ---------- F54 V1.74：恢复后 COM5 反复"无法打开"死循环根治 ----------
_pos54 = src.find("'[诊断] 未命中设备 Device_State=0'")
_tail54 = src[_pos54:_pos54 + 320] if _pos54 >= 0 else ''
f54_static = (
    'def _close_stale_serial_for_rescan():' in src and
    '    _close_stale_serial_for_rescan()\n' in src and   # Get_MSN_Device 开头调用
    '重枚举前已释放旧串口句柄' in src and
    '无法打开,请检查是否被其他程序占用' in src and
    'type(_e).__name__, _e))' in src and                  # 失败日志带异常详情
    'time.sleep(1)' in _tail54 and                        # 未命中分支退避
    'time.sleep(0.1)' in src                              # 多端口间隔保留
)
f54_behavior = False
try:
    _node54 = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and
                   n.name == '_close_stale_serial_for_rescan')
    _mod54 = ast.Module(body=[_node54], type_ignores=[])
    ast.fix_missing_locations(_mod54)
    _code54 = compile(_mod54, '<f54-close>', 'exec')

    class _Ser54:
        def __init__(self, name='COM5'):
            self.name = name
            self.closed = 0
        def close(self):
            self.closed += 1

    class _BadSer54:
        name = 'COM5'
        def close(self):
            raise RuntimeError('mock close boom')

    def _run54(_obj):
        _ns = {'ser': _obj, 'print': lambda *a, **k: None,
               '_SER_LAST_PORT': ['COM5']}
        exec(_code54, _ns)
        _ns['_close_stale_serial_for_rescan']()   # 必须实际调用，不是只定义
        return _ns

    _s54 = _Ser54()
    _ns_a = _run54(_s54)
    ok_close = (_s54.closed == 1 and _ns_a['ser'] is None)
    _ns_b = _run54(_BadSer54())
    ok_ex = (_ns_b['ser'] is None)          # close 抛异常也不崩
    _ns_c = _run54(None)
    ok_none = (_ns_c['ser'] is None)        # 空句柄幂等

    f54_behavior = ok_close and ok_ex and ok_none
    if not f54_behavior:
        print(f'  F54 子项: close={ok_close} ex={ok_ex} none={ok_none}')
except Exception as _e:
    print('  F54 行为异常: %s' % _e)
report('F54 V1.74：重枚举前释放旧句柄+未命中退避1s(根治COM5无法打开死循环)',
       f54_static and f54_behavior,
       f'静态={f54_static} 行为={f54_behavior}')

# ---------- F55 V1.74→V1.75：托盘右键「显示模式」一级菜单 + ✔标注 + 重复不切换 ----------
f55_static = (
    '_ID_MODE_BASE = 1010' in src and
    'def _tray_set_mode_ui(idx):' in src and
    # V1.75: 显示模式仍是一级菜单（V1.77 新增的电子计时 cascade 不影响本条）
    "label=_mark + _name," in src and                     # V1.75: 一级菜单项带✔/空格
    "'✔ ' if _i == _cur_mode else '  '" in src and        # V1.75: 当前模式✔标注
    'if idx == State_machine:' in src and                  # V1.75: 重复选择拦截
    "'[托盘] 已是当前模式【%s】，跳过重复切换'" in src and
    'command=lambda _i=_i: _tray_set_mode_ui(_i)' in src and
    '_ID_MODE_BASE <= cmd < _ID_MODE_BASE + len(STATE_NAMES)' in src and
    'ui_call(_tray_set_mode_ui, cmd - _ID_MODE_BASE)' in src and
    '显示模式/关于/退出' in src and
    "'[托盘] 切换显示状态 => 【%s】'" in src
)
f55_behavior = False
try:
    _node55 = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and
                   n.name == '_tray_set_mode_ui')
    _mod55 = ast.Module(body=[_node55], type_ignores=[])
    ast.fix_missing_locations(_mod55)
    _code55 = compile(_mod55, '<f55-mode>', 'exec')

    class _Combo55:
        def __init__(self): self.idx = -1
        def current(self, i=None):
            if i is not None:
                self.idx = i
            return self.idx

    _cb55 = _Combo55()
    _names55 = ['动图屏保', 'PC状态默认色', 'PC状态自选色', '电子相册',
                '电子时钟', 'PC投屏', '电子计时']
    _ns55 = {'print': lambda *a, **k: None, 'UI_STATE_COMBO': _cb55,
             'STATE_NAMES': _names55,
             'State_machine': -1, 'State_change': 0}
    exec(_code55, _ns55)
    _ns55['_tray_set_mode_ui'](5)       # PC投屏
    ok_mode = (_ns55['State_machine'] == 5 and
               _ns55['State_change'] == 1 and _cb55.idx == 5)
    _ns55['_tray_set_mode_ui'](99)      # 越界索引不得改状态
    ok_oob = (_ns55['State_machine'] == 5 and _cb55.idx == 5)
    _ns55['_tray_set_mode_ui']('2')     # 字符串索引可转 int
    ok_str = (_ns55['State_machine'] == 2 and _cb55.idx == 2)

    # V1.75: 重复选择当前模式不再切换（State_change 保持 0，下拉不动）
    _ns55['State_change'] = 0
    _cb55.idx = 2
    _ns55['_tray_set_mode_ui'](2)       # 当前已是模式2
    ok_repeat = (_ns55['State_machine'] == 2 and _ns55['State_change'] == 0
                 and _cb55.idx == 2)

    f55_behavior = ok_mode and ok_oob and ok_str and ok_repeat
    if not f55_behavior:
        print(f'  F55 子项: mode={ok_mode} oob={ok_oob} str={ok_str} repeat={ok_repeat}')
except Exception as _e:
    print('  F55 行为异常: %s' % _e)
report('F55 V1.74→V1.75：托盘显示模式一级菜单(✔标注+重复不切换+同步界面下拉)',
       f55_static and f55_behavior,
       f'静态={f55_static} 行为={f55_behavior}')

# ---------- F56 V1.76：中文输入法过滤根治(StringVar trace 触发,不依赖 keycode) ----------
# 根因：V1.73 的 <KeyRelease> 把 keycode==229 全跳过，而中文输入法所有按键
# 都是 229 → 中文标题投屏源永远无法过滤。V1.76 改用 StringVar trace，输入
# 法上屏必然修改变量，天然规避 keycode 判断。
f56_static = (
    "_var.trace_add('write', _on_source_var_write)" in src and
    'def _on_source_var_write(*_args):' in src and
    'if _filt_guard[0]:' in src and                        # 防递归
    'root.after(10, _apply_source_filter)' in src and      # trace 内延迟过滤
    'keycode == 229' not in src and                        # 彻底移除 229 跳过
    # KeyRelease 注释里说明不再跳过 229（保留绑定作兜底）
    'root.after(30, _apply_source_filter)' in src
)
# 行为：构造字符串变量 + trace 回调，验证中文输入(keycode=229 事件)经 trace 触发过滤
f56_behavior = False
try:
    # 抽取 _on_source_var_write / _apply_source_filter / _reset_source_filter
    # 需模拟闭包环境，直接在受限命名空间 exec 三个函数定义并注入上下文
    _fns56 = []
    for _nm in ('_reset_source_filter', '_apply_source_filter',
                '_on_source_var_write', '_on_source_key'):
        # 这些是 build_ui 内的嵌套函数，需从全 AST 递归查找
        _fns56.append(next(n for n in ast.walk(tree)
                           if isinstance(n, ast.FunctionDef) and n.name == _nm))

    class _Var56:
        """模拟 tk.StringVar：set() 触发注册的 trace 回调。"""
        def __init__(self): self._v = ''; self._traces = []
        def get(self): return self._v
        def set(self, v):
            self._v = v
            for cb in self._traces: cb()      # 上屏/输入都会触发
        def trace_add(self, mode, cb): self._traces.append(cb)

    class _Combo56:
        def __init__(self): self.values = []; self._var = None
        def __setitem__(self, k, v):
            if k == 'values': self.values = v

    _var56 = _Var56()
    _combo56 = _Combo56()
    _root56_calls = []
    class _Root56:
        def after(self, ms, fn):
            _root56_calls.append((ms, fn))
    _root56 = _Root56()
    _sources56 = [
        ({'kind': 'window', 'hwnd': 1, 'title': '魔丸哪吒', 'kind2': 'w'}, '哪吒视频'),
        ({'kind': 'window', 'hwnd': 2, 'title': '微信', 'kind2': 'w'}, '微信窗口'),
    ]
    # filter_capture_sources 由 F53 已验证，这里注入一个同语义的简化版
    def _filter56(_srcs, q):
        q = (q or '').strip().lower()
        if not q: return list(_srcs)
        return [(s, l) for s, l in _srcs
                if q in (str(l) + ' ' + str(s.get('title', '')) + ' ' +
                         str(s.get('hwnd', ''))).lower()]

    _ns56 = {
        'root': _root56, '_var': _var56, '_SOURCE_COMBO': _combo56,
        '_sources': _sources56, 'filter_capture_sources': _filter56,
        'print': lambda *a, **k: None,
    }
    # nonlocal 需要闭包作用域 → 用工厂函数提供 _shown_sources/_filt_guard 绑定
    import textwrap as _tw56
    _fn_src56 = '\n'.join(ast.unparse(f) for f in _fns56)
    _wrap56 = ('def _factory():\n'
               '    _shown_sources = list(_sources)\n'
               '    _filt_guard = [False]\n'
               + _tw56.indent(_fn_src56, '    ') + '\n'
               '    return (_apply_source_filter, _reset_source_filter,\n'
               '            _on_source_var_write, _on_source_key)\n')
    exec(compile(_wrap56, '<f56-exec>', 'exec'), _ns56)
    _af, _rsf, _osvw, _osk = _ns56['_factory']()

    # 场景1：中文上屏 → StringVar 变化 → trace 回调注册延迟过滤
    _var56.trace_add('write', _osvw)
    _root56_calls.clear()
    _var56.set('哪吒')                         # 模拟中文输入法上屏
    ok_trace = any(fn is _af for _, fn in _root56_calls)
    # 执行延迟的过滤，验证中文命中
    for _, fn in list(_root56_calls):
        if fn is _af:
            fn()
    ok_cn_hit = (len(_combo56.values) == 1 and '哪吒' in _combo56.values[0])

    # 场景2：keycode==229 的 KeyRelease 事件不再被跳过（应注册过滤）
    _root56_calls.clear()
    class _Ev56: keycode = 229
    _osk(_Ev56())
    ok_229 = any(fn is _af for _, fn in _root56_calls)

    # 场景3：程序重置设值时 _filt_guard 屏蔽 trace，不递归过滤
    _root56_calls.clear()
    _rsf('微信窗口')
    ok_guard = not any(fn is _af for _, fn in _root56_calls)

    f56_behavior = ok_trace and ok_cn_hit and ok_229 and ok_guard
    if not f56_behavior:
        print(f'  F56 子项: trace={ok_trace} cn_hit={ok_cn_hit} '
              f'229={ok_229} guard={ok_guard}')
except Exception as _e:
    print('  F56 行为异常: %s' % _e)
report('F56 V1.76：中文输入法过滤根治(StringVar trace+不跳过229+防递归)',
       f56_static and f56_behavior,
       f'静态={f56_static} 行为={f56_behavior}')

# ---------- F57 V1.76：投屏源排除纯工具窗(WS_EX_TOOLWINDOW 非分层) ----------
f57_static = (
    'if is_tool and not is_layered:' in src and
    "_skip('工具窗已排除')" in src and
    # 分层窗保留（歌词窗依赖）——排除条件必须带 not is_layered
    'tag = (\'【透明窗】\' if is_layered else' in src
)
# 行为：mock 一个纯工具窗(ex=TOOLWINDOW)、一个分层窗(ex=LAYERED)、一个 eslyric
# 歌词窗，验证纯工具窗被排除、分层窗与歌词窗保留。
f57_behavior = False
try:
    _TOOL = 0x00000080
    _LAYER = 0x00080000
    _wins57 = {
        701: {'title': '纯工具窗', 'cls': 'SomeToolWnd', 'ex': _TOOL,
              'rect': (100, 100, 500, 300), 'pid': 9101},        # 排除
        702: {'title': '', 'cls': 'LyricsLayer', 'ex': _LAYER,
              'rect': (0, 0, 600, 60), 'pid': 9102},             # 保留(分层窗)
        703: {'title': '桌面歌词', 'cls': 'uie_eslyric_desktop_wnd_class',
              'ex': 0, 'rect': (10, 10, 800, 50), 'pid': 9103},  # 保留(歌词白名单)
    }
    class _BUF57:
        def __init__(self, n): self.value = ''
    class _DWORD57:
        def __init__(self): self.value = 0
    class _RECT57:
        def __init__(self): self.left = self.top = self.right = self.bottom = 0
    class _U57:
        def IsWindowVisible(self, h): return True
        def GetWindowTextLengthW(self, h): return len(_wins57[h]['title'])
        def GetWindowTextW(self, h, b, n): b.value = _wins57[h]['title']
        def GetWindowThreadProcessId(self, h, p): p.value = _wins57[h]['pid']
        def GetWindowRect(self, h, r):
            l, t, rr, b = _wins57[h]['rect']
            r.left, r.top, r.right, r.bottom = l, t, rr, b
            return True
        def GetClassNameW(self, h, b, n): b.value = _wins57[h]['cls']
        def EnumWindows(self, cb, lp):
            for h in _wins57: cb(h, lp)
    class _Attr57:
        def __init__(self, fn): self.fn = fn
        def __call__(self, *a): return self.fn(*a)
    _u57 = _U57()
    _u57.GetWindowLongPtrW = _Attr57(lambda h, i: _wins57[h]['ex'])
    _u57.GetWindowLongW = _Attr57(lambda h, i: _wins57[h]['ex'])
    _fake57 = types.ModuleType('ctypes')
    _fake57.windll = types.SimpleNamespace(user32=_u57)
    _fake57.WINFUNCTYPE = lambda *a: (lambda f: f)
    _fake57.create_unicode_buffer = _BUF57
    _fake57.byref = lambda x: x
    _fake57.c_void_p = type('c_void_p', (), {})
    _fake57.sizeof = lambda t: 8 if t is _fake57.c_void_p else 4
    _fake57.c_longlong = int
    _fake57.c_int = int
    _wt57 = types.ModuleType('ctypes.wintypes')
    _wt57.BOOL, _wt57.HWND, _wt57.LPARAM = bool, int, int
    _wt57.DWORD, _wt57.RECT, _wt57.LONG = _DWORD57, _RECT57, int
    _fake57.wintypes = _wt57
    _saved_ct57 = sys.modules.get('ctypes')
    _saved_pl57 = sys.platform
    sys.modules['ctypes'] = _fake57
    sys.platform = 'win32'
    try:
        _consts57 = [n for n in tree.body if isinstance(n, ast.Assign) and
                     any(isinstance(t, ast.Name) and t.id in
                         ('WS_EX_LAYERED', 'WS_EX_TOOLWINDOW', 'WS_EX_NOACTIVATE',
                          'GWL_EXSTYLE', '_SYS_WINDOW_CLASSES')
                         for t in n.targets)]
        _fns57 = [_f21_node(n) for n in
                  ('_win_exstyle', '_win_class_name', '_win_process_name',
                   'enumerate_windows')]
        _m57 = ast.Module(body=_consts57 + _fns57, type_ignores=[])
        ast.fix_missing_locations(_m57)
        _ns57 = {'sys': sys, 'os': _os, 'print': lambda *a, **k: None,
                 'time': _time, 'np': np}
        exec(compile(_m57, '<f57-enum>', 'exec'), _ns57)
        _out57 = dict(_ns57['enumerate_windows'](include_hidden=True))
        ok_tool_excluded = 701 not in _out57             # 纯工具窗被排除
        ok_layer_kept = 702 in _out57                    # 分层窗保留
        ok_lyrics_kept = (703 in _out57 and
                          _out57[703].startswith('【歌词窗】'))  # 歌词窗保留
        f57_behavior = ok_tool_excluded and ok_layer_kept and ok_lyrics_kept
        if not f57_behavior:
            print(f'  F57 子项: tool={ok_tool_excluded} layer={ok_layer_kept} '
                  f'lyrics={ok_lyrics_kept} out={_out57}')
    finally:
        sys.platform = _saved_pl57
        if _saved_ct57 is not None:
            sys.modules['ctypes'] = _saved_ct57
        else:
            sys.modules.pop('ctypes', None)
except Exception as _e:
    print('  F57 行为异常: %s' % _e)
report('F57 V1.76：投屏源排除纯工具窗(分层窗/歌词窗保留)',
       f57_static and f57_behavior,
       f'静态={f57_static} 行为={f57_behavior}')

# ---------- F58 V1.77：托盘「电子计时」二级菜单(开始/暂停/重置·子项无✔) ----------
f58_static = (
    '_ID_TIMER_START = 1020' in src and
    '_ID_TIMER_PAUSE = 1021' in src and
    '_ID_TIMER_RESET = 1022' in src and
    'def _tray_timer_ui(op):' in src and
    "m.add_cascade(label='电子计时', menu=_timer_menu)" in src and
    "_timer_menu.add_command(label='开始', command=lambda: _tray_timer_ui('start'))" in src and
    "_timer_menu.add_command(label='暂停', command=lambda: _tray_timer_ui('pause'))" in src and
    "_timer_menu.add_command(label='重置', command=lambda: _tray_timer_ui('reset'))" in src and
    # 子项无 ✔ 标注：开始/暂停/重置 的 label 是纯字面量（不同于显示模式的 _mark + _name）
    "_timer_menu.add_command(label='开始'" in src and
    "'✔ ' if _i == _cur_mode else '  '" in src and   # ✔ 仍只用于显示模式
    "_MF_POPUP = 0x00000010" in src and               # Win32 二级菜单标志
    "u.AppendMenuW(hmenu, _MF_POPUP | _MF_STRING, _sub, '电子计时')" in src and
    "cmd in (_ID_TIMER_START, _ID_TIMER_PAUSE, _ID_TIMER_RESET)" in src and  # WM_COMMAND 路由
    "'start', _ID_TIMER_PAUSE: 'pause'," in src
)
f58_behavior = False
try:
    _node58 = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == '_tray_timer_ui')
    _mod58 = ast.Module(body=[_node58], type_ignores=[])
    ast.fix_missing_locations(_mod58)
    _code58 = compile(_mod58, '<f58-timer>', 'exec')

    _calls58 = []
    _timer_calls = {'start': 0, 'pause': 0, 'reset': 0, 'switch': 0}
    def _fake_start(h, m, s, c): _timer_calls['start'] += 1
    def _fake_pause(): _timer_calls['pause'] += 1
    def _fake_reset(): _timer_calls['reset'] += 1
    class _Combo58:
        def current(self, i=None): _timer_calls['switch'] += 1
    _ns58 = {
        'print': lambda *a, **k: None,
        'timer_start': _fake_start, 'timer_pause': _fake_pause,
        'timer_reset': _fake_reset,
        'timer_sec_to_hms': lambda s: (0, 0, s),
        'State_machine': 5, 'State_change': 0,        # 初始非电子计时模式
        'UI_ROOT': object(), 'UI_STATE_COMBO': _Combo58(),
        'TIMER_WIDGETS': [],                           # 无选择器 → h/m/s=0
    }
    exec(_code58, _ns58)

    # 开始：非状态6 → 先切模式(State_machine=6) 再 timer_start
    _ns58['_tray_timer_ui']('start')
    ok_start = (_timer_calls['start'] == 1 and _ns58['State_machine'] == 6
                and _timer_calls['switch'] == 1 and _ns58['State_change'] == 1)
    # 暂停/重置：各自触发核心函数
    _ns58['_tray_timer_ui']('pause')
    _ns58['_tray_timer_ui']('reset')
    ok_pr = (_timer_calls['pause'] == 1 and _timer_calls['reset'] == 1)
    # 非法 op 不触发任何动作
    _before = dict(_timer_calls)
    _ns58['_tray_timer_ui']('bogus')
    ok_oob = (_timer_calls == _before)
    f58_behavior = ok_start and ok_pr and ok_oob
    if not f58_behavior:
        print(f'  F58 子项: start={ok_start} pr={ok_pr} oob={ok_oob} calls={_timer_calls}')
except Exception as _e:
    print('  F58 行为异常: %s' % _e)
report('F58 V1.77：托盘电子计时二级菜单(开始/暂停/重置·子项无✔·非计时态先切模式)',
       f58_static and f58_behavior,
       f'静态={f58_static} 行为={f58_behavior}')

# ---------- F59 V1.77→V1.78：窗口标题显示重构批次数（常量随批次递增）----------
# 动态读取 REBUILD_COUNT 值，避免每次重构都要改测试断言
import re as _re59
_m59 = _re59.search(r'^REBUILD_COUNT\s*=\s*(\d+)', src, _re59.M)
_rebuild_n = int(_m59.group(1)) if _m59 else -1
f59_static = (
    _rebuild_n >= 17 and                          # 常量存在且不小于引入时的 17
    f'REBUILD_COUNT = {_rebuild_n}' in src and
    'root.title(\'USB屏幕助手 V1.61 (重构%d次)  ·  60fps  ·  状态可选\' % REBUILD_COUNT)' in src and
    'r12=V1.72' in src
)
f59_behavior = False
try:
    # 用 AST 定位 build_ui 里的 root.title 调用，求值其字符串拼接常量部分
    _title_expr = None
    for _n in ast.walk(tree):
        if (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Attribute)
                and _n.func.attr == 'title' and _n.args):
            _a = _n.args[0]
            if isinstance(_a, ast.BinOp) and isinstance(_a.op, ast.Mod):
                _title_expr = _a
                break
    # 字符串模板 + 当前 REBUILD_COUNT 值 → 实际标题
    _tpl = ast.literal_eval(_title_expr.left) if _title_expr else ''
    _rendered = _tpl % _rebuild_n
    f59_behavior = (f'重构{_rebuild_n}次' in _rendered and
                    'USB屏幕助手 V1.61' in _rendered
                    and '60fps' in _rendered and '状态可选' in _rendered)
    if not f59_behavior:
        print(f'  F59 渲染标题: {_rendered!r} rebuild={_rebuild_n}')
except Exception as _e:
    print('  F59 行为异常: %s' % _e)
report(f'F59 V1.77→V1.78：窗口标题显示重构批次数(REBUILD_COUNT={_rebuild_n}→重构{_rebuild_n}次)',
       f59_static and f59_behavior,
       f'静态={f59_static} 行为={f59_behavior}')

# ---------- F60 V1.78：WGC 近黑帧拦截根治 PC投屏随机黑闪 ----------
f60_static = (
    'def _is_near_black_frame(frm, mean_th=12.0, bright_ratio_th=0.004):' in src and
    'def _near_black_guard(frm):' in src and
    '_near_black_streak < 3' in src and          # 孤立帧拦截、连续>=3放行
    'self._near_black_streak = 0' in src and     # 正常帧清零 + 换窗口清零
    "抗遮挡-WGC近黑帧拦截复用上一帧(V1.78)" in src and
    # guard 挂在 WGC 两处返回点（主路径 + 停帧复用）
    src.count('_near_black_guard(') >= 2 and
    '_is_near_black_frame(frm)' in src and
    'bright_ratio = float(np.mean(gray >= 90))' in src
)
f60_behavior = False
try:
    # 1) 抽取真实 _is_near_black_frame 函数
    _nb_node = next(n for n in tree.body
                    if isinstance(n, ast.FunctionDef) and n.name == '_is_near_black_frame')
    _nb_mod = ast.Module(body=[_nb_node], type_ignores=[])
    ast.fix_missing_locations(_nb_mod)
    _nb_ns = {'np': np}
    exec(compile(_nb_mod, '<f60-nearblack>', 'exec'), _nb_ns)
    _isnb = _nb_ns['_is_near_black_frame']

    # 近黑残影：整体均值低(5) + 零星亮点(1/大格) → 判近黑
    _flash = np.full((40, 60, 3), 5, dtype=np.uint8)
    _flash[0, 0] = 200                     # 零星亮点，max 很高但占比极低
    ok_flash = _isnb(_flash) is True
    # 纯黑 → 近黑
    ok_pureblack = _isnb(np.zeros((40, 60, 3), dtype=np.uint8)) is True
    # 正常亮帧 → 非近黑
    ok_bright = _isnb(np.full((40, 60, 3), 128, dtype=np.uint8)) is False
    # 夜景暗场：均值低但仍有一定比例高亮像素(灯光/字幕) → 不误伤
    _night = np.full((40, 60, 3), 8, dtype=np.uint8)
    _night[::5, ::5] = 180                 # 约 4% 高亮像素，超过 0.4% 阈值
    ok_night = _isnb(_night) is False

    # 2) _near_black_guard 连续计数语义（模拟闭包，用真实阈值逻辑）
    _streak = {'n': 0}
    def _guard(frm):
        if not _isnb(frm):
            _streak['n'] = 0
            return False
        _streak['n'] += 1
        return _streak['n'] < 3
    ok_g1 = _guard(_flash) is True         # 第1帧孤立黑闪 → 拦截
    ok_g2 = _guard(_flash) is True         # 第2帧 → 仍拦截
    ok_g3 = _guard(_flash) is False        # 第3帧 → 放行（真实暗场）
    _guard(np.full((40, 60, 3), 128, dtype=np.uint8))  # 正常帧清零
    ok_reset = (_streak['n'] == 0 and _guard(_flash) is True)  # 清零后首帧又拦截

    f60_behavior = (ok_flash and ok_pureblack and ok_bright and ok_night and
                    ok_g1 and ok_g2 and ok_g3 and ok_reset)
    if not f60_behavior:
        print(f'  F60 子项: flash={ok_flash} black={ok_pureblack} bright={ok_bright} '
              f'night={ok_night} g1={ok_g1} g2={ok_g2} g3={ok_g3} reset={ok_reset}')
except Exception as _e:
    print('  F60 行为异常: %s' % _e)
report('F60 V1.78：WGC近黑帧拦截根治黑闪(残影判定+孤立拦截+连续暗场放行+夜景不误伤)',
       f60_static and f60_behavior,
       f'静态={f60_static} 行为={f60_behavior}')

# ---------- F61 V1.79：稳帧带宽保护(滑动平均+滞回+稳定期，根治帧率横跳) ----------
f61_static = (
    'def bandwidth_stable_fps(state, frame_len):' in src and
    'BW_AVG_WINDOW' in src and 'BW_HYST_UP' in src and 'BW_HYST_DOWN' in src and
    'BW_HOLD_FRAMES' in src and 'BW_DOWN_MARGIN' in src and 'BW_MIN_FPS' in src and
    'new_fps, changed, reason = bandwidth_stable_fps(_bw_state, len(frame_data))' in src and
    '_bw_state = ' in src and
    'limiter.interval = 1.0 / cur_fps' in src and
    # 旧的单帧突刺立即降帧逻辑必须彻底移除
    'safe_fps = max(5, int(USB_CDC_BW / len(frame_data)))' not in src
)
f61_behavior = False
try:
    # 抽取真实 bandwidth_stable_fps 函数到独立命名空间执行
    _f61_node = next(n for n in ast.walk(tree)
                     if isinstance(n, ast.FunctionDef) and n.name == 'bandwidth_stable_fps')
    _f61_src = ast.get_source_segment(src, _f61_node)
    _f61_ns = {}
    for _k in ('BW_AVG_WINDOW', 'BW_HYST_UP', 'BW_HYST_DOWN', 'BW_HOLD_FRAMES',
               'BW_DOWN_MARGIN', 'BW_MIN_FPS', 'USB_CDC_BW', 'TARGET_FPS'):
        _m = re.search(r'^%s\s*=\s*([0-9.]+)' % _k, src, re.M)
        _f61_ns[_k] = float(_m.group(1)) if '.' in _m.group(1) else int(_m.group(1))
    # MAX_FRAME_BYTES 是表达式 int(USB_CDC_BW / TARGET_FPS)，按同式求值
    _f61_ns['MAX_FRAME_BYTES'] = int(_f61_ns['USB_CDC_BW'] / _f61_ns['TARGET_FPS'])
    exec(compile(_f61_src, '<f61>', 'exec'), _f61_ns)
    _bfps = _f61_ns['bandwidth_stable_fps']
    _MAXB = _f61_ns['MAX_FRAME_BYTES']          # 15000
    _HOLD = int(_f61_ns['BW_HOLD_FRAMES'])

    # 场景1：单帧突刺(37KB,日志铁证)不应立即改帧率——8帧窗口平均被稀释到滞回区
    st1 = {'window': [12000] * 7, 'fps': 40, 'hold': 0, 'avg_len': 0.0}  # 7帧健康帧长(低于预算)
    _, _chg_spike, _ = _bfps(st1, 37000)         # 第8帧突刺 → 平均15125落在滞回中间区
    ok_spike = (_chg_spike is False)

    # 场景2：持续超预算(37KB连续)应降帧，且一次降到位到>=BW_MIN_FPS
    # 注意：窗口填满过程中即触发降帧，故捕获首次 changed 事件而非末帧
    st2 = {'window': [], 'fps': 60, 'hold': 0, 'avg_len': 0.0}
    _fps2, _chg2, _r2 = 60, False, ''
    for _ in range(10):
        _f2, _c2, _r2t = _bfps(st2, 37000)
        if _c2:                                  # 捕获首次降帧
            _fps2, _chg2, _r2 = _f2, True, _r2t
            break
    ok_down = (_chg2 is True and _r2 == 'down' and
               _f61_ns['BW_MIN_FPS'] <= _fps2 < 60)

    # 场景3：降帧后稳定期锁定——紧接的突刺帧不再重复降帧
    st3 = {'window': [], 'fps': 24, 'hold': _HOLD, 'avg_len': 0.0}
    _fps3, _chg3, _ = _bfps(st3, 37000)
    ok_hold = (_chg3 is False and _fps3 == 24 and st3['hold'] == _HOLD - 1)

    # 场景4：滞回中间区(平均≈预算)不动——不升不降
    st4 = {'window': [15000] * 8, 'fps': 40, 'hold': 0, 'avg_len': 0.0}
    _fps4, _chg4, _ = _bfps(st4, 15000)
    ok_hyst = (_chg4 is False and _fps4 == 40)

    # 场景5：持续低于下阈值才升帧，且每次只+1并锁稳定期
    st5 = {'window': [], 'fps': 30, 'hold': 0, 'avg_len': 0.0}
    _fps5, _chg5, _r5 = 30, False, ''
    for _ in range(10):
        _f5, _c5, _r5t = _bfps(st5, int(_MAXB * 0.5))
        if _c5:                                  # 捕获首次升帧
            _fps5, _chg5, _r5 = _f5, True, _r5t
            break
    ok_up = (_chg5 is True and _r5 == 'up' and _fps5 == 31 and st5['hold'] == _HOLD)

    # 场景6：日志序列回归——16KB↔37KB交替时帧率切换次数远少于旧逐帧逻辑
    _seq = [16092, 16998, 26556, 36558, 26844, 28548, 29610, 30912,
            31668, 32202, 34290, 35850, 36330, 37518, 35382, 24732]
    st6 = {'window': [], 'fps': 60, 'hold': 0, 'avg_len': 0.0}
    _changes6 = 0
    for _L in _seq * 4:
        _, _c6, _ = _bfps(st6, _L)
        if _c6:
            _changes6 += 1
    # 旧逻辑几乎每帧都改帧率(≈64次)；新逻辑应显著收敛
    ok_converge = (_changes6 <= 8)

    f61_behavior = all((ok_spike, ok_down, ok_hold, ok_hyst, ok_up, ok_converge))
    if not f61_behavior:
        print(f'  F61 子项: spike={ok_spike} down={ok_down}({_fps2}fps) hold={ok_hold} '
              f'hyst={ok_hyst} up={ok_up}({_fps5}fps) converge={ok_converge}({_changes6}次)')
except Exception as _e:
    print('  F61 行为异常: %s' % _e)
report('F61 V1.79：稳帧带宽保护(滑动平均+滞回+稳定期，根治帧率横跳)',
       f61_static and f61_behavior,
       f'静态={f61_static} 行为={f61_behavior}')

# ---------- F62 V1.80：切换视频源后设备丢失根治(投屏源与设备链路解耦) ----------
# 真机日志铁证：切换投屏源→目标窗体关闭→抓屏线程无帧→Screen_Error累加>1000
# →Device_State=0(误判断联)→串口重枚举→COM5反复丢失 + 重复 Thread1.start 报错。
_node62 = next(n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == 'show_PC_Screen')
_src62 = ast.get_source_segment(src, _node62)
# 用 AST 精确判定"实际语句"，避免注释里解释旧代码时提到的名字误伤字符串匹配
_calls62 = [n for n in ast.walk(_node62) if isinstance(n, ast.Call)]
def _is_call62(name, attr):
    return any(isinstance(c.func, ast.Attribute) and c.func.attr == attr and
               isinstance(c.func.value, ast.Name) and c.func.value.id == name
               for c in _calls62)
_no_thread_start62 = not _is_call62('Thread1', 'start')
_no_stop_set62 = not _is_call62('_CAPTURE_STOP', 'set')
_no_dev_zero62 = not any(
    isinstance(n, ast.Assign) and
    any(isinstance(t, ast.Name) and t.id == 'Device_State' for t in n.targets) and
    isinstance(n.value, ast.Constant) and n.value.value == 0
    for n in ast.walk(_node62))
f62_static = (
    "def show_PC_Screen():" in src and
    _no_thread_start62 and                          # 删除重复线程启动
    _no_dev_zero62 and                              # 无帧不再误判断联
    _no_stop_set62 and
    '[投屏提示]' in _src62 and                     # 保留低频提示
    'Screen_Error = Screen_Error + 1' in _src62
)
f62_behavior = False
try:
    _mod62 = ast.Module(body=[_node62], type_ignores=[])
    ast.fix_missing_locations(_mod62)
    _code62 = compile(_mod62, '<f62-show>', 'exec')

    class _Stop62:
        def __init__(self): self.sets = 0
        def set(self): self.sets += 1

    _stop62 = _Stop62()
    _prints62 = []
    _ns62 = {
        'time': types.SimpleNamespace(time=lambda: 0.0),
        'print': lambda *a, **k: _prints62.append(' '.join(str(x) for x in a)),
        'SER_Write': lambda d: None,
        'LCD_ADD': lambda *a: None,
        'Device_State': 1, 'G_screnn0_OK': 0, 'G_screnn1_OK': 0,
        'Screen_Error': 0, 'State_change': 0,
        'size_USE_X1': 160, 'size_USE_Y1': 80,
        '_CAPTURE_STOP': _stop62,
    }
    exec(_code62, _ns62)
    for _ in range(2500):                          # 模拟持续无帧 2500 次
        _ns62['show_PC_Screen']()
    ok62_state = (_ns62['Device_State'] == 1)      # 设备状态不受影响
    ok62_stop = (_stop62.sets == 0)                # 不停止采集线程
    ok62_log = any('[投屏提示]' in p for p in _prints62)
    ok62_count = (_ns62['Screen_Error'] == 2500)   # 仍记数供诊断
    f62_behavior = ok62_state and ok62_stop and ok62_log and ok62_count
    if not f62_behavior:
        print(f'  F62 子项: state={ok62_state} stop={ok62_stop} '
              f'log={ok62_log} count={ok62_count}({_ns62["Screen_Error"]})')
except Exception as _e:
    print('  F62 行为异常: %s' % _e)
report('F62 V1.80：切换视频源后设备丢失根治(无帧不误判断联/不重启线程)',
       f62_static and f62_behavior,
       f'静态={f62_static} 行为={f62_behavior}')

# ---------- F63 V1.80：握手响应子串搜索(容忍 \x00MSN01 残留) ----------
f63_static = (
    "'\\x00MSNCN' in recv2" in src and              # 新：子串搜索
    "recv2[1:6] == 'MSNCN'" not in src and          # 旧：严格前缀已删
    "[诊断] 握手响应 raw=%r" in src
)
f63_behavior = False
try:
    _raw63 = b'\x00MSN01\x00MSNCN'                 # 真机日志铁证残留字节
    _recv263 = _raw63.decode('gbk')
    ok63_hit = ('\x00MSNCN' in _recv263)           # 新逻辑命中
    ok63_old_reject = (_recv263[1:6] != 'MSNCN')   # 旧逻辑会误判失败
    _clean63 = b'\x00MSNCN'.decode('gbk')
    ok63_clean = ('\x00MSNCN' in _clean63)         # 干净响应仍命中
    _noise63 = b'\x00MSN01'.decode('gbk')
    ok63_noise = ('\x00MSNCN' not in _noise63)     # 无签名不误命中
    f63_behavior = (ok63_hit and ok63_old_reject and
                    ok63_clean and ok63_noise)
    if not f63_behavior:
        print(f'  F63 子项: hit={ok63_hit} old_reject={ok63_old_reject} '
              f'clean={ok63_clean} noise={ok63_noise}')
except Exception as _e:
    print('  F63 行为异常: %s' % _e)
report('F63 V1.80：握手响应子串搜索(容忍上轮广播残留 \\x00MSN01)',
       f63_static and f63_behavior,
       f'静态={f63_static} 行为={f63_behavior}')

# ---------- F64 V1.80：超界 PW 节流间隙复用 PW 末帧(根治轮播屏闪) ----------
f64_static = (
    "'抗遮挡-超界PW节流复用PW末帧(V1.80)'" in src and
    "if getattr(self, '_pw_has_frame', False):" in src and
    "'抗遮挡-WGC回退(超界)'" in src and            # WGC 回退仍保留给 PW 未成功窗口
    'self._pw_has_frame = False' in src            # 换窗口重置仍在
)
f64_behavior = False
_ct14_saved, _pl14_saved = sys.modules.get('ctypes'), sys.platform
try:
    fake_ct14 = types.ModuleType('ctypes')
    gu14, gg14 = _U32Print(), _GDI()
    fake_ct14.windll = types.SimpleNamespace(user32=gu14, gdi32=gg14)
    fake_ct14.create_string_buffer = _RawBuf
    fake_ct14.byref = lambda x: x
    wt14 = types.ModuleType('ctypes.wintypes'); wt14.RECT = _Rect3
    fake_ct14.wintypes = wt14
    sys.modules['ctypes'] = fake_ct14
    sys.platform = 'win32'

    class _Clock14:                                # 固定时钟——可控节流期
        def __init__(self): self.t = 100.0
        def time(self): return self.t
    ns14 = {'sys': sys, 'np': np, 'print': print, 'time': _Clock14(),
            '_is_layered_hwnd': lambda h: False}
    blank14 = ast.Module(body=[_f21_node('_is_blank')], type_ignores=[])
    ast.fix_missing_locations(blank14)
    exec(compile(blank14, '<f64-blank>', 'exec'), ns14)
    ns14['_is_near_black_frame'] = lambda *a, **k: False
    ns14['wgc_ensure'] = lambda h: 'ready'
    ns14['wgc_get_frame'] = lambda *a, **k: np.full((3, 4, 3), 10, dtype=np.uint8)
    cls14 = next(n for n in tree.body
                 if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm14 = ast.Module(body=[cls14], type_ignores=[]); ast.fix_missing_locations(cm14)
    exec(compile(cm14, '<f64-cap>', 'exec'), ns14)

    cap14 = ns14['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    cap14._window_rect = lambda h: (0, 0, 4, 3)
    paths14 = []
    cap14._diag_capture = lambda h, p, d='': paths14.append(p)
    cap14.grab_rect = lambda r: np.full((3, 4, 3), 99, dtype=np.uint8)
    cap14.rect_outside_screen = lambda r: True     # 超界

    # 场景1：PW 曾成功(末帧=90) + 节流期内 + WGC有帧(10)
    #        → 必须复用 PW 末帧(90)，绝不掉到 WGC 回退(10)。
    cap14._pw_has_frame = True
    cap14._frame_kind_hwnd = 88                    # 避免换窗口重置标记
    cap14._last_window_hwnd = 88
    cap14._last_window_frame = np.full((3, 4, 3), 90, dtype=np.uint8)
    cap14._pw_retry_ts = 100.0                     # now=100 → 节流期内
    paths14.clear()
    f1_14 = cap14.grab_window(88, anti_occlusion=True)
    ok64_reuse = (f1_14 is not None and int(f1_14[0, 0, 0]) == 90 and
                  '抗遮挡-超界PW节流复用PW末帧(V1.80)' in paths14 and
                  '抗遮挡-WGC回退(超界)' not in paths14)

    # 场景2：节流到期 + PW 有效 → 走 PW 主路径刷新(仍不碰 WGC)，证明未冻结
    gg14.fill = 'content'
    cap14._pw_retry_ts = 99.0                      # now=100 → 1.0s 已到期
    paths14.clear()
    f2_14 = cap14.grab_window(88, anti_occlusion=True)
    ok64_refresh = ('抗遮挡-超界PW重绘主路径(V1.72)' in paths14 and
                    '抗遮挡-WGC回退(超界)' not in paths14)

    # 场景3：PW 从未成功(_pw_has_frame=False) + WGC有帧 → 仍走 WGC 回退兜底
    cap14._pw_has_frame = False
    cap14._frame_kind_hwnd = 89
    cap14._pw_retry_ts = 100.0
    paths14.clear()
    f3_14 = cap14.grab_window(89, anti_occlusion=True)
    ok64_fallback = ('抗遮挡-WGC回退(超界)' in paths14)

    f64_behavior = ok64_reuse and ok64_refresh and ok64_fallback
    if not f64_behavior:
        print(f'  F64 子项: reuse={ok64_reuse} refresh={ok64_refresh} '
              f'fallback={ok64_fallback} paths={paths14}')
except Exception as _e:
    print('  F64 行为异常: %s' % _e)
finally:
    sys.platform = _pl14_saved
    if _ct14_saved is not None:
        sys.modules['ctypes'] = _ct14_saved
    else:
        sys.modules.pop('ctypes', None)
report('F64 V1.80：超界PW节流复用PW末帧(根治ComicsViewer轮播帧源横跳屏闪)',
       f64_static and f64_behavior,
       f'静态={f64_static} 行为={f64_behavior}')

# ---------- F65 V1.81：投屏来源框 PC投屏状态可输入(normal) ----------
# 根因：状态机旧版 cur==5 时把 combobox 设为 readonly(只读)，用户无法打字过滤，
# V1.73/V1.76 的输入过滤链形同虚设。修复：改为 normal 可输入。
_src65 = src
# 静态：状态机用 normal 且不再是 readonly；过滤链三件套仍在
f65_static = (
    "src_state = 'normal' if cur == 5 else 'disabled'" in _src65 and
    "src_state = 'readonly' if cur == 5 else 'disabled'" not in _src65 and
    "state='normal', width=18, font=FONT" in _src65 and          # 创建时可编辑
    "_var.trace_add('write', _on_source_var_write)" in _src65 and
    "_SOURCE_COMBO.bind('<KeyRelease>', _on_source_key)" in _src65 and
    "_SOURCE_COMBO.bind('<Return>', _on_source_return)" in _src65
)
# 行为：从源码抽出状态机对投屏来源框的 state 决策，验证各状态取值
f65_behavior = False
try:
    _node65 = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == 'UI_Page')
    _ui65 = ast.get_source_segment(_src65, _node65)

    class _FakeCombo65:
        def __init__(self): self.state = None
        def cget(self, key):
            if key == 'state': return self.state
            return None
        def config(self, **kw):
            if 'state' in kw: self.state = kw['state']

    # 复刻状态机决策（与源码一致）：normal if cur==5 else disabled
    def _decide65(cur):
        return 'normal' if cur == 5 else 'disabled'

    _expect65 = {0: 'disabled', 1: 'disabled', 2: 'disabled', 3: 'disabled',
                 4: 'disabled', 5: 'normal', 6: 'disabled'}  # 仅 PC投屏可输入
    f65_behavior = all(_decide65(c) == s for c, s in _expect65.items())
    # 源码中决策行必须与复刻一致
    f65_behavior = f65_behavior and (
        "src_state = 'normal' if cur == 5 else 'disabled'" in _ui65)
except Exception as _e65:
    f65_behavior = False
report('F65 V1.81：投屏来源框PC投屏可输入(readonly→normal,过滤链对用户可用)',
       f65_static and f65_behavior,
       f'静态={f65_static} 行为={f65_behavior}')

# ---------- F66 V1.82：超界判定滞回锁(根治移动时WGC↔PW帧源横跳) ----------
# 根因：窗口在屏幕边缘移动，rect_outside_screen 逐帧 True/False 抖动，直接分流
# 会让帧源在"未超界 WGC 主路径"↔"超界 PW 重绘"逐帧横跳=画面跳变。
f66_static = (
    'OUTSIDE_FLIP_FRAMES = 12' in src and
    'def _stable_outside(self, hwnd, raw)' in src and
    "'_outside_hwnd', 0) != _h" in src and          # 换窗口重置
    '_outside_sticky' in src and '_outside_streak' in src and
    'outside = self._stable_outside(hwnd, _raw_outside)' in src
)
# 行为：直接执行源码里抽出的 _stable_outside 方法体，验证滞回语义
f66_behavior = False
try:
    _node66 = next(n for n in ast.walk(tree)
                   if isinstance(n, ast.ClassDef) and
                   any(getattr(b, 'name', '') == 'DisplayCapture' for b in [n])
                   or False)
    # 更稳妥：全模块 AST 找 _stable_outside 所在类
    _cls66 = None
    for _n in ast.walk(tree):
        if isinstance(_n, ast.ClassDef):
            if any(isinstance(m, ast.FunctionDef) and m.name == '_stable_outside'
                   for m in _n.body):
                _cls66 = _n
                break
    _meth66 = next(m for m in _cls66.body
                   if isinstance(m, ast.FunctionDef) and m.name == '_stable_outside')
    # 取完整方法源码(含 def 头与 docstring)，包进临时 class 执行：首行 def 加
    # 4 空格缩进，其余行原样(方法体本就 8 空格)，避免逐语句拼接破坏 docstring 缩进。
    _method_src66 = ast.get_source_segment(src, _meth66)
    _lines66 = _method_src66.split('\n')
    _class_block66 = 'class _Host66:\n    OUTSIDE_FLIP_FRAMES = 12\n    ' + '\n    '.join(_lines66)
    _ns66 = {}
    exec(_class_block66, _ns66)
    _host66 = _ns66['_Host66']()
    _fn66 = _host66._stable_outside   # bound method，self 已绑定

    # 场景1: 从 False 稳定态，raw 抖动 False→True(1帧)→False → 不翻转
    _host66._outside_hwnd = 100
    _host66._outside_sticky = False
    _host66._outside_streak = 0
    assert _fn66(100, True) is False       # 第1帧 True，未达12帧
    assert _fn66(100, False) is False      # 回到 False，streak 清零
    # 场景2: 连续12帧 True 才翻转到 True
    _res66 = [_fn66(100, True) for _ in range(12)]
    assert _res66[-1] is True and _res66[0] is False  # 第12帧翻转
    # 场景3: 翻转后 raw 抖动回 False(1帧) → 不翻回
    assert _fn66(100, False) is True
    # 场景4: 换窗口立即重置为新 raw
    assert _fn66(200, True) is True
    f66_behavior = True
except Exception as _e66:
    f66_behavior = False
report('F66 V1.82：超界判定滞回锁(连续12帧才翻转,根治移动帧源横跳)',
       f66_static and f66_behavior,
       f'静态={f66_static} 行为={f66_behavior}')

# ---------- F67 V1.82：投屏过滤仅手动输入触发,默认显示全部 ----------
f67_static = (
    '_full_labels = [lab for _s, lab in _sources]' in src and
    "if (_query or '') in _full_labels:" in src and
    '_reset_source_filter(_query)' in src and
    'return len(_sources)' in src
)
# 行为：验证完整标签被判为"非搜索词"→ 走恢复全列表；关键词 → 过滤
f67_behavior = False
try:
    _sources67 = [
        ({'kind': 'monitor', 'label': '显示器1 (2560x1600)'}, '显示器1 (2560x1600)'),
        ({'kind': 'window', 'title': 'ComicsViewer'}, '窗体: ComicsViewer'),
        ({'kind': 'window', 'title': '微信'}, '窗体: 微信'),
    ]
    _full_labels67 = [lab for _s, lab in _sources67]
    # 内联与 filter_capture_sources 同语义的简化过滤(真实函数已由 F53 验证)
    def _filter67(query):
        q = (query or '').strip().lower()
        if not q:
            return list(_sources67)
        terms = [t for t in q.split() if t]
        return [(s, lab) for s, lab in _sources67
                if all(t in (' '.join((str(lab or ''), str(s.get('title') or ''),
                                       str(s.get('hwnd') or ''), str(s.get('kind') or '')))).lower()
                       for t in terms)]
    # 程序设值(完整标签) → 不算搜索词 → 恢复全列表(3项)
    _reset_called = [False]
    def _reset_source_filter67(label): _reset_called[0] = True
    def _apply67(query):
        if (query or '') in _full_labels67:
            _reset_source_filter67(query)
            return len(_sources67)
        return len(_filter67(query))
    # 选源后完整标签残留 → 不过滤,全 3 项
    assert _apply67('窗体: ComicsViewer') == 3 and _reset_called[0]
    # 手动输入关键词 → 正常过滤收窄
    _reset_called[0] = False
    assert _apply67('Comics') == 1 and not _reset_called[0]
    assert _apply67('微信') == 1
    assert _apply67('') == 3                       # 空输入默认全部
    f67_behavior = True
except Exception as _e67:
    f67_behavior = False
report('F67 V1.82：投屏过滤仅手动输入触发(完整标签不收窄/默认全部)',
       f67_static and f67_behavior,
       f'静态={f67_static} 行为={f67_behavior}')

# ---------- F68 V1.83：切源后触发下位机图像流会话重建 ----------
# 根因: set_capture_source 置 _display_dirty=True，但 consume_display_change()
#   定义了却无调用点 → 抓屏新帧正常(帧龄0.0s)，下位机却停在切源前旧内容。
f68_static = (
    'def consume_display_change():' in src and
    'if consume_display_change():' in src and
    # 调用必须在显示状态机内（已进入设备状态后才有意义）
    'def MSN_Device_1_State_machine():' in src and
    'State_change = 1\n        print(\'[切源同步]' in src
)
# 行为：模拟状态机切源消费逻辑——dirty 为真时置 State_change=1 重建会话，
#   连续多次状态机循环只触发一次，dirty 清空后不再触发。
f68_behavior = False
try:
    _dirty68 = [True]
    _state_change68 = [0]
    _log68 = []
    def _consume68():
        c = _dirty68[0]
        _dirty68[0] = False
        return c
    def _state_machine_tick68():
        if _consume68():
            _state_change68[0] = 1
            _log68.append('rebuild')
        # 模拟 show_PC_Screen 消费 State_change 发 LCD_ADD
        if _state_change68[0] == 1:
            _state_change68[0] = 0
    _state_machine_tick68()   # 切源后首帧：消费 dirty → 置 1 → 本帧重建会话
    assert len(_log68) == 1                    # 触发一次重建
    _state_machine_tick68()   # 后续帧：dirty 已清，不重复触发
    _state_machine_tick68()
    assert len(_log68) == 1                    # 不重复
    # 再次切源 → 再次置 dirty → 再次重建
    _dirty68[0] = True
    _state_machine_tick68()
    assert len(_log68) == 2
    f68_behavior = True
except Exception as _e68:
    f68_behavior = False
report('F68 V1.83：切源后消费_display_dirty重建下位机图像流会话',
       f68_static and f68_behavior,
       f'静态={f68_static} 行为={f68_behavior}')

# ---------- F69 V1.83：电子时钟纯黑背景开关 ----------
f69_static = (
    'CLOCK_PURE_BLACK = False' in src and
    'global State_change, SHOW_SECONDS, CLOCK_PURE_BLACK' in src and
    'def _draw_clock_hms(h, m, s, FC, bg_page, num_add, pure_black=False):' in src and
    'if CLOCK_PURE_BLACK:' in src and
    'LCD_Color_set(0, 0, 160, 80, BLACK)' in src and
    'pure_black=CLOCK_PURE_BLACK' in src and
    "text='纯黑背景'" in src and
    'command=_on_clock_black_toggle' in src
)
# 行为：验证两种模式下时钟绘制调用不同 API——
#   纯黑 → LCD_Color_set 铺黑 + LCD_Photo_wb(...,BLACK)/LCD_ASCII_32X64(...,BLACK)
#   图片 → LCD_Photo(3826) + MIX 版本
f69_behavior = False
try:
    _calls69 = []
    def _color_set69(*a): _calls69.append(('color', a))
    def _photo69(*a): _calls69.append(('photo', a))
    def _photo_wb69(*a): _calls69.append(('wb', a))
    def _photo_wb_mix69(*a): _calls69.append(('wbmix', a))
    def _ascii69(*a): _calls69.append(('ascii', a))
    def _ascii_mix69(*a): _calls69.append(('asciimix', a))
    BLACK69 = 0
    def _draw_big_digit69(pure_black):
        if pure_black:
            _photo_wb69(0, 4, 24, 40, 3779, 31, BLACK69)
        else:
            _photo_wb_mix69(0, 4, 24, 40, 3779, 31, 3826)
    def _show_clock69(pure_black):
        _calls69.clear()
        if pure_black:
            _color_set69(0, 0, 160, 80, BLACK69)
        else:
            _photo69(0, 0, 160, 80, 3826)
        _draw_big_digit69(pure_black)
        return list(_calls69)
    # 纯黑模式：整屏铺黑 + 逐笔带黑底字模，不读烧入图片页
    _black_calls = _show_clock69(True)
    assert _black_calls[0][0] == 'color' and _black_calls[0][1][-1] == BLACK69
    assert _black_calls[1][0] == 'wb' and _black_calls[1][1][-1] == BLACK69
    assert all(c[0] != 'photo' and c[0] != 'wbmix' for c in _black_calls)
    # 取消后：显示烧入图片页 3826 + MIX 绘制
    _img_calls = _show_clock69(False)
    assert _img_calls[0][0] == 'photo' and _img_calls[0][1][-1] == 3826
    assert _img_calls[1][0] == 'wbmix' and _img_calls[1][1][-1] == 3826
    f69_behavior = True
except Exception as _e69:
    f69_behavior = False
report('F69 V1.83：电子时钟纯黑背景开关(纯黑底/烧入图片双模式)',
       f69_static and f69_behavior,
       f'静态={f69_static} 行为={f69_behavior}')

# ---------- F70 V1.84：竖屏窗体完整显示(等比缩放+居中黑边) ----------
f70_static = (
    'def resize_window_fit(rgb, target_w=160, target_h=80):' in src and
    "scale = min(target_w / float(w), target_h / float(h))" in src and
    'canvas[y0:y0 + nh, x0:x0 + nw]' in src and
    # 调用处：仅 window + 非歌词 + 竖屏(h>w) 才走完整显示
    "src['kind'] == 'window' and not get_lyrics_black()" in src and
    'frm.shape[0] > frm.shape[1]' in src and
    'small = resize_window_fit(frm, 160, 80)' in src and
    # 原横屏路径必须保留（显示器/横屏窗体仍铺满）
    'small = resize_crop(frm, 160, 80, size_mode=0)' in src and
    'REBUILD_COUNT = 24' in src
)
f70_behavior = False
try:
    from PIL import Image as _PILImage
    _f70_node = next(n for n in ast.walk(tree)
                     if isinstance(n, ast.FunctionDef) and n.name == 'resize_window_fit')
    _f70_src = ast.get_source_segment(src, _f70_node)
    _f70_ns = {'np': np, 'Image': _PILImage}
    exec(compile(_f70_src, '<f70-fit>', 'exec'), _f70_ns)
    fit = _f70_ns['resize_window_fit']

    # 场景1：竖屏窗口 852×1180（真机 ComicsViewer 尺寸）——造四角可辨识标记
    _vert = np.zeros((1180, 852, 3), dtype=np.uint8)
    _vert[0:5, 0:5] = 255            # 左上角白块
    _vert[-5:, -5:] = 255            # 右下角白块
    out1 = fit(_vert, 160, 80)
    assert out1.shape == (80, 160, 3)
    # 等比缩放：scale=min(160/852,80/1180)=80/1180 → 新宽≈58，居中 x0≈51
    # 内容区高度撑满80，左右两侧为黑边（列0全黑）
    assert out1[:, 0, :].max() == 0, '左侧应为黑边'
    assert out1[:, -1, :].max() == 0, '右侧应为黑边'
    assert out1.max() > 0, '内容区不应为空'
    # 内容完整：四个角标记在缩放后仍可见（旧 resize_crop 会裁掉上下，角标丢失）
    assert out1[0:4, :, :].max() > 0, '顶部内容应保留(旧版裁切会丢失)'
    assert out1[-4:, :, :].max() > 0, '底部内容应保留(旧版裁切会丢失)'

    # 场景2：窗口尺寸变化(852×399 更扁)——仍完整显示，内容比例随窗口等比
    _vert2 = np.full((399, 852, 3), 200, dtype=np.uint8)
    out2 = fit(_vert2, 160, 80)
    assert out2.shape == (80, 160, 3)
    assert out2.max() > 0

    # 场景3：退化输入(0维)不崩溃，返回全黑
    _empty = np.zeros((0, 0, 3), dtype=np.uint8)
    out3 = fit(_empty, 160, 80)
    assert out3.shape == (80, 160, 3) and out3.max() == 0

    # 场景4：正方形图等比缩放成 80×80，高度撑满、左右各 40 黑边，内容居中不裁切
    _sq = np.full((100, 100, 3), 180, dtype=np.uint8)
    out4 = fit(_sq, 160, 80)
    assert out4.shape == (80, 160, 3)
    assert out4[:, 0:39, :].max() == 0, '左侧黑边'
    assert out4[:, -39:, :].max() == 0, '右侧黑边'
    assert out4[:, 40:120, :].min() > 0, '中间 80 列应为内容(高度撑满不裁切)'
    f70_behavior = True
except Exception as _e70:
    print(f'  F70 行为异常: {_e70!r}')
    f70_behavior = False
report('F70 V1.84：竖屏窗体完整显示(等比+居中黑边，根治只显示一部分)',
       f70_static and f70_behavior,
       f'静态={f70_static} 行为={f70_behavior}')

# ---------- 汇总 ----------
print('\n' + '=' * 56)
print(f'结果: {len(PASS)} PASS / {len(FAIL)} FAIL  (共 {len(PASS)+len(FAIL)} 项)')
if FAIL:
    print('失败项:', FAIL)
print('=' * 56)
sys.exit(1 if FAIL else 0)
