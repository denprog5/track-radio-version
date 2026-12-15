import hashlib
from pathlib import Path
import tempfile
import unittest
import zipfile

import numpy as np

from main import verify
from radio.analysis import RATE, analyze
from radio.audio import ffmpeg, inspect, metadata
from radio.batch import discover, process, run, sidecar, validate
from radio.update import unpack


class Analysis(unittest.TestCase):
    def test_dj_edges(self):
        time = np.arange(330*RATE)/RATE
        samples = .25*np.sin(2*np.pi*60*time)*np.exp(-10*(time%.5))
        samples += .22*np.sin(2*np.pi*440*time)*(time>60)*(time<270)
        r = analyze(samples.astype('f'))
        self.assertAlmostEqual(r['bpm'],120,delta=.1)
        first = r['alternatives'][0]['segments']
        self.assertEqual(len(first),1)
        self.assertAlmostEqual(first[0][0],60,delta=.5)
        self.assertAlmostEqual(first[0][1],270,delta=4)

    def test_weak_rhythm(self):
        r = analyze(np.random.default_rng(42).standard_normal(RATE*390,dtype='f')*.1)
        self.assertLess(r['beat_confidence'],.38)
        cut = r['alternatives'][0]['segments']
        self.assertEqual(len(cut),1)
        self.assertLessEqual(validate(cut,390),300)

    def test_silence(self):
        with self.assertRaises(ValueError):
            analyze(np.zeros(50000))

    def test_invalid_ranges(self):
        for segments in ([],[[0,301]], [[2,4],[1,3]], [[-1,4]], [[1,float('nan')]]):
            with self.assertRaises(ValueError):
                validate(segments,400)


class IO(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()/'Сборник'
        self.root.mkdir()
        self.addCleanup(self.temp.cleanup)

    def create(self,ext,stem='Группа - Песня (Extended Mix)'):
        path = self.root/f'{stem}.{ext}'
        ffmpeg('-v','error','-f','lavfi','-i','sine=frequency=480:duration=6',
               '-metadata','title=Мелодия (Extended Mix)','-metadata','artist=Тест',path)
        return path

    def test_formats(self):
        for ext in ('wav','flac','mp3','m4a','aac','ogg','opus','wma','aiff'):
            with self.subTest(ext=ext):
                path = self.create(ext)
                report = process(path)
                self.assertIn('short_source', report['warnings'])
                self.assertAlmostEqual(report['length'],6,delta=.2)
                self.assertEqual(report['qc']['bitrate'],320000)
                if ext in ('wav','flac','mp3','m4a','ogg','opus'):
                    self.assertEqual(report['qc']['title'],'Мелодия (Radio Edit)')
                    self.assertEqual(report['qc']['artist'],'Тест')
        self.assertEqual(len(discover(self.root)),9)
        self.assertEqual(len(list((self.root/'Radio').glob('*.mp3'))),9)

    def test_manual_join_and_cache(self):
        path = self.create('mp3')
        old = path.read_bytes()
        opts = dict(segments=[[0,2],[3,5]])
        r = process(path,**opts)
        self.assertIn('check_join',r['warnings'])
        self.assertAlmostEqual(r['qc']['seconds'],4,delta=.1)
        self.assertTrue(process(path,**opts)['cached'])
        output = Path(r['output'])
        self.assertEqual(verify(sidecar(output),inspect)['status'],'review')
        with output.open('ab') as f:
            f.write(b'bad')
        self.assertEqual(verify(sidecar(output),inspect)['status'],'error')
        other = process(path,**opts)
        self.assertNotEqual(other['output'],str(output))
        self.assertEqual(old,path.read_bytes())

    def test_error_isolation(self):
        bad = self.root/'broken.mp3'
        bad.write_bytes(b'bad')
        good = self.create('flac')
        reports = list(run([bad,good],jobs=2,preview=True))
        self.assertEqual({r['status'] for r in reports},{'review','error'})
        self.assertFalse((self.root/'Radio').exists())

    def test_update_digests(self):
        path = self.root/'test.zip'
        with zipfile.ZipFile(path,'w') as archive:
            for name in ('radio.exe','TrackRadioVersion.exe','_internal/ffmpeg.exe'):
                archive.writestr('TrackRadioVersion/'+name,b'test')
        stage = self.root/'stage'
        with self.assertRaises(ValueError):
            unpack(path,stage,'0'*64)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertTrue((unpack(path,stage,digest)/'radio.exe').exists())
