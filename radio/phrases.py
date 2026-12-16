"""Phrase lines on the beat grid, and the DJ intro and outro between them.

The rules follow Zehren et al., "Automatic Detection of Cue Points for DJ Mixing"
(2020): a cut belongs on the first beat of a period, where the sound changes, next
to a section that can stand on its own. A dynamic programme replaces their single
phase for the whole track, because arrangements often insert an extra bar or two.
"""
import numpy as np

from .structure import evidence, relative_db

# Cost of a phrase by its length in beats. Eight bars are the norm in dance music.
# Any other length needs a clear change in the sound to pay for it.
LENGTHS = {4:1.1, 8:.7, 12:1., 16:.35, 20:1., 24:.6, 28:1., 32:0., 36:1., 40:.6, 48:.3, 64:0.}
IRREGULAR = 2.5


def beat_edges(bands, fps, bpm, phase, start, end):
    """Beat times including both ends, and the matching spectrum frames."""
    beat = 60/bpm
    positions = np.arange(phase,end,beat)
    times = np.r_[start,positions[(positions > start+.5*beat) & (positions < end-.5*beat)],end]
    return times, np.clip(np.rint(times*fps).astype(int)-3,0,len(bands))


def change_strength(bass, upper, change):
    """How clearly a new section starts on each beat, around 1 for the main ones."""
    n = len(bass)
    strength = change.copy()
    for i in range(4,n-8):
        before = np.median(bass[i-4:i])
        if before-np.median(bass[i:i+3]) > 5 and np.median(bass[i+4:i+8]) > before-4:
            strength[i] *= .2  # A one-bar fill ends the old phrase. The new one follows it.
        jump = bass[i:i+4].mean()-bass[i-2:i].mean()
        if jump > 5:
            strength[i] += min(jump,15)/20
        fall = np.median(bass[max(0,i-8):i])-np.median(bass[i:i+8])
        if fall > 8:
            strength[i] += min(fall,20)/40
        lift = upper[i:i+4].mean()-upper[i-4:i].mean()
        if lift > 3:
            strength[i] += min(lift,10)/20
    padded = np.pad(strength,2)
    local = strength >= np.lib.stride_tricks.sliding_window_view(padded,5).max(axis=1)-1e-9
    strength = np.clip(strength/max(float(np.percentile(strength[local],95)),.3),0,1.5)
    strength[~local] *= .3
    return strength


def phrase_lines(strength):
    """Choose the chain of phrases that meets the strongest changes at the lowest cost."""
    n = len(strength)
    longest = max(LENGTHS)
    cost = np.full(longest+1,9.)
    cost[1:37] = IRREGULAR
    for length,value in LENGTHS.items():
        cost[length] = value
    best = np.empty(n)
    previous = np.full(n,-1)
    for i in range(n):
        best[i] = strength[i] if i <= 32 else -np.inf
        spans = np.arange(1,min(i,longest+1))  # Beat 0 may be a partial one.
        if len(spans):
            values = best[i-spans]-cost[spans]+strength[i]
            k = int(values.argmax())
            if values[k] > best[i]:
                best[i],previous[i] = values[k],i-spans[k]
    first = max(0,n-40)
    i = first+int(best[first:].argmax())
    lines = []
    while i > 0:
        lines.append(i)
        i = previous[i]
    return np.array(lines[::-1],dtype=int)


def align(flux, fps, beat, t):
    """Correct the remaining drift of a constant tempo from the attacks around a line."""
    beats = t+beat*np.arange(-4,13)
    frames = np.rint(beats*fps).astype(int)-3
    frames = frames[(frames >= 5) & (frames < len(flux)-5)]
    if len(frames) < 8:
        return t
    score = np.array([flux[frames+shift].sum() for shift in range(-4,5)])
    shift = int(score.argmax())-4
    return t+shift/fps if score.max() > 1.15*score[4] else t


def salience(bands, edges):
    """Level of notes that ring between the attacks. Bare drums leave gaps there."""
    frames = edges[:-1,None]+(np.diff(edges)[:,None]*np.arange(24)//24)
    ringing = np.percentile(bands[np.minimum(frames,len(bands)-1)][:,:,3:10],25,axis=1)
    return relative_db(np.linalg.norm(ringing,axis=1))


def dj_edges(bass, mid, activity, ringing, lines):
    """Beat where a bare drum intro ends, and beat where a bare drum outro starts."""
    n = len(bass)
    edges = np.r_[0,lines,n]
    edges = edges[np.r_[True,np.diff(edges) > 0]]
    spans = [(a,b) for a,b in zip(edges,edges[1:])]

    def bare(a, b, closing):
        tone,ring = np.median(mid[a:b]),np.median(ringing[a:b])
        if b-a < 8 or (b-a < 24 and tone < -15):
            return None  # A short rest or the last decay follows its neighbour.
        steady = np.median(activity[a:b]) > -9 and np.std(activity[a:b]) < 2
        # A pad, a voice or a fading chord is music even when it is quiet. Only an
        # outro may lose its kick, with a regular pattern and still less tone.
        # At the start such hats decide nothing until the bare kick that follows.
        kick = np.median(bass[a:b]) > -7
        limit = -7.4 if kick else -10 if steady else -np.inf
        found = bool(ring < -4.5 and ring+tone < limit)
        return None if found and not kick and not closing else found

    def edge(order, closing):
        found = None
        beats = 0
        for a,b in order:
            state = bare(a,b,closing)
            if state is False:
                break
            if state:
                found = a,b
                beats += b-a
        return found if beats >= 28 else None

    head,foot = edge(spans,False),edge(spans[::-1],True)
    intro = head[1] if head else 0
    outro = foot[0] if foot else n
    # A uniform minimal track would otherwise be all intro.
    return (0,n) if outro-intro < n/3 else (int(intro),int(outro))


def complete(lines, strength):
    """Lines followed by a complete phrase, and lines that a complete phrase precedes.

    Two bars inserted between phrases belong to either side if the sound changes there.
    A lone bar or an odd number of beats is a pickup or a fill in the middle of something."""
    gaps = np.diff(lines)
    whole = (gaps >= 16) & (gaps%8 == 0)
    after,before = np.r_[whole,True],np.r_[True,whole]
    clear = strength >= .6
    return (after | np.r_[gaps==8,False] & before & clear,
            before | np.r_[False,gaps==8] & after & clear)


def analyse(bands, fps, bpm, phase, start, end):
    """Return line times, their strengths, the lines that may open or close an edit,
    and the times where the DJ intro ends and the DJ outro starts."""
    times,edges = beat_edges(bands,fps,bpm,phase,start,end)
    bass,mid,treble,activity,change = evidence(bands,edges)
    strength = change_strength(bass,(mid+treble)/2,change)
    lines = phrase_lines(strength)
    lines = lines[(lines > 4) & (lines < len(bass)-4)]
    intro,outro = dj_edges(bass,mid,activity,salience(bands,edges),lines)
    flux = np.maximum(np.diff(np.log1p(bands),axis=0,prepend=bands[:1]),0).sum(axis=1)
    moments = np.array([align(flux,fps,60/bpm,times[i]) for i in lines])
    near = np.array([strength[max(0,i-1):i+2].max() for i in lines])
    opens,closes = complete(lines,near)
    return dict(times=moments,strength=np.minimum(near,1),opens=opens,closes=closes,
                intro=moments[lines==intro][0] if intro in lines else start,
                outro=moments[lines==outro][0] if outro in lines else end)


def snap(structure, phrases, beat):
    """Move section borders to phrase lines and label the bare drum edges.

    A section is heard to end on the next line even if its last bar is a fill,
    so a border may move further forwards than backwards."""
    lines = phrases['times']
    rows = [dict(row) for row in structure]
    for left,right in zip(rows,rows[1:]):
        # The previous border may have moved past this one.
        left['end'] = right['start'] = max(left['start'],right['start'])
        if right['kind']=='break' or not len(lines):
            continue
        gap = lines-right['start']
        ahead = 1.5 if left['kind'] in ('break','buildup') or right['kind'] in ('drop','buildup') else 5.5
        near = lines[(gap > -2.5*beat) & (gap < ahead*beat)]
        if len(near):
            line = round(float(near[np.argmin(np.abs(near-right['start']))]),4)
            left['end'] = right['start'] = max(left['start'],line)
    first,last = rows[0]['start'],rows[-1]['end']
    outro = phrases['outro']
    for row in rows:
        # A drop resolves the build before it, even when only drums and bass play.
        if row['kind']=='drop' and row['start'] < outro+beat < row['end']:
            outro = row['end']
    for kind,a,b in (('drum_intro',first,phrases['intro']),('drum_outro',outro,last)):
        if b-a < 8*beat:
            continue
        a,b = round(float(a),4),round(float(b),4)
        kept = []
        for row in rows:
            for lo,hi in ((row['start'],min(row['end'],a)),(max(row['start'],b),row['end'])):
                if hi-lo > 0:
                    kept.append(dict(row,start=lo,end=hi))
        source = max(rows,key=lambda r:min(r['end'],b)-max(r['start'],a))
        kept.append(dict(source,kind=kind,start=a,end=b,confidence=.8))
        rows = sorted(kept,key=lambda r:r['start'])
    # Borders that met on one line leave nothing between them.
    result = []
    for row in rows:
        if row['end']-row['start'] < .5*beat:
            if result:
                result[-1]['end'] = row['end']
        elif result and result[-1]['kind']==row['kind'] and row['kind']!='drop':
            result[-1]['end'] = row['end']
        else:
            result.append(row)
    result[0]['start'] = first
    return result
