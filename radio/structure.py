"""Beat-local evidence and structural hypotheses for electronic music in 4/4."""
import numpy as np


def runs(mask):
    changes = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return changes.reshape(-1, 2)


def novelty(features, span):
    """Local checkerboard contrast with a linear kernel, without a full similarity matrix."""
    sums = np.vstack([np.zeros(features.shape[1]), np.cumsum(features, axis=0, dtype='d')])
    idx = np.arange(len(features))
    left = np.maximum(0, idx-span)
    right = np.minimum(len(features), idx+span)
    before = (sums[idx]-sums[left])/np.maximum(idx-left,1)[:,None]
    after = (sums[right]-sums[idx])/(right-idx)[:,None]
    strength = np.linalg.norm(after-before, axis=1)
    strength[(idx < span//2) | (idx > len(features)-span//2)] = 0
    return strength


def relative_db(values):
    db = 20*np.log10(np.maximum(values,1e-6))
    return db - np.percentile(db,75)


def evidence(bands, edges):
    starts = edges[:-1]
    lengths = np.diff(edges)
    def mean(x):
        return np.add.reduceat(x[:edges[-1]], starts, axis=0)/lengths[:,None]
    levels = np.sqrt(mean(bands**2))
    bass = relative_db(np.linalg.norm(levels[:,:3],axis=1))
    melody = relative_db(np.linalg.norm(levels[:,4:10],axis=1))
    treble = relative_db(np.linalg.norm(levels[:,9:],axis=1))
    flux = np.maximum(np.diff(bands[:,4:],axis=0,prepend=bands[:1,4:]),0)
    activity = relative_db(mean(flux.sum(axis=1,keepdims=True))[:,0])
    shape = np.sqrt(levels/np.maximum(levels.sum(1,keepdims=True),1e-6))
    features = np.column_stack((shape*2.5, np.clip(bass,-18,6)/12,
                                np.clip(melody,-18,6)/12,np.clip(activity,-18,6)/16))
    change = .55*novelty(features,4)+.45*novelty(features,16)
    return bass,melody,treble,activity,change


def rise_length(a, b, treble, activity):
    """Require a sustained rise in brightness or attacks before a bass return."""
    for width in (32,16,8):
        if b-a < width:
            continue
        x = .5*(treble[b-width:b]+activity[b-width:b])
        first,second,third,last = np.median(x.reshape(4,-1),axis=1)
        if (max(last,third)-first >= 4 and second >= first+1
                and third >= second+.5 and last >= first+1):
            return width
    return 0


def kick_pattern(bands, edges, bass):
    """Compare the low-frequency envelope of each beat with the track's own pulse."""
    strong = bass > -3
    if strong.sum() < 24:
        return None
    # Sample relative to each beat, so small tempo/rounding differences do
    # not shift the envelope. Centre in dB to compare shape, not gain.
    frames = edges[:-1,None]+(np.diff(edges)[:,None]*np.arange(24)//24)
    envelope = np.log1p(np.linalg.norm(bands[frames,:3],axis=2))
    envelope -= envelope.mean(axis=1,keepdims=True)
    pulse = np.median(envelope[strong],axis=0)
    if np.ptp(pulse) < .35:
        return None
    norm = np.linalg.norm(envelope,axis=1)*np.linalg.norm(pulse)
    similarity = (envelope @ pulse)/np.maximum(norm,1e-8)
    matches = (bass > -7) & (similarity > .65) & (np.ptp(envelope,axis=1) > .35)
    # Do not extrapolate a rare kick from just one drop to the whole track.
    return matches if matches[strong].mean() >= .65 and matches.mean() >= .3 else None


def merge_lulls(low, smooth, kicks=None):
    """Keep one quiet passage until the low end really returns."""
    for a,b in runs(~low):
        if not a or b == len(low) or b-a > 96:
            continue
        gap = smooth[a:b]
        if kicks is not None and b-a >= 4:
            # Keep even a short return of the regular kick. A long pad can
            # cross the bass threshold many times without restoring that pulse.
            if np.max(np.convolve(kicks[a:b],np.ones(6),mode='valid')) >= min(4,b-a-1):
                continue
            context = low[max(0,a-32):a].sum()+low[b:b+32].sum()
            sustained = np.any(np.diff(runs(gap > -4),axis=1) >= 8)
            if context >= 24 and not sustained and (b-a <= 8 or np.median(gap)<-4):
                low[a:b] = True
                continue
        if b-a <= 3 or (b-a <= 24 and np.median(gap) < -6
                        and np.count_nonzero(gap > -4) < 3):
            low[a:b] = True
    # Use a second threshold at the edges of a long breakdown. A quiet
    # sustained pad can sit just above the detection threshold for several beats.
    for a,b in runs(low):
        if b-a < 24:
            continue
        for i in range(a-1,max(-1,a-13),-1):
            if smooth[i] >= -7:
                break
            low[i] = True
        for i in range(b,min(len(low),b+12)):
            if smooth[i] >= -7:
                break
            low[i] = True


def classify(bands, fps, bpm, phase, confidence, start, end, intro, tail):
    """Return a contiguous timeline. A flat or uncertain signal has no invented drops."""
    def region(kind, a, b, certainty, **fields):
        return dict(kind=kind, start=round(float(a),4), end=round(float(b),4),
                    confidence=round(float(certainty),2), **fields)

    beat = 60/bpm
    if confidence < .38 or end-start < 20*beat:
        return [region('main',start,end,0)]
    positions = np.arange(phase,end,beat)
    times = np.r_[start,positions[(positions > start+.5*beat) & (positions < end-.5*beat)],end]
    edges = np.clip(np.rint(times*fps).astype(int)-3,0,len(bands))
    bass,mid,high,activity,change = evidence(bands,edges)
    n = len(bass)
    kinds = np.full(n,'main',dtype=object)
    certainty = np.full(n,.4)
    # Ignore brief isolated kicks in a breakdown, but keep real short breaks.
    smooth = np.median(np.lib.stride_tricks.sliding_window_view(
        np.pad(bass,2,mode='edge'),5),axis=1)
    low = smooth < -10
    kicks = kick_pattern(bands,edges,bass)
    for a,b in runs(~low):
        if 0 < a and b < n and b-a <= 4 and (kicks is None or kicks[a:b].sum()<4):
            low[a:b] = True
    for a,b in runs(low):
        if b-a < 4 or (b-a < 8 and np.median(bass[a:b]) > -14):
            low[a:b] = False

    # A quiet build can end in only one bar of silence. Recover its release
    # if the surrounding bars also contrast, not for a fill between two kicks.
    for i in np.flatnonzero((bass[1:] >= -4) & (bass[:-1] < -7))+1:
        if i < 16 or i+12 > n or low[i]:
            continue
        post = np.median(bass[i:i+12])
        if (post-np.median(bass[i-16:i]) >= 6 and post > -2
                and change[i] > .6 and post-np.median(bass[i-4:i]) >= 9):
            low[i-4:i] = True
    merge_lulls(low,smooth,kicks)

    for a,b in runs(low):
        if b == n:
            kinds[a:b] = 'outro'
        elif a == 0:
            kinds[a:b] = 'intro'
        else:
            if b-a < 8:
                kinds[a:b] = 'break'
            elif b-a < 24 and (b-a < 16 or np.median(bass[a:b]) > -16):
                kinds[a:b] = 'transition'
            else:
                kinds[a:b] = 'breakdown'
        certainty[a:b] = np.clip(-np.median(bass[a:b])/20,.45,.95)
        if b+12 > n:
            continue
        pre = np.median(bass[max(a,b-8):b])
        post = np.median(bass[b:b+12])
        if b-a < 8 and (b < 16 or post-np.median(bass[b-16:b]) < 6):
            continue
        contrast = post-pre
        if (post < -4 or contrast < 8 or change[b] < .45
                or low[b:b+12].sum()>1 or np.median(mid[b:b+8]) < -7):
            continue
        width = rise_length(a,b,high,activity)
        if width:
            kinds[b-width:b] = 'buildup'
            certainty[b-width:b] = .7
        # A drop is a sustained phrase, not just the first transient. End at
        # a new low section or a strong later timbre change within 16 bars.
        stop = min(n,b+64)
        for k in range(b+8,stop):
            if low[k] or (k-b>=16 and change[k]>.85 and
                          change[k]>=max(change[k-2:k+3])):
                stop = k
                break
        kinds[b:stop] = 'drop'
        certainty[b:stop] = min(.98, .5+contrast/60+min(change[b],2)*.08)

    # Recognise sparse four-on-the-floor edges even when the kick stays loud.
    sparse = (mid < -6) & (bass > -7) & (kinds == 'main')
    for a,b in runs(~sparse):
        if a and b<n and b-a <= 2 and np.all(kinds[a:b]=='main'):
            sparse[a:b] = True
    for a,b in runs(sparse):
        if b-a >= 12 and (a <= 2 or b >= n-3 or np.all(kinds[b:]=='outro')):
            roles = slice(a,b)
            kinds[roles] = 'drum_intro' if a<=2 else 'drum_outro'
            certainty[roles] = .65
            if b>=n-3:
                kinds[b:] = 'outro'
    if intro > start:
        cut = int(np.argmin(np.abs(times-intro)))
        kinds[:cut],certainty[:cut] = 'drum_intro',.9
        times[cut] = intro
    if tail < end:
        cut = int(np.argmin(np.abs(times-tail)))
        kinds[cut:],certainty[cut:] = 'outro',.95
        times[cut] = tail
    boundaries = np.r_[0,np.flatnonzero(kinds[1:]!=kinds[:-1])+1,n]
    return [region(kinds[a],times[a],times[b],certainty[a:b].mean(),
                   bass_db=round(float(np.median(bass[a:b])),1),
                   novelty=round(float(change[a]),3))
            for a,b in zip(boundaries,boundaries[1:])]


def priorities(times, structure, beat):
    """Prefix values at candidate cuts, so ranking stays linear in candidate count."""
    starts = np.zeros(len(times))
    stops = np.zeros(len(times))
    reward = np.zeros(len(times))
    first_drop = True
    for row in structure:
        a,b = row['start'],row['end']
        kind = row['kind']
        if kind in ('breakdown','transition') and b < times[-1]-beat:
            # A lull opens an edit weakly and must not be left without its return.
            starts[(times > a-8*beat) & (times < a+beat)] += .08
            stops[(times > a+beat) & (times <= b+beat)] += .14
        if kind in ('drum_intro','drum_outro'):
            reward -= np.clip(times-a,0,b-a) * (.009*row['confidence'])
        if kind in ('intro','outro') and b-a > 24*beat:
            reward -= np.clip(times-a,0,b-a) * .002
        if kind == 'buildup':
            # Never prefer the end of a build without its resolution.
            stops[(times > a+beat) & (times <= b+beat)] += .14
        if kind != 'drop':
            continue
        # Value the approach and the first four bars more than a continuation.
        before = max(times[0],a-8*beat)
        after = min(b,a+16*beat)
        # The first full statement of the theme gives context to its reprise.
        weight = .15 if first_drop else .11
        first_drop = False
        reward += weight*row['confidence']*np.clip((times-before)/(after-before),0,1)
        starts[(times > a+.5*beat) & (times < b-beat)] += .105
        stops[(times > a-beat) & (times < after-beat)] += .125
        stops[(times >= after-beat) & (times < b-beat)] += .075
    return reward,starts,stops


def audit_structure(structure, segments):
    """Map original drop onsets onto the output timeline and flag clipped entries."""
    kept,omitted,cut = [],[],[]
    for row in structure:
        if row['kind'] != 'drop':
            continue
        first,last = row['start'],row['end']
        offset = 0.
        for a,b in segments:
            # The fade-out after the last phrase may touch the attack of the next drop.
            if a-.25 <= first < b-1.5:
                kept.append(dict(source=first,output=round(offset+max(0,first-a),3)))
                if b-first < min(4,last-first)-.1:
                    cut.append(first)
                break
            if first+.25 < a < last-.5:
                cut.append(first)
            offset += b-a
        else:
            omitted.append(first)
    return dict(drops=kept,omitted_drops=omitted,clipped_drops=cut)
