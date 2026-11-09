# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['inference_yolo.py'],
    pathex=[],
    binaries=[],
    datas=[('/home/xjm/project/Annotationsystem/models/best_0613.pt', 'models')],
    hiddenimports=['flask', 'PIL', 'sahi', 'ultralytics', 'torch', 'torchvision'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='inference_service',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
