"""Updates are fetched only from this project's published GitHub releases."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import zipfile

from . import REPO, VERSION

ASSET = 'TrackRadioVersion-Windows-x64.zip'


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


def install(release):
    if not getattr(sys,'frozen',False):
        raise ValueError('Автообновление доступно в сборке Windows')
    home = Path(sys.executable).parent
    with tempfile.TemporaryDirectory(dir=home.parent) as temp:
        temp = Path(temp)
        archive = temp/'release.zip'
        url = f"https://github.com/{REPO}/releases/download/{release['tag_name']}/{ASSET}"
        with urlopen(url, timeout=60) as response, archive.open('wb') as f:
            shutil.copyfileobj(response, f)
        new = unpack(archive, temp/'payload', release['sha256'])
        # Use a separate directory so users can always return to their previous version.
        dest = home.parent/('TrackRadioVersion-'+release['tag_name'])
        new.rename(dest)
    subprocess.Popen([str(dest/'TrackRadioVersion.exe')],cwd=dest)
