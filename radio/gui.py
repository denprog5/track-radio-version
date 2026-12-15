import os
from pathlib import Path
import sys
import tempfile
import threading

from PySide6.QtCore import Qt, QThread, Signal, QRectF, QUrl, QSettings, QStandardPaths
from PySide6.QtGui import QColor, QPainter, QIcon, QPixmap, QShortcut, QKeySequence
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QLabel, QPushButton, QHBoxLayout,
    QVBoxLayout, QFileDialog, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QComboBox, QProgressBar, QMessageBox, QFrame, QCheckBox)

from . import VERSION
from .audio import ffmpeg, fades, render
from .batch import discover, run
from .editing import Draft, points, moved, output_to_source, source_to_output
from . import update

MINT = '#7cefc3'
GOLD = '#ffc386'
DIM = '#90979f'
STYLE = """
* { font-family: "Segoe UI"; font-size: 14px; color: #f3f5f6; }
QMainWindow, QWidget#main { background: #101113; }
QFrame#card, QTableWidget { background: #191b1e; border: 1px solid #2a2d32; border-radius: 14px; }
QLabel#brand { font-size: 20px; font-weight: 700; }
QLabel#heading { font-size: 26px; font-weight: 600; }
QLabel#muted, QCheckBox { color: #a4abb4; font-size: 13px; }
QCheckBox::indicator { width:14px; height:14px; background:#26292e; border:1px solid #536161; border-radius:5px; }
QCheckBox::indicator:checked { background:#7cefc3; border:2px solid #29493e; }
QPushButton, QComboBox { background: #26292e; border: 1px solid #34383e; padding: 9px 16px; border-radius: 9px; font-weight: 600; }
QPushButton:hover, QComboBox:hover { background: #30343a; }
QFrame#card QPushButton, QFrame#card QComboBox { padding: 7px 11px; }
QPushButton#primary { background: #7cefc3; color: #10251c; border: none; padding: 11px 22px; }
QPushButton#primary:hover { background: #9ef6d4; }
QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled { background: #202226; color: #626770; }
QComboBox QAbstractItemView { background:#24272c; selection-background-color:#35524a; }
QComboBox::drop-down { border:none; width:19px; }
QTableWidget { outline:none; padding: 6px; selection-background-color:#253732; }
QTableWidget::item { padding: 0 10px; border: none; }
QHeaderView::section { color:#979da6; background:#191b1e; border:none; padding:10px; font-size:12px; }
QScrollBar:vertical { width:8px; background:#191b1e; }
QScrollBar::handle:vertical { background:#414850; border-radius:4px; min-height:20px; }
QProgressBar { background:#272a2f; border:0; border-radius:2px; }
QProgressBar::chunk { background:#7cefc3; border-radius:2px; }
QToolTip, QMessageBox, QMessageBox QLabel { color:#f3f5f6; background:#222529; }
"""
ROLES = {'main':('Основа','#a4abb4'), 'intro':('Вступление','#97b4ca'),
         'outro':('Финал','#97b4ca'), 'drum_intro':('Отбивка','#f5bd84'),
         'drum_outro':('Отбивка','#f5bd84'), 'breakdown':('Яма','#ac9afd'),
         'transition':('Переход','#d3acdb'), 'break':('Брейк','#79aaff'),
         'buildup':('Разгон','#ff987e'), 'drop':('Дроп',MINT)}
REASONS = dict(edge_silence='Тишина на краю',clipped_drop='Срезан дроп',no_drop_kept='Дроп вне монтажа',
               short_source='Короткий оригинал',too_short='Слишком коротко',long_edit='Длинная версия',
               weak_beat='Нестабильный ритм',missed_highlights='Часть пиков вне монтажа',
               strongest_omitted='Пик вне монтажа',weak_edges='Проверить края',
               missing_artist='Нет исполнителя',silence='Есть пауза',peak_over_0='Пик выше 0 dBTP',low_level='Низкий уровень')


def stamp(seconds):
    m,s = divmod(round(seconds),60)
    return f'{m}:{s:02d}'


def precise(seconds):
    minutes,tenths = divmod(round(seconds*10),600)
    return f'{minutes}:{tenths//10:02d}.{tenths%10}'


def label(text, name='muted'):
    w = QLabel(text)
    w.setObjectName(name)
    return w


def button(text, fn, primary=False):
    w = QPushButton(text)
    w.setCursor(Qt.PointingHandCursor)
    w.clicked.connect(fn)
    if primary:
        w.setObjectName('primary')
    return w


def logo():
    pix = QPixmap(96,96)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(MINT))
    p.drawRoundedRect(0,0,96,96,24,24)
    p.setBrush(QColor('#10251c'))
    for i,h in enumerate([20,42,66,34,48]):
        p.drawRoundedRect(14+i*15,(96-h)//2,9,h,4,4)
    p.end()
    return pix


class Wave(QWidget):
    clicked = Signal(float)
    editing = Signal(object)
    edited = Signal(object)
    report = None
    cursor = None
    drag = None
    snap = True
    editable = True
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(128)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        w,h = self.width(),self.height()-30
        r = self.report
        if not r:
            return
        values = r['waveform']
        ranges = [(a/r['duration'], b/r['duration']) for a,b in r['segments']]
        for a,b in ranges:
            p.setBrush(QColor('#20332e'))
            p.drawRoundedRect(QRectF(w*a,0,w*(b-a),h),6,6)
        for i,v in enumerate(values):
            t = (i+.5)/len(values)
            height = max(3, h*v/105)
            p.setBrush(QColor(MINT if any(a<=t<=b for a,b in ranges) else '#4c5158'))
            p.drawRoundedRect(QRectF(t*w,(h-height)/2,max(1,w/len(values)*.69),height),1,1)
        for pair in ranges:
            for side,t in enumerate(pair):
                x = min(w-2,max(0,t*w))
                p.fillRect(QRectF(x,0,2,h),QColor(MINT))
                handle = min(w-11,max(0,x-9*side))
                p.setBrush(QColor(MINT))
                p.drawRoundedRect(QRectF(handle,0,11,22),3,3)
                p.fillRect(QRectF(handle+5,6,1,10),QColor('#153931'))
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        for row in r.get('structure',[]):
            name,tint = ROLES[row['kind']]
            x = w*row['start']/r['duration']
            width = w*(row['end']-row['start'])/r['duration']
            p.fillRect(QRectF(x,h+5,max(1,width-2),4),QColor(tint))
            if width < p.fontMetrics().horizontalAdvance(name)+2:
                name = {'drop':'Д','breakdown':'Я','transition':'П','buildup':'↗','drum_intro':'Бит',
                        'drum_outro':'Бит','break':'Б'}.get(row['kind'],'')
            if name and width >= p.fontMetrics().horizontalAdvance(name)+2:
                p.setPen(QColor(tint))
                p.drawText(QRectF(x,h+10,width,18),Qt.AlignCenter,name)
        if self.cursor is not None:
            p.fillRect(int(self.cursor*w),0,2,h,QColor('white'))
        p.end()

    def region_at(self,x):
        if self.report:
            t = self.report['duration']*x/self.width()
            return next((r for r in self.report.get('structure',[]) if r['start']<=t<r['end']),None)

    def handle(self,x,y):
        if not self.report or not self.editable or y>=self.height()-30:
            return None
        candidates = [(abs(x-self.width()*t/self.report['duration']),i,j)
                      for i,pair in enumerate(self.report['segments']) for j,t in enumerate(pair)]
        distance,i,j = min(candidates)
        if distance <= (11 if y<=22 else 6):
            return (i,j)

    def move_handle(self,event):
        t = event.position().x()*self.report['duration']/self.width()
        markers = points(self.report,self.drag[1]) if self.snap and not event.modifiers() & Qt.AltModifier else ()
        spans = moved(self.original,self.drag,t,self.report['duration'],markers)
        self.report['segments'] = spans
        self.editing.emit(spans)
        self.update()

    def mouseMoveEvent(self,event):
        if self.drag is not None:
            self.move_handle(event)
            return
        edge = self.handle(event.position().x(),event.position().y())
        self.setCursor(Qt.SizeHorCursor if edge else Qt.PointingHandCursor)
        if edge:
            self.setToolTip('Перетащите границу · Alt — без привязки')
            return
        row = self.region_at(event.position().x())
        if row:
            role = ROLES[row['kind']][0]
            self.setToolTip(f"{role}  ·  {stamp(row['start'])} – {stamp(row['end'])}\n"
                            "Щелчок — поставить курсор · Пробел — слушать")
        else:
            self.setToolTip('Щелчок — поставить курсор · Пробел — слушать')

    def mousePressEvent(self, event):
        if self.report and event.button()==Qt.LeftButton:
            self.drag = self.handle(event.position().x(),event.position().y())
            self.press_x = event.position().x()
            if self.drag is not None:
                self.original = self.report['segments']
            else:
                self.clicked.emit(self.press_x*self.report['duration']/self.width())

    def mouseReleaseEvent(self,event):
        if self.drag is not None and event.button()==Qt.LeftButton:
            if abs(event.position().x()-self.press_x) >= 2:
                self.move_handle(event)
                self.edited.emit(self.report['segments'])
            else:
                self.report['segments'] = self.original
                self.editing.emit(self.original)
                self.clicked.emit(self.press_x*self.report['duration']/self.width())
            self.drag = None
            self.update()


class Task(QThread):
    item = Signal(object)
    failed = Signal(str)
    def __init__(self, func, parent):
        super().__init__(parent)
        self.func = func

    def run(self):
        try:
            for value in self.func():
                self.item.emit(value)
        except Exception as exc:
            self.failed.emit(str(exc))


class Window(QMainWindow):
    def __init__(self,settings=None):
        super().__init__()
        self.setWindowTitle('Track Radio Version')
        self.setWindowIcon(QIcon(logo()))
        self.setAcceptDrops(True)
        self.resize(1100,770)
        self.setMinimumSize(920,675)
        self.paths = []
        self.included = set()
        self.rows = {}
        self.completed = {}
        self.settings = settings or QSettings('TrackRadioVersion','Editor')
        self.drafts = {}
        self.tasks = set()
        self.stop = threading.Event()
        self.busy = False
        self.queued = False
        self.closing = False
        self.staged_update = None
        self.temp = tempfile.TemporaryDirectory()
        self.sound_id = 0
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.playing_edit = None
        self.pending_play = None
        self.preview_path = None
        self.rendering = False
        self.cursor_seconds = 0.
        main = QWidget()
        main.setObjectName('main')
        self.setCentralWidget(main)
        body = QVBoxLayout(main)
        body.setContentsMargins(30,24,30,22)
        body.setSpacing(16)
        top = QHBoxLayout()
        mark = QLabel()
        mark.setPixmap(logo().scaled(36,36,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        top.addWidget(mark)
        top.addSpacing(5)
        top.addWidget(label('Track Radio Version','brand'))
        top.addStretch()
        self.version = button('v'+VERSION, self.check_update)
        self.version.setToolTip('Проверить обновления')
        top.addWidget(self.version)
        self.home_button = button('Стартовая папка',self.choose_home)
        self.home_button.setToolTip(self.home_folder())
        top.addWidget(self.home_button)
        self.open_file = button('Файлы', self.pick_files)
        self.open_dir = button('Папка', self.pick_folder)
        top.addWidget(self.open_file)
        top.addWidget(self.open_dir)
        body.addLayout(top)
        controls = QHBoxLayout()
        self.count = label('Очередь','heading')
        controls.addWidget(self.count)
        controls.addSpacing(10)
        self.all_tracks = QCheckBox('Все')
        self.all_tracks.setToolTip('Выбрать все треки для экспорта или снять выбор')
        self.all_tracks.clicked.connect(self.select_all_tracks)
        self.all_tracks.hide()
        controls.addWidget(self.all_tracks)
        controls.addStretch()
        self.trim = QCheckBox('Только тишина')
        self.trim.setToolTip('Оставить всю музыку и паузы внутри трека · до 5:00')
        self.trim.toggled.connect(self.reanalyze)
        controls.addWidget(self.trim)
        controls.addSpacing(10)
        controls.addWidget(label('Ориентир'))
        self.target = QComboBox()
        for value in (180,200,210,220,240,270):
            self.target.addItem(stamp(value)+'   ▾', value)
        self.target.setCurrentIndex(2)
        self.target.setToolTip('Гибкая длительность · автоматически до 5:00')
        self.target.currentIndexChanged.connect(self.reanalyze)
        controls.addWidget(self.target)
        self.go = button('Сделать радио', self.start_batch, True)
        controls.addWidget(self.go)
        body.addLayout(controls)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(4)
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        body.addWidget(self.progress)
        self.empty = QFrame()
        self.empty.setObjectName('card')
        box = QVBoxLayout(self.empty)
        box.addStretch()
        for text,kind in [('Перетащите музыку сюда','brand'),
                          ('Файлы или папка со всеми вложенными треками','muted')]:
            w = label(text,kind)
            w.setAlignment(Qt.AlignCenter)
            box.addWidget(w)
        box.addStretch()
        body.addWidget(self.empty,1)
        self.table = QTableWidget(0,5)
        self.table.setHorizontalHeaderLabels(['ТРЕК','BPM','ИСХОДНИК','РАДИО','СТАТУС'])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
        self.table.setColumnWidth(1,75)
        self.table.setColumnWidth(4,148)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.itemSelectionChanged.connect(self.detail)
        self.table.itemChanged.connect(self.track_checked)
        self.table.hide()
        body.addWidget(self.table,1)
        self.card = QFrame()
        self.card.setObjectName('card')
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(20,14,20,14)
        editbar = QHBoxLayout()
        self.info = label('')
        editbar.addWidget(self.info,1)
        self.snap = QCheckBox('Привязка')
        self.snap.setChecked(self.settings.value('snap',True,type=bool))
        self.snap.setToolTip('К границам секций и фраз · Alt временно отключает')
        editbar.addWidget(self.snap)
        self.mark_in = button('Начало',lambda:self.at_cursor(0))
        self.mark_out = button('Конец',lambda:self.at_cursor(1))
        self.mark_in.setToolTip('Поставить левую границу на курсор · I')
        self.mark_out.setToolTip('Поставить правую границу на курсор · O')
        self.undo = button('↶',self.revert)
        self.undo.setToolTip('Отменить правку · Ctrl+Z')
        self.reset = button('Авто',lambda:self.edit(None))
        self.reset.setToolTip('Вернуть автоматический монтаж этого трека')
        for w in (self.mark_in,self.mark_out,self.undo,self.reset):
            editbar.addWidget(w)
        layout.addLayout(editbar)
        self.wave = Wave()
        self.wave.snap = self.snap.isChecked()
        self.snap.toggled.connect(self.set_snap)
        self.wave.clicked.connect(self.seek)
        self.wave.editing.connect(self.describe_edit)
        self.wave.edited.connect(self.edit)
        self.wave.setToolTip('Щелчок — поставить курсор · Пробел — слушать')
        layout.addWidget(self.wave)
        actions = QHBoxLayout()
        self.variant = QComboBox()
        self.variant.currentIndexChanged.connect(self.choose)
        self.apply = button('Сделать трек',lambda:self.start_batch(True))
        self.play = button('▶',self.toggle)
        self.play.setToolTip('Воспроизведение / пауза · Пробел')
        self.clock = label('0:00.0')
        self.clock.setMinimumWidth(54)
        self.preview = button('▶  Радио',lambda:self.listen_edit())
        self.preview.setToolTip('Прослушать выбранный монтаж с затуханиями')
        self.folder = button('Папка',self.open_result)
        for widget in (self.play,self.clock,self.preview):
            actions.addWidget(widget)
        actions.addStretch()
        for widget in (self.variant,self.apply,self.folder):
            actions.addWidget(widget)
        layout.addLayout(actions)
        self.card.hide()
        body.addWidget(self.card)
        foot = QHBoxLayout()
        self.status = label('Оригиналы сохраняются')
        foot.addWidget(self.status)
        foot.addStretch()
        foot.addWidget(label('MP3   /   320 кбит/с   /   Radio'))
        body.addLayout(foot)
        self.go.setEnabled(False)
        self.player.positionChanged.connect(self.advance)
        self.player.mediaStatusChanged.connect(self.media_ready)
        self.player.playbackStateChanged.connect(self.play_state)
        self.player.errorOccurred.connect(self.media_error)
        self.shortcuts = []
        for key,fn in [('Space',self.toggle),('Ctrl+Z',self.revert),
                       ('I',lambda:self.at_cursor(0)),('O',lambda:self.at_cursor(1)),
                       ('Left',lambda:self.seek(self.cursor_seconds-.1)),
                       ('Right',lambda:self.seek(self.cursor_seconds+.1))]:
            shortcut = QShortcut(QKeySequence(key),self)
            shortcut.setAutoRepeat(key in ('Left','Right'))
            shortcut.activated.connect(fn)
            self.shortcuts.append(shortcut)
        if getattr(sys,'frozen',False):
            self.check_update(True)

    def task(self, func, item, done=None, quiet=False):
        task = Task(func,self)
        self.tasks.add(task)
        task.item.connect(item)
        if not quiet:
            task.failed.connect(self.error)
        def finish():
            self.tasks.discard(task)
            task.deleteLater()
            if done:
                done()
        task.finished.connect(finish)
        task.start()

    def error(self, text):
        QMessageBox.warning(self, 'Track Radio Version',text)

    def check_update(self, automatic=False):
        self.version.setEnabled(False)
        def ready(stage):
            self.staged_update = stage
            self.version.setText('При выходе')
            self.version.setToolTip('Обновление установится после закрытия окна')

        def downloaded():
            if self.staged_update is None:
                self.version.setEnabled(True)
                self.version.setText('v'+VERSION)
            elif not self.paths and not self.busy and not self.tasks and not self.closing:
                self.apply_update(True)

        def found(release):
            if release:
                self.version.setText('Обновление…')
                self.task(lambda:[update.prepare(release)],ready,downloaded,automatic)
            elif not automatic:
                self.status.setText('Установлена последняя версия')
        self.task(lambda:[update.check()],found,
                  lambda:self.version.setEnabled(self.version.text()=='v'+VERSION),automatic)

    def apply_update(self,restart):
        try:
            update.start_worker(self.staged_update,restart)
        except OSError as exc:
            self.error(str(exc))
            return
        self.staged_update = None
        if restart:
            self.close()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and not self.busy:
            e.acceptProposedAction()

    def dropEvent(self,e):
        if not self.busy:
            self.load([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def home_folder(self):
        stored = self.settings.value('homeFolder','',type=str)
        if stored and Path(stored).is_dir():
            return stored
        return QStandardPaths.writableLocation(QStandardPaths.MusicLocation)

    def choose_home(self):
        folder = QFileDialog.getExistingDirectory(self,'Стартовая папка для файлов и папок',
                                                 self.home_folder())
        if folder:
            folder = str(Path(folder))
            self.settings.setValue('homeFolder',folder)
            self.settings.sync()
            self.home_button.setToolTip(folder)
            self.status.setText('Стартовая папка · '+self.fontMetrics().elidedText(folder,Qt.ElideMiddle,400))

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self,'Папка с музыкой',self.home_folder())
        if folder:
            self.load([folder])

    def pick_files(self):
        files,_ = QFileDialog.getOpenFileNames(self,'Музыка',self.home_folder())
        if files:
            self.load(files)

    def load(self, roots):
        self.stop_sound()
        self.lock('search')
        self.status.setText('Поиск музыки…')
        self.task(lambda:[sorted(set(p for r in roots for p in discover(r)))],
                  self.populate,self.reanalyze)

    def populate(self, paths):
        self.stop_sound()
        self.rows.clear()
        self.drafts.clear()
        self.paths = paths
        self.included = set(range(len(paths)))
        self.index = {p:i for i,p in enumerate(paths)}
        self.table.setRowCount(0)
        self.table.setRowCount(len(paths))
        for i,p in enumerate(paths):
            for j,text in enumerate((p.stem,'—','—','—','В очереди')):
                item = QTableWidgetItem(text)
                item.setToolTip(str(p))
                if j==0:
                    item.setCheckState(Qt.Checked)
                self.table.setItem(i,j,item)
        self.all_tracks.setVisible(bool(paths))
        self.update_selection()
        self.empty.setVisible(not paths)
        self.table.setVisible(bool(paths))
        self.card.hide()
        self.progress.setValue(0)
        self.status.setText('Готово к обработке' if paths else 'Нет аудиофайлов')

    def track_checked(self,item):
        if item.column()!=0:
            return
        row = item.row()
        checked = item.checkState()==Qt.Checked
        if checked == (row in self.included):
            return
        if checked:
            self.included.add(row)
        else:
            self.included.discard(row)
        self.update_selection()

    def select_all_tracks(self,checked):
        self.included = set(range(len(self.paths))) if checked else set()
        for i in range(len(self.paths)):
            self.table.item(i,0).setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.update_selection()

    def update_selection(self):
        count = len(self.included)
        self.count.setText(f'Треки  ·  {count}/{len(self.paths)}' if self.paths else 'Очередь')
        self.all_tracks.setChecked(bool(count) and count==len(self.paths))
        if self.busy!='export':
            if not count:
                self.queued = False
                self.go.setText('Сделать радио')
            self.go.setEnabled(bool(count) and self.busy!='search')
        self.update_single()

    def update_single(self):
        r = self.current()
        enabled = not self.busy and self.table.currentRow() in self.included and 'segments' in r
        saved = enabled and 'output' in r and self.draft().spans(r)==r['segments']
        self.apply.setEnabled(bool(enabled and not saved))

    def lock(self, mode):
        if (self.busy=='export') != (mode=='export'):
            for i in range(len(self.paths)):
                item = self.table.item(i,0)
                flags = item.flags()
                item.setFlags(flags & ~Qt.ItemIsUserCheckable if mode=='export'
                              else flags | Qt.ItemIsUserCheckable)
        self.busy = mode
        for widget in (self.open_file,self.open_dir,self.home_button,self.trim):
            widget.setEnabled(not mode)
        self.all_tracks.setEnabled(mode not in ('export','search'))
        self.target.setEnabled(not mode and not self.trim.isChecked())
        self.go.setEnabled(bool(self.included) and mode!='search')
        self.go.setText('Остановить' if mode=='export' else 'Сделать радио')
        self.wave.editable = mode not in ('export','search') and not self.trim.isChecked()
        self.variant.setEnabled(self.wave.editable)
        self.update_single()
        for widget in (self.mark_in,self.mark_out,self.reset,self.undo):
            widget.setEnabled(self.wave.editable)

    def reanalyze(self):
        if self.closing or not self.paths:
            self.lock(False)
            return
        self.stop_sound()
        self.rows.clear()
        self.wave.drag = None
        self.card.hide()
        self.queued = False
        for i in range(len(self.paths)):
            self.table.item(i,4).setText('Анализ…')
        self.lock('analyze')
        self.start_work(self.paths,True)

    def start_batch(self, single=False):
        if self.busy=='analyze':
            self.queued = not self.queued
            self.go.setText('Отменить экспорт' if self.queued else 'Сделать радио')
            return
        if self.busy:
            self.stop.set()
            self.go.setEnabled(False)
            self.status.setText('Завершаю текущие треки…')
            return
        indices = [self.table.currentRow()] if single else range(len(self.paths))
        paths = [self.paths[i] for i in indices if i in self.included
                 and i in self.rows and 'segments' in self.rows[i]]
        if not paths:
            self.status.setText('Нет треков для экспорта')
            return
        self.stop_sound()
        self.lock('export')
        self.start_work(paths,False)

    def start_work(self, paths, preview):
        self.stop.clear()
        target = self.target.currentData()
        trim_only = self.trim.isChecked()
        self.progress.setRange(0,len(paths))
        self.progress.setValue(0)
        self.status.setText('Анализ…' if preview else 'Экспорт…')
        overrides = {}
        self.completed = {}
        if not preview:
            for path in paths:
                i = self.index[path]
                overrides[path] = dict(segments=None if trim_only else self.drafts[i].manual,prepared=self.rows[i])
        def done():
            self.lock(False)
            errors = sum(r['status']=='error' for r in self.completed.values())
            saved = sum('output' in r for r in self.completed.values())
            review = sum(r['status']=='review' for r in self.completed.values())
            title = f'Проанализировано {len(self.completed)-errors}' if preview else f'Сохранено {saved}'
            self.status.setText(f'{title}    ·    Прослушать {review}    ·    Ошибки {errors}')
            if self.wave.drag is None:
                self.draw_variant()
            if preview and self.queued and not self.stop.is_set() and not self.closing:
                self.queued = False
                self.start_batch()
        self.task(lambda:run(paths,stop=self.stop,preview=preview,target=target,
                             trim_only=trim_only,per_file=overrides),self.received,done)

    def received(self,r):
        i = self.index[Path(r['source'])]
        self.rows[i] = r
        self.completed[i] = r
        if 'segments' in r:
            if i not in self.drafts or self.drafts[i].source!=r['key'][1:4]:
                self.drafts[i] = Draft(r,self.settings)
            self.table.item(i,1).setText(str(r['bpm']))
            self.table.item(i,2).setText(stamp(r['duration']))
            self.table.item(i,0).setText(' - '.join(filter(None,(r['tags'].get('artist'),r['tags']['title']))))
        self.refresh_row(i)
        self.progress.setValue(self.progress.value()+1)
        if self.table.currentRow()<0:
            self.table.selectRow(i)
        elif self.table.currentRow()==i:
            self.detail()

    def refresh_row(self,i):
        r = self.rows[i]
        if 'segments' not in r:
            status,color = 'Ошибка','#fe8585'
            self.table.item(i,3).setText('—')
        else:
            spans = self.drafts[i].spans(r)
            saved = 'output' in r and spans==r['segments']
            self.table.item(i,3).setText(stamp(sum(b-a for a,b in spans)))
            if saved:
                status,color = ('Прослушать',GOLD) if r['warnings'] else ('Готово',MINT)
            elif self.drafts[i].manual and not r['trim_only']:
                status,color = 'Вручную','#b9acff'
            elif r['warnings']:
                status,color = 'Проверить',GOLD
            else:
                status,color = 'Размечено',DIM
        self.table.item(i,4).setText(status)
        self.table.item(i,4).setForeground(QColor(color))
        alerts = ' · '.join(REASONS.get(x,x) for x in r.get('warnings',[]))
        self.table.item(i,4).setToolTip(r.get('error') or alerts or r.get('output',r['source']))

    def current(self):
        return self.rows.get(self.table.currentRow(),{})

    def draft(self):
        return self.drafts[self.table.currentRow()]

    def detail(self):
        self.stop_sound()
        self.wave.drag = None
        self.wave.cursor = None
        self.cursor_seconds = 0.
        self.clock.setText('0:00.0')
        r = self.current()
        self.card.setVisible('segments' in r)
        if 'error' in r:
            self.status.setText(r['error'][:100])
        self.draw_variant()

    def draw_variant(self):
        r = self.current()
        if 'segments' not in r:
            return
        draft = self.draft()
        spans = draft.spans(r)
        self.wave.report = dict(r,segments=spans)
        self.wave.update()
        self.variant.blockSignals(True)
        self.variant.clear()
        index = -1
        for i,c in enumerate(r['alternatives']):
            variant = spans if i==0 and draft.manual is None else c['segments']
            length = sum(b-a for a,b in variant)
            self.variant.addItem(f'Вариант {i+1}  ·  {stamp(length)}   ▾')
            if variant==spans:
                index = i
        if index==-1:
            self.variant.addItem('Вручную   ▾')
            index = self.variant.count()-1
        self.variant.setCurrentIndex(index)
        self.variant.blockSignals(False)
        self.reset.setEnabled(self.wave.editable and draft.manual is not None)
        self.undo.setEnabled(self.wave.editable and bool(draft.undo))
        self.update_single()
        self.folder.setVisible('output' in r)
        self.describe_edit(spans)
        self.info.setToolTip(' · '.join(REASONS.get(x,x) for x in r['warnings']) if spans==r['segments'] else '')

    def describe_edit(self,spans):
        (a,b), = spans
        length = b-a
        text = f'{precise(a)} – {precise(b)}'
        self.info.setText(f'{text}    ·    {precise(length)}')
        self.info.setStyleSheet('color: '+(GOLD if length>280 or length<160 else MINT))

    def set_snap(self,checked):
        self.wave.snap = checked
        self.settings.setValue('snap',checked)

    def choose(self,i):
        choices = self.current().get('alternatives',[])
        if 0 <= i < len(choices):
            self.edit(choices[i]['segments'] if i else None)

    def edit(self,spans):
        if not self.wave.editable or 'segments' not in self.current():
            return
        self.stop_sound()
        self.draft().set(spans)
        self.refresh_row(self.table.currentRow())
        self.draw_variant()

    def revert(self):
        if self.wave.editable and 'segments' in self.current():
            self.stop_sound()
            self.draft().revert()
            self.refresh_row(self.table.currentRow())
            self.draw_variant()

    def at_cursor(self,side):
        if not self.wave.editable or 'segments' not in self.current():
            return
        r = self.current()
        spans = self.draft().spans(r)
        self.edit(moved(spans,(0,side),self.cursor_seconds,r['duration'],points(r,side) if self.wave.snap else ()))

    def open_result(self):
        os.startfile(str(Path(self.current()['output']).parent))

    def stop_sound(self):
        self.sound_id += 1
        self.pending_play = None
        self.rendering = False
        self.playing_edit = None
        self.player.stop()
        self.player.setSource(QUrl())
        if self.preview_path:
            try:
                self.preview_path.unlink(missing_ok=True)
            except PermissionError:
                pass
            self.preview_path = None
        self.play_state()

    def play_state(self,*_):
        active = self.rendering or self.pending_play is not None or self.player.isPlaying()
        self.play.setText('Ⅱ' if active else '▶')

    def place(self,t):
        self.cursor_seconds = max(0.,min(t,self.current()['duration']))
        self.clock.setText(precise(self.cursor_seconds))
        self.wave.cursor = self.cursor_seconds/self.current()['duration']
        self.wave.update()

    def seek(self,t):
        if 'segments' not in self.current():
            return
        self.place(t)
        position = self.cursor_seconds
        playing = self.player.isPlaying() or self.pending_play is not None
        if self.playing_edit:
            position = source_to_output(self.playing_edit,position)
            if position is None:
                # The selected audio exists only in the original.
                selected = self.cursor_seconds
                self.stop_sound()
                self.place(selected)
                if playing:
                    self.play_file(self.current()['source'],selected)
                return
        if self.rendering:
            self.stop_sound()
        elif self.pending_play is not None:
            self.pending_play = round(position*1000)
        elif playing or self.player.playbackState()==QMediaPlayer.PlaybackState.PausedState:
            self.player.setPosition(round(position*1000))

    def advance(self,ms):
        if not self.player.isPlaying() or 'segments' not in self.current():
            return
        seconds = ms/1000
        self.place(output_to_source(self.playing_edit,seconds) if self.playing_edit else seconds)

    def media_ready(self,status):
        if status==QMediaPlayer.MediaStatus.LoadedMedia and self.pending_play is not None:
            ms = self.pending_play
            self.pending_play = None
            self.player.setPosition(ms)
            self.player.play()
        elif status==QMediaPlayer.MediaStatus.EndOfMedia:
            self.playing_edit = None
            if 'segments' in self.current():
                self.place(0)
        self.play_state()

    def media_error(self,code,description):
        self.pending_play = None
        self.play_state()
        self.status.setText('Воспроизведение · '+description[:90])

    def play_file(self,path,start,segments=None):
        self.playing_edit = segments
        self.pending_play = round(start*1000)
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.play_state()

    def toggle(self):
        if 'segments' not in self.current():
            return
        if self.pending_play is not None or self.rendering:
            self.stop_sound()
        elif self.player.isPlaying():
            self.player.pause()
        elif self.player.playbackState()==QMediaPlayer.PlaybackState.PausedState:
            self.player.play()
        else:
            self.stop_sound()
            self.play_file(self.current()['source'],self.cursor_seconds)

    def listen_edit(self):
        self.stop_sound()
        token = self.sound_id
        r = self.current()
        spans = self.draft().spans(r)
        if 'output' in r and spans==r['segments']:
            self.play_file(r['output'],0,spans)
            return
        self.rendering = True
        self.play_state()
        dest = Path(self.temp.name)/f'{token}.mp3'
        def decode():
            envelope = fades(spans,r['active_end'],r['decay_end'],r['active_start'])
            render(r['source'],dest,spans,envelope,r['source_gain_db'])
            yield dest
        def ready(path):
            if token==self.sound_id:
                self.rendering = False
                self.preview_path = path
                self.play_file(path,0,spans)
            else:
                path.unlink(missing_ok=True)
        def done():
            if token==self.sound_id:
                self.rendering = False
                self.play_state()
        self.task(decode,ready,done)

    def closeEvent(self,e):
        self.closing = True
        self.stop_sound()
        if self.tasks:
            self.stop.set()
            self.status.setText('Завершаю операции…')
            e.ignore()
            from PySide6.QtCore import QTimer
            QTimer.singleShot(500,self.close)
        else:
            self.temp.cleanup()
            if self.staged_update:
                self.apply_update(False)
            e.accept()


def launch():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    w = Window()
    w.show()
    sys.exit(app.exec())
