import os
from pathlib import Path
import re
import subprocess
import sys
import hashlib

import mutagen
from mutagen import id3
from mutagen.mp3 import MP3, BitrateMode
import numpy as np

from .analysis import RATE

FORMATS = set(".mp3 .wav .wave .flac .aac .m4a .m4b .ogg .oga .opus .wma .aif .aiff .alac .ape .wv .mp4 .mka .ac3 .webm .caf".split())
MAX_SECONDS = 3600


def ffmpeg(*args):
    if getattr(sys, 'frozen', False):
        exe = Path(sys._MEIPASS) / "ffmpeg.exe"
    else:
        folder = Path(sys.prefix) / "Lib/site-packages/imageio_ffmpeg/binaries"
        exe = next(folder.glob('ffmpeg*.exe'), 'ffmpeg')
    result = subprocess.run([str(exe), '-nostdin', '-hide_banner', '-nostats', *map(str, args)],
                            capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                            timeout=900)
    log = result.stderr.decode('utf-8', 'replace')
    if result.returncode:
        raise ValueError(log.strip()[-600:] or "Ошибка FFmpeg")
    return result.stdout, log


def read_source(path):
    raw, log = ffmpeg('-xerror','-threads',1,'-i',path,'-map','0:a:0',
                    '-t',MAX_SECONDS+1,'-af','ebur128=peak=sample:framelog=verbose',
                    '-ac',1,'-ar',RATE,'-f','f32le','-')
    samples = np.frombuffer(raw, '<f4')
    if len(samples) > MAX_SECONDS * RATE:
        raise ValueError("Запись длиннее часа. Разделите сет на отдельные треки")
    loudness = re.findall(r'I:\s+(-?[\d.]+) LUFS',log)
    gain = min(0., -12.-float(loudness[-1])) if loudness else 0.
    return samples, round(gain,2)


_VERSION = re.compile(
    r'(?i)\b(?:radio\s+(?:mix|edit|version)|(?:full|club)\s+(?:mix|edit|version)|'
    r'(?:extended|extendet|original)(?:\s+(?:club\s+)?(?:mix|edit|version))?)\b'
)
_REMIX = re.compile(r'(?i)\b(?:remix|re-mix|rmx)\b')
_GROUP = re.compile(r'\([^()]*\)|\[[^\[\]]*\]')


def clean_title(title):
    """Keep the song title and remix credits, removing edition labels."""
    def group(match):
        content = match[0][1:-1]
        if not (_REMIX.search(content) or _VERSION.fullmatch(content.strip())
                or re.search(r'(?i)\b(?:mix|edit|version)\s*$',content)):
            return match[0]
        credit = ' '.join(_VERSION.sub('',content).split()).strip(' -–—,/')
        return match[0][0]+credit+match[0][-1] if credit else ''

    text = _GROUP.sub(group,title).strip(' -–—')
    # Unbracketed edition labels belong at the end, not inside a song name.
    def edition(match):
        after = text[match.end():].strip()
        if not after or after.startswith(('(', '[', '-', '–', '—')) or _REMIX.match(after):
            return ''
        if text[:match.start()].rstrip().endswith(('-', '–', '—')) and _REMIX.search(after):
            return ''
        return match[0]

    text = _VERSION.sub(edition, text)
    return ' '.join(text.split()).strip(' -–—') or title.strip()


def metadata(path):
    tags = {}
    picture = None
    try:
        src = mutagen.File(path)
        fields = {'artist':('TPE1','©ART','Author'), 'title':('TIT2','©nam','Title'),
                  'album':('TALB','©alb','WM/AlbumTitle'), 'date':('TDRC','©day','WM/Year'),
                  'genre':('TCON','©gen','WM/Genre'), 'albumartist':('TPE2','aART','WM/AlbumArtist'),
                  'composer':('TCOM','©wrt','WM/Composer'), 'copyright':('TCOP','cprt','Copyright'),
                  'bpm':('TBPM','tmpo','WM/BeatsPerMinute')}
        data = src.tags or {}
        for name, keys in fields.items():
            for key in (*keys, name):
                try:
                    value = data.get(key)
                except ValueError:
                    continue
                if value:
                    value = value[0] if isinstance(value, list) else value
                    tags[name] = ' '.join(str(value).split())
                    break
        if isinstance(data, id3.ID3):
            covers = data.getall('APIC')
        else:
            covers = getattr(src, 'pictures', []) or data.get('covr', [])
        if covers:
            first = next((p for p in covers if getattr(p, 'type', None) == 3), covers[0])
            picture = getattr(first, 'data', first)
    except (mutagen.MutagenError, AttributeError, TypeError, ValueError):
        pass
    if not tags.get('title') and path.suffix.lower() in {'.wav','.wave','.aif','.aiff','.aac'}:
        raw,_ = ffmpeg('-v','error','-i',path,'-f','ffmetadata','-')
        for line in raw.decode('utf-8','replace').splitlines():
            field,_,value = line.partition('=')
            if field.lower() in ('artist','title','album','genre','date') and value.strip():
                tags[field.lower()] = re.sub(r'\\([\\=;#])',r'\1',value.strip())
    parts = re.split(r'\s+[-–—]\s+', path.stem, maxsplit=1)
    if len(parts) == 2 and 'artist' not in tags:
        tags['artist'] = parts[0].strip()
    title = clean_title(tags.get('title') or parts[-1])
    if not _REMIX.search(title):
        # A tag may contain only the base title while the filename credits a remix.
        stem = clean_title(parts[-1])
        credit = next((m[0] for m in _GROUP.finditer(stem) if _REMIX.search(m[0])), None)
        if credit:
            title += ' ' + credit
        elif stem.casefold().startswith(title.casefold()+' ') and _REMIX.search(stem):
            title = stem
    tags['title'] = title
    return tags, picture


def filename(tags):
    name = ' - '.join(filter(None, (tags.get('artist'), tags['title'])))
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)[:156].rstrip(' .')


def tag(path, tags, picture):
    data = id3.ID3()
    for name, frame in [('artist',id3.TPE1),('title',id3.TIT2),('album',id3.TALB),
                        ('date',id3.TDRC),('genre',id3.TCON),('albumartist',id3.TPE2),
                        ('composer',id3.TCOM),('copyright',id3.TCOP),('bpm',id3.TBPM)]:
        if tags.get(name):
            data.add(frame(encoding=1, text=tags[name]))
    if picture and picture.startswith((b'\xff\xd8', b'\x89PNG')):
        mime = 'image/jpeg' if picture.startswith(b'\xff') else 'image/png'
        data.add(id3.APIC(encoding=0,mime=mime,type=3,desc='Cover',data=picture))
    data.save(path, v2_version=3)


def fades(segments, active_end, decay_end):
    length = sum(b-a for a,b in segments)
    fade_in = .16 if segments[0][0] > 0 else .008
    end = segments[-1][1]
    if end >= active_end-.001:
        fade_out = .12
    elif abs(end-decay_end) < .001:
        fade_out = 1.2
    else:
        fade_out = 2.2
    return dict(in_seconds=min(length*.15,fade_in), out_seconds=min(length*.15,fade_out))


def render(path, dest, segments, envelope, gain):
    # Overlap the lead-in before each downbeat, keeping the beat interval intact.
    num = len(segments)
    filters = ['[0:a:0]asetpts=N/SR/TB,asplit='+str(num)+''.join(f'[a{k}]' for k in range(num))]
    length = 0.
    for k,(a,b) in enumerate(segments):
        lead = .045 if k else 0
        filters.append(f'[a{k}]atrim=start={a-lead:.6f}:end={b},asetpts=PTS-STARTPTS[p{k}]')
        if k:
            filters.append(f'[s{k-1}][p{k}]acrossfade=d={lead}:c1=tri:c2=tri[s{k}]')
        else:
            filters.append('[p0]anull[s0]')
        length += b-a
    fade_in, fade_out = envelope['in_seconds'], envelope['out_seconds']
    filters.append(f'[s{num-1}]volume={gain}dB,afade=t=in:d={fade_in},afade=t=out:st={length-fade_out:.6f}:d={fade_out}[out]')
    ffmpeg('-v','error','-xerror','-threads',1,'-i',path,'-filter_complex_threads',1,
           '-filter_complex',';'.join(filters),'-map','[out]','-map_metadata',-1,'-map_chapters',-1,
           '-ac',2,'-ar',44100,'-c:a','libmp3lame','-b:a','320k','-y',dest)
    return length


def inspect(path, expected=None):
    info = MP3(path)
    if (abs(info.info.bitrate-320000)>1000 or info.info.bitrate_mode == BitrateMode.VBR
        or info.info.sample_rate!=44100 or info.info.channels!=2):
        raise ValueError('Ожидался MP3 320 кбит/с, 44,1 кГц, стерео')
    if expected is not None and abs(info.info.length - expected) > .12:
        raise ValueError('Длина результата не совпадает с планом')
    _, log = ffmpeg('-xerror','-threads',1,'-i',path,'-map','0:a:0','-af',
                    'silencedetect=n=-50dB:d=1.5,ebur128=peak=true:framelog=verbose','-f','null','-')
    def metric(key):
        value = re.findall(key+r':\s+(-?\d+\.?\d*|-inf)', log)
        return float(value[-1]) if value and value[-1] != '-inf' else None
    loudness = metric('I')
    if loudness is None or loudness <= -69:
        raise ValueError('Выходной сигнал слишком тихий')
    return dict(seconds=round(info.info.length,3), bitrate=round(info.info.bitrate,-3), lufs=loudness,
                peak_dbtp=metric('Peak'), silence_at=[float(t) for t in re.findall(r'silence_start: ([\d.]+)',log)],
                title=str(info.get('TIT2','')), artist=str(info.get('TPE1','')),
                cover=bool(info.tags and info.tags.getall('APIC')),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())
