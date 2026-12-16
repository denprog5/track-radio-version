import hashlib
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from mutagen import id3
from mutagen.flac import FLAC
import numpy as np

from main import cli, verify
from radio.analysis import LEAD, RATE, TAIL, analyze, decay_end, drum_intro
from radio.audio import clean_title, fades, ffmpeg, inspect, metadata
from radio.batch import discover, process, run, sidecar, validate
from radio.update import unpack


class Analysis(unittest.TestCase):
    def test_title_editions(self):
        cases = {
            'Sky Bird (Extended Mix)': 'Sky Bird',
            'Sun [ORIGINAL MIX]': 'Sun',
            'Sun - Extended Version': 'Sun',
            'Sun (Radio Edit)': 'Sun',
            'Sun (Mira Extended Remix)': 'Sun (Mira Remix)',
            'Sun [Original Mira Remix]': 'Sun [Mira Remix]',
            'Sun (Mira Remix) (Extended)': 'Sun (Mira Remix)',
            'Sun (feat. O) (Mira Remix)': 'Sun (feat. O) (Mira Remix)',
            'Sun - Mira Original Remix': 'Sun - Mira Remix',
            'Sun Extended Remix': 'Sun Remix',
            'Original Love': 'Original Love',
            'Extended Play': 'Extended Play',
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(clean_title(raw),expected)
                self.assertEqual(clean_title(expected),expected)

    def test_dj_edges(self):
        time = np.arange(330*RATE)/RATE
        samples = .25*np.sin(2*np.pi*60*time)*np.exp(-10*(time%.5))
        samples += .22*np.sin(2*np.pi*440*time)*(time>60)*(time<268)
        r = analyze(samples.astype('f'))
        self.assertAlmostEqual(r['bpm'],120,delta=.1)
        first = r['alternatives'][0]['segments']
        self.assertEqual(len(first),1)
        self.assertAlmostEqual(first[0][0]+LEAD,60,delta=.06)
        self.assertAlmostEqual(first[0][1]-TAIL,268,delta=.06)

    def test_short_mix_with_drum_intro(self):
        t = np.arange(195*RATE)/RATE
        samples = .5*np.sin(2*np.pi*60*t)*np.exp(-8*(t%.5))
        samples += .025*np.sin(2*np.pi*650*t)*np.exp(-10*(t%.5))
        samples += .22*np.sin(2*np.pi*440*t)*(t>=12)
        samples *= 10**(-np.maximum(t-180,0)*.17)
        # Twelve seconds of drums may open a song. The label tells that it is a mix.
        self.assertEqual(analyze(samples.astype('f'))['treatment'],'whole')
        report = analyze(samples.astype('f'),edition='extended')
        a,b = report['alternatives'][0]['segments'][0]
        self.assertAlmostEqual(a+LEAD,12,delta=.06)
        self.assertTrue(186 <= b <= 192)
        self.assertGreaterEqual(b-a,160)
        envelope = fades([[a,b]],report)
        self.assertAlmostEqual(envelope['in_seconds'],LEAD,delta=.01)
        self.assertEqual(envelope['out_seconds'],1.2)

    def test_protect_musical_edges(self):
        bands = np.ones((20000,12),'f')
        self.assertEqual(drum_intro(bands,120,0,0,200),0)
        values = np.repeat([1.]*10+[.25]*18+[.15,.09,.04,.02,.008,.003,.001,.0005],RATE//2)
        self.assertEqual(decay_end(values,0,18),18)
        report = dict(active_start=0,active_end=250,decay_end=250,
                      sections=[dict(start=t) for t in (0,20,40,180)])
        for cut,fade_in,fade_out in (([5,200],.04,2.2),([0,250],.008,.12),([18.75,181],1.25,1),
                                     ([20,180],.04,.12)):
            result = fades([cut],report)
            self.assertAlmostEqual(result['in_seconds'],fade_in)
            self.assertAlmostEqual(result['out_seconds'],fade_out)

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
                self.assertEqual(report['warnings'],['low_level'])  # Nothing about its length.
                self.assertAlmostEqual(report['length'],6,delta=.2)
                self.assertEqual(report['qc']['bitrate'],320000)
                if ext in ('wav','flac','mp3','m4a','ogg','opus'):
                    self.assertEqual(report['qc']['title'],'Мелодия')
                    self.assertEqual(report['qc']['artist'],'Тест')
        self.assertEqual(len(discover(self.root)),9)
        self.assertEqual(len(list((self.root/'Radio').glob('*.mp3'))),9)

    def test_several_artists_and_year(self):
        path = self.create('mp3')
        tags = id3.ID3()
        tags.add(id3.TPE1(encoding=3,text=['Анна','Борис']))
        tags.add(id3.TIT2(encoding=3,text='Дуэт'))
        tags.add(id3.TDRC(encoding=3,text='2021-05-02'))
        tags.save(path)
        song = self.create('flac')
        info = FLAC(song)
        info['artist'] = ['Анна','Борис']
        info.save()
        self.assertEqual(metadata(song)[0]['artist'],'Анна, Борис')
        output = Path(process(path)['output'])
        self.assertEqual(output.name,'Анна, Борис - Дуэт.mp3')
        saved = id3.ID3(output,translate=False)
        self.assertEqual(str(saved['TYER']),'2021')
        self.assertNotIn('TDRC',saved)

    def test_discover_skips_system_folders_only(self):
        for name in ('$RECYCLE.BIN/$R1.mp3','System Volume Information/x.mp3','.cache/x.mp3',
                     'Radio/x.mp3','._Song.mp3','...And Justice/One.mp3','...Baby.mp3'):
            path = self.root/name
            path.parent.mkdir(exist_ok=True)
            path.touch()
        self.assertEqual([p.name for p in discover(self.root)],['One.mp3','...Baby.mp3'])

    def test_abandoned_batch_does_not_run_the_queue(self):
        calls = []
        def slow(path,**options):
            calls.append(path)
            time.sleep(.02)
            return dict(status='ok')
        with patch('radio.batch.process',slow):
            results = run([Path(str(i)) for i in range(30)],jobs=2)
            next(results)
            results.close()
        self.assertLess(len(calls),10)

    def test_cli_rejects_bad_arguments(self):
        for args in (['process',str(self.root/'gone')],['analyze',str(self.root),'--target','20'],
                     ['analyze',str(self.root),'--report',str(self.root/'gone'/'r.json')]):
            with self.subTest(args=args), patch('sys.argv',['radio',*args]), \
                    patch('sys.stderr'), self.assertRaises(SystemExit) as stop:
                cli()
            self.assertEqual(stop.exception.code,2)

    def test_remix_in_filename(self):
        path = self.create('mp3','Тест - Мелодия (Alex Extended Remix)')
        result = process(path)
        self.assertEqual(result['qc']['title'],'Мелодия (Alex Remix)')
        self.assertEqual(Path(result['output']).name,'Тест - Мелодия (Alex Remix).mp3')

    def test_manual_range_and_cache(self):
        path = self.create('mp3')
        old = path.read_bytes()
        with self.assertRaisesRegex(ValueError,'непрерывный'):
            process(path,segments=[[0,2],[3,5]])
        opts = dict(segments=[[1,5]])
        r = process(path,**opts)
        self.assertEqual(r['audit']['joins_at'],[])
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
        self.assertEqual({r['status'] for r in reports},{'ok','error'})
        self.assertFalse((self.root/'Radio').exists())

    def test_trailing_tag_is_not_damage(self):
        path = self.create('mp3')
        clean = process(path,preview=True)
        # FFmpeg hands a Lyrics3 block to the decoder as a broken frame.
        lyrics = b'LYRICSBEGININD0000200ETT00005Songs'
        with path.open('ab') as f:
            f.write(lyrics+b'%06dLYRICS200TAG' % len(lyrics)+b'\0'*125)
        with self.assertRaises(ValueError):
            ffmpeg('-xerror','-i',path,'-f','null','-')
        report = process(path)
        self.assertIsNone(report['damaged_at'])
        self.assertNotIn('damaged_source',report['warnings'])
        self.assertAlmostEqual(report['duration'],clean['duration'],delta=.1)

    def test_damage_inside_music(self):
        path = self.create('mp3')
        data = bytearray(path.read_bytes())
        middle = len(data)//2
        data[middle:middle+400] = b'\xa5'*400
        path.write_bytes(data)
        report = process(path)
        self.assertAlmostEqual(report['damaged_at'],3,delta=.5)
        self.assertIn('damaged_source',report['warnings'])
        self.assertEqual(report['status'],'review')
        for start in range(2000,len(data)-400,900):
            data[start:start+300] = b'\xa5'*300
        path.write_bytes(data)
        with self.assertRaisesRegex(ValueError,'повреждён') as error:
            process(path)
        self.assertNotIn('Conversion failed',str(error.exception))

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
