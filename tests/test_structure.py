import unittest

import numpy as np

from radio.analysis import RATE, TAIL, analyze, plan
from radio.structure import audit_structure, classify, novelty, priorities


def dance_track(bpm, offset=.19):
    """Controlled two-drop arrangement. Beat numbers are independent of the detector."""
    t = np.arange(round((512*60/bpm+offset)*RATE),dtype='d')/RATE-offset
    beat = t*bpm/60
    def span(a,b):
        return (beat>=a) & (beat<b)
    low = span(96,160) | span(224,228) | span(288,336)
    kick = .55*np.exp(-7*(beat%1))*np.sin(2*np.pi*60*t)
    bass = .18*np.sin(2*np.pi*92*t)
    lead = (.15*np.sin(2*np.pi*440*t)+.06*np.sin(2*np.pi*660*t))*span(32,448)
    noise = np.random.default_rng(42).standard_normal(len(t))
    hats = .04*np.exp(-8*((beat+.5)%1))*noise
    build = span(144,160)*(beat-144)/16 + span(320,336)*(beat-320)/16
    return np.where(t>=0,(kick+bass)*(~low)+lead+hats+.18*build*noise,0).astype('f')


class Structure(unittest.TestCase):
    def test_pad_surges_and_an_actual_kick_return(self):
        # Half-second beats. High energy without the recurring attack must
        # not split the breakdown, even for a swell longer than eight bars.
        bands = np.ones((20000,12))
        pulse = np.tile(np.r_[np.ones(10)*4,np.ones(40)],400)
        bands[:,:3] *= pulse[:,None]
        bands[4000:15000,:3] = .12
        bands[5500:5750,:3] = 1.6
        bands[7000:7500,:3] = .49
        bands[8500:12500,:3] = .85
        def find():
            return [(s['start'],s['end']) for s in classify(bands,100,120,0,1,0,200,0,200)
                    if s['kind']=='breakdown']
        self.assertEqual(find(),[(40,150)])
        bands[9600:10400,:3] = pulse[9600:10400,None]
        spans = find()
        self.assertEqual(len(spans),2)
        self.assertLessEqual(spans[0][1],96)
        self.assertGreaterEqual(spans[1][0],104)

    def test_extended_breakdown_and_transition(self):
        # A long pad crosses the bass threshold several times, with no beat return.
        bands = np.ones((18000,12))
        for i in range(5000,11000,1000):
            bands[i:i+500,:3] *= .23
            bands[i+500:i+1000,:3] *= .36
        bands[2000:2700,:3] *= .2
        rows = classify(bands,100,120,0,1,0,180,0,180)
        self.assertEqual(len([s for s in rows if s['kind']=='transition']),1)
        self.assertEqual([(s['start'],s['end']) for s in rows if s['kind']=='breakdown'],[(50,110)])

    def test_soft_duration_keeps_drop_and_climax(self):
        times = np.arange(0,401,14.)
        q = np.full(len(times)-1,.4)
        q[7:10] = .87
        q[18:22] = .9
        roles = [dict(kind='drop',start=t,end=t+27,confidence=.9) for t in (55,225)]
        plans = plan(times,q,210,roles,.44)
        a,b = plans[0]['segments'][0]
        self.assertLess(a,55)
        self.assertGreaterEqual(b,308)
        self.assertTrue(240 < b-a <= 280)

    def test_continuous_choices_cannot_start_inside_breakdown(self):
        times = np.arange(0,421,14.)
        q = np.full(len(times)-1,.12)
        q[2:10] = .94
        q[21:29] = .96
        roles = [dict(kind='breakdown',start=155,end=249,confidence=.9)]
        for target in (160,210,220,280,300):
            choices = plan(times,q,target,roles,.43)
            self.assertTrue(choices)
            for variant in choices:
                (a,b), = variant['segments']
                self.assertFalse(155<a<249)
                self.assertTrue(160<=b-a<=300)

    def test_arrangements(self):
        for bpm in (120,128,140,165,174):
            with self.subTest(bpm=bpm):
                result = analyze(dance_track(bpm))
                rows = result['structure']
                self.assertAlmostEqual(result['bpm'],bpm,delta=.2)
                self.assertTrue(all(x['end']==y['start'] for x,y in zip(rows,rows[1:])))
                self.assertTrue(all(x['end']>x['start'] for x in rows))
                drops = [x['start'] for x in rows if x['kind']=='drop']
                self.assertEqual(len(drops),2)
                for actual,beat in zip(drops,(160,336)):
                    self.assertAlmostEqual(actual,.19+beat*60/bpm,delta=60/bpm)
                builds = [r['start'] for r in rows if r['kind']=='buildup']
                self.assertEqual(len(builds),2)
                for actual,beat in zip(builds,(144,320)):
                    self.assertAlmostEqual(actual,.19+beat*60/bpm,delta=60/bpm)
                self.assertTrue({'drum_intro','breakdown','buildup','break','drum_outro'}
                                <= {x['kind'] for x in rows})
                audit = audit_structure(rows,result['alternatives'][0]['segments'])
                self.assertEqual(len(audit['drops']),2)
                self.assertFalse(audit['clipped_drops'])
                segments = result['alternatives'][0]['segments']
                self.assertGreaterEqual(sum(b-a for a,b in segments),160)
                if bpm==140:
                    self.assertAlmostEqual(segments[-1][1]-TAIL,.19+448*60/bpm,delta=60/bpm)

    def test_no_drops_on_uniform_bass_or_uncertain_tempo(self):
        bands = np.ones((16000,12))
        bands[4000:10000,5:]*=12
        self.assertNotIn('drop',{r['kind'] for r in classify(bands,100,120,0,1,0,160,0,160)})
        bands[:4000,:3]*=.01
        self.assertEqual([r['kind'] for r in classify(bands,100,120,0,.2,0,160,0,160)],['main'])

    def test_isolated_kick_and_brief_pause_are_not_drops(self):
        bands = np.ones((16000,12))
        bands[4000:4200,:3] *= .01
        bands[8000:10000,:3] *= .01
        bands[8800:8850,:3] = 1
        rows = classify(bands,100,120,0,1,0,160,0,160)
        self.assertIn('break',[row['kind'] for row in rows])
        self.assertEqual([row['start'] for row in rows if row['kind']=='drop'],[100])

    def test_quiet_offset_arrangement(self):
        # A separate gain, leading silence, tempo and steady recording noise.
        track = dance_track(132,offset=2.43)*.07
        track += np.random.default_rng(77).normal(0,.0001,len(track)).astype('f')
        result = analyze(track)
        drops = [r['start'] for r in result['structure'] if r['kind']=='drop']
        self.assertEqual(len(drops),2)
        for actual,beat in zip(drops,(160,336)):
            self.assertAlmostEqual(actual,2.43+beat*60/132,delta=60/132)

    def test_contrast_and_splice_audit(self):
        x = np.r_[np.zeros((20,2)),np.ones((20,2))]
        self.assertEqual(novelty(x,8).argmax(),20)
        regions = [dict(kind='drop',start=t,end=t+25,confidence=.9) for t in (20,100,170)]
        audit = audit_structure(regions,[[0,60],[104,200]])
        self.assertEqual(audit['clipped_drops'],[100])
        self.assertEqual(audit['omitted_drops'],[100])
        self.assertEqual(audit['drops'][-1],dict(source=170,output=126))
        times = np.arange(0,200,5)
        _,entry,stop = priorities(times,regions,.5)
        self.assertGreater(entry[5],entry[3])
        self.assertGreater(stop[5],stop[7])
