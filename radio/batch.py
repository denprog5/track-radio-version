import hashlib
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter

from . import VERSION
from .analysis import analyze
from .structure import audit_structure
from .audio import FORMATS, fades, filename, inspect, metadata, read_source, render, tag

WORKERS = min(4, max(1, (os.cpu_count() or 2)//2))


def hidden(name):
    # Names such as "...And Justice" are music. ".git" and "._Song.mp3" are not.
    return (name.startswith('.') and not name.startswith('..')) or name.startswith('$')


def discover(root):
    root = Path(root).resolve(strict=True)
    if root.is_file():
        if root.suffix.lower() not in FORMATS:
            raise ValueError(f'Неизвестный формат {root.suffix}')
        return [root]
    paths = []
    def fail(error):
        raise error
    for folder, dirs, names in os.walk(root, onerror=fail):
        dirs[:] = [d for d in dirs if d.lower() not in ('radio','system volume information') and not hidden(d)
                   and not os.path.isjunction(Path(folder)/d)]
        paths.extend(Path(folder)/n for n in names if Path(n).suffix.lower() in FORMATS
                     and not hidden(n) and not (Path(folder)/n).is_symlink())
    return sorted(paths)


def parse_segments(value):
    return [[float(x) for x in span.split(':')] for span in value.split(',')]


def validate(segments, duration):
    if len(segments)!=1:
        raise ValueError('Выберите один непрерывный отрезок')
    a,b = segments[0]
    if not (math.isfinite(a+b) and 0 <= a < b <= duration+.001 and b-a >= .5-1e-6):
        raise ValueError('Проверьте границы отрезка')
    length = b-a
    if length > 300.0001:
        raise ValueError('Результат длиннее 5 минут')
    return length


def warnings(report):
    result = []
    qc = report.get('qc', {})
    length = report['length']
    if report.get('damaged_at') is not None:
        result.append('damaged_source')
    if length > 280:
        result.append('long_edit')
    if report['duration']-length > 5 and report['beat_confidence'] < .38:
        result.append('weak_beat')
    if report['coverage'] < .65:
        result.append('missed_highlights')
    if report['audit']['strongest_omitted']:
        result.append('strongest_omitted')
    # The quiet edges of an untouched track belong to the artist.
    untouched = length > report['active_end']-report['active_start']-5.01
    if report['audit']['weak_edges'] and not untouched:
        result.append('weak_edges')
    if report['audit']['clipped_drops']:
        result.append('clipped_drop')
    if report['audit']['omitted_drops'] and not report['audit']['drops']:
        result.append('no_drop_kept')
    if not report['tags'].get('artist'):
        result.append('missing_artist')
    if qc.get('silence_at'):
        result.append('silence')
    if qc.get('leading_silence') or qc.get('trailing_silence'):
        result.append('edge_silence')
    if (qc.get('peak_dbtp') or 0) > 0:
        result.append('peak_over_0')
    if qc.get('lufs', -14) < -20:
        result.append('low_level')
    return result


def audit(sections, segments):
    included, omitted = [], []
    for section in sections:
        middle = (section['start']+section['end'])/2
        group = included if any(a <= middle <= b for a,b in segments) else omitted
        group.append(section)
    ranked = lambda rows: sorted(rows,key=lambda x:x['interest'],reverse=True)
    best = ranked(included)
    outside = ranked(omitted)
    weak = []
    if len(included) >= 5:
        for label, edge in [('start', included[:2]),('end', included[-2:])]:
            if max(s['interest'] for s in edge) < .32*best[0]['interest']:
                weak.append(label)
    return dict(highlights=best[:3], omitted=outside[:3], weak_edges=weak,
                strongest_omitted=bool(outside and (not best or
                outside[0]['interest'] > best[0]['interest']+.05)), joins_at=[])


def sidecar(dest):
    return dest.with_suffix('.radio.json')


def save_report(report):
    output = sidecar(Path(report['output']))
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    with NamedTemporaryFile('w', encoding='utf-8', dir=output.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(text, encoding='utf-8')
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)


def process(path, output=None, target=210, choice=1, segments=None,
            preview=False, force=False, prepared=None, use_edits=False,trim_only=False):
    started = perf_counter()
    path = Path(path).resolve(strict=True)
    if not 160 <= target <= 300 or not 1 <= choice <= 5:
        raise ValueError('Цель 160–300 секунд, вариант 1–5')
    folder = Path(output).resolve() if output else path.parent/'Radio'
    tags, picture, labels = metadata(path)
    base = filename(tags)
    stat = path.stat()
    if use_edits and segments is None:
        from PySide6.QtCore import QSettings
        from .editing import saved_edit
        segments = saved_edit(QSettings('TrackRadioVersion','Editor'),
                              [str(path),stat.st_size,stat.st_mtime_ns],float('inf'))
    if trim_only and (segments is not None or choice!=1 or use_edits):
        raise ValueError('В режиме удаления тишины нельзя задать другой монтаж')
    if segments is not None:
        validate(segments,float('inf'))
    options = dict(target=target, choice=choice, manual=segments,trim_only=trim_only)
    key = [VERSION, str(path), stat.st_size, stat.st_mtime_ns, options]
    if prepared and prepared['key'][:4] != key[:4]:
        raise ValueError('Оригинал изменился. Откройте его заново')
    token = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:10]
    def destinations():
        yield folder/(base+'.mp3')
        yield folder/f'{base} [{token}].mp3'
        for n in range(2, 10000):
            yield folder/f'{base} [{token}-{n}].mp3'
    if not preview and not force:
        for dest in destinations():
            if not dest.exists() and not sidecar(dest).exists():
                break
            if dest.is_file() and sidecar(dest).is_file():
                try:
                    old = json.loads(sidecar(dest).read_text('utf-8'))
                    if (old['key'] == key and old['output'] == str(dest) and
                        hashlib.sha256(dest.read_bytes()).hexdigest() == old['qc']['sha256']):
                        return dict(old, cached=True, elapsed=round(perf_counter()-started,3))
                except (ValueError, KeyError, TypeError):
                    pass
    if prepared and all(prepared['key'][-1][k]==options[k] for k in ('target','trim_only')):
        fields = ('duration','treatment','active_start','active_end','trimmed_silence','intro_end','decay_end','structure','bpm',
                  'beat_confidence','waveform','sections','alternatives','damaged_at')
        report = {k:prepared[k] for k in fields}
        gain = prepared['source_gain_db']
    else:
        samples, gain, damaged_at = read_source(path)
        report = analyze(samples, target, trim_only=trim_only, **labels)
        del samples
        report['damaged_at'] = damaged_at
    report['source_gain_db'] = gain
    if segments is None:
        if choice > len(report['alternatives']):
            raise ValueError('Нет такого варианта')
        candidate = report['alternatives'][choice-1]
        segments, coverage = candidate['segments'], candidate['coverage']
    else:
        validate(segments,report['duration'])
        segments = [[max(a,report['active_start']),min(b,report['active_end'])] for a,b in segments
                    if a < report['active_end'] and b > report['active_start']]
        if not segments:
            raise ValueError('В выбранном диапазоне только тишина')
        peaks = sorted(report['sections'], key=lambda x:x['interest'], reverse=True)
        peaks = peaks[:max(1, math.ceil(len(peaks)/4))]
        coverage = round(sum(any(a <= (s['start']+s['end'])/2 <= b for a,b in segments)
                             for s in peaks)/len(peaks),3)
    length = validate(segments, report['duration'])
    report['fades'] = fades(segments,report)
    report.update(key=key, source=str(path), tags=tags, segments=segments, coverage=coverage,
                  manual=options['manual'] is not None,trim_only=trim_only,
                  length=round(length,3), cached=False, version=VERSION,
                  audit=audit(report['sections'],segments))
    report['audit'].update(audit_structure(report['structure'],segments))
    if not preview:
        folder.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=folder, prefix='.radio-', suffix='.mp3', delete=False) as f:
            tmp = Path(f.name)
        try:
            for attempt in range(3):
                render(path, tmp, segments, report['fades'], gain)
                tag(tmp, tags, picture)
                report['qc'] = inspect(tmp, length)
                report['gain_db'] = gain
                peak = report['qc']['peak_dbtp']
                if attempt==2:
                    break
                retry = False
                if peak is not None and peak > -.5:
                    gain = round(gain - peak - 1.2, 2)
                    retry = True
                # Gain and fades may push a quiet tail below the air threshold.
                # Correct once from the source, without trimming internal pauses.
                qc = report['qc']
                if 'edge_correction' not in report and (qc['leading_silence'] or qc['trailing_silence']):
                    left = max(0.,qc['leading_silence']-.02)
                    right = max(0.,qc['trailing_silence']-.02)
                    trimmed = [pair.copy() for pair in segments]
                    trimmed[0][0] += left
                    trimmed[-1][1] -= right
                    if all(b-a>=.5 for a,b in trimmed):
                        segments = trimmed
                        length = validate(segments,report['duration'])
                        report.update(segments=segments,length=round(length,3),
                                      edge_correction=dict(start=left,end=right),
                                      audit=audit(report['sections'],segments))
                        report['audit'].update(audit_structure(report['structure'],segments))
                        if left:
                            report['fades']['in_seconds'] = .008
                        if right:
                            report['fades']['out_seconds'] = .04
                        retry = True
                if not retry:
                    break
            if path.stat().st_mtime_ns != stat.st_mtime_ns:
                raise ValueError('Источник изменился во время обработки')
            for dest in destinations():
                if sidecar(dest).exists() or dest.exists():
                    continue
                try:
                    if os.name == 'nt':
                        tmp.rename(dest)
                    else:
                        os.link(tmp, dest)
                    break
                except FileExistsError:
                    continue
            else:
                raise ValueError('Не удалось подобрать свободное имя')
            report['output'] = str(dest)
        finally:
            tmp.unlink(missing_ok=True)
    report['warnings'] = warnings(report)
    report['status'] = 'review' if report['warnings'] else 'ok'
    report['elapsed'] = round(perf_counter()-started, 3)
    if not preview:
        save_report(report)
    return report


def run(paths, jobs=WORKERS, stop=None, root=None, per_file=None, wanted=None, **options):
    def one(path):
        if stop and stop.is_set() or wanted and not wanted(path):
            return None
        try:
            opts = options.copy()
            if per_file:
                opts.update(per_file.get(path,{}))
            if opts.get('output') and root and Path(root).is_dir():
                opts['output'] = Path(opts['output']) / path.parent.relative_to(Path(root).resolve())
            return process(path, **opts)
        except Exception as exc:
            return dict(source=str(path), status='error', error=str(exc))
    pool = ThreadPoolExecutor(max_workers=jobs)
    try:
        futures = [pool.submit(one, p) for p in paths]
        for future in as_completed(futures):
            result = future.result()
            if result is not None:
                yield result
    finally:
        # Ctrl+C finishes the tracks in progress, not the whole queue.
        pool.shutdown(cancel_futures=True)
