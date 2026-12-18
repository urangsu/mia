"""Compact, read-only price strip for the desktop snapshot."""
from datetime import date
from functools import lru_cache
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QLinearGradient
from PySide6.QtWidgets import QAbstractButton, QWidget, QHBoxLayout, QSizePolicy


def palette(name):
    for key,mark,bg,fg in (
        ('황산니켈','Ni','#168b83','#ffffff'),('황산코발트','Co','#fb923c','#211305'),
        ('수산화리튬','LH','#ffffff','#101014'),('탄산리튬','Li','#ffffff','#101014'),('블랙매스','BM','#414552','#ffffff'),
        ('니켈','Ni','#75dec6','#082c28'),('코발트','Co','#ffb377','#311804'),
        ('USD','$','#b8cfff','#14203a'),('구리','Cu','#d99569','#291608')):
        if key in name:
            return mark,bg,fg
    return None


@lru_cache(maxsize=12)
def badge(colors):
    mark,bg,fg=colors
    pix=QPixmap(56,56)
    pix.fill(Qt.transparent)
    painter=QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(bg))
    painter.drawEllipse(0,0,56,56)
    painter.setPen(QColor(fg))
    font=painter.font()
    font.setBold(True)
    font.setPixelSize(25)
    painter.setFont(font)
    painter.drawText(pix.rect(),Qt.AlignCenter,mark)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


from watch_history import watch_items


class QuoteCard(QAbstractButton):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(154)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def bind(self,title,source,unit,points,identity):
        self.title,self.source,self.unit,self.identity=title,source,unit,identity
        self.points=points[-30:]
        current=self.points[-1] if self.points else {}
        previous=self.points[-2] if len(self.points)>1 else {}
        self.day=current.get('date','')
        value,prior=current.get('value'),previous.get('value')
        self.price='—' if value is None else f'{value:,.2f}'
        self.accent='#91abc8'
        self.move='이력 1건' if value is not None else '저장 자료 없음'
        if value is not None and prior is not None:
            diff=value-prior
            self.move=f'{diff:+,.2f}'+(f'  ({diff/prior:+.2%})' if prior else '')
            self.accent='#ff7986' if diff>0 else '#6faaff' if diff<0 else '#adbacc'
        elif len(self.points)>1:
            self.move='비교 보류'
        tip=f'{title} · {source} · {self.day}  {self.price} {unit}  {self.move}'
        if previous:
            tip+='\n직전 관측 '+previous['date']
        if any(p.get('archive') for p in self.points):
            tip+=' · 이전 보고서 이력 포함'
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w=self.width()
        p.setPen(QPen(QColor('#74aeff' if self.hasFocus() or self.underMouse() else '#373740')))
        p.setBrush(QColor('#212128'))
        p.drawRoundedRect(QRectF(1,1,w-2,152),12,12)
        badge(palette(self.title)).paint(p,13,11,26,26)
        def label(text,x,y,size,color,bold=False):
            f=p.font()
            f.setPixelSize(size)
            f.setBold(bold)
            p.setFont(f)
            p.setPen(QColor(color))
            p.drawText(x,y,text)
        market=self.source.split(' ')[0]
        title=self.title+'('+market+')' if market in ('LME','FMB','SMM') else self.title
        label(title,46,30,13 if w<235 else 15,'#fafaff',True)
        label(self.day[5:].replace('-','.'),w-51,29,12,'#b8bbc8')
        label(self.price,14,64,22,'#ffffff',True)
        label(self.unit,20+p.fontMetrics().horizontalAdvance(self.price),63,12,'#c7cad6')
        label(self.move,14,85,13,self.accent,True)
        comparison=(' · '+self.points[-2]['date'][5:].replace('-','.')+' 대비') if len(self.points)>1 else ''
        label(self.source + comparison,14,143,11,'#b8bbc8')
        values=[v['value'] for v in self.points if v.get('value') is not None]
        if values:
            days=[date.fromisoformat(r['date']).toordinal() for r in self.points]
            span=max(1,days[-1]-days[0])
            low,high=min(values),max(values)
            path=QPainterPath()
            start=True
            dots=[]
            for day,row in zip(days,self.points):
                v=row.get('value')
                if v is None:
                    start=True
                    continue
                x=15+(w-32)*(day-days[0])/span
                y=110 if high==low else 124-28*(v-low)/(high-low)
                (path.moveTo if start else path.lineTo)(x,y)
                dots.append(QPointF(x,y))
                start=False
            color=QColor(self.accent)
            if len(values)==len(days)>1:
                area=QPainterPath(path)
                area.lineTo(w-17,129)
                area.lineTo(15,129)
                grad=QLinearGradient(0,95,0,129)
                grad.setColorAt(0,QColor(self.accent).lighter(105))
                grad.setColorAt(1,QColor('#00212128'))
                p.setOpacity(.24)
                p.fillPath(area,grad)
                p.setOpacity(1)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(color,2))
            p.drawPath(path)
            p.setBrush(color)
            p.drawEllipse(dots[-1],2.5,2.5)
        p.end()


class WatchStrip(QWidget):
    def __init__(self,activate):
        super().__init__()
        layout=QHBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(10)
        self.cards=[]
        for item in watch_items({}):
            card=QuoteCard()
            card.bind(*item)
            card.clicked.connect(lambda checked=False,c=card:activate(c.title,c.identity))
            self.cards.append(card)
            layout.addWidget(card,1)

    def refresh(self,data):
        for card,item in zip(self.cards,watch_items(data)):
            card.bind(*item)
