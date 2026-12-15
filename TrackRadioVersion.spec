from pathlib import Path
import sys

binary = next((Path(sys.prefix)/'Lib/site-packages/imageio_ffmpeg/binaries').glob('ffmpeg*.exe'))
staging = Path('build/bundle')
staging.mkdir(parents=True, exist_ok=True)
import shutil
shutil.copyfile(binary, staging/'ffmpeg.exe')
datas = [('LICENSE', 'licenses'), ('THIRD_PARTY.md', 'licenses')]
for pattern in ('numpy-*.dist-info/licenses','mutagen-*.dist-info/licenses','imageio_ffmpeg-*.dist-info/licenses'):
    folder = next((Path(sys.prefix)/'Lib/site-packages').glob(pattern))
    datas.append((str(folder), 'licenses/'+folder.parent.name))
datas.append((str(next(Path(sys.base_prefix).glob('LICENSE*.txt'))), 'licenses/python'))
analysis = Analysis(['main.py'], binaries=[(str(staging/'ffmpeg.exe'),'.')], datas=datas,
                    hiddenimports=[], excludes=['tkinter','unittest','pydoc','PySide6.QtNetwork'])
pyz = PYZ(analysis.pure)
def build(name, console):
    return EXE(pyz,analysis.scripts,[],exclude_binaries=True,name=name,
               console=console,upx=False,icon='build/icon.ico')
gui = build('TrackRadioVersion',False)
cli = build('radio',True)
app = COLLECT(gui,cli,analysis.binaries,analysis.datas,upx=False,name='TrackRadioVersion')
