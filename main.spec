import os
import customtkinter

customtkinter_path = os.path.dirname(customtkinter.__file__)
customtkinter_assets = (os.path.join(customtkinter_path, 'assets'), 'customtkinter/assets')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('ui/bg.png', 'ui'), ('ui/icon.ico', 'ui'), customtkinter_assets],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['scipy', 'pandas', 'matplotlib', 'IPython', 'pytest', 'setuptools', 'py', 'pygments', 'gmpy2', 'lxml'],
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
    name='PortalClient',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='ui\\icon.ico',
)
