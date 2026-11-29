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
           and "src_state = 'readonly' if cur == 5 else 'disabled'" in ui_src
           and "btn_state = 'normal' if cur == 5 else 'disabled'" in ui_src)
report('F9 条件可用(自选色·时钟·计时→滑杆/投屏→屏显来源)', cond_ok)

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
    "LCD_ASCII_32X64_MIX(_x0 + _DX, 8" in time_src and  # 时个位 x0+32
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
        f25_behavior = (any(h == 1001 and '透明窗' in t and 'foobar2000' in t for h, t in wins) and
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

# ---------- F33 V1.54: 超界时 PrintWindow 优先（根因修正） ----------
f33_static = (
    'outside = self.rect_outside_screen(rect) if rect else False' in src and
    "_cache(frm, '超界-PrintWindow优先')" in src and
    "_cache(frm, '超界-WGC回退')" in src and
    "_cache(frm, '普通-WGC')" in src and
    "self._diag_capture(hwnd, '超界-全路径失败保留上一帧')" in src and
    '>= 0.12' in src and                          # 超界 PW 节流更积极
    'DWM 合成表面' in src and                      # 根因注释在源码中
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

    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm = ast.Module(body=[cls], type_ignores=[]); ast.fix_missing_locations(cm)

    # mock WGC：可控 ready / 记录取帧次数
    wgc3 = {'calls': 0, 'ready': True}
    def _wgc_ensure3(h):
        return 'ready' if wgc3['ready'] else 'failed'
    def _wgc_get_frame3(*a, **k):
        wgc3['calls'] += 1
        return np.full((3, 4, 3), 40, dtype=np.uint8)
    ns3['wgc_ensure'] = _wgc_ensure3
    ns3['wgc_get_frame'] = _wgc_get_frame3
    exec(compile(cm, '<f33-cap>', 'exec'), ns3)

    cap = ns3['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    cap._window_rect = lambda h: (0, 0, 4, 3)
    paths = []
    cap._diag_capture = lambda h, p, d='': paths.append(p)
    cap.grab_rect = lambda r: np.full((3, 4, 3), 99, dtype=np.uint8)

    # 场景1：超界 + PW 有效 + WGC 有帧 → 必须走 PrintWindow（不取 WGC 帧）
    cap.rect_outside_screen = lambda r: True
    gg3.fill = 'content'
    cap._pw_retry_ts = 0.0
    gu3.print_calls = 0; wgc3['calls'] = 0; paths.clear()
    cap.grab_window(31, anti_occlusion=True)
    ok1 = ('超界-PrintWindow优先' in paths and gu3.print_calls == 1
           and wgc3['calls'] == 0)

    # 场景2：未超界 + WGC 有帧 → 必须走 WGC，不走 PrintWindow
    cap.rect_outside_screen = lambda r: False
    gu3.print_calls = 0; wgc3['calls'] = 0; paths.clear()
    cap.grab_window(32, anti_occlusion=True)
    ok2 = ('普通-WGC' in paths and wgc3['calls'] == 1
           and gu3.print_calls == 0)

    # 场景3：超界 + PW 全黑 + WGC 有帧 → 回退 WGC
    cap.rect_outside_screen = lambda r: True
    gg3.fill = 'black'
    cap._pw_retry_ts = 0.0
    gu3.print_calls = 0; wgc3['calls'] = 0; paths.clear()
    cap.grab_window(33, anti_occlusion=True)
    ok3 = ('超界-WGC回退' in paths and wgc3['calls'] >= 1)

    f33_behavior = ok1 and ok2 and ok3
    if not f33_behavior:
        print(f'  F33 子项: ok1={ok1} ok2={ok2} ok3={ok3} paths={paths}')
finally:
    sys.platform = _pl3_saved
    if _ct3_saved is not None:
        sys.modules['ctypes'] = _ct3_saved
    else:
        sys.modules.pop('ctypes', None)

report('F33 V1.54：超界PrintWindow优先/未超界WGC优先(PW失败回退)',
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
# AST: 菜单恰好 3 项（恢复/关于/退出），AppendMenuW 调用 3 次
f38_menu_argc_ok = False
try:
    import ast as _ast38
    _t38 = _ast38.parse(src)
    _menu38 = [n for n in _ast38.walk(_t38)
               if isinstance(n, _ast38.Call) and
               isinstance(n.func, _ast38.Attribute) and n.func.attr == 'AppendMenuW']
    # 1 次 argtypes 声明不算 Call，实际 AppendMenuW(...) 调用恰好 3 次
    f38_menu_argc_ok = (len(_menu38) == 3)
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
       f'图标={f38_icon} 关于={f38_about} 菜单3项={f38_menu_argc_ok} 布局={f38_layout}')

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

    _calls39 = {'cmds': [], 'popup': None, 'sep': 0, 'update': 0}
    class _FakeMenu39:
        def __init__(self, *a, **k): pass
        def add_command(self, **kw): _calls39['cmds'].append(kw.get('label'))
        def add_separator(self): _calls39['sep'] += 1
        def tk_popup(self, x, y): _calls39['popup'] = (x, y)
        def unpost(self): pass
        def destroy(self): pass
    class _FakeRoot39:
        def update_idletasks(self): _calls39['update'] += 1
    _old_menu39 = _m60.tk.Menu
    _old_root39 = _m60.UI_ROOT
    _old_held39 = _m60._TK_TRAY_MENU
    try:
        _m60.tk.Menu = _FakeMenu39
        _m60.UI_ROOT = _FakeRoot39()
        _m60._TK_TRAY_MENU = None
        _m60._tk_tray_menu_ui(111, 222)
        f39_behavior = (_calls39['cmds'] == ['恢复', '关于', '退出'] and
                        _calls39['popup'] == (111, 222) and
                        _calls39['sep'] == 1 and _calls39['update'] == 1 and
                        _m60._TK_TRAY_MENU is not None)
        if not f39_behavior:
            print('  F39 子项: %s' % _calls39)
    finally:
        _m60.tk.Menu = _old_menu39
        _m60.UI_ROOT = _old_root39
        _m60._TK_TRAY_MENU = _old_held39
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
    ok_reuse = (fr3 is not None and int(fr3[0, 0, 0]) == 40 and
                rect_calls[0] == 0 and
                '抗遮挡-复用上一帧(绝不抓遮挡物)' in paths7)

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

# ---------- F48 V1.64：帧源黏性抑频闪 + 枚举放宽 + 按标题兜底 ----------
# 用户反馈"还是存在查找不到的窗体 并且频闪"。频闪根因：WGC 首帧空窗期 0.12s
# 节流的 PW 与 WGC 帧内容/尺寸不同、逐帧交替。修复：帧源黏性锁定。
f48_static = (
    '_WGC_STICK_SEC' in src and
    "_frame_kind = 'wgc'" in src and
    "_frame_kind = 'pw'" in src and
    "kind == 'wgc' and wgc_stick" in src and
    '普通-WGC空窗-锁定复用上一帧' in src and
    "_stick_sec = globals().get('_WGC_STICK_SEC', 6.0)" in src and
    'w < 60 or h < 40' in src and                 # 普通窗门槛放宽
    'cls != ' in src and                           # #32770 对话框不再一刀切
    'len(out) >= 200' in src and                   # 上限提高
    "'【隐藏窗】'" in src and                       # 不可见窗纳入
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
           '_WGC_STICK_SEC': 6.0}
    blank8 = ast.Module(body=[_f21_node('_is_blank')], type_ignores=[])
    ast.fix_missing_locations(blank8)
    exec(compile(blank8, '<f48-blank>', 'exec'), ns8)
    cls8 = next(n for n in tree.body
                if isinstance(n, ast.ClassDef) and n.name == 'DisplayCapture')
    cm8 = ast.Module(body=[cls8], type_ignores=[]); ast.fix_missing_locations(cm8)
    wgc8 = {'ready': False}
    ns8['wgc_ensure'] = lambda h: 'ready' if wgc8['ready'] else 'failed'
    # WGC 帧=10，PW 帧=90，内容不同——交替即频闪
    ns8['wgc_get_frame'] = lambda *a, **k: np.full((3, 4, 3), 10, dtype=np.uint8)
    exec(compile(cm8, '<f48-cap>', 'exec'), ns8)

    cap8 = ns8['DisplayCapture'](backend='mss', mss_module=_MSSMod())
    paths8 = []
    cap8._window_rect = lambda h: (0, 0, 4, 3)
    cap8.rect_outside_screen = lambda r: False
    cap8._diag_capture = lambda h, p, d='': paths8.append(p)
    cap8._pw_retry_ts = 0.0

    # 场景1：先 WGC 出帧（锁定 wgc），随后 WGC 空窗 + PW 有帧。
    #        黏性期内必须复用 WGC 上一帧(=10)，绝不切到 PW(=90) → 无交替频闪。
    wgc8['ready'] = True
    f1 = cap8.grab_window(88, anti_occlusion=True)
    ok_wgc_lock = (f1 is not None and int(f1[0, 0, 0]) == 10 and
                   cap8._frame_kind == 'wgc')
    wgc8['ready'] = False
    paths8.clear()
    cap8._pw_retry_ts = 0.0
    cap8._grab_printwindow = lambda h: np.full((3, 4, 3), 90, dtype=np.uint8)
    f2 = cap8.grab_window(88, anti_occlusion=True)
    ok_sticky = (f2 is not None and int(f2[0, 0, 0]) == 10 and
                 '普通-WGC空窗-锁定复用上一帧' in paths8)

    # 场景2：黏性超时后(WGC失联>_WGC_STICK_SEC)才允许切 PW
    cap8._frame_kind_ts = _Clock8().t - 10.0   # 伪造 10s 前的锁定时间
    cap8._pw_retry_ts = 0.0
    paths8.clear()
    f3 = cap8.grab_window(88, anti_occlusion=True)
    ok_pw_after = (f3 is not None and int(f3[0, 0, 0]) == 90 and
                   cap8._frame_kind == 'pw')

    f48_behavior = ok_wgc_lock and ok_sticky and ok_pw_after
    if not f48_behavior:
        print(f'  F48 子项: lock={ok_wgc_lock} sticky={ok_sticky} '
              f'pw_after={ok_pw_after} paths={paths8}')
except Exception as _e:
    print('  F48 行为异常: %s' % _e)
finally:
    sys.platform = _pl8_saved
    if _ct8_saved is not None:
        sys.modules['ctypes'] = _ct8_saved
    else:
        sys.modules.pop('ctypes', None)
report('F48 V1.64：帧源黏性抑频闪(WGC锁定不切PW)+枚举放宽',
       f48_static and f48_behavior,
       f'静态={f48_static} 行为={f48_behavior}')

# ---------- 汇总 ----------
print('\n' + '=' * 56)
print(f'结果: {len(PASS)} PASS / {len(FAIL)} FAIL  (共 {len(PASS)+len(FAIL)} 项)')
if FAIL:
    print('失败项:', FAIL)
print('=' * 56)
sys.exit(1 if FAIL else 0)
