from collections import Counter
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

from PySide6.QtCore import Qt, QThread, Signal, QPointF, QRectF, QSize, QTimer, QUrl, QSettings, QStandardPaths
from PySide6.QtGui import (QColor, QPainter, QIcon, QPalette, QPen, QPixmap, QPolygonF, QShortcut,
    QKeySequence)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QtAudio
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QLabel, QPushButton, QHBoxLayout,
    QVBoxLayout, QFileDialog, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QComboBox, QProgressBar, QMessageBox, QFrame, QCheckBox, QSizePolicy, QStyle,
    QStyledItemDelegate, QDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QSlider, QTabBar)

from . import VERSION
from .audio import FORMATS, ffmpeg, fades, render
from .batch import discover, recategorize, run
from .editing import Draft, points, moved, output_to_source, source_to_output
from . import categories, update

BASE = '#142426'
SCREEN = '#0a1517'
RAISED = '#21373a'
LINE = '#34504f'
TEXT = '#ecf3f0'
DIM = '#9fb6b1'
MINT = '#74f0c2'
GOLD = '#ffc27a'
RED = '#ff9288'
VIOLET = '#b9acff'
STYLE = """
* { font-family:"Segoe UI"; font-size:14px; color:%(TEXT)s; }
QMainWindow, QWidget#main { background:%(BASE)s; }
QFrame#deck { background:%(SCREEN)s; border:none; }
QLabel#brand, QLabel#title, QLabel#length, QLabel#clock, QLabel#heading, QPushButton, QComboBox,
QHeaderView::section { font-family:"Bahnschrift","Segoe UI"; }
QLabel#brand { font-size:18px; font-weight:600; }
QLabel#title { font-size:24px; font-weight:600; }
QLabel#length { font-size:34px; font-weight:600; }
QLabel#clock { font-size:20px; }
QLabel#heading { font-size:18px; font-weight:600; }
QLabel#muted, QCheckBox { color:%(DIM)s; }
QCheckBox { spacing:8px; padding:4px; border:1px solid transparent; border-radius:5px; }
QCheckBox:focus { border-color:%(MINT)s; }
QCheckBox:disabled { color:#5f7874; }
QCheckBox::indicator, QTableWidget::indicator { width:16px; height:16px; background:%(SCREEN)s;
    border:1px solid #56736f; border-radius:4px; }
QCheckBox::indicator:checked, QTableWidget::indicator:checked { background:%(MINT)s;
    border-color:%(MINT)s; image:url(%(ASSETS)s/check.png); }
QCheckBox::indicator:disabled, QTableWidget::indicator:disabled { border-color:#34504f; }
QCheckBox::indicator:checked:disabled, QTableWidget::indicator:checked:disabled { background:#4d8b78; }
QPushButton, QComboBox { background:%(RAISED)s; border:1px solid transparent; border-radius:9px;
    padding:8px 14px; font-size:15px; min-height:20px; }
QPushButton:hover, QComboBox:hover { background:#2c474a; }
QPushButton:pressed { background:#19292c; }
QPushButton:focus, QComboBox:focus { border-color:%(MINT)s; }
QPushButton:disabled, QComboBox:disabled { background:#172a2c; color:#5f7874; }
QPushButton#flat { background:transparent; border-color:transparent; color:%(DIM)s; }
QPushButton#flat:hover { color:%(TEXT)s; background:%(RAISED)s; }
QPushButton#flat:focus { border-color:%(MINT)s; }
QPushButton#flat:disabled { background:transparent; color:#4d6662; }
QPushButton#primary { background:%(MINT)s; color:#07261b; border-color:%(MINT)s; font-weight:600;
    padding:9px 24px; }
QPushButton#primary:hover { background:#a3f8d9; }
QPushButton#primary:focus { border-color:white; }
QPushButton#primary:disabled { background:#294641; color:#7f9c95; border-color:#294641; }
QComboBox { padding-right:30px; }
QComboBox::drop-down { border:none; width:28px; }
QComboBox::down-arrow { image:url(%(ASSETS)s/down.png); width:12px; height:12px; }
QComboBox QAbstractItemView { background:%(RAISED)s; border:1px solid %(LINE)s; outline:none;
    selection-background-color:#3a5f5c; }
QMenu { background:%(RAISED)s; border:1px solid %(LINE)s; padding:5px; }
QMenu::item { padding:7px 26px 7px 8px; border-radius:6px; }
QMenu::item:selected { background:#3a5f5c; }
QMenu::icon { padding-left:8px; }
QMenu::separator { height:1px; background:%(LINE)s; margin:5px 8px; }
QLineEdit, QListWidget { background:%(SCREEN)s; border:1px solid %(LINE)s; border-radius:9px; outline:none;
    selection-background-color:#3a5f5c; }
QLineEdit { padding:8px 10px; min-height:20px; }
QLineEdit:focus, QListWidget:focus { border-color:%(MINT)s; }
QListWidget { padding:4px; }
QListWidget::item { padding:0 8px; border-radius:4px; }
QListWidget::item:selected { background:%(RAISED)s; color:%(TEXT)s; }
QListWidget QLineEdit { padding:0 6px; min-height:0; border-radius:4px; }
QPushButton#speaker { background:transparent; padding:8px 6px; }
QPushButton#speaker:hover { background:%(RAISED)s; }
QPushButton#speaker:focus { border-color:%(MINT)s; }
QSlider { min-height:24px; }
QSlider::groove:horizontal { height:4px; background:%(LINE)s; border-radius:2px; }
QSlider::sub-page:horizontal { background:%(DIM)s; border-radius:2px; }
QSlider::handle:horizontal { width:12px; height:12px; margin:-4px 0; border-radius:6px; background:%(TEXT)s; }
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus { background:%(MINT)s; }
QTabBar { background:transparent; }
QTabBar::tab { background:transparent; color:%(DIM)s; border-radius:9px; padding:6px 12px; margin-right:4px; }
QTabBar::scroller { width:56px; }
QTabBar QToolButton { background:%(RAISED)s; border:2px solid %(BASE)s; border-radius:8px; }
QTabBar::tab:hover { color:%(TEXT)s; }
QTabBar::tab:selected { background:%(RAISED)s; color:%(TEXT)s; }
QLabel#drop { font-family:"Bahnschrift","Segoe UI"; font-size:28px; font-weight:600;
    background:rgba(10,21,23,225); border:2px solid %(MINT)s; border-radius:14px; }
QTableWidget { background:%(BASE)s; border:none; outline:none; selection-background-color:%(RAISED)s; }
QTableWidget::item { padding:0 12px; border:none; }
QHeaderView, QHeaderView::section { background:%(BASE)s; }
QHeaderView::section { color:%(DIM)s; border:none; border-bottom:1px solid %(LINE)s;
    padding:8px 12px; font-size:14px; }
QScrollBar:vertical { width:10px; background:%(BASE)s; border:none; }
QScrollBar::handle:vertical { background:#47645f; border-radius:5px; min-height:28px; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; }
QProgressBar { background:%(LINE)s; border:none; }
QProgressBar::chunk { background:%(MINT)s; }
QToolTip { color:%(TEXT)s; background:%(RAISED)s; border:1px solid %(LINE)s; padding:4px; }
QDialog, QMessageBox, QMessageBox QLabel { color:%(TEXT)s; background:%(BASE)s; }
"""
ROLES = {'main':('Основа','#8fb5aa'), 'intro':('Вступление','#7f9fb5'),
         'outro':('Финал','#7f9fb5'), 'drum_intro':('Отбивка','#e3b07a'),
         'drum_outro':('Отбивка','#e3b07a'), 'breakdown':('Яма','#a793ff'),
         'transition':('Переход','#dba8e0'), 'break':('Брейк','#74a9ff'),
         'buildup':('Разгон','#ff8a6e'), 'drop':('Дроп',MINT)}
REASONS = dict(damaged_source='Оригинал повреждён',edge_silence='Тишина на краю',clipped_drop='Срезан дроп',no_drop_kept='Дроп вне монтажа',
               long_edit='Длинная версия',
               weak_beat='Нестабильный ритм',missed_highlights='Часть пиков вне монтажа',
               strongest_omitted='Пик вне монтажа',weak_edges='Проверить края',
               missing_artist='Нет исполнителя',silence='Есть пауза',peak_over_0='Пик выше 0 dBTP',low_level='Низкий уровень')


TREATMENTS = dict(whole='Оставлен целиком',trimmed='Убрана только отбивка',edit='Сокращён')


def reasons(report):
    return ', '.join(REASONS.get(x,x) for x in report.get('warnings',[]))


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


class Line(QLabel):
    """One line of text that is shortened instead of widening the window."""
    def __init__(self,text='',name='muted'):
        super().__init__()
        self.setText(text)
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)

    def setText(self,text):
        super().setText(' '.join(text.split()))

    def paintEvent(self,event):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        text = self.fontMetrics().elidedText(self.text(),Qt.ElideRight,self.width())
        p.drawText(self.rect(),Qt.AlignLeft|Qt.AlignVCenter|Qt.TextSingleLine,text)
        p.end()


def button(text, fn, name=''):
    w = QPushButton(text)
    w.setCursor(Qt.PointingHandCursor)
    w.clicked.connect(fn)
    w.setObjectName(name)
    return w


def glyph(kind, size, color, ratio=1):
    """Small icons drawn in code, so the build carries no image files."""
    pix = QPixmap(round(size*ratio),round(size*ratio))
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(pix.width()/16,pix.height()/16)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    if kind=='play':
        p.drawPolygon(QPolygonF([QPointF(4,2),QPointF(14,8),QPointF(4,14)]))
    elif kind=='pause':
        p.drawRect(QRectF(3,2,3.6,12))
        p.drawRect(QRectF(9.4,2,3.6,12))
    elif kind in ('sound','mute'):
        p.drawPolygon(QPolygonF([QPointF(*xy) for xy in ((1,5.5),(4,5.5),(8,2),(8,14),(4,10.5),(1,10.5))]))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(color),1.6,Qt.SolidLine,Qt.RoundCap))
        if kind=='sound':
            p.drawArc(QRectF(6.5,5,6,6),-60*16,120*16)
            p.drawArc(QRectF(4.5,2.5,11,11),-55*16,110*16)
        else:
            p.drawLine(QPointF(10.8,5.8),QPointF(15,10.2))
            p.drawLine(QPointF(15,5.8),QPointF(10.8,10.2))
    elif kind=='dot':
        p.drawEllipse(QPointF(8,8),4,4)
    else:
        line = dict(undo=[(6.5,2.5),(3,6),(6.5,9.5)],folder=[(1.5,13),(1.5,3),(6,3),(7.7,5),(14.5,5),(14.5,13),(1.5,13)],
                    check=[(3.5,8.5),(6.7,11.5),(12.5,4.8)],down=[(3,5.5),(8,10.5),(13,5.5)])[kind]
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(color),2,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        if kind=='undo':
            p.drawPolyline(QPolygonF([QPointF(3,6),QPointF(10,6)]))
            p.drawArc(QRectF(6.5,6,7,7),-90*16,180*16)
            p.drawLine(QPointF(10,13),QPointF(7,13))
        p.drawPolyline(QPolygonF([QPointF(*xy) for xy in line]))
    p.end()
    return pix


def icon(kind, color=TEXT):
    result = QIcon(glyph(kind,16,color))
    for ratio in (1.5,2,3):
        result.addPixmap(glyph(kind,16,color,ratio))
    result.addPixmap(glyph(kind,16,'#4d6662',3),QIcon.Disabled)
    return result


def plain(pix):
    """An icon that keeps its colours in a selected row."""
    result = QIcon(pix)
    result.addPixmap(pix,QIcon.Selected)
    return result


def dress(app):
    """Style the application. The returned folder must outlive it."""
    folder = tempfile.TemporaryDirectory(prefix='trv-ui-',ignore_cleanup_errors=True)
    for kind,color in (('check','#07261b'),('down',DIM)):
        glyph(kind,16,color).save(f'{folder.name}/{kind}.png')
        glyph(kind,16,color,2).save(f'{folder.name}/{kind}@2x.png')
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE % dict(globals(),ASSETS=Path(folder.name).as_posix()))
    return folder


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


class Volume(QSlider):
    """A click sets the level under the cursor instead of moving by a step."""
    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setRange(0,100)
        self.setFixedWidth(84)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            edge = 6  # Half of the handle.
            self.setValue(round((event.position().x()-edge)/(self.width()-2*edge)*100))
        super().mousePressEvent(event)


class Wave(QWidget):
    """The source timeline. Bars take the colour of their section."""
    clicked = Signal(float)
    editing = Signal(object)
    edited = Signal(object)
    FOOT = 48
    def __init__(self):
        super().__init__()
        self.report = None
        self.message = ''
        self.cursor = None
        self.drag = None
        self.snap = True
        self.editable = True
        self.setMinimumHeight(130)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        return QSize(900,260)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w,h = self.width(),self.height()-self.FOOT
        r = self.report
        if not r:
            p.setPen(QColor(DIM))
            p.drawText(self.rect(),Qt.AlignCenter|Qt.TextWordWrap,self.message)
            p.end()
            return
        p.setPen(Qt.NoPen)
        duration = r['duration']
        (a,b), = r['segments']
        left,right = w*a/duration,w*b/duration
        p.fillRect(QRectF(left,0,right-left,h),QColor('#17302e'))
        values = r['waveform']
        rows = r.get('structure',[])
        pitch = w/len(values)
        k = 0
        for i,v in enumerate(values):
            t = (i+.5)*duration/len(values)
            while k+1<len(rows) and t>=rows[k]['end']:
                k += 1
            color = QColor(ROLES[rows[k]['kind']][1] if rows else DIM)
            if not a<=t<=b:
                color.setAlpha(70)
            height = max(3,h*v/106)
            p.fillRect(QRectF(i*pitch,(h-height)/2,max(1,pitch*.68),height),color)
        font = p.font()
        font.setPixelSize(13)
        p.setFont(font)
        for row in rows:
            name,tint = ROLES[row['kind']]
            x = w*row['start']/duration
            width = w*(row['end']-row['start'])/duration
            p.fillRect(QRectF(x,h+6,max(1,width-2),4),QColor(tint))
            if width >= p.fontMetrics().horizontalAdvance(name)+6:
                p.setPen(QColor(tint))
                p.drawText(QRectF(x,h+11,width,18),Qt.AlignLeft|Qt.AlignVCenter,name)
        self.paint_ruler(p,w,h+30,duration)
        p.setPen(Qt.NoPen)
        for side,x in enumerate((left,right)):
            edge = min(w-2,max(0,x-side*2))
            p.fillRect(QRectF(edge,0,2,h),QColor(TEXT))
            handle = min(w-12,max(0,x-12*side))
            p.setBrush(QColor(TEXT))
            p.drawRoundedRect(QRectF(handle,0,12,24),2,2)
            for line in (4,7):
                p.fillRect(QRectF(handle+line,7,1,10),QColor(SCREEN))
        if self.cursor is not None:
            x = min(w-1.,max(1.,self.cursor*w))
            p.fillRect(QRectF(x-1,0,2,h),QColor('white'))
            p.setBrush(QColor('white'))
            p.drawPolygon(QPolygonF([QPointF(x-6,h),QPointF(x+6,h),QPointF(x,h-8)]))
        p.end()

    def paint_ruler(self,p,w,top,duration):
        step = next((s for s in (1,5,10,15,30,60,120,300,600) if s*w/duration>=74),1200)
        p.setPen(QColor(DIM))
        for i in range(math.floor(duration/step)+1):
            x = i*step*w/duration
            text = stamp(i*step)
            width = p.fontMetrics().horizontalAdvance(text)
            if x+width<=w:
                p.drawText(QRectF(x,top,width+2,18),Qt.AlignLeft|Qt.AlignVCenter,text)

    def region_at(self,x):
        if self.report:
            t = self.report['duration']*x/self.width()
            return next((r for r in self.report.get('structure',[]) if r['start']<=t<r['end']),None)

    def handle(self,x,y):
        if not self.report or not self.editable or y>=self.height()-self.FOOT:
            return None
        candidates = [(abs(x-self.width()*t/self.report['duration']),i,j)
                      for i,pair in enumerate(self.report['segments']) for j,t in enumerate(pair)]
        distance,i,j = min(candidates)
        if distance <= (13 if y<=24 else 6):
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


def dots(keys):
    """A colour for each category in the order of the list, and a dim one for Radio itself."""
    return {key:plain(glyph('dot',16,COLORS[i%len(COLORS)],3)) for i,key in enumerate(keys)} | \
        {'':plain(glyph('dot',16,'#47645f',3))}


CATEGORY = 5  # The table column.
COLORS = ('#74a9ff','#ff9fcf','#c9e36f','#62d5ea','#ffb07a','#d7a6ff')  # Categories in their order.


class StatusColor(QStyledItemDelegate):
    """Keep the colour of a status readable in the selected row too."""
    def __init__(self,parent):
        super().__init__(parent)
        self.arrow = icon('down',DIM)

    def initStyleOption(self,option,index):
        super().initStyleOption(option,index)
        brush = index.data(Qt.ForegroundRole)
        if brush:
            option.palette.setBrush(QPalette.HighlightedText,brush)
        option.state &= ~QStyle.State_HasFocus
        if index.column()==CATEGORY:
            option.text = option.fontMetrics.elidedText(option.text,Qt.ElideRight,option.rect.width()-76)

    def paint(self,p,option,index):
        super().paint(p,option,index)
        if index.column()==CATEGORY:
            area = option.rect
            self.arrow.paint(p,area.right()-27,area.center().y()-7,16,16)


class Choices(QMenu):
    """The numbers shown next to the items work while the menu is open too."""
    def keyPressEvent(self,event):
        digit = event.text()
        found = [a for a in self.actions() if digit.isdecimal() and a.text().endswith('\t'+digit)]
        if found:
            self.close()
            found[0].trigger()
        else:
            super().keyPressEvent(event)


class Tracks(QTableWidget):
    """Opening the category of a selected row keeps the whole selection."""
    picked = Signal(int)
    def __init__(self,*size):
        super().__init__(*size)
        self.setMouseTracking(True)

    def mousePressEvent(self,event):
        index = self.indexAt(event.position().toPoint())
        if index.column()!=CATEGORY or event.button()!=Qt.LeftButton or event.modifiers():
            super().mousePressEvent(event)
            return
        if not self.selectionModel().isSelected(index):
            self.selectRow(index.row())
        self.picked.emit(index.row())

    def mouseMoveEvent(self,event):
        over = self.indexAt(event.position().toPoint()).column()==CATEGORY
        self.viewport().setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)
        super().mouseMoveEvent(event)


class CategoryDialog(QDialog):
    """Edit the list of folders inside Radio. Nothing changes until it is accepted."""
    def __init__(self,names,parent=None):
        super().__init__(parent)
        self.setWindowTitle('Категории')
        self.setMinimumSize(460,420)
        self.added = []
        self.refused = False
        box = QVBoxLayout(self)
        box.setContentsMargins(22,20,22,18)
        box.setSpacing(12)
        box.addWidget(label('Каждая категория — папка внутри Radio'))
        line = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText('Новая категория')
        self.name.returnPressed.connect(self.add)
        self.name.textEdited.connect(lambda:self.note.setText(''))
        line.addWidget(self.name,1)
        self.plus = button('Добавить',self.add)
        line.addWidget(self.plus)
        box.addLayout(line)
        self.note = label('')
        self.note.setWordWrap(True)
        self.note.setStyleSheet('color: '+RED)
        self.list = QListWidget()
        self.list.setEditTriggers(QAbstractItemView.DoubleClicked|QAbstractItemView.EditKeyPressed)
        for key,name in names.items():
            self.append(key,name)
        self.paint_dots()
        self.list.itemChanged.connect(self.renamed)
        self.list.currentRowChanged.connect(self.selected)
        box.addWidget(self.list,1)
        box.addWidget(self.note)
        foot = QHBoxLayout()
        self.rename = button('Переименовать',lambda:self.list.editItem(self.list.currentItem()),'flat')
        self.delete = button('Удалить',self.remove,'flat')
        self.delete.setToolTip('Треки вернутся в Radio')
        self.done_button = button('Готово',self.accept,'primary')
        self.cancel = button('Отмена',self.reject)
        for widget in (self.rename,self.delete):
            foot.addWidget(widget)
        foot.addStretch()
        for widget in (self.cancel,self.done_button):
            foot.addWidget(widget)
        box.addLayout(foot)
        for widget in (self.plus,self.rename,self.delete,self.cancel,self.done_button):
            widget.setAutoDefault(False)  # Enter belongs to the name being typed.
        self.selected(-1)
        self.name.setFocus()

    def names(self):
        items = [self.list.item(i) for i in range(self.list.count())]
        return {item.data(Qt.UserRole)[0]:item.text() for item in items}

    def paint_dots(self):
        marks = dots(self.names())
        self.list.blockSignals(True)
        for i,key in enumerate(self.names()):
            self.list.item(i).setIcon(marks[key])
        self.list.blockSignals(False)

    def append(self,key,name):
        item = QListWidgetItem(name)
        item.setFlags(item.flags()|Qt.ItemIsEditable)
        item.setData(Qt.UserRole,(key,name))
        item.setSizeHint(QSize(0,34))
        self.list.addItem(item)
        return item

    def selected(self,row):
        for widget in (self.rename,self.delete):
            widget.setEnabled(row>=0)

    def add(self):
        name = self.name.text().strip()
        error = categories.problem(name,self.names().values())
        self.note.setText(error or '')
        if error:
            self.name.setFocus()
            return False
        key = categories.new_id()
        self.added.append(key)
        self.list.setCurrentItem(self.append(key,name))
        self.paint_dots()
        self.name.clear()
        return True

    def renamed(self,item):
        key,before = item.data(Qt.UserRole)
        name = item.text().strip()
        others = [x for k,x in self.names().items() if k!=key]
        error = categories.problem(name,others)
        self.refused = bool(error)
        self.note.setText(error or '')
        self.list.blockSignals(True)
        item.setText(before if error else name)
        item.setData(Qt.UserRole,(key,item.text()))
        self.list.blockSignals(False)

    def remove(self):
        self.list.takeItem(self.list.currentRow())
        self.paint_dots()
        self.note.setText('')

    def accept(self):
        # Show a rejected name instead of closing over it.
        if self.refused:
            self.refused = False
            return
        if self.name.text().strip() and not self.add():
            return
        super().accept()


def demo():
    """An example arrangement for the empty window."""
    plan = [('drum_intro',30,42),('main',75,66),('breakdown',115,34),('buildup',130,58),('drop',190,94),
            ('main',225,68),('breakdown',262,30),('buildup',277,60),('drop',330,97),('drum_outro',360,44)]
    rows,wave,start = [],[],0
    for kind,end,level in plan:
        rows.append(dict(kind=kind,start=start,end=end))
        for i in range(start,end):
            rise = (i-start)/(end-start)*26 if kind=='buildup' else 0
            wave.append(min(100,level+rise+9*math.sin(i*1.9)*math.sin(i*.37)))
        start = end
    return dict(duration=360,waveform=wave,structure=rows,segments=[[75,277]])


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
        self.paths = []
        self.included = set()
        self.rows = {}
        self.completed = {}
        self.index = {}
        self.pending = set()
        self.settings = settings or QSettings('TrackRadioVersion','Editor')
        self.categories = categories.load(self.settings)
        self.drafts = {}
        self.tasks = set()
        self.stop = threading.Event()
        self.busy = False
        self.queued = False
        self.where = {}  # The category id of each track in the list.
        self.filter = None  # The only category on view, None for the whole list.
        self.scope = None  # The filter at the moment the export was queued.
        self.closing = False
        self.staged_update = None
        self.quitting = threading.Event()
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.sound_id = 0
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.playing_edit = None
        self.pending_play = None
        self.preview_path = None
        self.rendering = False
        self.cursor_seconds = 0.
        self.placed = False  # The user has chosen the cursor position.
        main = QWidget()
        main.setObjectName('main')
        main.setFocusPolicy(Qt.ClickFocus)
        self.setCentralWidget(main)
        body = QVBoxLayout(main)
        body.setContentsMargins(0,0,0,0)
        body.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(28,14,28,14)
        top.setSpacing(8)
        mark = QLabel()
        pix = logo()
        pix.setDevicePixelRatio(3)
        mark.setPixmap(pix)
        top.addWidget(mark)
        top.addSpacing(4)
        top.addWidget(label('Track Radio Version','brand'))
        self.version = button('v'+VERSION,lambda:self.check_update(),'flat')
        self.version.setToolTip('Проверить обновления')
        top.addWidget(self.version)
        top.addStretch()
        self.home_button = button('Стартовая папка',self.choose_home,'flat')
        self.home_button.setToolTip(self.home_folder())
        self.sort_button = button('Категории',self.edit_categories,'flat')
        self.sort_button.setToolTip('Папки внутри Radio, по которым раскладываются треки')
        self.open_file = button('Открыть файлы',self.pick_files)
        self.open_dir = button('Открыть папку',self.pick_folder)
        for widget in (self.sort_button,self.home_button,self.open_file,self.open_dir):
            top.addWidget(widget)
        body.addLayout(top)

        self.empty = QFrame()
        self.empty.setObjectName('deck')
        box = QVBoxLayout(self.empty)
        box.setContentsMargins(28,36,28,36)
        box.setSpacing(10)
        sample = Wave()
        sample.report = demo()
        sample.setAttribute(Qt.WA_TransparentForMouseEvents)
        sample.setMaximumHeight(460)
        box.addStretch(1)
        box.addWidget(sample,6)
        box.addSpacing(26)
        for text,kind in [('Перетащите сюда треки или папку','title'),
                          ('Программа разметит структуру и выберет непрерывный отрезок для эфира. '
                           'Оригиналы не меняются.','muted')]:
            w = label(text,kind)
            w.setAlignment(Qt.AlignCenter)
            box.addWidget(w)
        box.addStretch(1)
        body.addWidget(self.empty,1)

        self.card = QFrame()
        self.card.setObjectName('deck')
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(28,18,28,18)
        layout.setSpacing(14)
        head = QHBoxLayout()
        head.setSpacing(18)
        names = QVBoxLayout()
        names.setSpacing(2)
        self.title = Line('','title')
        self.facts = Line()
        names.addWidget(self.title)
        names.addWidget(self.facts)
        head.addLayout(names,1)
        self.variant = QComboBox()
        self.variant.setToolTip('Варианты автоматического монтажа')
        self.variant.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.variant.currentIndexChanged.connect(self.choose)
        head.addWidget(self.variant,0,Qt.AlignVCenter)
        self.info = label('')
        self.info.setToolTip('Выбранный отрезок оригинала')
        head.addWidget(self.info,0,Qt.AlignVCenter)
        self.length = label('','length')
        self.length.setToolTip('Длина радио-версии')
        head.addWidget(self.length,0,Qt.AlignVCenter)
        layout.addLayout(head)
        self.wave = Wave()
        self.wave.clicked.connect(self.seek)
        self.wave.editing.connect(self.describe_edit)
        self.wave.edited.connect(self.edit)
        layout.addWidget(self.wave,1)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.icons = {False:icon('play'),True:icon('pause')}
        self.speakers = {False:icon('sound',DIM),True:icon('mute',GOLD)}
        self.play = button('',self.toggle)
        self.play.setIcon(self.icons[False])
        self.play.setAccessibleName('Воспроизведение')
        self.play.setToolTip('Слушать оригинал с курсора / пауза (Пробел)')
        self.clock = label('0:00.0','clock')
        self.clock.setMinimumWidth(78)
        self.clock.setAlignment(Qt.AlignCenter)
        self.preview = button('Результат',lambda:self.listen_edit())
        self.preview.setIcon(icon('play'))
        self.preview.setToolTip('Прослушать выбранный отрезок с затуханиями')
        self.speaker = button('',lambda:self.audio.setMuted(not self.audio.isMuted()),'speaker')
        self.speaker.setAccessibleName('Без звука')
        self.volume = Volume()
        self.volume.setAccessibleName('Громкость прослушивания')
        self.volume.setValue(self.settings.value('volume',100,type=int))
        self.volume.valueChanged.connect(self.set_volume)
        self.audio.mutedChanged.connect(self.show_volume)
        self.apply_volume()
        self.mark_in = button('Начало',lambda:self.at_cursor(0))
        self.mark_out = button('Конец',lambda:self.at_cursor(1))
        self.mark_in.setToolTip('Поставить начало на курсор (I)')
        self.mark_out.setToolTip('Поставить конец на курсор (O)')
        self.snap = QCheckBox('Привязка')
        self.snap.setChecked(self.settings.value('snap',True,type=bool))
        self.snap.setToolTip('К границам квадратов с запасом на фейд. Alt временно отключает')
        self.wave.snap = self.snap.isChecked()
        self.snap.toggled.connect(self.set_snap)
        self.undo = button('',self.revert,'flat')
        self.undo.setIcon(icon('undo',DIM))
        self.undo.setAccessibleName('Отменить')
        self.undo.setToolTip('Отменить последнюю правку (Ctrl+Z)')
        self.reset = button('Авто',lambda:self.edit(None),'flat')
        self.reset.setToolTip('Вернуть автоматический монтаж этого трека')
        self.apply = button('Сделать трек',lambda:self.start_batch(True))
        self.apply.setToolTip('Сохранить только этот трек')
        self.folder = button('',self.open_result)
        self.folder.setIcon(icon('folder'))
        self.folder.setAccessibleName('Показать файл')
        self.folder.setToolTip('Показать готовый файл в Проводнике')
        for widget in (self.play,self.clock,self.preview,self.speaker):
            actions.addWidget(widget)
        actions.addWidget(self.volume)
        actions.addStretch()
        for widget in (self.mark_in,self.mark_out,self.snap,self.undo,self.reset):
            actions.addWidget(widget)
        actions.addStretch()
        for widget in (self.folder,self.apply):
            actions.addWidget(widget)
        layout.addLayout(actions)
        self.card.hide()
        body.addWidget(self.card,5)

        self.progress = QProgressBar()
        self.progress.setFixedHeight(3)
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        body.addWidget(self.progress)

        self.library = QWidget()
        shelf = QVBoxLayout(self.library)
        shelf.setContentsMargins(28,14,28,0)
        shelf.setSpacing(10)
        controls = QHBoxLayout()
        controls.setContentsMargins(9,0,0,0)
        controls.setSpacing(10)
        self.all_tracks = QCheckBox()
        self.all_tracks.setAccessibleName('Отметить все')
        self.all_tracks.setToolTip('Отметить всё или снять отметки')
        self.all_tracks.clicked.connect(self.select_all_tracks)
        controls.addWidget(self.all_tracks)
        self.count = label('','heading')
        controls.addWidget(self.count)
        self.halt = button('',self.toggle_analysis,'flat')
        self.halt.hide()
        controls.addWidget(self.halt)
        controls.addStretch()
        self.trim = QCheckBox('Только тишина')
        self.trim.setToolTip('Убрать тишину по краям и оставить всю музыку, до 5:00')
        self.trim.toggled.connect(self.reanalyze)
        controls.addWidget(self.trim)
        controls.addSpacing(8)
        controls.addWidget(label('Ориентир'))
        self.target = QComboBox()
        for value in (180,200,210,220,240,270):
            self.target.addItem(stamp(value), value)
        self.target.setCurrentIndex(2)
        self.target.setToolTip('Примерная длина для треков, которым нужен монтаж. Готовые версии до 4:30 и песни до 5:00 остаются целиком')
        self.target.currentIndexChanged.connect(self.reanalyze)
        controls.addWidget(self.target)
        controls.addSpacing(8)
        self.go = button('Сделать радио',lambda:self.start_batch(),'primary')
        controls.addWidget(self.go)
        shelf.addLayout(controls)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setFocusPolicy(Qt.NoFocus)
        self.tabs.setElideMode(Qt.ElideNone)  # Scroll instead of squeezing the names.
        self.tabs.currentChanged.connect(self.choose_filter)
        shelf.addWidget(self.tabs)
        self.table = Tracks(0,6)
        self.table.setHorizontalHeaderLabels(['Трек','BPM','Исходник','Радио','Статус','Категория'])
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0,QHeaderView.Stretch)
        for column,width in ((1,90),(2,110),(3,110),(4,150),(CATEGORY,180)):
            header.setSectionResizeMode(column,QHeaderView.Fixed)
            self.table.setColumnWidth(column,width)
        for column in range(6):
            self.table.horizontalHeaderItem(column).setTextAlignment(
                Qt.AlignVCenter|(Qt.AlignRight if 0<column<4 else Qt.AlignLeft))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setItemDelegate(StatusColor(self.table))
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.currentCellChanged.connect(lambda row,_,old,__:row!=old and self.detail())
        self.table.itemChanged.connect(self.track_checked)
        self.table.picked.connect(self.pick_category)
        shelf.addWidget(self.table,1)
        self.library.hide()
        body.addWidget(self.library,6)

        foot = QHBoxLayout()
        foot.setContentsMargins(28,9,28,11)
        foot.setSpacing(24)
        self.status = Line('Готово к работе')
        foot.addWidget(self.status,1)
        foot.addWidget(label('MP3 320 кбит/с, папка Radio рядом с оригиналом'))
        body.addLayout(foot)
        self.drop = label('','drop')
        self.drop.setParent(main)
        self.drop.setAlignment(Qt.AlignCenter)
        self.drop.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.drop.hide()
        self.setMinimumSize(1040,640)
        self.restore_size()
        main.setFocus()
        self.go.setEnabled(False)
        self.player.positionChanged.connect(self.advance)
        self.player.mediaStatusChanged.connect(self.media_ready)
        self.player.playbackStateChanged.connect(self.play_state)
        self.player.errorOccurred.connect(self.media_error)
        self.shortcuts = []
        for key,fn in [('Space',self.toggle),('Ctrl+Z',self.revert),('Del',self.remove_track),
                       *((str(n),lambda n=n:self.digit(n)) for n in range(10)),
                       ('I',lambda:self.at_cursor(0)),('O',lambda:self.at_cursor(1)),
                       ('Left',lambda:self.seek(self.cursor_seconds-.1)),
                       ('Right',lambda:self.seek(self.cursor_seconds+.1))]:
            shortcut = QShortcut(QKeySequence(key),self)
            shortcut.setAutoRepeat(key in ('Left','Right'))
            shortcut.activated.connect(fn)
            self.shortcuts.append(shortcut)
        # Set by the updater after it failed to replace files in use.
        skip = os.environ.pop('TRV_SKIP_UPDATE','')
        self.recheck = QTimer(self)
        self.recheck.setInterval(15*60*1000)
        self.recheck.timeout.connect(self.auto_update)
        if getattr(sys,'frozen',False) and not skip:
            self.check_update(True)
            self.recheck.start()

    def auto_update(self):
        """One failed or stale answer at startup must not postpone an update until tomorrow."""
        if self.version.isEnabled() and self.staged_update is None and not self.closing:
            self.check_update(True)

    def restore_size(self):
        geometry = self.settings.value('geometry')
        if geometry and self.restoreGeometry(geometry):
            return
        area = QApplication.primaryScreen().availableGeometry()
        size = QSize(min(1600,round(area.width()*.88)),min(1020,round(area.height()*.9)))
        self.resize(size.expandedTo(self.minimumSize()))
        self.move(area.center()-self.rect().center())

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
        if self.closing:
            return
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
            elif (not self.paths and not self.busy and not self.tasks and not self.closing
                  and not QApplication.activeModalWidget()):
                self.apply_update(True)

        def found(release):
            if release:
                self.version.setText('Обновление…')
                self.task(lambda:[update.prepare(release,self.quitting.is_set)],ready,downloaded,automatic)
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
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        if not self.busy and any(p.suffix.lower() in FORMATS or p.is_dir() for p in paths):
            e.acceptProposedAction()
            self.drop.setText('Заменить список' if self.paths else 'Открыть')
            self.drop.setGeometry(self.centralWidget().rect().adjusted(10,10,-10,-10))
            self.drop.raise_()
            self.drop.show()

    def dragLeaveEvent(self,e):
        self.drop.hide()

    def dropEvent(self,e):
        self.drop.hide()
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
            self.status.setText('Стартовая папка: '+folder)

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
        found = []
        def search():
            # Covers and playlists often come along with the tracks.
            music = [r for r in roots if not Path(r).is_file() or Path(r).suffix.lower() in FORMATS]
            yield sorted(set(p for r in music for p in discover(r)))
        def done():
            if found and not self.closing:
                self.populate(found)
                self.reanalyze()
            else:
                self.lock(False)
                self.status.setText('Музыка не найдена. Очередь не изменилась' if self.paths
                                    else 'Музыка не найдена. Выберите другую папку или файлы')
        self.task(search,lambda paths:found.extend(paths),done)

    def populate(self, paths):
        self.stop_sound()
        self.rows.clear()
        self.drafts.clear()
        self.paths = paths
        self.included = set(range(len(paths)))
        self.filter = None
        self.index = {p:i for i,p in enumerate(paths)}
        self.table.setRowCount(0)
        self.table.setRowCount(len(paths))
        for i,p in enumerate(paths):
            for j,text in enumerate((p.stem,'—','—','—','В очереди','')):
                item = QTableWidgetItem(text)
                item.setToolTip(str(p))
                if j==0:
                    item.setToolTip(f'{p}\nDel — убрать из списка, файл останется на диске')
                    item.setCheckState(Qt.Checked)
                elif j<4:
                    item.setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
                self.table.setItem(i,j,item)
        self.show_categories()
        self.update_selection()
        self.empty.setVisible(not paths)
        self.card.setVisible(bool(paths))
        self.library.setVisible(bool(paths))
        self.progress.setValue(0)

    def category(self,path):
        """The folder inside Radio, empty for Radio itself."""
        return self.categories.get(self.where[path],'')

    def members(self,key):
        """The rows of a category, or all of them."""
        return [i for i,p in enumerate(self.paths) if key is None or self.where[p]==key]

    def choose_filter(self,tab):
        self.filter = self.tabs.tabData(tab)
        self.show_filtered()
        self.update_selection()

    def show_tabs(self):
        """A tab for each category in use. One group needs no tabs."""
        counts = Counter(self.where.values())
        if len(counts)<2 or self.filter not in counts:
            self.filter = None
        marks = dots(self.categories)
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for key,name in [(None,'Все'),('','Radio'),*self.categories.items()]:
            count = len(self.paths) if key is None else counts[key]
            if count:
                short = self.tabs.fontMetrics().elidedText(name,Qt.ElideRight,150)
                tab = self.tabs.addTab(marks.get(key,QIcon()),short.replace('&','&&')+f'  {count}')
                self.tabs.setTabData(tab,key)
                self.tabs.setTabToolTip(tab,name)
                if key==self.filter:
                    self.tabs.setCurrentIndex(tab)
        self.tabs.blockSignals(False)
        self.tabs.setVisible(len(counts)>1)
        self.show_filtered()

    def show_filtered(self):
        rows = self.members(self.filter)
        shown = set(rows)
        for i in range(len(self.paths)):
            self.table.setRowHidden(i,i not in shown)
        row = self.table.currentRow()
        if rows and row>=0 and row not in shown:
            self.table.selectRow(next((i for i in rows if i>row),rows[-1]))

    def show_categories(self):
        self.where = {p:categories.assigned(self.settings,p,self.categories) for p in self.paths}
        self.settle()
        self.show_tabs()
        marks = dots(self.categories)
        for i,path in enumerate(self.paths):
            key = self.where[path]
            name = self.category(path)
            item = self.table.item(i,CATEGORY)
            item.setText(name or 'Radio')
            item.setIcon(marks[key])
            item.setForeground(QColor(TEXT if name else DIM))
            item.setToolTip(str(Path('Radio',name)))
            if i in self.rows:
                self.refresh_row(i)
        self.update_selection()

    def settle(self):
        """Move the tracks exported in this window after their category."""
        if self.busy=='export':
            return
        for i,r in self.rows.items():
            if 'output' not in r or r['category']==self.category(self.paths[i]):
                continue
            if self.player.source()==QUrl.fromLocalFile(r['output']):
                self.stop_sound()
            try:
                self.rows[i] = recategorize(r,self.category(self.paths[i]))
            except (OSError,ValueError) as exc:
                self.status.setText(f'Не удалось перенести файл: {exc}')

    def edit_categories(self):
        """Return the ids of new categories."""
        self.categories = categories.load(self.settings)  # Another window may have changed them.
        dialog = CategoryDialog(self.categories,self)
        if not dialog.exec():
            return []
        self.categories = dialog.names()
        categories.save(self.settings,self.categories)
        self.show_categories()
        return [key for key in dialog.added if key in self.categories]

    def chosen(self):
        """The paths of the selected rows. A range may cover rows hidden by the filter."""
        rows = {x.row() for x in self.table.selectionModel().selectedRows()}
        rows = rows.intersection(self.members(self.filter)) or {self.table.currentRow()}
        return [self.paths[i] for i in sorted(rows) if i>=0]

    def category_menu(self):
        menu = Choices(self)
        marks = dots(self.categories)
        paths = self.chosen()
        current = {self.where[p] for p in paths}
        for n,(key,name) in enumerate([('','Radio'),*self.categories.items()]):
            action = menu.addAction(name.replace('&','&&')+(f'\t{n}' if n<10 else ''))
            action.setIcon(marks[key])
            font = action.font()
            font.setBold(current=={key})
            action.setFont(font)
            action.triggered.connect(lambda _,key=key:self.set_category(paths,key))
        menu.addSeparator()
        menu.addAction('Новая категория…').triggered.connect(lambda:self.new_category(paths))
        return menu

    def pick_category(self,row):
        if self.busy in ('export','search'):
            return
        cell = self.table.visualItemRect(self.table.item(row,CATEGORY))
        menu = self.category_menu()
        menu.setMinimumWidth(cell.width())
        menu.exec(self.table.viewport().mapToGlobal(cell.bottomLeft()))
        menu.deleteLater()

    def digit(self,n):
        """The number shown in the menu sorts the selected tracks and goes on to the next one."""
        keys = ['',*self.categories]
        chosen = self.chosen()
        if not chosen or n>=len(keys) or self.busy in ('export','search'):
            return
        last = self.index[chosen[-1]]
        row = next((i for i in self.members(self.filter) if i>last),None)
        playing = self.rendering or self.pending_play is not None or self.player.isPlaying()
        result = self.rendering or self.playing_edit is not None
        self.set_category(chosen,keys[n])
        if row is None:
            return
        self.stop_sound()
        self.table.selectRow(row)
        if playing and 'segments' in self.current():
            # Keep listening in the same way: to the result or to the original.
            self.listen_edit() if result else self.toggle()

    def new_category(self,paths):
        added = self.edit_categories()
        if added:
            self.set_category(paths,added[-1])

    def set_category(self,paths,key):
        for path in paths:
            categories.assign(self.settings,path,key)
        self.settings.sync()
        self.show_categories()

    def saved(self,i):
        """The exported file has the current borders and lies in the current folder."""
        r = self.rows[i]
        return self.exported(i) and r['category']==self.category(self.paths[i])

    def exported(self,i):
        r = self.rows[i]
        return 'output' in r and self.drafts[i].spans(r)==r['segments']

    def remove_track(self):
        """Take the selected tracks off the list. Their files and saved edits stay."""
        gone = self.chosen()
        if not gone or self.busy in ('export','search'):
            return
        rows = sorted(self.index[p] for p in gone)
        for path in self.pending.intersection(gone) if self.busy=='analyze' else ():
            self.pending.discard(path)
            self.progress.setMaximum(max(1,self.progress.maximum()-1))  # Zero means an endless bar.
        before,gone_set = self.paths,set(gone)
        self.paths = [p for p in before if p not in gone_set]
        self.index = {p:i for i,p in enumerate(self.paths)}
        place = {i:self.index[p] for i,p in enumerate(before) if p in self.index}
        self.included = {place[i] for i in self.included if i in place}
        for name in ('rows','drafts','completed'):
            setattr(self,name,{place[i]:v for i,v in getattr(self,name).items() if i in place})
        # The selection must not be read before the tracks match the rows again.
        self.table.blockSignals(True)
        for row in reversed(rows):
            self.table.removeRow(row)
        self.where = {p:self.where[p] for p in self.paths}
        self.show_tabs()
        left = self.members(self.filter)
        self.table.selectRow(next((i for i in left if i>=rows[0]),left[-1] if left else -1))
        self.table.blockSignals(False)
        self.detail()
        self.update_selection()
        if not self.busy:
            self.lock(False)
        if self.paths:
            self.status.setText(f'Убран из списка: {gone[0].stem}' if len(gone)==1 else
                                f'Убрано из списка: {len(gone)}')
            return
        self.stop.set()
        self.empty.show()
        self.card.hide()
        self.library.hide()
        self.status.setText('Список пуст. Перетащите треки или папку')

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
        rows = self.members(self.filter)
        self.included = self.included.union(rows) if checked else self.included.difference(rows)
        for i in rows:
            self.table.item(i,0).setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.update_selection()

    def update_selection(self):
        rows = self.members(self.filter)
        count = len(self.included.intersection(rows))
        self.count.setText(f'Выбрано {count} из {len(rows)}')
        self.all_tracks.setChecked(bool(count) and count==len(rows))
        if self.queued and not self.included.intersection(self.members(self.scope)):
            self.queued = False
            self.go.setText('Сделать радио')
        self.update_go()
        self.update_single()

    def update_go(self):
        ready = self.busy=='export' or self.queued or not self.included.isdisjoint(self.members(self.filter))
        stopping = self.busy and self.stop.is_set()
        self.go.setEnabled(bool(ready and not stopping and self.busy!='search'))

    def update_single(self):
        r = self.current()
        ready = 'segments' in r
        editable = ready and self.wave.editable
        for widget in (self.play,self.preview):
            widget.setEnabled(ready)
        for widget in (self.variant,self.mark_in,self.mark_out):
            widget.setEnabled(editable)
        self.reset.setEnabled(editable and self.draft().manual is not None)
        self.undo.setEnabled(editable and bool(self.draft().undo))
        self.variant.setVisible(ready)
        self.folder.setVisible('output' in r)
        enabled = ready and not self.busy and self.table.currentRow() in self.included
        self.apply.setEnabled(bool(enabled and not self.saved(self.table.currentRow())))

    def lock(self, mode):
        if (self.busy=='export') != (mode=='export'):
            for i in range(len(self.paths)):
                item = self.table.item(i,0)
                flags = item.flags()
                item.setFlags(flags & ~Qt.ItemIsUserCheckable if mode=='export'
                              else flags | Qt.ItemIsUserCheckable)
        self.busy = mode
        if mode:
            self.stop.clear()
        for widget in (self.open_file,self.open_dir,self.home_button,self.trim):
            widget.setEnabled(not mode)
        self.all_tracks.setEnabled(mode not in ('export','search'))
        self.sort_button.setEnabled(mode not in ('export','search'))
        self.target.setEnabled(not mode and not self.trim.isChecked())
        self.update_go()
        self.go.setText('Остановить' if mode=='export' else 'Сделать радио')
        self.wave.editable = mode not in ('export','search') and not self.trim.isChecked()
        self.update_single()
        unmarked = any(i not in self.rows for i in range(len(self.paths)))
        self.halt.setVisible(mode=='analyze' or (not mode and unmarked))
        self.halt.setEnabled(True)
        self.halt.setText('Остановить анализ' if mode=='analyze' else 'Продолжить анализ')

    def reanalyze(self):
        if self.closing or not self.paths:
            self.lock(False)
            return
        self.rows.clear()
        self.queued = False
        self.mark_pending('Анализ…')
        self.lock('analyze')
        self.detail()
        self.start_work(self.paths,True)

    def mark_pending(self,text):
        for i in range(len(self.paths)):
            if i not in self.rows:
                item = self.table.item(i,4)
                item.setText(text)
                item.setToolTip(str(self.paths[i]))
                item.setForeground(QColor(DIM))

    def toggle_analysis(self):
        """Stop a long analysis and keep what is ready, or finish the rest."""
        if self.busy=='analyze':
            self.stop.set()
            self.queued = False
            self.halt.setEnabled(False)
            self.go.setEnabled(False)
            self.status.setText('Завершаю текущие треки…')
        elif not self.busy:
            self.mark_pending('Анализ…')
            self.lock('analyze')
            if 'segments' not in self.current():
                self.detail()
            self.start_work([p for i,p in enumerate(self.paths) if i not in self.rows],True)

    def start_batch(self, single=False, queued=False):
        if self.busy=='analyze':
            self.queued = not self.queued
            self.scope = self.filter
            self.go.setText('Отменить экспорт' if self.queued else 'Сделать радио')
            return
        if self.busy:
            self.stop.set()
            self.go.setEnabled(False)
            self.status.setText('Завершаю текущие треки…')
            return
        indices = [self.table.currentRow()] if single else self.members(self.scope if queued else self.filter)
        paths = [self.paths[i] for i in indices if i in self.included
                 and i in self.rows and 'segments' in self.rows[i]]
        if not paths:
            self.status.setText('Нет треков для экспорта')
            return
        self.stop_sound()
        self.lock('export')
        self.start_work(paths,False)

    def start_work(self, paths, preview):
        target = self.target.currentData()
        trim_only = self.trim.isChecked()
        self.progress.setRange(0,len(paths))
        self.progress.setValue(0)
        self.status.setText('Анализ…' if preview else 'Экспорт…')
        overrides = {}
        self.completed = {}
        self.pending = set(paths)
        if not preview:
            for path in paths:
                i = self.index[path]
                overrides[path] = dict(segments=None if trim_only else self.drafts[i].manual,
                                       prepared=self.rows[i],category=self.category(path))
        def done():
            if preview:
                self.mark_pending('Не размечен')
            self.lock(False)
            self.progress.setValue(0)
            errors = sum(r['status']=='error' for r in self.completed.values())
            saved = sum('output' in r for r in self.completed.values())
            review = sum(r['status']=='review' for r in self.completed.values())
            title = f'Размечено: {len(self.completed)-errors}' if preview else f'Сохранено: {saved}'
            check = 'проверить' if preview else 'прослушать'
            if self.table.currentRow()<0:
                self.table.selectRow(0)
            if 'segments' not in self.current():
                self.detail()
            elif self.wave.drag is None:
                self.draw_variant()
            notes = [title,f'{check}: {review}' if review else '',f'ошибок: {errors}' if errors else '']
            self.status.setText(', '.join(filter(None,notes)))
            if preview and self.queued and not self.stop.is_set() and not self.closing:
                self.queued = False
                self.start_batch(queued=True)
        self.task(lambda:run(paths,stop=self.stop,preview=preview,target=target,
                             trim_only=trim_only,per_file=overrides,
                             wanted=lambda p:p in self.index),self.received,done)

    def received(self,r):
        path = Path(r['source'])
        if path not in self.index:
            return  # Taken off the list while it was being analysed.
        self.pending.discard(path)
        i = self.index[path]
        before = self.rows.get(i,{})
        if 'error' in r and 'segments' in before:
            # A failed export must not discard the analysis. The user can retry.
            r = {k:v for k,v in before.items() if k not in ('output','qc','cached')} | r
        self.rows[i] = r
        self.completed[i] = r
        if 'segments' in r:
            if i not in self.drafts or self.drafts[i].source!=r['key'][1:4]:
                self.drafts[i] = Draft(r,self.settings)
            self.table.item(i,1).setText(f"{r['bpm']:g}")
            self.table.item(i,2).setText(stamp(r['duration']))
            self.table.item(i,0).setText(' - '.join(filter(None,(r['tags'].get('artist'),r['tags']['title']))))
        self.refresh_row(i)
        self.progress.setValue(self.progress.value()+1)
        if self.table.currentRow()<0:
            if 'segments' in r:
                self.table.selectRow(i)
        elif self.table.currentRow()==i:
            self.detail()

    def refresh_row(self,i):
        r = self.rows[i]
        if 'segments' not in r:
            status,color = 'Ошибка',RED
            for column in (1,2,3):
                self.table.item(i,column).setText('—')
        else:
            spans = self.drafts[i].spans(r)
            self.table.item(i,3).setText(stamp(sum(b-a for a,b in spans)))
            if 'error' in r:
                status,color = 'Ошибка',RED
            elif self.exported(i) and not self.saved(i):
                status,color = 'Сменить папку',VIOLET
            elif self.exported(i):
                status,color = ('Прослушать',GOLD) if r['warnings'] else ('Готово',MINT)
            elif self.drafts[i].manual and not r['trim_only']:
                status,color = 'Вручную',VIOLET
            elif r['warnings']:
                status,color = 'Проверить',GOLD
            else:
                status,color = 'Размечено',DIM
        self.table.item(i,4).setText(status)
        self.table.item(i,4).setForeground(QColor(color))
        hint = 'Файл не удалось перенести. «Сделать радио» повторит' if status=='Сменить папку' else ''
        self.table.item(i,4).setToolTip(r.get('error') or hint or reasons(r) or r.get('output',r['source']))

    def current(self):
        return self.rows.get(self.table.currentRow(),{})

    def draft(self):
        return self.drafts[self.table.currentRow()]

    def detail(self):
        self.stop_sound()
        self.wave.drag = None
        self.wave.cursor = None
        self.cursor_seconds = 0.
        self.placed = False
        self.clock.setText('0:00.0')
        r = self.current()
        row = self.table.currentRow()
        self.title.setText(self.table.item(row,0).text() if row>=0 else 'Анализ треков')
        if 'error' in r:
            self.status.setText(r['error'])
        if 'segments' not in r:
            self.wave.report = None
            self.wave.message = r.get('error') or ('Анализ…' if self.busy=='analyze' else
                                                  'Трек ещё не размечен' if row>=0 else '')
            self.wave.update()
            for widget in (self.facts,self.info,self.length):
                widget.setText('')
            self.update_single()
        self.draw_variant()

    def draw_variant(self):
        r = self.current()
        if 'segments' not in r:
            return
        draft = self.draft()
        spans = draft.spans(r)
        self.wave.report = dict(r,segments=spans)
        self.rest()
        self.wave.update()
        self.variant.blockSignals(True)
        self.variant.clear()
        index = -1
        for i,c in enumerate(r['alternatives']):
            variant = spans if i==0 and draft.manual is None else c['segments']
            length = sum(b-a for a,b in variant)
            whole = length > r['active_end']-r['active_start']-5.01
            self.variant.addItem(f"{'Целиком' if whole else f'Вариант {i+1}'}, {stamp(length)}")
            if variant==spans and index==-1:
                index = i
        if index==-1:
            self.variant.addItem('Вручную')
            index = self.variant.count()-1
        self.variant.setCurrentIndex(index)
        self.variant.blockSignals(False)
        self.update_single()
        self.describe_edit(spans)
        self.title.setText(self.table.item(self.table.currentRow(),0).text())
        # Warnings describe the analysed or exported cut, not a later manual edit.
        alerts = reasons(r) if spans==r['segments'] else ''
        facts = f"{r['bpm']:g} BPM, оригинал {stamp(r['duration'])}"
        if spans==r['alternatives'][0]['segments']:
            facts += '. '+TREATMENTS[r['treatment']]
        note,color = (r['error'],RED) if 'error' in r else (alerts,GOLD if alerts else DIM)
        self.facts.setText(facts+('. '+note if note else ''))
        self.facts.setStyleSheet('color: '+color)
        self.facts.setToolTip(note)

    def describe_edit(self,spans):
        (a,b), = spans
        length = b-a
        self.info.setText(f'{precise(a)} – {precise(b)}')
        self.length.setText(precise(length))
        self.length.setStyleSheet('color: '+(GOLD if length>280 else MINT))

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
        self.current().pop('error',None)
        self.draft().set(spans)
        self.refresh_row(self.table.currentRow())
        self.draw_variant()

    def revert(self):
        if self.wave.editable and 'segments' in self.current():
            self.stop_sound()
            self.current().pop('error',None)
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
        path = Path(self.current()['output'])
        if path.exists():
            subprocess.Popen(f'explorer /select,"{path}"')
        else:
            self.status.setText('Файл перемещён или удалён: '+str(path))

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

    def set_volume(self,level):
        self.settings.setValue('volume',level)
        self.audio.setMuted(False)
        self.apply_volume()

    def apply_volume(self):
        """Only for listening. The level of exported files does not depend on it."""
        # Half of the slider should sound half as loud.
        self.audio.setVolume(QtAudio.convertVolume(self.volume.value()/100,QtAudio.LogarithmicVolumeScale,
                                                   QtAudio.LinearVolumeScale))
        self.show_volume()

    def show_volume(self,*_):
        silent = self.audio.isMuted() or not self.volume.value()
        self.speaker.setIcon(self.speakers[silent])
        self.speaker.setToolTip('Включить звук' if self.audio.isMuted() else 'Выключить звук')
        self.volume.setToolTip(f'Громкость прослушивания {self.volume.value()}%. На готовый файл не влияет')

    def play_state(self,*_):
        active = self.rendering or self.pending_play is not None or self.player.isPlaying()
        self.play.setIcon(self.icons[bool(active)])

    def place(self,t):
        self.cursor_seconds = max(0.,min(t,self.current()['duration']))
        self.clock.setText(precise(self.cursor_seconds))
        self.wave.cursor = self.cursor_seconds/self.current()['duration']
        self.wave.update()

    def rest(self):
        """Wait at the start of the radio edit until the user picks another place."""
        if (not self.placed and self.pending_play is None and not self.rendering
                and self.player.playbackState()==QMediaPlayer.PlaybackState.StoppedState):
            self.place(self.draft().spans(self.current())[0][0])

    def seek(self,t):
        if 'segments' not in self.current():
            return
        self.placed = True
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
                self.placed = False
                self.place(self.draft().spans(self.current())[0][0])
        self.play_state()

    def media_error(self,code,description):
        self.pending_play = None
        self.play_state()
        self.status.setText('Не удалось воспроизвести: '+description)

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
            envelope = fades(spans,r)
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
        self.quitting.set()
        self.settings.setValue('geometry',self.saveGeometry())
        self.stop_sound()
        if self.tasks:
            self.stop.set()
            self.status.setText('Завершаю операции…')
            e.ignore()
            QTimer.singleShot(500,self.close)
        else:
            self.temp.cleanup()
            if self.staged_update:
                self.apply_update(False)
            e.accept()


def launch(paths=()):
    app = QApplication(sys.argv)
    assets = dress(app)
    w = Window()
    w.show()
    if paths:
        w.load(list(paths))
    code = app.exec()
    assets.cleanup()
    sys.exit(code)
