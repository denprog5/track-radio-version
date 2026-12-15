"""Updates are fetched only from this project's published GitHub releases."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
import zipfile

from . import REPO, VERSION

ASSET = 'TrackRadioVersion-Windows-x64.zip'
GUI = 'TrackRadioVersion.exe'
CLI = 'radio.exe'
FILES = ('_internal',CLI,GUI,'README.md','AGENTS.md','CLAUDE.md','LICENSE','THIRD_PARTY.md',
         'docs/analysis.md')


def check():
    with urlopen(f'https://api.github.com/repos/{REPO}/releases/latest',timeout=6) as response:
        release = json.load(response)
    tag = release['tag_name']
    if not re.fullmatch(r'v\d+\.\d+\.\d+', tag):
        return None
    if tuple(map(int, tag[1:].split('.'))) <= tuple(map(int,VERSION.split('.'))):
        return None
    for asset in release['assets']:
        digest = asset.get('digest') or ''
        if asset['name']==ASSET and re.fullmatch(r'sha256:[a-f0-9]{64}',digest):
            return dict(tag_name=tag,sha256=digest[7:])
    raise ValueError('У релиза нет проверяемой сборки Windows')


def unpack(archive, stage, expected):
    with archive.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest() != expected:
            raise ValueError('SHA-256 обновления не совпадает')
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if not (stage/name).resolve().is_relative_to(stage.resolve()):
                raise ValueError('Некорректный архив')
        z.extractall(stage)
    new = stage/'TrackRadioVersion'
    if not all((new/f).is_file() for f in ('TrackRadioVersion.exe','radio.exe','_internal/ffmpeg.exe')):
        raise ValueError('Сборка неполная')
    return new


def prune(home, keep):
    """Remove copies left by earlier updates. A fresh one may belong to another window."""
    for old in home.glob('.trv-update-*'):
        if (old!=keep and old.is_dir() and not old.is_symlink() and not old.is_junction()
                and time.time()-old.stat().st_mtime > 86400):
            shutil.rmtree(old,ignore_errors=True)


def prepare(release, cancelled=lambda:False):
    if not getattr(sys,'frozen',False):
        raise ValueError('Автообновление доступно в сборке Windows')
    home = Path(sys.executable).parent
    if not re.fullmatch(r'v\d+\.\d+\.\d+',release['tag_name']):
        raise ValueError('Неверная версия')
    stage = Path(tempfile.mkdtemp(prefix='.trv-update-',dir=home))
    try:
        temp = stage/'payload'
        temp.mkdir()
        archive = temp/'release.zip'
        url = f"https://github.com/{REPO}/releases/download/{release['tag_name']}/{ASSET}"
        with urlopen(url, timeout=60) as response, archive.open('wb') as f:
            while block := response.read(1<<18):
                if cancelled():
                    raise ValueError('Загрузка обновления остановлена')
                f.write(block)
        unpack(archive,temp,release['sha256'])
        archive.unlink()
        # A separate copy of the current runtime can run while Windows releases
        # the original EXEs and DLLs. It becomes the rollback installation.
        backup = stage/'previous'
        backup.mkdir()
        for name in FILES:
            src = home/name
            if src.is_symlink() or src.is_junction():
                raise ValueError('Каталог приложения содержит ссылку')
            if src.is_dir():
                shutil.copytree(src,backup/name,symlinks=True)
            elif src.is_file():
                (backup/name).parent.mkdir(exist_ok=True)
                shutil.copy2(src,backup/name)
        prune(home,stage)
        return stage
    except Exception:
        shutil.rmtree(stage,ignore_errors=True)
        raise


def restore(moves):
    for src,dst in reversed(moves):
        for attempt in range(20):
            try:
                src.rename(dst)
                break
            except PermissionError:
                # An antivirus may briefly hold a file that has just appeared.
                if attempt==19:
                    raise
                time.sleep(.1)


def swap(stage):
    """Replace only bundled items. Restore the originals on any failed move."""
    home = stage.parent
    new = stage/'payload'/'TrackRadioVersion'
    if not all((new/f).is_file() for f in (CLI,GUI,'_internal/ffmpeg.exe')):
        raise ValueError('Нет полного обновления')
    temp = Path(tempfile.mkdtemp(dir=stage))
    moved = []
    try:
        for name in FILES:
            src,dst = new/name,home/name
            if not src.exists():
                continue
            if not dst.resolve().is_relative_to(home.resolve()):
                raise ValueError('Недопустимый путь установки')
            dst.parent.mkdir(exist_ok=True)
            if dst.exists():
                saved = temp/name
                saved.parent.mkdir(exist_ok=True)
                dst.rename(saved)
                moved.append((saved,dst))
            src.rename(dst)
            moved.append((dst,src))
    except Exception:
        restore(moved)
        shutil.rmtree(temp,ignore_errors=True)
        raise
    # A lingering Windows file handle must not cause a second swap.
    shutil.rmtree(temp,ignore_errors=True)


def start_worker(stage, restart=True):
    backup = stage/'previous'
    args = [str(backup/CLI),'--apply-release','restart' if restart else 'exit']
    subprocess.Popen(args,cwd=backup,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                     env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1'))


def finish(restart):
    if not getattr(sys,'frozen',False):
        raise RuntimeError('Требуется сборка Windows')
    backup = Path(sys.executable).resolve().parent
    stage = backup.parent
    if backup.name!='previous' or not stage.name.startswith('.trv-update-'):
        raise ValueError('Неверная папка обновления')
    home = stage.parent
    env = dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1')
    try:
        for attempt in range(60):
            try:
                time.sleep(.5)
                swap(stage)
                break
            except PermissionError:
                if attempt==59:
                    raise
    except Exception:
        # Another window may hold the files. Reopen the old version without
        # an automatic check, otherwise it would restart in a loop.
        env['TRV_SKIP_UPDATE'] = '1'
        raise
    finally:
        if restart:
            subprocess.Popen([str(home/GUI)],cwd=home,env=env)


def install(release):
    start_worker(prepare(release),restart=False)
