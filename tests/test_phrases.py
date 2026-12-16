import unittest

import numpy as np

from radio.analysis import LEAD, RATE, TAIL, analyze, approach, loose_lines, rhythm, spectrum
from radio.audio import fades, traits
from radio.batch import validate
from radio.phrases import complete, phrase_lines, snap


def arrangement(bpm, parts, seed=3):
    """Parts are (beats, layers): k kick, b bass, m melody, h hats."""
    total = sum(n for n,_ in parts)
    t = np.arange(round(total*60/bpm*RATE),dtype='d')/RATE
    beat = t*bpm/60
    noise = np.random.default_rng(seed).standard_normal(len(t))
    sounds = dict(k=.55*np.exp(-7*(beat%1))*np.sin(2*np.pi*60*t),
                  b=.18*np.sin(2*np.pi*92*t),
                  m=.15*np.sin(2*np.pi*440*t)+.08*np.sin(2*np.pi*660*t),
                  h=.05*np.exp(-9*((beat+.5)%1))*noise)
    samples = np.zeros(len(t))
    start = 0
    for beats,layers in parts:
        span = (beat>=start) & (beat<start+beats)
        for name in layers:
            samples[span] += sounds[name][span]
        start += beats
    return samples.astype('f')


class Phrases(unittest.TestCase):
    def test_chain_follows_an_extra_bar(self):
        strength = np.zeros(300)
        borders = [32,64,128,168,200,232]  # Eight extra beats before 168.
        strength[borders] = 1
        lines = list(phrase_lines(strength))
        self.assertTrue(set(borders) <= set(lines))
        self.assertTrue(set(np.diff(lines)) <= {8,16,24,32,40})

    def check(self, bpm, parts, start, end):
        report = analyze(arrangement(bpm,parts),220)
        (a,b), = report['alternatives'][0]['segments']
        self.assertAlmostEqual(a+LEAD,start*60/bpm,delta=.06)
        self.assertAlmostEqual(b-TAIL,end*60/bpm,delta=.06)
        envelope = fades([[a,b]],report)
        self.assertAlmostEqual(envelope['in_seconds'],LEAD,delta=.01)
        self.assertAlmostEqual(envelope['out_seconds'],TAIL,delta=.01)
        return report

    def test_drum_edges_with_and_without_kick(self):
        body = [(64,'kbmh'),(32,'mh'),(64,'kbmh'),(64,'kbmh'),(40,'mh'),(160,'kbmh')]
        for bpm in (126,140,152):
            for intro,outro in (('kh','kh'),('kh','h')):
                with self.subTest(bpm=bpm,outro=outro):
                    parts = [(64,intro),*body,(64,outro)]
                    report = self.check(bpm,parts,64,64+424)
                    self.assertEqual(report['structure'][0]['kind'],'drum_intro')
                    self.assertEqual(report['structure'][-1]['kind'],'drum_outro')

    def test_cut_never_leaves_before_a_drop(self):
        parts = [(64,'kh'),(96,'kbmh'),(64,'mh'),(128,'kbmh'),(64,'mh'),(64,'kbh'),(64,'kh')]
        report = analyze(arrangement(140,parts),220)
        beat = 60/140
        for choice in report['alternatives']:
            (a,b), = choice['segments']
            for low,high in ((160,224),(352,416)):
                self.assertFalse(low*beat+1 < b-TAIL < (high+1)*beat)
                self.assertFalse(low*beat+1 < a+LEAD < high*beat-1)

    def test_length_never_breaks_a_phrase(self):
        # No pair of lines is exactly as long as the target.
        parts = [(64,'kh'),(128,'kbmh'),(72,'mh'),(160,'kbmh'),(64,'mh'),(128,'kbmh'),(64,'kh')]
        borders = np.cumsum([0]+[n for n,_ in parts])
        for bpm in (124,138):
            beat = 60/bpm
            for target in (170,200,223,251,290):
                report = analyze(arrangement(bpm,parts),target)
                for choice in report['alternatives']:
                    (a,b), = choice['segments']
                    with self.subTest(bpm=bpm,target=target,cut=(a,b)):
                        for t in [a+LEAD]*(a>0)+[b-TAIL]*(b<report['decay_end']):
                            # Every phrase here counts from the border before it.
                            offset = t/beat-borders[borders <= t/beat+.2][-1]
                            self.assertLess(abs(offset-round(offset/8)*8),.2)

    def test_pickup_before_a_phrase_does_not_open_the_edit(self):
        # The melody enters four beats early, as a pickup into beat 64.
        parts = [(60,'kh'),(4,'kmh'),(128,'kbmh'),(64,'mh'),(192,'kbmh'),(64,'kh')]
        report = analyze(arrangement(128,parts),210)
        (a,_), = report['alternatives'][0]['segments']
        self.assertAlmostEqual(a+LEAD,64*60/128,delta=.06)

    def test_finished_tracks_stay_whole(self):
        # 4:15 of music without a part for mixing, then the same track with one.
        body = [(64,'mh'),(128,'kbmh'),(64,'mh'),(128,'kbmh'),(32,'mh'),(128,'kbmh')]
        report = analyze(arrangement(128,body))
        self.assertEqual(report['treatment'],'whole')
        self.assertEqual(report['alternatives'][0]['segments'],[[report['active_start'],report['active_end']]])
        self.assertGreater(len(report['alternatives']),1)
        mix = analyze(arrangement(128,[(64,'kh'),*body[1:],(64,'kh')]))
        (a,b), = mix['alternatives'][0]['segments']
        self.assertEqual(mix['treatment'],'trimmed')
        self.assertAlmostEqual(a+LEAD,30,delta=.06)
        self.assertAlmostEqual(b-TAIL,255,delta=.06)
        self.assertEqual(mix['alternatives'][-1]['segments'],[[mix['active_start'],mix['active_end']]])

    def test_long_tracks_are_edited_and_keep_the_whole_as_an_option(self):
        samples = arrangement(128,[(64,'mh'),(192,'kbmh'),(64,'mh'),(192,'kbmh'),(64,'mh'),(48,'kbmh')])
        report = analyze(samples)
        self.assertEqual(report['treatment'],'edit')
        self.assertIn([[report['active_start'],report['active_end']]],[c['segments'] for c in report['alternatives']])
        self.assertEqual(analyze(samples,edition='radio')['treatment'],'whole')
        self.assertEqual(analyze(samples,rock=True)['treatment'],'whole')

    def test_approach(self):
        cases = [((263,False,.4),(False,300)), ((280,False,1.),(False,270)), ((205,True,1.),(False,270)),
                 ((250,True,.5),(True,260)), ((250,True,1.,'radio'),(False,300)), ((250,False,.5,'extended'),(True,260))]
        for given,expected in cases:
            with self.subTest(given=given):
                self.assertEqual(approach(*given)[:2],expected)

    def test_labels(self):
        cases = [('Band - Song',{},None,False), ('Band - Song',{'title':'Song (Extended Mix)'},'extended',False),
                 ('A_-_B_Extended_Mix',{},'extended',False), ('A - B (Original Mix)',{},'extended',False),
                 ('A - B (Remix Radio Edit)',{},'radio',False), ('A - Extended Family Radio',{},'extended',False),
                 ('A - B',{'genre':'Alternative Rock'},None,True), ('A - B',{'genre':'Electronic/Alternative'},None,False),
                 ('A - B (C Remix)',{'genre':'Rock'},None,False), ('A - B',{'genre':'Русский рок'},None,True),
                 ('A - B',{'genre':'Demo'},None,False), ('A - B',{'genre':'Hardcore'},None,False)]
        for stem,tags,edition,rock in cases:
            with self.subTest(stem=stem,tags=tags):
                self.assertEqual(traits(stem,tags),dict(edition=edition,rock=rock))

    def test_insertions_do_not_open_or_close_an_edit(self):
        lines = np.array([32,64,68,100,108,140,160])
        opens,closes = complete(lines,np.array([1,.3,1,1,.9,1,1.]))
        self.assertEqual(list(opens),[True,False,True,True,True,False,True])
        self.assertEqual(list(closes),[True,True,False,True,True,True,False])

    def test_syncopation_does_not_change_the_tempo(self):
        # Accents on every third half-beat repeat better at 4:3 of the tempo.
        for bpm in (126,137,150):
            t = np.arange(120*RATE)/RATE
            beat = t*bpm/60
            noise = np.random.default_rng(5).standard_normal(len(t))
            samples = .4*np.exp(-14*(beat%1))*np.sin(2*np.pi*60*t)
            samples += .3*np.exp(-14*(beat%4%.75))*np.sin(2*np.pi*700*t)+.02*noise
            found = rhythm(spectrum(samples.astype('f')))[0]
            self.assertLess(min(abs(found/bpm-k) for k in (.5,1)),.002)

    def test_grid_stays_on_the_kick(self):
        # Loud hats a quarter of a beat away, or an off-beat bass, must not hold the grid.
        bpm = 128
        for hat,bass in ((.25,None),(.5,None),(None,.5)):
            with self.subTest(hat=hat,bass=bass):
                total = 64+128+64+192+64
                t = np.arange(round(total*60/bpm*RATE))/RATE
                beat = t*bpm/60
                noise = np.random.default_rng(8).standard_normal(len(t))
                body = ((beat>=64) & (beat<192)) | ((beat>=256) & (beat<448))
                kick = (beat<192) | (beat>=256)
                samples = .5*kick*np.exp(-9*(beat%1))*np.sin(2*np.pi*55*t)
                samples += .12*body*np.sin(2*np.pi*440*t)
                if hat:
                    samples += .5*np.exp(-25*((beat-hat)%1))*noise
                if bass:
                    samples += .35*body*np.exp(-6*((beat-bass)%1))*np.sin(2*np.pi*80*t)
                report = analyze(samples.astype('f'),210)
                for choice in report['alternatives']:
                    (a,b), = choice['segments']
                    for moment in [a+LEAD]*(a>0)+[b-TAIL]*(b<report['decay_end']):
                        position = moment*bpm/60
                        self.assertLess(abs(position-round(position/8)*8),.15)

    def test_loose_lines_stay_inside_the_music(self):
        noise = np.random.default_rng(1).random((9000,12))
        for end in np.arange(70,85,.7):
            noise[round(end*100)-60:] *= 3  # The strongest change is next to the end.
            lines = loose_lines(noise,.5,end)
            self.assertTrue(np.all(np.diff(lines) > 1),lines)

    def test_cuts_stay_within_five_minutes(self):
        for parts in ([(1600,'kbmh')],[(300,'mh'),(400,'kbmh'),(300,'mh')]):
            for target in (160,300):
                for bpm in (80,128):
                    report = analyze(arrangement(bpm,parts),target)
                    for choice in report['alternatives']:
                        validate(choice['segments'],report['duration'])

    def test_short_tracks_stay_whole(self):
        for beats in (4,16,40,130,260):
            for layers in ('kbmh','kh','m'):
                with self.subTest(beats=beats,layers=layers):
                    report = analyze(arrangement(128,[(beats,layers)]),220)
                    (a,b), = report['alternatives'][0]['segments']
                    self.assertLess(a,.1)
                    self.assertAlmostEqual(b,report['active_end'],delta=.1)

    def test_snap_never_reverses_a_section(self):
        rows = [dict(kind=k,start=a,end=b,confidence=.5) for k,a,b in
                (('breakdown',0.,10.),('main',10.,12.),('break',12.,14.),('main',14.,80.))]
        result = snap(rows,dict(times=np.array([12.5,40.]),intro=0.,outro=40.),.5)
        self.assertTrue(all(x['end']==y['start'] for x,y in zip(result,result[1:])))
        self.assertTrue(all(x['end']>x['start'] for x in result))

    def test_snap_keeps_the_timeline(self):
        rows = [dict(kind=k,start=a,end=b,confidence=.5) for k,a,b in
                (('intro',.3,14.),('main',14.,46.5),('breakdown',46.5,64.),('drop',64.,96.),('outro',96.,120.))]
        lines = dict(times=np.array([16.,32.,48.,64.,80.,96.]),intro=16.,outro=96.)
        result = snap(rows,lines,.5)
        self.assertEqual((result[0]['start'],result[-1]['end']),(.3,120.))
        self.assertTrue(all(x['end']==y['start'] for x,y in zip(result,result[1:])))
        self.assertEqual([(r['kind'],r['start']) for r in result],
                         [('drum_intro',.3),('main',16.),('breakdown',48.),('drop',64.),('drum_outro',96.)])
