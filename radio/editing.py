"""Non-destructive edits. All positions, including the playhead, use source seconds."""
import hashlib
import json

from .batch import validate


def points(report):
    markers = {0.,report['duration']}
    for row in report['structure'] + report['sections']:
        markers.update((row['start'],row['end']))
    return sorted(markers)


def moved(spans, edge, seconds, duration, markers=()):
    result = [list(pair) for pair in spans]
    i,side = edge
    a,b = result[i]
    allowance = 300-sum(y-x for k,(x,y) in enumerate(result) if k!=i)
    if side == 0:
        lower = max(b-allowance,result[i-1][1]+.051 if i else 0.)
        upper = b-.5
    else:
        lower = a+.5
        upper = min(a+allowance,result[i+1][0]-.051 if i+1<len(result) else duration)
    valid = [t for t in markers if lower <= t <= upper]
    if markers and not valid:
        return result
    value = min(valid,key=lambda t:abs(t-seconds)) if valid else min(upper,max(lower,seconds))
    result[i][side] = round(value,5)
    validate(result,duration)
    return result


def output_to_source(segments, seconds):
    for a,b in segments:
        if seconds < b-a:
            return a+seconds
        seconds -= b-a
    return segments[-1][1]


def source_to_output(segments, seconds):
    """Return None for a click in a section omitted from the radio edit."""
    offset = 0.
    for a,b in segments:
        if a <= seconds < b:
            return offset+seconds-a
        offset += b-a
    return None


def draft_key(path):
    return 'cuts/'+hashlib.sha256(str(path).casefold().encode()).hexdigest()


def saved_edit(settings,source,duration):
    try:
        data = json.loads(settings.value(draft_key(source[0]),'{}'))
        if data['stamp']==source[1:]:
            validate(data['segments'],duration)
            return data['segments']
    except (ValueError,TypeError,KeyError,OverflowError):
        pass
    return None


class Draft:
    def __init__(self,report,settings):
        self.settings = settings
        self.source = report['key'][1:4]
        self.name = draft_key(self.source[0])
        self.manual = saved_edit(settings,self.source,report['duration'])
        self.undo = []

    def spans(self,report):
        if report.get('trim_only') or ('output' in report and self.manual==report['key'][-1]['manual']):
            return report['segments']
        return self.manual or report['alternatives'][0]['segments']

    def set(self,segments,remember=True):
        if self.manual==segments:
            return
        if remember:
            self.undo = self.undo[-29:]+[self.manual]
        self.manual = segments
        if segments is None:
            self.settings.remove(self.name)
        else:
            self.settings.setValue(self.name,json.dumps(dict(stamp=self.source[1:],segments=segments)))
        self.settings.sync()

    def revert(self):
        if self.undo:
            self.set(self.undo.pop(),False)
