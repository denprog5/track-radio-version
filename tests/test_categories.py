import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QMimeData,QPointF,QSettings,Qt,QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from main import verify
from radio import categories
from radio.audio import ffmpeg, inspect
from radio.batch import process, sidecar
from radio.gui import CATEGORY, CategoryDialog, Window


class Categories(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.radio = self.root/'Radio'
        self.settings = QSettings(str(self.root/'editor.ini'),QSettings.IniFormat)

    def track(self,name):
        path = self.root/name
        ffmpeg('-v','error','-f','lavfi','-i','sine=frequency=550:duration=6',path)
        return path

    def wait(self,w):
        deadline = time.monotonic()+12
        while w.tasks and time.monotonic()<deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.app.processEvents()
        self.assertFalse(w.tasks)

    def open(self):
        w = Window(self.settings)
        self.addCleanup(w.close)
        w.show()
        w.activateWindow()
        w.load([self.root])
        self.wait(w)
        w.table.selectRow(0)
        return w

    def files(self):
        return sorted(p.relative_to(self.radio).as_posix() for p in self.radio.rglob('*.mp3'))

    def test_names(self):
        for name in ('Рок','Неформат','Drum & Bass','90-е'):
            self.assertIsNone(categories.problem(name,['Утреннее']))
        for name in ('',' ','Рок/Поп','..','../x','C:','x.','CON','nul.txt','radio','утреннее','x'*61):
            self.assertTrue(categories.problem(name,['Утреннее']),name)
        path = self.root/'x.mp3'
        categories.save(self.settings,{'a':'Рок','b':'Утреннее, 7:00'.replace(':','-')})
        categories.assign(self.settings,path,'a')
        fresh = QSettings(self.settings.fileName(),QSettings.IniFormat)
        names = categories.load(fresh)
        self.assertEqual(names,{'a':'Рок','b':'Утреннее, 7-00'})
        self.assertEqual(categories.assigned(fresh,path,names),'a')
        self.assertEqual(categories.assigned(fresh,path,{}),'')
        for broken in ('{','[1]','null',json.dumps([['a','../x']])):
            self.settings.setValue('categories',broken)
            self.assertEqual(categories.load(self.settings),{})

    def test_result_moves_between_folders(self):
        path = self.track('Band - A.wav')
        with self.assertRaises(ValueError):
            process(path,category='../x')
        first = process(path,category='Рок')
        self.assertEqual(self.files(),['Рок/Band - A.mp3'])
        self.assertEqual(first['category'],'Рок')
        self.assertTrue(process(path,category='Рок')['cached'])
        # Another track with the same name already occupies the next folder.
        (self.radio/'Поп').mkdir()
        (self.radio/'Поп'/'Band - A.mp3').write_bytes(b'x')
        with patch('radio.batch.render',side_effect=AssertionError('repeated export')):
            second = process(path,category='Поп')
            self.assertTrue(second['cached'])
            self.assertEqual((self.radio/'Поп'/'Band - A.mp3').read_bytes(),b'x')
            self.assertFalse(Path(first['output']).exists() or sidecar(Path(first['output'])).exists())
            self.assertEqual(verify(sidecar(Path(second['output'])),inspect)['output'],second['output'])
            third = process(path,category='')
            self.assertEqual(third['output'],str(self.radio/'Band - A.mp3'))
            self.assertEqual(json.loads(sidecar(Path(third['output'])).read_text('utf-8'))['category'],'')
            process(path,category='рок')
            self.assertTrue(process(path,category='Рок')['cached'])  # Only the case differs.
        self.assertEqual(len(self.files()),2)
        # A failed report must not leave the music in the new folder.
        with patch('radio.batch.save_report',side_effect=OSError('disk full')), self.assertRaises(OSError):
            process(path,category='Джаз')
        self.assertTrue(process(path,category='Рок')['cached'])
        # A run that knows nothing about categories does not move anything.
        process(path)
        self.assertEqual(len(self.files()),3)

    def test_window_sorts_tracks(self):
        for name in 'ABC':
            self.track(f'Band - {name}.wav')
        w = self.open()
        self.assertEqual([w.table.item(i,CATEGORY).text() for i in range(3)],['Radio']*3)
        def fill(dialog):
            for name in ('Неформат','Утреннее'):
                dialog.name.setText(name)
                QTest.keyClick(dialog.name,Qt.Key_Return)
            self.assertFalse(dialog.isHidden() and dialog.result())
            dialog.accept()
            return dialog.result()
        with patch.object(CategoryDialog,'exec',fill):
            w.sort_button.click()
        self.assertEqual(list(w.categories.values()),['Неформат','Утреннее'])
        def choose(row,text):
            w.table.selectRow(row)
            next(a for a in w.category_menu().actions() if a.text().split('\t')[0]==text).trigger()
        choose(0,'Неформат')
        choose(1,'Утреннее')
        bold = [a.text() for a in w.category_menu().actions() if a.font().bold()]
        self.assertEqual(bold,['Утреннее\t2'])
        w.table.selectRow(0)
        w.go.click()
        w.pick_category(0)  # Ignored during an export.
        self.wait(w)
        self.assertEqual(self.files(),['Band - C.mp3','Неформат/Band - A.mp3','Утреннее/Band - B.mp3'])
        self.assertFalse(w.apply.isEnabled())
        # A finished file follows its category at once, and an empty folder disappears.
        with patch('radio.gui.recategorize',side_effect=PermissionError('busy')):
            choose(0,'Утреннее')
        self.assertEqual(w.table.item(0,4).text(),'Сменить папку')
        self.assertTrue(w.apply.isEnabled())
        choose(0,'Утреннее')
        self.assertNotEqual(w.table.item(0,4).text(),'Сменить папку')
        self.assertFalse(w.apply.isEnabled())
        self.assertEqual(self.files(),['Band - C.mp3','Утреннее/Band - A.mp3','Утреннее/Band - B.mp3'])
        self.assertFalse((self.radio/'Неформат').exists())
        saved = verify(sidecar(Path(w.rows[0]['output'])),inspect)
        self.assertNotIn('error',saved)
        # It also moves while its result is playing and after the borders have changed.
        w.preview.click()
        deadline = time.monotonic()+5
        while not w.player.isPlaying() and time.monotonic()<deadline:
            self.app.processEvents()
        self.assertTrue(w.player.isPlaying())
        choose(0,'Неформат')
        self.assertIn('Неформат/Band - A.mp3',self.files())
        w.edit([[1,5]])
        choose(0,'Утреннее')
        w.undo.click()
        self.assertTrue(w.saved(0))
        self.assertEqual(self.files(),['Band - C.mp3','Утреннее/Band - A.mp3','Утреннее/Band - B.mp3'])
        w.close()
        # The next start remembers the list and the folder of each track.
        w = self.open()
        self.assertEqual([w.table.item(i,CATEGORY).text() for i in range(3)],['Утреннее','Утреннее','Radio'])
        key = next(k for k,v in w.categories.items() if v=='Утреннее')
        def rename(dialog):
            dialog.list.item(1).setText('Вечер')
            dialog.accept()
            return True
        with patch.object(CategoryDialog,'exec',rename):
            w.sort_button.click()
        self.assertEqual(w.categories[key],'Вечер')
        self.assertEqual(w.table.item(0,CATEGORY).text(),'Вечер')
        choose(1,'Radio')
        w.go.click()
        self.wait(w)
        self.assertEqual(self.files(),['Band - B.mp3','Band - C.mp3','Вечер/Band - A.mp3'])
        with patch('PySide6.QtCore.QSettings',return_value=self.settings):
            self.assertTrue(process(w.paths[0],use_edits=True)['cached'])
        def remove(dialog):
            dialog.list.setCurrentRow(1)
            dialog.delete.click()
            dialog.accept()
            return True
        with patch.object(CategoryDialog,'exec',remove):
            w.sort_button.click()
        self.assertEqual(w.table.item(0,CATEGORY).text(),'Radio')

    def test_dialog_keeps_wrong_names_out(self):
        dialog = CategoryDialog({'a':'Рок','b':'Поп'})
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        dialog.name.setText('рок')
        dialog.done_button.click()
        self.assertTrue(dialog.isVisible())
        self.assertIn('уже есть',dialog.note.text())
        dialog.name.clear()
        dialog.list.item(1).setText('Рок')
        self.assertEqual(dialog.names(),{'a':'Рок','b':'Поп'})
        dialog.list.item(1).setText(' Поп-рок ')
        dialog.name.setText('Джаз')  # Typed, but not added with the button.
        dialog.done_button.click()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(list(dialog.names().values()),['Рок','Поп-рок','Джаз'])

    def test_new_category_goes_to_the_track(self):
        self.track('Band - A.wav')
        w = self.open()
        def fill(dialog):
            dialog.name.setText('Рок & ролл')
            dialog.accept()
            return True
        with patch.object(CategoryDialog,'exec',fill):
            w.category_menu().actions()[-1].trigger()
        self.assertEqual(w.table.item(0,CATEGORY).text(),'Рок & ролл')
        with patch.object(CategoryDialog,'exec',return_value=False):
            w.category_menu().actions()[-1].trigger()
        self.assertEqual(w.table.item(0,CATEGORY).text(),'Рок & ролл')

    def test_several_tracks_by_mouse_and_digits(self):
        for name in 'ABCD':
            self.track(f'Band - {name}.wav')
        categories.save(self.settings,{'a':'Рок','b':'Поп'})
        w = self.open()
        table = w.table
        def click(row,column,modifier=Qt.NoModifier):
            QTest.mouseClick(table.viewport(),Qt.LeftButton,modifier,
                             table.visualItemRect(table.item(row,column)).center())
        shown = lambda:[table.item(i,CATEGORY).text() for i in range(table.rowCount())]
        click(0,1)
        click(2,1,Qt.ShiftModifier)
        with patch('radio.gui.Choices.exec') as menu:
            click(1,CATEGORY)  # The selection stays.
            self.assertEqual(len(w.chosen()),3)
            QTest.keyClick(table,Qt.Key_2)
            self.assertEqual(shown(),['Поп','Поп','Поп','Radio'])
            click(3,CATEGORY)  # Another row is selected first.
            self.assertEqual(menu.call_count,2)
        self.assertEqual(w.chosen(),[w.paths[3]])
        QTest.keyClick(table,Qt.Key_1)
        QTest.keyClick(table,Qt.Key_9)
        self.assertEqual(shown(),['Поп','Поп','Поп','Рок'])
        self.assertEqual(w.chosen(),[w.paths[3]])  # There is nothing after the last one.
        click(1,1)
        QTest.keyClick(table,Qt.Key_0)
        self.assertEqual(shown(),['Поп','Radio','Поп','Рок'])
        self.assertEqual(w.title.text(),'Band - C')  # On to the next track.
        click(1,1)
        menu = w.category_menu()
        menu.show()
        QTest.keyClick(menu,Qt.Key_1)
        self.assertFalse(menu.isVisible())
        self.assertEqual(shown()[1],'Рок')
        w.activateWindow()
        QTest.keyClick(table,Qt.Key_Up)
        self.assertEqual(w.title.text(),'Band - A')
        QTest.keyClick(table,Qt.Key_Down)
        QTest.keyClick(table,Qt.Key_0)
        w.table.item(3,0).setCheckState(Qt.Unchecked)
        click(0,1)
        click(2,1,Qt.ControlModifier)
        QTest.keyClick(table,Qt.Key_Delete)
        self.assertEqual([p.stem for p in w.paths],['Band - B','Band - D'])
        self.assertEqual(shown(),['Radio','Рок'])
        self.assertEqual(w.included,{0})
        self.assertEqual(sorted(w.rows),[0,1])
        self.assertEqual(Path(w.rows[1]['source']),w.paths[1])

    def tab(self,w,name):
        found = [i for i in range(w.tabs.count()) if w.tabs.tabText(i).split('  ')[0]==name]
        w.tabs.setCurrentIndex(found[0])

    def labels(self,w):
        return [w.tabs.tabText(i) for i in range(w.tabs.count())] if w.tabs.isVisible() else []

    def test_filter_limits_everything_to_one_category(self):
        for name in 'ABCDE':
            self.track(f'Band - {name}.wav')
        categories.save(self.settings,{'a':'Рок','b':'Поп'})
        w = self.open()
        self.assertEqual(self.labels(w),[])
        w.set_category([w.paths[1],w.paths[3]],'a')
        self.assertEqual(self.labels(w),['Все  5','Radio  3','Рок  2'])
        seen = lambda:[p.stem[-1] for i,p in enumerate(w.paths) if not w.table.isRowHidden(i)]
        self.tab(w,'Рок')
        self.assertEqual(seen(),['B','D'])
        self.assertEqual(w.title.text(),'Band - B')  # A hidden track does not stay open.
        self.assertEqual(w.count.text(),'Выбрано 2 из 2')
        w.all_tracks.click()
        self.assertEqual(w.included,{0,2,4})
        self.assertFalse(w.go.isEnabled())
        w.all_tracks.click()
        w.go.click()
        self.assertTrue(w.go.isEnabled())
        self.wait(w)
        self.assertEqual(self.files(),['Рок/Band - B.mp3','Рок/Band - D.mp3'])
        # Hidden rows inside a range are left alone.
        w.table.selectAll()
        self.assertEqual(w.chosen(),[w.paths[1],w.paths[3]])
        w.remove_track()
        self.assertEqual(seen(),['A','C','E'])  # The empty category gives way to the whole list.
        self.assertEqual(self.labels(w),[])
        self.assertEqual(sorted(w.rows),[0,1,2])
        # Sorting a filtered list takes the tracks away one by one.
        w.set_category([w.paths[0]],'b')
        self.tab(w,'Radio')
        self.assertEqual(w.title.text(),'Band - C')
        QTest.keyClick(w.table,Qt.Key_1)
        self.assertEqual((seen(),w.title.text()),(['E'],'Band - E'))
        QTest.keyClick(w.table,Qt.Key_1)
        self.assertEqual(seen(),['A','C','E'])
        self.assertEqual(self.labels(w),['Все  3','Рок  2','Поп  1'])

    def test_queued_export_keeps_its_filter(self):
        for name in 'AB':
            self.track(f'Band - {name}.wav')
        categories.save(self.settings,{'a':'Рок'})
        w = self.open()
        w.set_category([w.paths[1]],'a')
        self.tab(w,'Рок')
        w.reanalyze()
        w.go.click()
        self.tab(w,'Все')
        self.assertEqual(w.go.text(),'Отменить экспорт')
        self.wait(w)
        self.assertEqual(self.files(),['Рок/Band - B.mp3'])
        w.reanalyze()
        w.go.click()
        self.tab(w,'Рок')
        w.table.item(1,0).setCheckState(Qt.Unchecked)
        self.assertTrue(w.queued and w.go.isEnabled())
        self.wait(w)
        self.assertEqual(self.files(),['Band - A.mp3','Рок/Band - B.mp3'])

    def test_next_track_keeps_playing(self):
        for name in 'ABC':
            self.track(f'Band - {name}.wav')
        categories.save(self.settings,{'a':'Рок'})
        w = self.open()
        w.audio.setMuted(True)
        def playing(source):
            deadline = time.monotonic()+8
            while not (w.player.isPlaying() and source(w.player.source().toLocalFile())):
                self.assertLess(time.monotonic(),deadline)
                self.app.processEvents()
                time.sleep(.01)
        w.play.click()
        playing(lambda p:p.endswith('A.wav'))
        QTest.keyClick(w.table,Qt.Key_1)
        playing(lambda p:p.endswith('B.wav'))
        w.preview.click()
        playing(lambda p:p.endswith('.mp3'))
        QTest.keyClick(w.table,Qt.Key_1)
        playing(lambda p:p.endswith('.mp3'))
        self.assertEqual(w.title.text(),'Band - C')
        self.assertIsNotNone(w.playing_edit)
        w.stop_sound()
        w.table.selectRow(0)
        QTest.keyClick(w.table,Qt.Key_0)
        self.assertEqual(w.title.text(),'Band - B')
        self.assertFalse(w.player.isPlaying() or w.rendering)
        self.wait(w)

    def test_drop_shows_what_will_happen(self):
        path = self.track('Band - A.wav')
        cover = self.root/'cover.jpg'
        cover.write_bytes(b'x')
        w = Window(self.settings)
        self.addCleanup(w.close)
        w.show()
        def drag(*paths):
            data = QMimeData()
            data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
            event = Mock(mimeData=lambda:data)
            w.dragEnterEvent(event)
            return event.acceptProposedAction.called,w.drop.isVisible(),data
        self.assertEqual(drag(cover)[:2],(False,False))
        self.assertEqual(drag(cover,path)[:2],(True,True))
        self.assertEqual(w.drop.text(),'Открыть')
        w.dragLeaveEvent(None)
        self.assertFalse(w.drop.isVisible())
        data = drag(self.root)[2]
        w.dropEvent(QDropEvent(QPointF(50,50),Qt.CopyAction,data,Qt.LeftButton,Qt.NoModifier))
        self.assertFalse(w.drop.isVisible())
        self.wait(w)
        self.assertEqual(w.paths,[path])
        drag(path)
        self.assertEqual(w.drop.text(),'Заменить список')
