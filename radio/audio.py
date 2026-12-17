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
MAX_DAMAGE = .05  # Share of undecodable frames that still leaves a usable track.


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
        error = ValueError(log.strip()[-600:] or "Ошибка FFmpeg")
        error.output = result.stdout
        raise error
    return result.stdout, log


def read_source(path):
    """Return samples, gain and the time of the first damage inside the music."""
    def decode(*options):
        return ffmpeg(*options,'-threads',1,'-i',path,'-map','0:a:0',
                      '-t',MAX_SECONDS+1,'-af','ebur128=peak=sample:framelog=verbose',
                      '-ac',1,'-ar',RATE,'-f','f32le','-')
    intact = None
    try:
        try:
            raw, log = decode('-xerror')
        except ValueError as exc:
            # The strict pass stops at the first bad frame, so its output shows where that is.
            intact = len(exc.output)/4/RATE
            raw, log = decode('-max_error_rate',MAX_DAMAGE)
    except ValueError as exc:
        lines = [line for line in str(exc).splitlines() if line.strip()!='Conversion failed!']
        reason = re.sub(r'^(?:\[[^\]]*\]\s*)+','',lines[-1] if lines else str(exc))
        raise ValueError('Не удалось прочитать аудио. Файл повреждён или формат '
                         f'не поддерживается. FFmpeg: {reason}') from exc
    samples = np.frombuffer(raw, '<f4')
    if len(samples) > MAX_SECONDS * RATE:
        raise ValueError("Запись длиннее часа. Разделите сет на отдельные треки")
    damaged_at = None
    if intact is not None:
        # Lyrics3 and similar tags after the last frame look like a broken frame. No music is lost.
        length = len(samples)/RATE
        estimated = 'Estimating duration from bitrate' in log
        declared = None if estimated else re.search(r'Duration: (\d+):(\d+):([\d.]+)',log)
        declared = sum(float(x)*k for x,k in zip(declared.groups(),(3600,60,1))) if declared else 0
        # A file split without re-encoding may open with one frame that lacks its data.
        opening = intact < .5 and log.count('Error submitting packet') <= 1
        if (intact < length-.5 and not opening) or declared > length+1:
            damaged_at = round(intact,1)
    loudness = re.findall(r'I:\s+(-?[\d.]+) LUFS',log)
    gain = min(0., -12.-float(loudness[-1])) if loudness else 0.
    return samples, round(gain,2), damaged_at


_VERSION = re.compile(
    r'(?i)\b(?:radio\s+(?:mix|edit|version)|(?:full|club)\s+(?:mix|edit|version)|'
    r'(?:extended|extendet|original)(?:\s+(?:club\s+)?(?:mix|edit|version))?)\b'
)
_RADIO = re.compile(r'(?i)\b(?:radio|single)\s+(?:mix|edit|version|cut)\b')
_EXTENDED = re.compile(
    r'(?i)\b(?:extended|extendet|(?:original|club|full|long|dj)\s+(?:mix|edit|version))\b'
)
_ROCK = re.compile(r'(?i)rock|metal|punk|grunge|alternative|indie|post-hardcore|\bemo\b|\bрок\b|метал|панк|альтернатив|\bинди\b')
_ELECTRONIC = re.compile(
    r'(?i)electro|house|techno|trance|dance|\bedm\b|dubstep|drum|bass|breaks|hardstyle|рейв|электро|танц|транс|хаус|техно'
)
_REMIX = re.compile(r'(?i)\b(?:remix|re-mix|rmx)\b')
_GROUP = re.compile(r'\([^()]*\)|\[[^\[\]]*\]')
_SHOW_SUFFIX = re.compile(r'\s*\|\|[^|]*\|\|\s*\d+\s*$')
_CUE = re.compile(r'^(?:\d{1,2}:)?\d{1,2}:[0-5]\d\s+')
# Guests type the cue by hand: 00-22, 01.37, 00_25, 00 46, [00:22], "0. 01", 00'15 -
_MARK = r'(?:[\W_]|ː)'
_FILE_END = r'(?:\s*[\])]\s*|\s*[-–—_|]\s+|[\s_]+)'  # "BOg, 19 26, Diana Miro" lists artists.
_CUE_END = rf'(?:{_FILE_END}|[.,:;]\s+)'
# Next to a show's suffix any mark makes a cue.
_SHOW_CUE = re.compile(
    rf'^[\[(]?(?:\d{{1,2}}:\d{{1,2}}:|0\d?{_MARK}{{1,3}}|\d{{1,2}}{_MARK})[0-5]\d{_CUE_END}'
)
# Without it a band may be called 3-11 Porter and "01 50 Cent" may be a numbered track.
_PLAIN_CUE = re.compile(rf'^[\[(]?(?:\d{{1,2}}:\d{{1,2}}:|\d{{1,2}}:|0\d?(?:[^\w\s]|[_ː]))[0-5]\d{_CUE_END}')
_FILE_CUE = rf'[\[(]?(?:\d{{1,2}}[ .:_-]|0\d?{_MARK})[0-5]\d{_FILE_END}'
_BARE_CUE = rf'[\[(]?(?:\d{{1,2}}[ .:_]|0\d?{_MARK})[0-5]\d{_FILE_END}'
_SHOW_PREFIX = re.compile(
    rf'^(?:(?:\S+\s+){{1,4}}?\d{{1,3}}\.\s+(?:{_FILE_CUE})?|'
    rf'(?:\S+\s+){{1,4}}?{_FILE_CUE}|{_BARE_CUE}|\d{{1,3}}\.\s+)'
)


def track_identity(stem, tags):
    """Prefer ID3 credits. A show's cue is a text label, never an audio cut."""
    # "01 - Artist - Title" carries a track number, "99 - Title" an artist.
    stem = re.sub(r'^\d{1,2}\s+[-–—]\s+(?=.+?\s[-–—]\s)','',stem)
    parts = re.split(r'\s+[-–—]\s+',stem,maxsplit=1)
    if len(parts)==2:
        parts[0] = _SHOW_PREFIX.sub('',parts[0],count=1).strip()
    tagged = tags.get('title','')
    title = _SHOW_SUFFIX.sub('',tagged).strip()
    cue = _SHOW_CUE if _SHOW_SUFFIX.search(tagged) else _PLAIN_CUE
    artist = cue.sub('',tags.get('artist','')).strip()
    # Some tools put the entire display string into TIT2.
    if title != tagged or _CUE.match(title):
        pair = re.split(r'\s+[-–—]\s+',cue.sub('',title),maxsplit=1)
        title = _CUE.sub('',title)
        if len(pair)==2 and (not artist or artist.casefold()==pair[0].casefold()):
            artist,title = pair
    if not artist and len(parts)==2:
        artist = parts[0]
    if artist:
        tags['artist'] = artist
    stem_title = _SHOW_SUFFIX.sub('',parts[-1]).strip()
    title = clean_title(title or stem_title)
    if not _REMIX.search(title):
        # A tag may contain only the base title while the filename credits a remix.
        original = clean_title(stem_title)
        credit = next((m[0] for m in _GROUP.finditer(original) if _REMIX.search(m[0])),None)
        if credit:
            title += ' '+credit
        elif original.casefold().startswith(title.casefold()+' ') and _REMIX.search(original):
            title = original
    tags['title'] = title
    return tags


def traits(stem, tags):
    """What the labels say about the edit a track needs. The sound decides the rest."""
    text = f"{stem} {tags.get('title','')}".replace('_',' ')
    genre = tags.get('genre','')
    edition = 'radio' if _RADIO.search(text) else 'extended' if _EXTENDED.search(text) else None
    rock = bool(_ROCK.search(genre) and not _ELECTRONIC.search(genre)
                and edition != 'extended' and not _REMIX.search(text))
    return dict(edition=edition,rock=rock)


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


def text_values(value):
    """Flatten ID3 frames, Vorbis/MP4 lists and NUL-separated APE fields."""
    if value is None:
        return []
    items = getattr(value,'text',value)
    items = items if isinstance(items,list) else [items]
    parts = (' '.join(part.split()) for item in items for part in str(item).split('\0'))
    return list(dict.fromkeys(filter(None,parts)))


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
                values = text_values(value)
                if values:
                    credits = name in ('artist','albumartist','composer','genre')
                    tags[name] = ', '.join(values) if credits else values[0]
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
            if line.startswith('['):
                break  # Chapters and streams have titles of their own.
            field,_,value = line.partition('=')
            if field.lower() in ('artist','title','album','genre','date') and value.strip():
                tags[field.lower()] = re.sub(r'\\([\\=;#])',r'\1',value.strip())
    labels = traits(path.stem,tags)
    return track_identity(path.stem,tags), picture, labels


def filename(tags):
    name = ' - '.join(filter(None, (tags.get('artist'), tags['title'])))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+',' ',name)
    name = ' '.join(name.split())[:156].rstrip(' .') or 'Track'
    if re.match(r'(?i)^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)',name):
        name = '_'+name
    return name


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
    data.update_to_v23()  # Splits TDRC into the year and date frames of v2.3.
    data.save(path, v2_version=3)


def fades(segments, report):
    """Fade outside the phrases: in up to the first line, out from the last one."""
    (a,b), = segments
    length = b-a
    lines = [s['start'] for s in report['sections']]
    if a <= report['active_start']+.001:
        fade_in = .008
    else:
        ahead = min((t-a for t in lines if t > a-.05),default=9)
        fade_in = max(.04,ahead) if ahead <= 2 else .04
    if b >= report['active_end']-.001:
        fade_out = .12
    elif abs(b-report['decay_end']) < .001:
        fade_out = 1.2
    else:
        behind = min((b-t for t in lines if t < b+.05),default=9)
        fade_out = max(.12,behind) if behind <= 2 else 2.2
    return dict(in_seconds=min(length*.15,fade_in), out_seconds=min(length*.15,fade_out))


def render(path, dest, segments, envelope, gain):
    (a,b), = segments
    length = b-a
    fade_in, fade_out = envelope['in_seconds'], envelope['out_seconds']
    filters = (f'[0:a:0]asetpts=N/SR/TB,atrim=start={a:.6f}:end={b},asetpts=PTS-STARTPTS,'
               f'volume={gain}dB,afade=t=in:d={fade_in},afade=t=out:st={length-fade_out:.6f}:d={fade_out}[out]')
    # read_source has judged the damage. inspect checks the length and decodes the result strictly.
    ffmpeg('-v','error','-threads',1,'-i',path,'-filter_complex_threads',1,
           '-filter_complex',filters,'-map','[out]','-map_metadata',-1,'-map_chapters',-1,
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
                    'silencedetect=n=-50dB:d=0.15,ebur128=peak=true:framelog=verbose','-f','null','-')
    def metric(key):
        value = re.findall(key+r':\s+(-?\d+\.?\d*|-inf)', log)
        return float(value[-1]) if value and value[-1] != '-inf' else None
    loudness = metric('I')
    if loudness is None or loudness <= -69:
        raise ValueError('Выходной сигнал слишком тихий')
    pauses = [(float(end)-float(size),float(end),float(size)) for end,size in
              re.findall(r'silence_end: ([\d.]+)\s*\|\s*silence_duration: ([\d.]+)',log)]
    return dict(seconds=round(info.info.length,3), bitrate=round(info.info.bitrate,-3), lufs=loudness,
                peak_dbtp=metric('Peak'), silence_at=[round(max(0,t),3) for t,_,size in pauses if size>=1.5],
                leading_silence=round(pauses[0][2],3) if pauses and pauses[0][0]<.02 else 0.,
                trailing_silence=round(pauses[-1][2],3) if pauses and info.info.length-pauses[-1][1]<.1 else 0.,
                title=str(info.get('TIT2','')), artist=str(info.get('TPE1','')),
                cover=bool(info.tags and info.tags.getall('APIC')),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())
