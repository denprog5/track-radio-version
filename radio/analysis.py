"""Score sections on an approximate musical grid. All times are source seconds."""
import math
import numpy as np
from .phrases import analyse, snap
from .structure import classify, priorities

RATE = 8000
FPS = 100
HOP = RATE // FPS
LEAD = .04  # A cut opens just before the beat, so the fade-in spares its attack.


def scale(x):
    low, high = np.percentile(x, [10, 90])
    return np.clip((x - low) / max(float(high - low), .001), 0, 1)


def spectrum(samples):
    frames = np.lib.stride_tricks.sliding_window_view(samples, 512)[::HOP]
    win = np.hanning(512).astype('f')
    edges = [1, 4, 7, 11, 16, 23, 33, 47, 67, 96, 136, 192]
    bands = np.empty((len(frames), len(edges)), dtype='f')
    for pos in range(0, len(frames), 2048):
        batch = frames[pos:pos + 2048] * win
        power = np.abs(np.fft.rfft(batch)) ** 2
        bands[pos:pos + len(batch)] = np.sqrt(np.add.reduceat(power, edges, axis=1))
    return bands


def rhythm(bands):
    # Sub-frame refinement over many beats limits drift across a six-minute mix.
    change = np.maximum(np.diff(np.log1p(bands), axis=0, prepend=bands[:1]), 0)
    flux = change.sum(1) + change[:, :2].sum(1) * 2
    x = flux - flux.mean()
    n = 1 << (len(x) * 2 - 1).bit_length()
    corr = np.fft.irfft(np.abs(np.fft.rfft(x, n)) ** 2)[:700]
    corr /= max(float(corr[0]), 1e-8)
    lags = np.arange(33, 81)
    score = sum(corr[lags * m] / m for m in (1, 2, 3))
    lag = int(lags[np.argmax(score)])
    period = float(lag)
    for mult in (4, 8, 24, 64, 128, 256):
        center = round(period * mult)
        if center > len(x) // 2:
            break
        if center + 10 >= len(corr):
            corr = np.fft.irfft(np.abs(np.fft.rfft(x, n)) ** 2)
        period = (center - 9 + np.argmax(corr[center-9:center+10])) / mult
    bpm = round(6000 / period, 2)
    if abs(bpm - round(bpm)) < .035:
        bpm = round(bpm)
        period = 6000 / bpm
    # Resolve half-time estimates only with strong independent bass pulses.
    if bpm <= 90:
        low = np.linalg.norm(bands[:,:3],axis=1)
        low -= low.mean()
        half, whole = round(period/2), round(period)
        half_score = low[:-half] @ low[half:]
        if half_score > .5*(low @ low) and half_score > .9*(low[:-whole] @ low[whole:]):
            bpm *= 2
            period /= 2
    phase = np.rint(np.arange(len(x)) % period).astype(int) % round(period)
    histogram = np.bincount(phase, weights=flux, minlength=round(period))
    offset = int(np.argmax(histogram + np.roll(histogram, 1) + np.roll(histogram, -1)))
    # Onset is measured near the middle of a 64 ms window.
    confidence = float(np.clip((score.max() - .05) * 1.15, 0, 1))
    return float(bpm), (offset + 3) / FPS, confidence


def even_grid(start, end, step=10.):
    """Plain steps for music without a reliable beat."""
    points = np.arange(start, end, step)
    return np.r_[start, points[(points > start + .35*step) & (points < end - .35*step)], end]


def describe(bands, times):
    idx = np.clip(np.rint(times * FPS).astype(int), 0, len(bands))
    chunks = [bands[a:b] for a, b in zip(idx, idx[1:])]
    means = np.array([c.mean(0) for c in chunks])
    energy = np.linalg.norm(means, axis=1)
    # A kick-only intro can be louder than a hook. Reward midrange, movement and
    # spectral breadth independently of overall level.
    tone = np.linalg.norm(means[:, 3:10], axis=1)
    shape = np.sqrt(means / np.maximum(means.sum(1, keepdims=True), 1e-6))
    motion = np.array([np.linalg.norm(c[:, 3:10].std(0)) for c in chunks])
    quality = (.24*scale(energy) + .36*scale(tone) + .16*scale(shape.sum(1))
               + .16*scale(motion) + .08*scale(means[:, :3].sum(1)))
    return quality


def core_mask(q):
    core = q >= max(.45, np.percentile(q,75))
    return core if core.any() else np.ones(len(q),dtype=bool)


def in_breakdown(position, structure):
    t = round(float(position),4)
    return any(s['kind'] in ('breakdown','transition','buildup') and s['start'] < t < s['end']
               for s in structure)


def section_strength(times, strength, structure, beat):
    """A border between two long sections is a good cut even when it is gradual."""
    strength = strength.copy()
    for left,right in zip(structure,structure[1:]):
        if min(left['end']-left['start'],right['end']-right['start']) > 15*beat:
            strength[np.abs(times-right['start']) < .5*beat] = 1.
    return strength


def plan(times, q, target, structure, beat, strength=None):
    count = len(q)
    total = times[-1] - times[0]
    if total <= min(240, target + 30):
        return [dict(segments=[[float(times[0]), float(times[-1])]], score=1., coverage=1.)]
    duration = np.diff(times)
    core = core_mask(q)
    candidates = []
    # Prefix sums give constant cost per candidate, independent of track length.
    mass = np.r_[0., np.cumsum(duration * q)]
    peaks = np.r_[0., np.cumsum(duration * core)]
    best = int(q.argmax())
    # Keep a continuous source range. Apply the exclusion before ranking so
    # even the optional near-target choice cannot start halfway through a lull.
    earliest = np.searchsorted(times,times+160)
    latest = np.searchsorted(times,times+300-LEAD,side='right')
    for a in range(count):
        if in_breakdown(times[a],structure):
            continue
        candidates.extend((a,b) for b in range(earliest[a],latest[a]))
    if not candidates:
        raise ValueError("Не удалось выбрать границы")
    a, b = np.array(candidates).T
    length = times[b]-times[a]
    avg = (mass[b]-mass[a]) / length
    coverage = (peaks[b]-peaks[a]) / peaks[-1]
    kept = (a <= best) & (best < b)
    # Prefer starts with a little runway and a natural exit.
    intro = (a == 0)*.035 + (a > 0)*np.maximum(q[a] - q[a-1], 0)*.08
    outro = (b == count)*.045 + (1 - q[b-1])*.035
    miss = np.abs(length - target)
    # Length is a tie-breaker within a musical phrase. Penalise excess
    # beyond 4:40 steeply, independent of the requested target.
    penalty = .00055*miss + .0008*np.maximum(0,miss-30) + .008*np.maximum(0,length-280)
    value,entry,exit_cost = priorities(times,structure,beat)
    penalty += entry[a]+exit_cost[b]
    if strength is not None:
        # Cutting at a line without a change sounds like the middle of a section.
        penalty += .16*(1-strength[a])+.12*(1-strength[b])
    form = value[b]-value[a]
    score = avg*.52 + coverage*.57 + kept*.09 + intro + outro + form - penalty
    valid = np.flatnonzero((length>=160) & (length<=300))
    ranked = valid[np.argsort(-score[valid])[:5]]
    # Keep one near-target option when the music favours longer/shorter cuts.
    if len(ranked)==5 and np.min(miss[ranked])>10:
        close = valid[miss[valid]<=10]
        if len(close):
            ranked[-1] = close[np.argmax(score[close])]
    result = []
    for k in ranked:
        result.append(dict(segments=[[round(float(times[a[k]]),4),round(float(times[b[k]]),4)]],
                           score=round(float(score[k]), 4), coverage=round(float(coverage[k]), 3)))
    return result


def drum_intro(bands, bpm, phase, start, end):
    """Find a change from a stable, bass-heavy loop to sustained melodic content."""
    beat = 60 / bpm
    if bpm < 100:
        beat /= 2
    first = start + (phase-start) % beat
    if first - start > .85 * beat:
        first = start
    edges = np.rint(np.arange(first, min(end, start+56), beat)*FPS).astype(int)
    if len(edges) < 25:
        return start
    # Compare one bar with its predecessor, preserving the within-beat pattern.
    # Each spectrum window spans 64 ms. Keep it inside this beat so an attack
    # at the next boundary cannot make the final drum beat look melodic.
    frames = edges[:-1,None] + np.arange(int(beat*FPS)-6)
    beats = bands[frames]
    tone = beats[:,:,4:].mean(axis=(1,2))
    bass = beats[:,:,:3].mean(axis=(1,2))
    db = 20*np.log10(tone+1e-6)
    body = np.percentile(bands[:,4:].mean(axis=1),70)
    if np.median(tone[:12]) > .48*body or np.median(bass[:12]) < np.median(tone[:12]):
        return start
    loops = beats[:,:,4:].reshape(len(tone),-1)
    loops = loops - loops.mean(axis=1,keepdims=True)
    loops /= np.maximum(np.linalg.norm(loops,axis=1,keepdims=True),1e-6)
    matches = (loops[4:]*loops[:-4]).sum(axis=1)
    baseline = np.median(db[:12])
    for i in range(12,len(tone)-8):
        if (db[i] >= baseline+3 and np.median(db[i:i+8]) >= baseline+4.5
                and np.median(matches[:i-4]) > .78
                and np.std(db[:i]) < 2.5):
            # Keep the pickup intact by fading in just before its first attack.
            return round(float(edges[i]/FPS-.16),4)
    return start


def decay_end(samples, start, end):
    """Trim only the quiet last third of a sustained fade, never a brief final hit."""
    step = RATE//2
    stop = round(end*RATE)
    count = min(36, int((end-start)*2))
    if count < 14:
        return end
    tail = samples[stop-count*step:stop].reshape(count,step)
    level = 10*np.log10(np.mean(tail**2,axis=1)+1e-12)
    if level[-1] > level.max()-24:
        return end
    # Measure from the last loud half-second or the last two-second plateau.
    # A quiet verse followed by a brief fade must not count as one long fade.
    last = int(np.flatnonzero(level > level.max()-4)[-1])
    plateaus = np.flatnonzero(level[4:] >= level[:-4]-2)
    if len(plateaus):
        last = max(last, int(plateaus[-1])+4)
    decay = level[last:]
    if len(decay) < 14 or np.mean(np.diff(decay) < -.45) < .65:
        return end
    if np.max(np.diff(decay)) > 6 or decay[len(decay)//2] > decay[0]-9:
        return end
    quiet = int(np.flatnonzero(decay > decay[0]-22)[-1])
    remove = min((len(decay)-quiet-2)*.5, len(decay)/6, 5.)
    return round(end-remove,4) if remove >= 1 else end


def audible_bounds(samples):
    """Find sustained music in 10 ms frames. Keep short margins around attacks."""
    peak = float(np.max(np.abs(samples)))
    if not math.isfinite(peak) or peak < .0001:
        raise ValueError("Нет слышимого сигнала")
    frames = samples[:len(samples)//HOP*HOP].reshape(-1,HOP)
    env = np.abs(frames).max(1)
    rms = np.sqrt(np.mean(frames**2,axis=1))
    threshold = min(.00316,peak*.00316)
    # A single click in several seconds of silence should not set the boundary.
    present = rms >= threshold
    reliable = np.convolve(present.astype(int),np.ones(5,dtype=int),mode='same') >= 3
    active = np.flatnonzero(reliable & present)
    if len(active)==0:
        raise ValueError("Нет музыкального фрагмента")
    start = max(0.,(int(active[0])-2)/FPS)
    end = min(len(samples)/RATE,(int(active[-1])+5)/FPS)
    return start,end,env


def analyze(samples, target=210, trim_only=False):
    seconds = len(samples) / RATE
    if seconds < 1:
        raise ValueError("Слишком короткий сигнал")
    start,end,env = audible_bounds(samples)
    peak = float(env.max())
    if end - start < 1:
        raise ValueError("Нет музыкального фрагмента")
    bands = spectrum(samples)
    bpm, phase, confidence = rhythm(bands)
    locked = confidence >= .38
    beat = 60/bpm
    phrases = strength = None
    if locked and end-start >= 20*beat:
        phrases = analyse(bands,FPS,bpm,phase,start,end)
        times = np.r_[start,phrases['times'],end]
        strength = np.r_[1.,phrases['strength'],1.]
    else:
        times = even_grid(start,end)
    q = describe(bands, times)
    intro = drum_intro(bands,bpm,phase,start,end) if locked and end-start > 160 else start
    tail = decay_end(samples,start,end) if end-start > 160 else end
    structure = classify(bands,FPS,bpm,phase,confidence,start,end,intro,tail)
    if phrases:
        structure = snap(structure,phrases,beat)
        strength = section_strength(times,strength,structure,beat)
        near = phrases['times'][np.abs(phrases['times']-intro) < 1.5*beat]
        if intro > start and len(near):
            intro = float(near[np.argmin(np.abs(near-intro))])
        intro = max(intro,phrases['intro'])
    if trim_only:
        if end-start > 300:
            raise ValueError('После удаления тишины остаётся больше 5 минут. Выберите обычный монтаж')
        choices = [dict(segments=[[start,end]],score=1.,coverage=1.)]
    else:
        choices = plan(times,q,target,structure,beat,strength)
    drum_end = next((r['start'] for r in structure if r['kind']=='drum_outro'),end)
    core = core_mask(q)
    for choice in ([] if trim_only else choices):
        segments = choice['segments']
        spare = sum(b-a for a,b in segments)-160
        lull = any(r['kind'] in ('breakdown','transition') and abs(r['start']-intro) < beat
                   for r in structure)
        if (0 < intro-segments[0][0] <= spare and intro < segments[0][1]-1
                and not lull and not in_breakdown(intro,structure)):
            spare -= intro-segments[0][0]
            segments[0][0] = intro
        # A short edit may not have enough spare time for the whole outro.
        # Stop at the earliest phrase line that keeps 160 s of the original.
        stops = times[(times >= drum_end-.01) & (times < segments[-1][1]-.1)
                      & (times >= segments[-1][1]-spare)]
        if len(stops):
            spare -= segments[-1][1]-stops[0]
            segments[-1][1] = round(float(stops[0]),4)
        if 0 < segments[-1][1]-tail <= spare and tail > segments[-1][0]+1:
            segments[-1][1] = tail
        # Recompute after edge adjustments, including fractional phrase overlaps.
        kept = sum(np.maximum(0,np.minimum(times[1:],b)-np.maximum(times[:-1],a))
                   for a,b in segments)
        choice['coverage'] = round(float(kept[core].sum()/np.diff(times)[core].sum()),3)
        if segments[0][0] > start+LEAD:
            segments[0][0] = round(segments[0][0]-LEAD,4)
    # Edge adjustments can turn neighbouring candidates into the same cut.
    choices = [c for i,c in enumerate(choices)
               if all(c['segments']!=other['segments'] for other in choices[:i])]
    wave = [int(100 * np.sqrt(part.mean()/peak)) for part in np.array_split(env, min(320, len(env)))]
    return dict(duration=round(seconds, 4), active_start=round(start,4), active_end=round(end,4),
                trimmed_silence=dict(start=start,end=round(seconds-end,4)),
                intro_end=round(intro,4), decay_end=round(tail,4), structure=structure,
                bpm=bpm, beat_confidence=round(confidence, 3),
                waveform=wave, sections=[dict(start=round(float(a), 3), end=round(float(b), 3),
                interest=round(float(v), 3)) for a,b,v in zip(times, times[1:], q)],
                alternatives=choices)
