# -*- mode: python ; coding: utf-8 -*-
# PyInstaller build definition for Mini IDM (downloader.py).
# Build with:  build.bat   (or:  py -m PyInstaller --noconfirm --clean downloader.spec)
# If ffmpeg.exe is in this folder it gets packed INSIDE the exe,
# so the exe merges sound+video on any PC without an ffmpeg install.
# (downloader.py already looks for a bundled ffmpeg next to the exe
#  and inside the PyInstaller bundle folder, so no extra setup needed.)
import os
import sys

block_cipher = None

# pystray (أيقونة جنب الساعة) بيحمّل الـ backend بتاعه ديناميكياً،
# فبنقوله لـ PyInstaller صراحة حسب نظام التشغيل اللي بيتبنى عليه
_hiddenimports = []
if sys.platform == 'win32':
    _hiddenimports = ['pystray._win32']
elif sys.platform == 'darwin':
    _hiddenimports = ['pystray._darwin']
else:
    _hiddenimports = ['pystray._xorg']

# curl_cffi اختياري (بصمة متصفح حقيقية). لو متثبت بنضمّه هو والمكتبة
# الثنائية بتاعته (libcurl) جوه الـ exe، عشان البرنامج يلاقيه وهو شغال.
_extra_binaries = []
try:
    import curl_cffi  # noqa: F401
    _hiddenimports.append('curl_cffi')
    from PyInstaller.utils.hooks import collect_dynamic_libs
    _extra_binaries = collect_dynamic_libs('curl_cffi')
except Exception:
    pass

# Bundle ffmpeg if present: ffmpeg.exe on Windows, ffmpeg on Linux/macOS
ffmpeg_binaries = []
for _ffmpeg_name in ('ffmpeg.exe', 'ffmpeg'):
    if os.path.exists(os.path.join(os.getcwd(), _ffmpeg_name)):
        ffmpeg_binaries = [(_ffmpeg_name, '.')]
        break

a = Analysis(
    ['downloader.py'],
    pathex=[],
    binaries=ffmpeg_binaries + _extra_binaries,
    datas=[],
    hiddenimports=_hiddenimports,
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
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='MiniIDM',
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
)
