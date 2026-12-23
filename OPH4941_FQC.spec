a = Analysis(['main.py'], pathex=[], binaries=[], datas=[('CT_White.ico','.')], hiddenimports=[], hookspath=[], runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name='OPH4941_FQC_V1.0.17', debug=False, strip=False, upx=False, console=False, icon='CT_White.ico')
