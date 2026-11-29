# -*- coding: utf-8 -*-
"""MSU2 上位机 —— 自动版本号构建器

每次执行完成一件事：版本号 +1（minor），并同步到源码 / PyInstaller spec /
验证脚本，然后在 Wine 中重新打包 Windows exe，最后把成品复制到 /workspace。

用法：
    python3 /workspace/build_auto_version.py            # 完整构建（递增版本 + 打包）
    python3 /workspace/build_auto_version.py --dry-run  # 只预览将发生的变更，不改文件

设计要点：
  * 版本号单一事实来源是 /workspace/version.txt（当前 1.7）。
  * 只有打包成功后才写回版本文件，失败不会造成版本号空跳。
  * spec 里的源文件路径曾残留 V1.6，构建时一律按新版本文件名纠正。
"""
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

WORKSPACE = Path('/workspace')
ARTIFACT = Path('/root/.codebuddy/artifact/2f8a7d30-9c21-4f0b-1d81-c69065b21000')
WINEBUILD = ARTIFACT / 'winebuild'
VERSION_FILE = WORKSPACE / 'version.txt'
CHANGELOG = WORKSPACE / '版本记录.txt'
VERIFY = WORKSPACE / '最终版验证测试.py'
SPEC = WINEBUILD / 'MSU2_final.spec'
WINEPREFIX = WINEBUILD / 'wineprefix'
PY_EXE = WINEPREFIX / 'drive_c/Python311/python.exe'
SPEC_NAME = 'MSU2_final.spec'


def read_version() -> str:
    if not VERSION_FILE.exists():
        VERSION_FILE.write_text('1.7\n', encoding='utf-8')
    return VERSION_FILE.read_text(encoding='utf-8').strip()


def bump(v: str) -> str:
    """1.7 -> 1.8；1.9 -> 1.10；支持三段版本时递增最后一段。"""
    parts = v.split('.')
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        raise SystemExit(f'无法解析版本号: {v!r}')
    if len(nums) >= 3:
        nums[-1] += 1
    elif len(nums) == 2:
        nums[1] += 1
    else:
        nums[0] += 1
    return '.'.join(str(n) for n in nums)


def latest_source() -> Path:
    cands = sorted(
        WORKSPACE.glob('MSU2_MINI_DemoV*_最终版.py'),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not cands:
        raise SystemExit('未找到任何 MSU2_MINI_DemoV*_最终版.py 源码')
    return cands[0]


def main(dry_run: bool) -> int:
    cur = read_version()
    new = bump(cur)
    src_old = latest_source()
    src_new = WORKSPACE / f'MSU2_MINI_DemoV{new}_最终版.py'
    exe_name = f'MSU2_MINI_DemoV{new}_最终版'
    print(f'[版本] {cur} -> {new}')
    print(f'[源码] {src_old.name} -> {src_new.name}')
    print(f'[产物] {exe_name}.exe')

    if dry_run:
        print('\n[dry-run] 预览结束，未修改任何文件。')
        return 0

    # 1) 生成新版本源码：把所有 V<旧版本> 替换为 V<新版本>
    content = src_old.read_text(encoding='utf-8')
    rep_count = content.count(f'V{cur}')
    content = content.replace(f'V{cur}', f'V{new}')
    src_new.write_text(content, encoding='utf-8')
    print(f'[源码] 写入 {src_new.name}（版本标记替换 {rep_count} 处）')

    # 2) 同步 PyInstaller spec：源文件名、产物名、注释版本号
    spec_text = SPEC.read_text(encoding='utf-8')
    spec_text = re.sub(
        r"\['MSU2_MINI_DemoV[\d.]*_最终版\.py'\]",
        f"['{src_new.name}']",
        spec_text,
        count=1,
    )
    spec_text = re.sub(
        r"name='MSU2_MINI_DemoV[\d.]*_最终版'",
        f"name='{exe_name}'",
        spec_text,
        count=1,
    )
    spec_text = re.sub(
        r'MSU2 MINI Demo V[\d.]+',
        f'MSU2 MINI Demo V{new}',
        spec_text,
        count=1,
    )
    SPEC.write_text(spec_text, encoding='utf-8')
    print('[spec ] 已同步源文件/产物名/注释版本号')

    # 3) 把新源码放到 winebuild 供 PyInstaller 读取
    shutil.copy2(src_new, WINEBUILD / src_new.name)

    # 4) 让回归测试指向最新源码
    if VERIFY.exists():
        vtext = VERIFY.read_text(encoding='utf-8')
        # 只改 FINAL 指向；F36 等历史测试仍要读 V1.57 源码，不能被一起替换。
        vtext = re.sub(
            r"(FINAL = BASE / ')MSU2_MINI_DemoV[\d.]*_最终版\.py(')",
            lambda m: m.group(1) + src_new.name + m.group(2), vtext, count=1)
        VERIFY.write_text(vtext, encoding='utf-8')
        print('[测试 ] 验证脚本已指向最新源码')

    # 5) 在 Wine 中打包
    if not PY_EXE.exists():
        raise SystemExit(f'Wine Python 不存在: {PY_EXE}')
    env = os.environ.copy()
    env['WINEPREFIX'] = str(WINEPREFIX)
    env['WINEDEBUG'] = '-all'
    cmd = ['wine', str(PY_EXE), '-m', 'PyInstaller',
           '--clean', '--noconfirm', SPEC_NAME]
    print('[打包] ' + ' '.join(cmd))
    proc = subprocess.run(cmd, cwd=str(WINEBUILD), env=env, timeout=1200)
    if proc.returncode != 0:
        raise SystemExit(f'打包失败，退出码 {proc.returncode}（版本号未写回）')

    built = WINEBUILD / 'dist' / f'{exe_name}.exe'
    if not built.exists():
        raise SystemExit(f'未找到打包产物: {built}（版本号未写回）')
    shutil.copy2(built, WORKSPACE / f'{exe_name}.exe')
    print(f'[产物] 已复制到 /workspace/{exe_name}.exe')

    # 6) 打包成功后才写回版本文件与日志
    VERSION_FILE.write_text(new + '\n', encoding='utf-8')
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with CHANGELOG.open('a', encoding='utf-8') as fh:
        fh.write(f'V{new} | {stamp} | 源={src_new.name} | 产物={exe_name}.exe\n')
    print(f'[完成] 版本 V{new}，记录已写入 版本记录.txt')
    return 0


if __name__ == '__main__':
    main('--dry-run' in sys.argv)
