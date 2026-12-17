import io
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from radio.analysis import RATE, analyze, audible_bounds
from radio.audio import track_identity, filename
from radio.batch import process
from radio import update


class Titles(unittest.TestCase):
    def test_filename_fallback(self):
        for stem in ('Guest 2. 00 04 Artist','Guest 1. Artist','Guest 00 12 Artist',
                     'Guest 10. 0 11 Artist','Мой отбор 4. 00.50 Artist','Artist',
                     'Guest 7. 00-22 Artist','Guest 8. 00_24 Artist','Guest 1_20 Artist',
                     '00-22 Artist','00_24 Artist','[00_24] Artist',
                     "Guest 3. 00'24 Artist",'Guest 3. 00_24_Artist'):
            with self.subTest(stem=stem):
                result = track_identity(stem+' - Tune (Sol Extended Remix)',{})
                self.assertEqual(result,dict(artist='Artist',title='Tune (Sol Remix)'))

    def test_radio_fields_and_safe_filename(self):
        for artist in ('07:24 Act:One','Act:One'):
            result = track_identity('Guest 1. Other - Unrelated',
                                    dict(artist=artist,title='Tune? (feat. J)|| User Name ||12345'))
            self.assertEqual(result,dict(artist='Act:One',title='Tune? (feat. J)'))
            self.assertEqual(filename(result),'Act One - Tune (feat. J)')
        for cue in ('00-22','01.37','0.24','00_25','0. 01','1:02:33','00 46','1 20','00 - 22',
                    '00–22','00;22','00,22',"00'22",'00：22','00ː22','00/22','00=22','00::22',
                    '[00:22]','(00_22)','00:22 -','00_22_','00.22.'):
            with self.subTest(cue=cue):
                self.assertEqual(track_identity('show',dict(artist=cue+' Act',title='Tune|| X ||123')),
                                 dict(artist='Act',title='Tune'))
                self.assertEqual(track_identity('show',dict(title=cue+' Act - Tune|| X ||123')),
                                 dict(artist='Act',title='Tune'))
        for cue in ('00-22','[00_22]','00.22','00：22','1:20'):
            with self.subTest(cue=cue):
                self.assertEqual(track_identity('show',dict(artist=cue+' Act',title='Tune'))['artist'],'Act')
        for artist in ('50 Cent','2 Unlimited','1200 Micrograms','999','30 Seconds To Mars'):
            for cue in ('','00:22 ','00 22 ','00_22 '):
                with self.subTest(artist=artist,cue=cue):
                    self.assertEqual(track_identity('show',dict(artist=cue+artist,title='Tune|| X ||123')),
                                     dict(artist=artist,title='Tune'))
        self.assertEqual(track_identity('show',dict(artist='Act',title='10-20 Love|| X ||123'))['title'],
                         '10-20 Love')
        self.assertEqual(track_identity('01. 50 Cent - Tune',{})['artist'],'50 Cent')
        self.assertEqual(track_identity('BOg, 19 26, Mira - Tune',{})['artist'],'BOg, 19 26, Mira')
        # Without the show's suffix such digits may belong to the name.
        self.assertEqual(track_identity('show',dict(artist='3-11 Porter',title='Tune'))['artist'],
                         '3-11 Porter')
        self.assertEqual(track_identity('3-11 Porter - Tune',{})['artist'],'3-11 Porter')
        self.assertEqual(track_identity('show',dict(artist='Zero 9:36',title='Tune|| X ||123'))['artist'],
                         'Zero 9:36')
        self.assertEqual(filename(dict(title='NUL')),'_NUL')
        self.assertEqual(filename(dict(title='???')),'Track')
        self.assertEqual(track_identity('show',dict(title='00:21 Band - Track|| X ||123')),
                         dict(artist='Band',title='Track'))
        self.assertEqual(track_identity('01 - Band - Tune',{}),dict(artist='Band',title='Tune'))
        self.assertEqual(track_identity('99 - Tune',{}),dict(artist='99',title='Tune'))
        self.assertEqual(track_identity('Band - 12:45 Tomorrow',{})['title'],'12:45 Tomorrow')
        self.assertEqual(track_identity('Band - Text || Part II',{})['title'],'Text || Part II')


class Silence(unittest.TestCase):
    def test_noise_and_clicks(self):
        s = np.random.default_rng(7).normal(0,.0001,RATE*16)
        s[RATE]=.9
        s[4*RATE:12*RATE] += .2*np.sin(np.arange(RATE*8)*.6)
        first,last,_ = audible_bounds(s)
        self.assertAlmostEqual(first,4,delta=.05)
        self.assertAlmostEqual(last,12,delta=.05)

    def test_trim_only_long_music(self):
        t = np.arange(245*RATE)/RATE
        result = analyze((.2*np.sin(t*2*np.pi*440)).astype('f'),trim_only=True)
        self.assertEqual(result['alternatives'][0]['segments'],[[0.,245.]])

    def test_render_preserves_middle_pause(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'Band - Tune (Radio Edit).wav'
            raw = np.zeros(16*RATE,dtype='<i2')
            raw[4*RATE:12*RATE] = 10000*np.sin(np.arange(RATE*8)*.6)
            raw[7*RATE:9*RATE] = 0
            with wave.open(str(path),'wb') as f:
                f.setparams((1,2,RATE,0,'NONE',''))
                f.writeframes(raw.tobytes())
            for options in ({},{'trim_only':True},{'segments':[[0,16]]}):
                r = process(path,**options)
                self.assertAlmostEqual(r['length'],8,delta=.08)
                self.assertAlmostEqual(r['qc']['silence_at'][0],3,delta=.1)
                self.assertEqual(r['qc']['leading_silence'],0)
                self.assertEqual(r['qc']['trailing_silence'],0)


class Updates(unittest.TestCase):
    def fixture(self,root):
        stage=root/'.trv-update-fixture'
        payload=stage/'payload'/'TrackRadioVersion'
        for directory,value in ((root,'old'),(payload,'new')):
            for item in (update.GUI,update.CLI,'_internal/ffmpeg.exe'):
                path=directory/item
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(value)
        (root/'user.txt').write_text('kept')
        return stage

    def test_replace_in_place(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            update.swap(self.fixture(root))
            self.assertEqual((root/update.GUI).read_text(),'new')
            self.assertEqual((root/'user.txt').read_text(),'kept')

    def test_prune_keeps_recent_copies(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            old,recent,keep=(root/('.trv-update-'+x) for x in ('old','recent','keep'))
            for folder in (old,recent,keep,root/'music'):
                folder.mkdir()
            for folder in (old,keep,root/'music'):
                os.utime(folder,(1,1))
            update.prune(root,keep)
            self.assertFalse(old.exists())
            self.assertTrue(recent.exists() and keep.exists() and (root/'music').exists())

    def test_reopen_after_failed_swap(self):
        with tempfile.TemporaryDirectory() as temp:
            stage=Path(temp).resolve()/'.trv-update-test'
            (stage/'previous').mkdir(parents=True)
            with patch.object(update.sys,'frozen',True,create=True), \
                    patch.object(update.sys,'executable',str(stage/'previous'/update.CLI)), \
                    patch.object(update.time,'sleep'), \
                    patch.object(update,'swap',side_effect=PermissionError), \
                    patch.object(update.subprocess,'Popen') as start:
                with self.assertRaises(PermissionError):
                    update.finish(True)
                self.assertEqual(start.call_args.kwargs['env']['TRV_SKIP_UPDATE'],'1')
                start.reset_mock()
                with self.assertRaises(PermissionError):
                    update.finish(False)
                start.assert_not_called()

    def test_cancelled_download_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with patch.object(update.sys,'frozen',True,create=True), \
                    patch.object(update.sys,'executable',str(root/update.GUI)), \
                    patch.object(update,'urlopen',return_value=io.BytesIO(b'x'*10)), \
                    self.assertRaisesRegex(ValueError,'остановлена'):
                update.prepare(dict(tag_name='v9.0.0',sha256='0'*64),lambda:True)
            self.assertEqual(list(root.iterdir()),[])

    def test_restore_when_busy(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            stage=self.fixture(root)
            original=Path.rename
            def blocked(src,dest):
                if src==root/update.GUI:
                    raise PermissionError
                return original(src,dest)
            with patch.object(Path,'rename',blocked), self.assertRaises(PermissionError):
                update.swap(stage)
            for item in (update.GUI,update.CLI,'_internal/ffmpeg.exe'):
                self.assertEqual((root/item).read_text(),'old')
            update.swap(stage)
            self.assertEqual((root/update.GUI).read_text(),'new')
