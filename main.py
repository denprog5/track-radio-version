import argparse
import json
from pathlib import Path
import sys

from radio import VERSION


def cli():
    from radio.audio import inspect
    from radio.batch import discover, parse_segments, run, WORKERS
    parser = argparse.ArgumentParser(prog="radio", description="Track Radio Version")
    parser.add_argument('--version', action='version', version=VERSION)
    parser.add_argument('action', choices=['process','analyze','verify','update'])
    parser.add_argument('path', type=Path, nargs='?')
    parser.add_argument('-o','--output', type=Path)
    parser.add_argument('--jobs', type=int, default=WORKERS)
    parser.add_argument('--target', type=int, default=210)
    parser.add_argument('--choice', type=int, default=1)
    parser.add_argument('--segments', type=parse_segments, help='Один отрезок в секундах, например 30:240')
    parser.add_argument('--use-edits',action='store_true',help='Применить сохранённые в окне границы')
    parser.add_argument('--no-join', action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--trim-only', action='store_true',help='Только убрать тишину с краёв')
    parser.add_argument('--force', action='store_true', help='Сохранить новую копию')
    parser.add_argument('--brief', action='store_true')
    parser.add_argument('--report', type=Path)
    a = parser.parse_args()
    if a.segments is not None and (len(a.segments)!=1 or len(a.segments[0])!=2):
        parser.error('Укажите один непрерывный отрезок, например --segments 30:240')
    if a.trim_only and (a.segments is not None or a.choice!=1 or a.use_edits or a.action not in ('process','analyze')):
        parser.error('--trim-only применяется отдельно от вариантов и ручных границ')
    if a.use_edits and (a.segments is not None or a.choice!=1 or a.action not in ('process','analyze')):
        parser.error('--use-edits доступен для process и analyze без --segments и --choice')
    if a.action == 'update':
        from radio.update import check, install
        release = check()
        print(json.dumps(release))
        if release:
            install(release)
        return 0
    if not a.path or not 1 <= a.jobs <= 16:
        parser.error('Укажите путь и от 1 до 16 потоков')
    if not a.path.exists():
        parser.error(f'Путь не найден: {a.path}')
    if not 160 <= a.target <= 300 or not 1 <= a.choice <= 5:
        parser.error('Допустимы --target от 160 до 300 секунд и --choice от 1 до 5')
    if a.report and (a.report.suffix.lower() != '.json' or a.report.name.endswith('.radio.json')
                     or a.report.exists() or not a.report.resolve().parent.is_dir()):
        parser.error('Для отчёта нужен новый файл .json в существующей папке')
    if a.action == 'verify':
        paths = sorted(a.path.rglob('*.radio.json')) if a.path.is_dir() else [a.path]
        results = (verify(p, inspect) for p in paths)
    else:
        paths = discover(a.path)
        if a.segments is not None and not a.path.is_file():
            parser.error('--segments доступен для одного файла')
        if a.output and a.path.is_dir() and a.output.resolve().is_relative_to(a.path.resolve()):
            parser.error('Для --output выберите каталог за пределами исходной папки')
        results = run(paths, jobs=a.jobs, root=a.path, output=a.output, target=a.target, choice=a.choice,
                      segments=a.segments, preview=a.action=='analyze',force=a.force,
                      use_edits=a.use_edits,trim_only=a.trim_only)
    if not paths:
        parser.error('Ничего не найдено')
    code = 0
    reports = []
    for result in results:
        reports.append(result)
        if result['status']=='error':
            code = 1
        if a.brief:
            result = {k:v for k,v in result.items() if k not in ('key','waveform','sections','alternatives','tags')}
        print(json.dumps(result,ensure_ascii=False),flush=True)
    if a.report:
        with a.report.open('x',encoding='utf-8') as f:
            json.dump(reports,f,ensure_ascii=False,indent=2)
    return code


def verify(path, inspect):
    try:
        saved = None
        if path.name.endswith('.radio.json'):
            saved = json.loads(path.read_text('utf-8'))
            path = path.with_name(path.name[:-11]+'.mp3')
        qc = inspect(path, saved['length'] if saved else None)
        if saved and saved['qc']['sha256'] != qc['sha256']:
            raise ValueError('Контрольная сумма изменилась')
        return dict(output=str(path),qc=qc,status=saved['status'] if saved else 'ok',
                    warnings=saved['warnings'] if saved else [])
    except Exception as exc:
        return dict(output=str(path),status='error',error=str(exc))


if __name__ == '__main__':
    if sys.argv[1:2]==['--apply-release']:
        from radio.update import finish
        finish(sys.argv[2:] == ['restart'])
    elif len(sys.argv)==1 or sys.argv[1]=='gui':
        from radio.gui import launch
        launch()
    elif sys.stdout is None and all(Path(p).exists() for p in sys.argv[1:]):
        # Files dropped onto the desktop program or opened with it.
        from radio.gui import launch
        launch(sys.argv[1:])
    else:
        for stream in (sys.stdout,sys.stderr):
            if stream:
                stream.reconfigure(encoding='utf-8')
        try:
            sys.exit(cli())
        except Exception as e:
            print(json.dumps(dict(status='error', error=str(e)),ensure_ascii=False))
            sys.exit(1)
