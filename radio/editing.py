"""Non-destructive edits. All positions, including the playhead, use source seconds."""
import hashlib
import json

from .batch import validate
from .analysis import LEAD, TAIL, in_breakdown


def points(report,side):
    """Phrase lines with room for the fade outside the phrase, and the track's own edges."""
    first,last = report['active_start'],report['active_end']
    lines = [s['start'] for s in report['sections'][1:]]
    if side==0:
        return sorted({0.,first,*(max(first,t-LEAD) for t in lines
                                  if not in_breakdown(t,report['structure']))})
    return sorted({report['duration'],report['decay_end'],last,*(min(last,t+TAIL) for t in lines)})


def moved(spans, edge, seconds, duration, markers=()):
    (a,b), = spans
    _,side = edge
    if side == 0:
        lower = max(b-300,0.)
        upper = b-.5
    else:
        lower = a+.5
        upper = min(a+300,duration)
    valid = [t for t in markers if lower <= t <= upper]
    if markers and not valid:
        return spans
    value = min(valid,key=lambda t:abs(t-seconds)) if valid else min(upper,max(lower,seconds))
    result = [[a,b]]
    result[0][side] = round(value,5)
    validate(result,duration)
    return result


def output_to_source(segments, seconds):
    (a,b), = segments
    return min(a+seconds,b)


def source_to_output(segments, seconds):
    """Return None for a click in a section omitted from the radio edit."""
    (a,b), = segments
    return seconds-a if a<=seconds<b else None


def draft_key(path,group='cuts'):
    return group+'/'+hashlib.sha256(str(path).casefold().encode()).hexdigest()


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
        if segments is not None:
            validate(segments,float('inf'))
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
