# -*- coding: utf-8 -*-
"""График свечей AlphaTrader: свечи, объёмы, перекрестье, индикаторы."""
import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui

pg.setConfigOptions(antialias=True, background="#131722", foreground="#d1d4dc")

UP = "#26a69a"
DOWN = "#ef5350"


class CandleItem(pg.GraphicsObject):
    def __init__(self, candles):
        super().__init__()
        self.candles = candles
        self.picture = None
        self.w = 0.32
        self._gen()

    def set_data(self, candles):
        self.candles = candles
        self._gen()
        self.prepareGeometryChange()
        self.update()

    def _gen(self):
        self.picture = QtGui.QPicture()
        p = QtGui.QPainter(self.picture)
        p.setPen(pg.mkPen("#7e838f"))
        for c in self.candles:
            col = pg.mkColor(UP if c["c"] >= c["o"] else DOWN)
            p.setPen(pg.mkPen(col))
            p.setBrush(pg.mkBrush(col))
            x = c["i"]
            p.drawLine(QtCore.QPointF(x, c["l"]), QtCore.QPointF(x, c["h"]))
            y1, y2 = c["o"], c["c"]
            p.drawRect(QtCore.QRectF(x - self.w, min(y1, y2), self.w * 2,
                                     abs(y2 - y1) or 1e-9))
        p.end()

    def boundingRect(self):
        if not self.candles:
            return QtCore.QRectF(0, 0, 1, 1)
        xs = [c["i"] for c in self.candles]
        lows = [c["l"] for c in self.candles]
        highs = [c["h"] for c in self.candles]
        return QtCore.QRectF(min(xs) - 1, min(lows), max(xs) - min(xs) + 2,
                             max(highs) - min(lows))

    def paint(self, p, *args):
        p.drawPicture(0, 0, self.picture)


class TimeAxis(pg.AxisItem):
    def __init__(self, times, *a, **kw):
        super().__init__(*a, **kw)
        self.times = times

    def tickStrings(self, values, scale, spacing):
        import datetime
        out = []
        for v in values:
            i = int(round(v))
            if 0 <= i < len(self.times):
                t = datetime.datetime.fromtimestamp(self.times[i])
                out.append(t.strftime("%H:%M") if spacing > 0.9
                           else t.strftime("%d.%m %H:%M"))
            else:
                out.append("")
        return out


class ChartWidget(pg.GraphicsLayoutWidget):
    """Панель графика: цена (свечи + индикаторы) и объёмы снизу."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.times = []
        self.pi = self.addPlot(row=0, col=0)
        self.pi.setMenuEnabled(False)
        self.pi.showGrid(x=True, y=True, alpha=0.25)
        self.pi.setLabel("left", "Цена, руб.")
        self.axis = TimeAxis([], orientation="bottom")
        self.pi.setAxisItems({"bottom": self.axis})
        self.candle_item = CandleItem([])
        self.pi.addItem(self.candle_item)

        self.vi = self.addPlot(row=1, col=0)
        self.vi.setMenuEnabled(False)
        self.vi.showGrid(x=False, y=False, alpha=0.2)
        self.vi.setLabel("left", "Объём")
        self.vi.setXLink(self.pi)
        self.vaxis = TimeAxis([], orientation="bottom")
        self.vi.setAxisItems({"bottom": self.vaxis})


        # перекрестье
        self.vline = pg.InfiniteLine(angle=90, movable=False,
                                      pen=pg.mkPen("#8892a0", style=QtCore.Qt.DashLine))
        self.hline = pg.InfiniteLine(angle=0, movable=False,
                                      pen=pg.mkPen("#8892a0", style=QtCore.Qt.DashLine))
        self.pi.addItem(self.vline, ignoreBounds=True)
        self.pi.addItem(self.hline, ignoreBounds=True)
        self.label = pg.TextItem(anchor=(0, 1), color="#f0f3f6")
        self.pi.addItem(self.label)
        self.scene().sigMouseMoved.connect(self._mouse_moved)
        self.scene().sigMouseClicked.connect(self._mouse_clicked)

        self.overlay_items = {}
        self.level_items = {}

    # ---------- данные ----------
    def set_candles(self, candles):
        for k, c in enumerate(candles):
            c["i"] = k
        self.times = [c["t"] for c in candles]
        self.axis.times = self.times
        self.vaxis.times = self.times
        self.candle_item.set_data(candles)
        if candles:
            self.pi.setXRange(max(0, len(candles) - 150), len(candles) + 2, padding=0)
            pad = (max(c["h"] for c in candles) - min(c["l"] for c in candles)) * 0.05
            self.pi.setYRange(min(c["l"] for c in candles) - pad,
                              max(c["h"] for c in candles) + pad)
            self._set_volume(candles)

    def _set_volume(self, candles):
        for it in list(self.vi.listDataItems()):
            self.vi.removeItem(it)
        if not candles:
            return
        xs = [c["i"] for c in candles]
        vs = [c["v"] for c in candles]
        cs = [UP if c["c"] >= c["o"] else DOWN for c in candles]
        bg = pg.BarGraphItem(x0=[x - 0.32 for x in xs], x1=[x + 0.32 for x in xs],
                             y0=0, y1=vs, brushes=cs, pens=cs)
        self.vi.addItem(bg)

    # ---------- индикаторы ----------
    def set_overlay(self, name, values, color):
        self.clear_overlay(name)
        xs = [i for i, v in enumerate(values) if v is not None]
        ys = [v for v in values if v is not None]
        if not xs:
            return
        it = self.pi.plot(xs, ys, pen=pg.mkPen(color, width=2))
        self.overlay_items[name] = it

    def clear_overlay(self, name):
        it = self.overlay_items.pop(name, None)
        if it:
            self.pi.removeItem(it)

    def set_panel(self, name, values, color, title=""):
        """Отдельная панель (RSI/MACD) под объёмами — упрощённо рисуем в vi+1."""
        self.clear_panel(name)
        xs = [i for i, v in enumerate(values) if v is not None]
        ys = [v for v in values if v is not None]
        if not xs:
            return
        row = 2
        plot = getattr(self, "_panel_%s" % name, None)
        if plot is None:
            plot = self.addPlot(row=row, col=0)
            plot.setMenuEnabled(False)
            plot.showGrid(x=False, y=True, alpha=0.2)
            plot.setXLink(self.pi)
            plot.setLabel("left", title)
            pax = TimeAxis(self.times, orientation="bottom")
            plot.setAxisItems({"bottom": pax})
            setattr(self, "_panel_%s" % name, plot)
            plot._axis = pax
        if plot._axis.times != self.times:
            plot._axis.times = self.times
        plot.plot(xs, ys, pen=pg.mkPen(color, width=2))

    def clear_panel(self, name):
        plot = getattr(self, "_panel_%s" % name, None)
        if plot:
            for it in list(plot.listDataItems()):
                plot.removeItem(it)
            plot.setVisible(True)

    # ---------- уровни ----------
    def set_level(self, name, y, color, label=""):
        self.clear_level(name)
        if y is None:
            return
        line = pg.InfiniteLine(pos=y, angle=0,
                               pen=pg.mkPen(color, width=1, style=QtCore.Qt.DashLine))
        self.pi.addItem(line)
        txt = pg.TextItem(label + " %.2f" % y, color=color, anchor=(0, 1))
        txt.setPos(2, y)
        self.pi.addItem(txt)
        self.level_items[name] = (line, txt)

    def clear_level(self, name):
        v = self.level_items.pop(name, None)
        if v:
            for it in v:
                self.pi.removeItem(it)

    # ---------- мышь ----------
    def _mouse_moved(self, pos):
        if not self.candle_item.candles:
            return
        vb = self.pi.vb
        if not self.sceneBoundingRect().contains(pos):
            self.vline.hide(); self.hline.hide(); self.label.hide()
            return
        mp = vb.mapSceneToView(pos)
        self.vline.setPos(mp.x())
        self.hline.setPos(mp.y())
        self.vline.show(); self.hline.show()
        i = int(round(mp.x()))
        cs = self.candle_item.candles
        if 0 <= i < len(cs):
            c = cs[i]
            import datetime
            t = datetime.datetime.fromtimestamp(c["t"])
            self.label.setText(
                "%s  O:%.2f H:%.2f L:%.2f C:%.2f  V:%d" % (
                    t.strftime("%d.%m %H:%M"), c["o"], c["h"], c["l"], c["c"], c["v"]))
            self.label.setPos(i, min(c["l"] for c in cs))
            self.label.show()
        else:
            self.label.hide()

    def _mouse_clicked(self, ev):
        pass
