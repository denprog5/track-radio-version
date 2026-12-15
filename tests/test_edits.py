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
from radio.batch import process
from radio.editing import moved,output_to_source,source_to_output
from radio.gui import Window


class Editing(unittest.TestCase):
    def test_move_clamps_and_snap(self):
        source = [[20,90],[110,285]]
        self.assertEqual(moved(source,(0,0),4,500,[0,10,20])[0],[0,90])
        self.assertEqual(moved(source,(0,0),4.8,500)[0],[4.8,90])
        self.assertLess(moved(source,(0,1),120,500)[0][1],110)
        self.assertEqual(moved(source,(1,1),500,500)[1],[110,340])
        self.assertEqual(output_to_source(source,70),110)
        self.assertEqual(output_to_source(source,75),115)
        self.assertEqual(source_to_output(source,115),75)
        self.assertIsNone(source_to_output(source,95))
        self.assertEqual(source,[[20,90],[110,285]])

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
        w.edit([[1,4],[6,9]])
        w.preview.click()
        self.wait(lambda:w.player.isPlaying() and not w.tasks)
        self.assertEqual(w.playing_edit,[[1,4],[6,9]])
        events.clear()
        w.seek(7)
        self.assertTrue(w.player.isPlaying())
        self.assertAlmostEqual(w.player.position(),4000,delta=100)
        self.assertEqual(events,[])
        w.seek(5)
        self.wait(lambda:w.player.isPlaying())
        self.assertIsNone(w.playing_edit)
        self.assertAlmostEqual(w.player.position(),5000,delta=200)
        self.assertFalse((self.root/'Radio').exists())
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

    def test_automatic_update_restarts_idle_window(self):
        w = Window(self.settings)
        self.addCleanup(w.close)
        with patch('radio.gui.update.check',return_value={'tag_name':'v9.0.0'}), \
                patch('radio.gui.update.prepare',return_value=self.root), \
                patch('radio.gui.update.start_worker') as start:
            w.check_update(True)
            self.wait(lambda:not w.tasks)
            start.assert_called_once_with(self.root,True)
