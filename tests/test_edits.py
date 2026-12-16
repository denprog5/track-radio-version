import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QPoint,QSettings,Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from radio.audio import ffmpeg
from radio.batch import process,run
from radio.editing import draft_key,moved,output_to_source,source_to_output,points
from radio.gui import Window


class Editing(unittest.TestCase):
    def test_move_clamps_and_snap(self):
        source = [[20,90]]
        self.assertEqual(moved(source,(0,0),4,500,[0,10,20])[0],[0,90])
        self.assertEqual(moved(source,(0,0),4.8,500)[0],[4.8,90])
        self.assertEqual(moved(source,(0,1),120,500),[[20,120]])
        self.assertEqual(moved(source,(0,1),500,500),[[20,320]])
        self.assertEqual(output_to_source(source,70),90)
        self.assertEqual(output_to_source(source,75),90)
        self.assertEqual(source_to_output(source,65),45)
        self.assertIsNone(source_to_output(source,95))
        self.assertEqual(source,[[20,90]])
        # Binary fractions used to make some shortest ranges fail validation.
        for i in range(2000):
            end = round(7+i*.0371,4)
            (a,b), = moved([[0,end]],(0,0),999,500)
            self.assertAlmostEqual(b-a,.5,places=4)
        report = dict(duration=300,active_start=1,active_end=299,decay_end=295,
                      structure=[dict(kind='breakdown',start=100,end=180)],
                      sections=[dict(start=t) for t in (1,2,100,110,180,298.5)])
        # A snapped border leaves room for the fade outside the phrase.
        self.assertEqual(points(report,0),[0,1,98.75,178.75,297.25])
        self.assertEqual(points(report,1),[3,101,111,181,295,299,300])

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.settings = QSettings(str(self.root/'editor.ini'),QSettings.IniFormat)

    def wait(self,condition):
        deadline = time.monotonic()+12
        while not condition() and time.monotonic()<deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.app.processEvents()
        self.assertTrue(condition())

    def open(self):
        w = Window(self.settings)
        self.addCleanup(w.close)
        w.audio.setMuted(True)
        w.show()
        w.activateWindow()
        w.load([self.root])
        self.wait(lambda:not w.tasks)
        w.table.selectRow(0)
        return w

    def track(self,name):
        path = self.root/name
        ffmpeg('-v','error','-f','lavfi','-i','sine=frequency=550:duration=10',path)
        return path

    def test_persistent_edits_batch_and_single(self):
        first = self.track('Band - A.wav')
        self.track('Band - B.wav')
        w = self.open()
        self.assertFalse((self.root/'Radio').exists())
        w.snap.setChecked(False)
        wave = w.wave
        QTest.mousePress(wave,Qt.LeftButton,pos=QPoint(2,8))
        QTest.mouseMove(wave,QPoint(wave.width()//5,8))
        QTest.mouseRelease(wave,Qt.LeftButton,pos=QPoint(wave.width()//5,8))
        mark = w.draft().manual[0][0]
        self.assertAlmostEqual(mark,2,delta=.03)
        w.table.selectRow(1)
        w.seek(7.5)
        w.mark_out.click()
        w.undo.click()
        self.assertIsNone(w.draft().manual)
        w.mark_out.click()
        w.table.selectRow(0)
        self.assertEqual(w.draft().manual[0][0],mark)
        w.apply.click()
        self.wait(lambda:not w.tasks)
        self.assertEqual(w.current()['segments'][0][0],mark)
        self.assertEqual(len(list((self.root/'Radio').glob('*.mp3'))),1)
        w.close()
        w = self.open()
        self.assertFalse(w.wave.snap)
        self.assertEqual(w.draft().manual[0][0],mark)
        with patch('radio.batch.read_source',side_effect=AssertionError('repeated analysis')):
            w.go.click()
            self.wait(lambda:not w.tasks)
        self.assertTrue(w.rows[0]['cached'])
        self.assertAlmostEqual(w.rows[1]['qc']['seconds'],7.5,delta=.1)
        self.assertEqual(len(list((self.root/'Radio').glob('*.mp3'))),2)
        with patch('PySide6.QtCore.QSettings',return_value=self.settings):
            self.assertTrue(process(first,use_edits=True)['cached'])
            w.reset.click()
            self.assertFalse(process(first,preview=True,use_edits=True)['manual'])

    def test_space_seek_and_pause(self):
        self.track('Band - Player.wav')
        w = self.open()
        wave = w.wave
        QTest.mouseClick(wave,Qt.LeftButton,pos=QPoint(wave.width()//2,40))
        self.assertAlmostEqual(w.cursor_seconds,5,delta=.03)
        self.assertTrue(w.player.source().isEmpty())
        QTest.keyClick(wave,Qt.Key_Space)
        self.wait(lambda:w.player.isPlaying())
        self.assertAlmostEqual(w.player.position(),5000,delta=250)
        QTest.keyClick(wave,Qt.Key_Space)
        self.assertEqual(w.player.playbackState(),QMediaPlayer.PausedState)
        QTest.mouseClick(wave,Qt.LeftButton,pos=QPoint(wave.width()//3,40))
        self.assertEqual(w.player.playbackState(),QMediaPlayer.PausedState)
        self.assertAlmostEqual(w.player.position(),3333,delta=100)
        QTest.keyClick(wave,Qt.Key_Space)
        self.wait(lambda:w.player.isPlaying())
        events = []
        w.player.playbackStateChanged.connect(events.append)
        QTest.mouseClick(wave,Qt.LeftButton,pos=QPoint(wave.width()//4,40))
        self.assertTrue(w.player.isPlaying())
        self.assertEqual(events,[])
        self.assertAlmostEqual(w.player.position(),2500,delta=100)
        self.assertAlmostEqual(w.cursor_seconds,2.5,delta=.03)
        w.edit([[6,9]])
        w.preview.click()
        self.wait(lambda:w.player.isPlaying() and not w.tasks)
        self.assertEqual(w.playing_edit,[[6,9]])
        events.clear()
        w.seek(7)
        self.assertTrue(w.player.isPlaying())
        self.assertAlmostEqual(w.player.position(),1000,delta=100)
        self.assertEqual(events,[])
        w.seek(5)
        self.wait(lambda:w.player.isPlaying())
        self.assertIsNone(w.playing_edit)
        self.assertAlmostEqual(w.player.position(),5000,delta=200)
        self.assertFalse((self.root/'Radio').exists())
        w.stop_sound()

    def test_volume_is_remembered(self):
        self.track('Band - Player.wav')
        w = self.open()
        w.audio.setMuted(False)
        self.assertEqual(w.volume.value(),100)
        self.assertAlmostEqual(w.audio.volume(),1,places=2)
        middle = w.volume.rect().center()
        QTest.mouseClick(w.volume,Qt.LeftButton,pos=middle)
        self.assertAlmostEqual(w.volume.value(),50,delta=2)
        self.assertTrue(0<w.audio.volume()<.5)  # The scale follows the ear.
        level = w.volume.value()
        w.speaker.click()
        self.assertTrue(w.audio.isMuted())
        self.assertEqual(w.volume.value(),level)
        w.volume.setValue(30)  # Moving the slider brings the sound back.
        self.assertFalse(w.audio.isMuted())
        w.table.selectRow(0)
        QTest.keyClick(w.table,Qt.Key_Space)
        self.wait(lambda:w.player.isPlaying())
        before = w.audio.volume()
        w.volume.setValue(0)
        self.assertEqual(w.audio.volume(),0)
        self.assertTrue(w.player.isPlaying())
        w.volume.setValue(30)
        self.assertEqual(w.audio.volume(),before)
        w.stop_sound()
        w.close()
        w = Window(QSettings(self.settings.fileName(),QSettings.IniFormat))
        self.addCleanup(w.close)
        self.assertEqual(w.volume.value(),30)
        self.assertEqual(w.audio.volume(),before)
        self.settings.setValue('volume','loud')
        w = Window(self.settings)
        self.addCleanup(w.close)
        self.assertTrue(0<=w.volume.value()<=100)

    def test_play_starts_at_the_radio_edit(self):
        self.track('Band - Player.wav')
        self.track('Band - Second.wav')
        w = self.open()
        w.edit([[4,9]])
        self.assertEqual(w.cursor_seconds,4)
        w.edit([[3,9]])
        w.play.click()
        self.wait(lambda:w.player.isPlaying())
        self.assertAlmostEqual(w.player.position(),3000,delta=250)
        w.media_ready(QMediaPlayer.MediaStatus.EndOfMedia)
        self.assertEqual(w.cursor_seconds,3)
        w.stop_sound()
        w.seek(6)
        w.edit([[2,9]])
        self.assertEqual(w.cursor_seconds,6)
        w.table.selectRow(1)
        w.table.selectRow(0)
        self.assertEqual(w.cursor_seconds,2)
        w.stop_sound()

    def test_home_folder_is_shared_by_both_pickers(self):
        w = Window(self.settings)
        with patch('radio.gui.QFileDialog.getExistingDirectory',return_value=str(self.root)):
            w.home_button.click()
        self.assertFalse(w.tasks)
        w.close()
        w = Window(QSettings(self.settings.fileName(),QSettings.IniFormat))
        self.addCleanup(w.close)
        with patch('radio.gui.QFileDialog.getOpenFileNames',return_value=([],'')) as files:
            w.open_file.click()
            self.assertEqual(files.call_args.args[2],str(self.root))
        with patch('radio.gui.QFileDialog.getExistingDirectory',return_value='') as folder:
            w.open_dir.click()
            self.assertEqual(folder.call_args.args[2],str(self.root))
            w.home_button.click()
        self.assertEqual(w.home_folder(),str(self.root))
        self.settings.setValue('homeFolder',str(self.root/'gone'))
        self.assertNotEqual(w.home_folder(),str(self.root/'gone'))

    def test_queue_export_during_analysis(self):
        path = self.track('Band - Fast.wav')
        w = self.open()
        w.edit([[.25,8.75]])
        w.target.setCurrentIndex(0)
        self.assertEqual(w.busy,'analyze')
        w.go.click()
        self.wait(lambda:not w.tasks)
        self.assertEqual(w.current()['segments'],[[.25,8.75]])
        self.assertTrue(Path(w.current()['output']).exists())
        self.assertEqual(w.current()['key'][-1]['target'],180)
        path.touch()
        w.reanalyze()
        self.wait(lambda:not w.tasks)
        self.assertIsNone(w.draft().manual)

    def test_skip_tracks_and_remember_selection_during_analysis(self):
        self.track('Band - A.wav')
        self.track('Band - B.wav')
        w = self.open()
        self.assertEqual(w.included,{0,1})
        w.table.item(0,0).setCheckState(Qt.Unchecked)
        self.assertEqual(w.included,{1})
        self.assertFalse(w.apply.isEnabled())
        w.target.setCurrentIndex(3)
        w.go.click()
        self.wait(lambda:not w.tasks)
        self.assertEqual(w.included,{1})
        self.assertNotIn('output',w.rows[0])
        self.assertEqual([x.stem for x in (self.root/'Radio').glob('*.mp3')],['Band - B'])
        w.all_tracks.click()
        self.assertEqual(w.included,{0,1})
        w.all_tracks.click()
        self.assertFalse(w.go.isEnabled())
        self.assertFalse(w.apply.isEnabled())
        w.all_tracks.click()
        self.assertTrue(w.go.isEnabled())

    def test_delete_key_takes_a_track_off_the_list(self):
        for name in 'ABC':
            self.track(f'Band - {name}.wav')
        w = self.open()
        w.table.selectRow(2)
        w.edit([[2,7]])
        w.table.item(0,0).setCheckState(Qt.Unchecked)
        w.table.selectRow(1)
        w.table.setFocus()
        QTest.keyClick(w.table,Qt.Key_Delete)
        self.assertEqual([p.stem for p in w.paths],['Band - A','Band - C'])
        self.assertEqual(w.table.rowCount(),2)
        self.assertEqual(w.included,{1})
        self.assertEqual(w.count.text(),'Выбрано 1 из 2')
        # The next track takes the place of the removed one with its own edit.
        self.assertEqual(w.table.currentRow(),1)
        self.assertEqual(w.title.text(),w.table.item(1,0).text())
        self.assertEqual(w.draft().manual,[[2,7]])
        self.assertEqual(w.wave.report['segments'],[[2,7]])
        w.go.click()
        QTest.keyClick(w.table,Qt.Key_Delete)  # Ignored during an export.
        self.assertEqual(len(w.paths),2)
        self.wait(lambda:not w.tasks)
        self.assertEqual([x.stem for x in (self.root/'Radio').glob('*.mp3')],['Band - C'])
        QTest.keyClick(w.table,Qt.Key_Delete)
        self.assertEqual(w.table.currentRow(),0)
        QTest.keyClick(w.table,Qt.Key_Delete)
        self.assertFalse(w.paths or w.rows or w.drafts or w.included)
        self.assertTrue(w.empty.isVisible())
        self.assertFalse(w.library.isVisible())
        QTest.keyClick(w,Qt.Key_Delete)
        self.assertTrue(all((self.root/f'Band - {x}.wav').exists() for x in 'ABC'))
        w.load([self.root])
        self.wait(lambda:not w.tasks)
        self.assertEqual(len(w.rows),3)
        self.assertEqual(w.drafts[2].manual,[[2,7]])

    def test_delete_during_analysis(self):
        for name in 'ABCDEF':
            self.track(f'Band - {name}.wav')
        w = Window(self.settings)
        self.addCleanup(w.close)
        w.show()
        seen = []
        def slow(path,**options):
            seen.append(path.stem)
            time.sleep(.2)
            return process(path,**options)
        with patch('radio.batch.process',slow), patch('radio.batch.WORKERS',1), \
                patch('radio.gui.run',lambda *a,**k:run(*a,jobs=1,**k)):
            w.load([self.root])
            self.wait(lambda:w.busy=='analyze')
            for row in (5,0):  # One is still waiting, the other is being analysed.
                w.table.selectRow(row)
                w.remove_track()
            self.assertEqual(w.progress.maximum(),4)
            self.wait(lambda:not w.tasks)
        self.assertNotIn('Band - F',seen)
        self.assertEqual([p.stem for p in w.paths],[f'Band - {x}' for x in 'BCDE'])
        self.assertEqual(sorted(w.rows),[0,1,2,3])
        for i,p in enumerate(w.paths):
            self.assertEqual(Path(w.rows[i]['source']),p)
            self.assertEqual(w.table.item(i,0).text(),p.stem)
        w.load([self.root])
        self.wait(lambda:w.busy=='analyze')
        while w.paths:
            w.remove_track() if w.table.currentRow()>=0 else w.table.selectRow(0)
        self.wait(lambda:not w.tasks)
        self.assertFalse(w.rows or w.busy)
        self.assertGreater(w.progress.maximum(),0)
        self.assertTrue(w.empty.isVisible())

    def test_failed_search_keeps_the_queue(self):
        self.track('Band - A.wav')
        w = self.open()
        w.edit([[2,7]])
        before = w.rows[0]
        cover = self.root/'cover.jpg'
        cover.write_bytes(b'x')
        with patch('radio.gui.run',side_effect=AssertionError('repeated analysis')):
            w.load([cover])
            self.wait(lambda:not w.tasks)
        self.assertIs(w.rows[0],before)
        self.assertEqual(w.draft().manual,[[2,7]])
        self.assertFalse(w.busy)
        # A cover next to the tracks is skipped without rejecting the drop.
        w.load([cover,self.root/'Band - A.wav'])
        self.wait(lambda:not w.tasks)
        self.assertEqual([p.stem for p in w.paths],['Band - A'])

    def test_failed_export_can_be_retried(self):
        self.track('Band - A.wav')
        w = self.open()
        with patch('radio.batch.render',side_effect=OSError('disk full')):
            w.apply.click()
            self.wait(lambda:not w.tasks)
        self.assertEqual(w.table.item(0,4).text(),'Ошибка')
        self.assertIn('disk full',w.facts.text())
        self.assertTrue(w.apply.isEnabled())
        w.apply.click()
        self.wait(lambda:not w.tasks)
        self.assertNotIn('error',w.current())
        self.assertTrue(Path(w.current()['output']).exists())

    def test_stop_and_continue_analysis(self):
        for name in 'ABCDEF':
            self.track(f'Band - {name}.wav')
        w = Window(self.settings)
        self.addCleanup(w.close)
        w.show()
        def slow(path,**options):
            time.sleep(.15)
            return process(path,**options)
        with patch('radio.batch.process',slow):
            w.load([self.root])
            self.wait(lambda:w.busy=='analyze')
            w.halt.click()
            self.wait(lambda:not w.tasks)
        done = dict(w.rows)
        self.assertLess(len(done),6)
        self.assertEqual(w.halt.text(),'Продолжить анализ')
        self.assertTrue(w.halt.isVisible())
        w.halt.click()
        self.wait(lambda:not w.tasks)
        self.assertEqual(len(w.rows),6)
        self.assertTrue(all(w.rows[i] is r for i,r in done.items()))
        self.assertFalse(w.halt.isVisible())

    def test_window_size_is_remembered(self):
        w = Window(self.settings)
        screen = w.screen().availableGeometry()
        self.assertGreaterEqual(w.width(),min(1600,round(screen.width()*.88)))
        w.resize(1100,700)
        w.close()
        w = Window(self.settings)
        self.addCleanup(w.close)
        self.assertEqual((w.width(),w.height()),(1100,700))

    def test_old_split_draft_falls_back_to_one_editable_range(self):
        path = self.track('Band - Old.wav')
        stat = path.stat()
        self.settings.setValue(draft_key(path),json.dumps(
            dict(stamp=[stat.st_size,stat.st_mtime_ns],segments=[[0,3],[6,10]])))
        w = self.open()
        self.assertIsNone(w.draft().manual)
        self.assertEqual(w.wave.report['segments'],[[0.,10.]])
        w.snap.setChecked(False)
        w.seek(1.5)
        w.mark_in.click()
        self.assertEqual(w.wave.report['segments'],[[1.5,10.]])

    def test_silence_mode_does_not_destroy_manual_edits(self):
        self.track('Band - Test.wav')
        w = self.open()
        w.edit([[2,7]])
        w.trim.click()
        self.wait(lambda:not w.tasks)
        self.assertFalse(w.wave.editable)
        self.assertEqual(w.wave.report['segments'],[[0.,10.]])
        w.go.click()
        self.wait(lambda:not w.tasks)
        self.assertEqual(w.current()['segments'],[[0.,10.]])
        w.trim.click()
        self.wait(lambda:not w.tasks)
        self.assertEqual(w.wave.report['segments'],[[2,7]])

    def test_automatic_update_waits_for_loaded_tracks(self):
        self.track('Band - Test.wav')
        w = self.open()
        with patch('radio.gui.update.check',return_value={'tag_name':'v9.0.0'}), \
                patch('radio.gui.update.prepare',return_value=self.root), \
                patch('radio.gui.update.start_worker') as start:
            w.check_update(True)
            self.wait(lambda:not w.tasks)
            start.assert_not_called()
            self.assertEqual(w.staged_update,self.root)
            w.close()
            start.assert_called_once_with(self.root,False)

    def test_update_is_found_after_a_failed_check(self):
        w = Window(self.settings)
        self.addCleanup(w.close)
        answers = [OSError('offline'),None,{'tag_name':'v9.0.0'}]
        with patch('radio.gui.update.check',side_effect=answers) as check, \
                patch('radio.gui.update.prepare',return_value=self.root), \
                patch('radio.gui.update.start_worker') as start:
            w.recheck.setInterval(20)
            w.recheck.start()
            self.wait(lambda:start.called and not w.tasks)
            start.assert_called_once_with(self.root,True)
            self.assertEqual(check.call_count,3)

    def test_automatic_update_restarts_idle_window(self):
        w = Window(self.settings)
        self.addCleanup(w.close)
        with patch('radio.gui.update.check',return_value={'tag_name':'v9.0.0'}), \
                patch('radio.gui.update.prepare',return_value=self.root), \
                patch('radio.gui.update.start_worker') as start:
            w.check_update(True)
            self.wait(lambda:not w.tasks)
            start.assert_called_once_with(self.root,True)
