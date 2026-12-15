import sys
import tempfile
import time
import unittest
from pathlib import Path


@unittest.skipUnless(sys.platform == 'win32','Windows desktop')
class WindowTest(unittest.TestCase):
    def test_batch_from_window(self):
        from radio.gui import Window, QApplication, QSettings, ffmpeg
        app = QApplication.instance() or QApplication([])
        def wait():
            deadline = time.monotonic()+15
            while window.tasks and time.monotonic()<deadline:
                app.processEvents()
                time.sleep(.01)
            self.assertFalse(window.tasks)
        with tempfile.TemporaryDirectory() as folder:
            window = Window(QSettings(str(Path(folder)/'editor.ini'),QSettings.IniFormat))
            source = Path(folder)/'Group - Track.wav'
            ffmpeg('-v','error','-f','lavfi','-i','sine=frequency=320:duration=5',source)
            window.load([folder])
            wait()
            self.assertEqual(len(window.paths),1)
            window.go.click()
            wait()
            self.assertEqual(window.current()['qc']['bitrate'],320000)
            self.assertFalse(window.card.isHidden())
            self.assertFalse(window.apply.isEnabled())
            self.assertTrue(window.play.isEnabled())
            self.assertEqual(window.wave.region_at(window.wave.width()/2)['kind'],'main')
            self.assertFalse(window.wave.grab().isNull())
            window.close()
