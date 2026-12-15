import unittest

import numpy as np

from radio.analysis import LEAD, RATE, analyze
from radio.batch import validate
from radio.phrases import phrase_lines, snap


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
        self.assertAlmostEqual(b,end*60/bpm,delta=.06)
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
                self.assertFalse(low*beat+1 < b < (high+1)*beat)
                self.assertFalse(low*beat+1 < a+LEAD < high*beat-1)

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
