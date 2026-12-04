# -*- mode: python ; coding: utf-8 -*-
"""Aris 2.0 打包配置。

**目录打包（onedir），不是单文件。** 理由：
  - 后端只用标准库，体积本来就小，单文件没意义；
  - 目录打包时动态库独立，排查问题和替换都方便；
  - 1.0 吃过「单文件 + 字体/Qt 库」的坑。

**console=True** —— 同一个 exe 既当后台常驻又当 CLI，PyInstaller 的 console 开关
只能二选一。统一用 console=True，由 daemon 启动时自己把控制台窗口藏掉
（见 ``aris2/entry/daemon.py`` 的 ``_hide_console()``）。

2.0 后端**不依赖任何第三方包**，所以 ``datas`` / ``binaries`` / ``hiddenimports``
都是空的 —— 托盘走 ctypes，不需要额外资源。
"""

block_cipher = None

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Aris",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Aris",
)
