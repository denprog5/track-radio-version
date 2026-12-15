import os
from pathlib import Path
import sys
import tempfile
import threading
import winsound

from PySide6.QtCore import Qt, QThread, Signal, QRectF
from PySide6.QtGui import QColor, QPainter, QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QLabel, QPushButton, QHBoxLayout,
    QVBoxLayout, QFileDialog, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QComboBox, QProgressBar, QMessageBox, QFrame, QCheckBox)

from . import VERSION
from .audio import ffmpeg
from .batch import discover, run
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
         'break':('Брейк','#79aaff'), 'buildup':('Разгон','#ff987e'), 'drop':('Дроп',MINT)}
REASONS = dict(clipped_drop='Срезан дроп',no_drop_kept='Дроп вне монтажа',
               short_source='Короткий оригинал',too_short='Слишком коротко',long_edit='Длинная версия',
               weak_beat='Нестабильный ритм',check_join='Проверить стык',missed_highlights='Часть пиков вне монтажа',
               strongest_omitted='Пик вне монтажа',weak_edges='Проверить края',
               missing_artist='Нет исполнителя',silence='Есть пауза',peak_over_0='Пик выше 0 dBTP',low_level='Низкий уровень')


def stamp(seconds):
    m,s = divmod(round(seconds),60)
    return f'{m}:{s:02d}'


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
    report = None
    cursor = None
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
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        for row in r.get('structure',[]):
            name,tint = ROLES[row['kind']]
            x = w*row['start']/r['duration']
            width = w*(row['end']-row['start'])/r['duration']
            p.fillRect(QRectF(x,h+5,max(1,width-2),4),QColor(tint))
            if width < p.fontMetrics().horizontalAdvance(name)+2:
                name = {'drop':'Д','breakdown':'Я','buildup':'↗','drum_intro':'Бит',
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

    def mouseMoveEvent(self,event):
        row = self.region_at(event.position().x())
        if row:
            role = ROLES[row['kind']][0]
            self.setToolTip(f"{role}  ·  {stamp(row['start'])} – {stamp(row['end'])}\n"
                            "Нажмите на полосу, чтобы услышать переход")
        else:
            self.setToolTip('Нажмите, чтобы услышать 12 секунд оригинала')

    def mousePressEvent(self, event):
        if self.report:
            self.cursor = event.position().x()/self.width()
            row = self.region_at(event.position().x())
            if row and event.position().y()>=self.height()-30:
                self.cursor = max(0,row['start']-4)/self.report['duration']
            self.update()
            self.clicked.emit(self.cursor*self.report['duration'])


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
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Track Radio Version')
        self.setWindowIcon(QIcon(logo()))
        self.setAcceptDrops(True)
        self.resize(1060,730)
        self.setMinimumSize(900,660)
        self.paths = []
        self.rows = {}
        self.tasks = set()
        self.stop = threading.Event()
        self.busy = False
        self.temp = tempfile.TemporaryDirectory()
        self.sound_id = 0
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
        self.open_file = button('Файлы', self.pick_files)
        self.open_dir = button('Папка', self.pick_folder)
        top.addWidget(self.open_file)
        top.addWidget(self.open_dir)
        body.addLayout(top)
        controls = QHBoxLayout()
        self.count = label('Очередь','heading')
        controls.addWidget(self.count)
        controls.addStretch()
        self.join = QCheckBox('Умный стык')
        self.join.setChecked(True)
        self.join.setToolTip('Разрешить один стык между похожими фразами')
        controls.addWidget(self.join)
        controls.addSpacing(12)
        controls.addWidget(label('Цель'))
        self.target = QComboBox()
        for value in (180,200,210,220,240,270):
            self.target.addItem(stamp(value)+'   ▾', value)
        self.target.setCurrentIndex(2)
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
        self.table.hide()
        body.addWidget(self.table,1)
        self.card = QFrame()
        self.card.setObjectName('card')
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(20,14,20,14)
        self.info = label('')
        layout.addWidget(self.info)
        self.wave = Wave()
        self.wave.clicked.connect(lambda t:self.listen(False,t))
        self.wave.setToolTip('Нажмите, чтобы услышать 12 секунд оригинала')
        layout.addWidget(self.wave)
        actions = QHBoxLayout()
        self.variant = QComboBox()
        self.variant.currentIndexChanged.connect(self.draw_variant)
        self.apply = button('Сохранить',self.save_variant)
        self.play = button('▶  Радио',lambda:self.listen(True))
        self.junction = button('▶  Стык',lambda:self.listen(True, max(0,self.current()['segments'][0][1]-self.current()['segments'][0][0]-6)))
        for widget in (self.variant,self.apply):
            actions.addWidget(widget)
        actions.addStretch()
        for widget in (self.play,self.junction,button('■',self.stop_sound),button('Открыть папку',self.open_result)):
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
        def found(release):
            if release:
                if QMessageBox.question(self,'Обновление',f"Установить {release['tag_name']} и перезапустить?") == QMessageBox.Yes:
                    if self.busy:
                        self.error('Дождитесь завершения обработки')
                        return
                    self.setEnabled(False)
                    self.task(lambda:[update.install(release)],lambda _:self.quit_updated(),lambda:self.setEnabled(True))
            elif not automatic:
                self.status.setText('Установлена последняя версия')
        self.task(lambda:[update.check()],found,lambda:self.version.setEnabled(True),automatic)

    def quit_updated(self):
        self.stop_sound()
        QApplication.quit()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and not self.busy:
            e.acceptProposedAction()

    def dropEvent(self,e):
        if not self.busy:
            self.load([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self,'Папка с музыкой')
        if folder:
            self.load([folder])

    def pick_files(self):
        files,_ = QFileDialog.getOpenFileNames(self,'Музыка')
        if files:
            self.load(files)

    def load(self, roots):
        self.lock(True)
        self.status.setText('Поиск музыки…')
        self.task(lambda:[sorted(set(p for r in roots for p in discover(r)))], self.populate,lambda:self.lock(False))

    def populate(self, paths):
        self.stop_sound()
        self.rows.clear()
        self.paths = paths
        self.index = {p:i for i,p in enumerate(paths)}
        self.table.setRowCount(0)
        self.table.setRowCount(len(paths))
        for i,p in enumerate(paths):
            for j,text in enumerate((p.stem,'—','—','—','В очереди')):
                item = QTableWidgetItem(text)
                item.setToolTip(str(p))
                self.table.setItem(i,j,item)
        self.count.setText(f'Треки  ·  {len(paths)}')
        self.empty.setVisible(not paths)
        self.table.setVisible(bool(paths))
        self.card.hide()
        self.progress.setValue(0)
        self.status.setText('Готово к обработке' if paths else 'Нет аудиофайлов')

    def lock(self, busy):
        self.busy = busy
        for widget in (self.open_file,self.open_dir,self.join,self.target,self.apply):
            widget.setEnabled(not busy)
        self.go.setEnabled(bool(self.paths) and not busy)
        self.go.setText('Сделать радио')

    def start_batch(self, choice=1, single=False):
        if self.busy:
            self.stop.set()
            self.go.setEnabled(False)
            self.status.setText('Завершаю текущие треки…')
            return
        self.lock(True)
        self.stop.clear()
        paths = [self.paths[self.table.currentRow()]] if single else self.paths
        target,join = self.target.currentData(),self.join.isChecked()
        self.progress.setRange(0,len(paths))
        self.progress.setValue(0)
        self.go.setEnabled(True)
        self.go.setText('Остановить')
        self.status.setText('Обработка…')
        def done():
            self.lock(False)
            counts = [sum(r['status']==s for r in self.rows.values()) for s in ('ok','review','error')]
            self.status.setText(f'Готово {counts[0]}    ·    Прослушать {counts[1]}    ·    Ошибки {counts[2]}')
            self.detail()
        self.task(lambda:run(paths,stop=self.stop,choice=choice or 1,target=target,join=join),self.received,done)

    def received(self,r):
        i = self.index[Path(r['source'])]
        self.rows[i] = r
        status,color = dict(ok=('Готово',MINT),review=('Прослушать',GOLD),error=('Ошибка','#fe8585'))[r['status']]
        for j,text in enumerate((str(r.get('bpm','—')),stamp(r.get('duration',0)),stamp(r.get('length',0)),status),1):
            self.table.item(i,j).setText(text)
        self.table.item(i,4).setForeground(QColor(color))
        self.table.item(i,4).setToolTip(r.get('error',r.get('output','')))
        self.progress.setValue(self.progress.value()+1)
        if self.table.currentRow()<0:
            self.table.selectRow(i)
        if self.table.currentRow()==i:
            self.detail()

    def current(self):
        return self.rows.get(self.table.currentRow(),{})

    def detail(self):
        r = self.current()
        if self.card.isVisible():
            self.stop_sound()
        self.card.setVisible('output' in r)
        if 'error' in r:
            self.status.setText(r['error'][:100])
        if 'output' not in r:
            return
        self.variant.blockSignals(True)
        self.variant.clear()
        for i,c in enumerate(r['alternatives'],1):
            length = sum(b-a for a,b in c['segments'])
            self.variant.addItem(f'Вариант {i}  ·  {stamp(length)}   ▾')
        self.variant.setCurrentIndex(r['key'][-1]['choice']-1)
        self.variant.blockSignals(False)
        self.draw_variant()

    def draw_variant(self):
        r = self.current()
        i = self.variant.currentIndex()
        if i<0 or not r:
            return
        seg = r['alternatives'][i]['segments']
        self.wave.report = dict(r,segments=seg)
        self.wave.cursor = None
        self.wave.update()
        saved = seg == r['segments']
        self.apply.setEnabled(not self.busy and not saved)
        self.play.setEnabled(saved)
        self.junction.setVisible(saved and len(seg)>1)
        text = '   +   '.join(f'{stamp(a)} – {stamp(b)}' for a,b in seg)
        notes = '  ·  '.join(REASONS.get(x,x) for x in r['warnings']) if saved else 'Предпросмотр границ'
        self.info.setText(text+'     '+notes)

    def save_variant(self):
        opts = self.current()['key'][-1]
        self.target.setCurrentIndex(self.target.findData(opts['target']))
        self.join.setChecked(opts['join'])
        self.start_batch(self.variant.currentIndex()+1,True)

    def open_result(self):
        os.startfile(str(Path(self.current()['output']).parent))

    def stop_sound(self):
        self.sound_id += 1
        winsound.PlaySound(None,0)
        for path in Path(self.temp.name).glob('*.wav'):
            try:
                path.unlink()
            except OSError:
                pass

    def listen(self, output, start=None):
        self.stop_sound()
        token = self.sound_id
        path = self.current()['output' if output else 'source']
        dest = Path(self.temp.name)/f'{token}.wav'
        def decode():
            duration = 300 if start is None else 12
            ffmpeg('-v','error','-ss',start or 0,'-i',path,'-map','0:a:0','-t',duration,
                   '-ar',44100,'-ac',2,'-c:a','pcm_s16le',dest)
            yield dest
        def play(file):
            if token==self.sound_id:
                winsound.PlaySound(str(file),winsound.SND_FILENAME|winsound.SND_ASYNC)
        self.task(decode,play)

    def closeEvent(self,e):
        self.stop_sound()
        if self.tasks:
            self.stop.set()
            self.status.setText('Завершаю операции…')
            e.ignore()
            from PySide6.QtCore import QTimer
            QTimer.singleShot(500,self.close)
        else:
            self.temp.cleanup()
            e.accept()


def launch():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    w = Window()
    w.show()
    sys.exit(app.exec())
