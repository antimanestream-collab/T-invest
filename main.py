# -*- coding: utf-8 -*-
"""AlphaTrader PY — торговый терминал (Python/PySide6).

Запуск:  python main.py
Токен:   файл .env рядом с main.py (TINVEST_TOKEN=...)
"""
import json
import os
import sys
import time

os.environ.setdefault("QT_API", "pyside6")

from PySide6 import QtCore, QtGui, QtWidgets

from api_client import AsyncApi, ApiError, TInvestClient, token_from_env
from chart import ChartWidget
from engine import TradingEngine

DARK_BG = "#131722"
PANEL_BG = "#1c2030"
BORDER = "#2a2e39"
TEXT = "#d1d4dc"
ACCENT = "#2962ff"
BUY = "#26a69a"
SELL = "#ef5350"

STYLE = f"""
QWidget {{ background: {DARK_BG}; color: {TEXT}; font-size: 12px; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {PANEL_BG}; border: 1px solid {BORDER}; padding: 3px; color: {TEXT};
}}
QTabWidget::pane {{ border: 1px solid {BORDER}; }}
QTabBar::tab {{ background: {PANEL_BG}; padding: 5px 14px; border: 1px solid {BORDER}; }}
QTabBar::tab:selected {{ background: {DARK_BG}; color: #ffffff; }}
QHeaderView::section {{ background: {PANEL_BG}; border: none; padding: 4px; }}
QTableWidget {{ gridline-color: {BORDER}; }}
QPushButton {{ padding: 6px 14px; border: 1px solid {BORDER}; }}
QPushButton:hover {{ border-color: #555; }}
QStatusBar {{ border-top: 1px solid {BORDER}; }}
QToolBar {{ border-bottom: 1px solid {BORDER}; spacing: 4px; }}
QListWidget, QTableWidget {{ background: {PANEL_BG}; }}
"""

TF_LIST = ["M1", "M5", "M15", "H1", "D1"]
TF_MINUTES = {"M1": 120, "M5": 600, "M15": 1440, "H1": 7200, "D1": 86400}


class Wallet:
    """Виртуальный счёт для DEMO: свободные средства, открытые позиции,
    реализованный результат. Сохраняется в wallet.json между запусками."""

    def __init__(self, path, start=1_000_000.0):
        self.path = path
        self.start = start
        self.free = start
        self.realized = 0.0
        self.open = []  # [символ, лоты, цена входа, затраты]
        self.load()

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"free": self.free, "realized": self.realized,
                           "open": self.open}, f, ensure_ascii=False)
        except OSError:
            pass

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
            self.free = float(d.get("free", self.start))
            self.realized = float(d.get("realized", 0.0))
            self.open = list(d.get("open", []))
        except (OSError, ValueError):
            pass

    def try_open(self, symbol, cost):
        if cost > self.free + 1e-9:
            return False, ("Недостаточно средств: нужно %.2f руб., свободно %.2f руб."
                           % (cost, self.free))
        self.free -= cost
        return True, ""

    def register(self, symbol, lots, entry, cost):
        self.open.append([symbol, lots, entry, cost])
        self.save()

    def close_by_symbol(self, symbol, pnl):
        for i, rec in enumerate(self.open):
            if rec[0] == symbol:
                self.free += rec[3] + pnl
                self.open.pop(i)
                self.realized += pnl
                self.save()
                return
        # позиция без учёта (осталась от прошлой версии) — просто фиксируем итог
        self.realized += pnl
        self.save()

    def frozen(self):
        return sum(r[3] for r in self.open)

    def reset(self):
        self.free = self.start
        self.realized = 0.0
        self.open = []
        self.save()



class PositionsModel(QtCore.QAbstractTableModel):
    HEAD = ["Символ", "Напр.", "Лоты", "Вход", "Текущ.", "P&L",
            "SL", "TP", "Трейлинг", ""]

    def __init__(self, engine):
        super().__init__()
        self.engine = engine

    def rowCount(self, p=QtCore.QModelIndex()):
        return len(self.engine.positions)

    def columnCount(self, p=QtCore.QModelIndex()):
        return len(self.HEAD)

    def headerData(self, s, o, r):
        if r == QtCore.Qt.Horizontal and o == QtCore.Qt.Vertical:
            return self.HEAD[s]
        return None

    def data(self, idx, role=QtCore.Qt.DisplayRole):
        if not idx.isValid() or idx.row() >= len(self.engine.positions):
            return None
        p = self.engine.positions[idx.row()]
        if role == QtCore.Qt.DisplayRole:
            col = idx.column()
            if col == 0: return p.symbol
            if col == 1: return "LONG" if p.direction == "LONG" else "SHORT"
            if col == 2: return str(p.lots)
            if col == 3: return "%.2f" % p.entry
            if col == 4: return "%.2f" % p.last
            if col == 5:
                pnl = p.pnl()
                return ("%+.2f" % pnl) if pnl >= 0 else ("−%.2f" % abs(pnl))
            if col == 6: return ("%.2f" % p.sl) if p.sl else "—"
            if col == 7: return ("%.2f" % p.tp) if p.tp else "—"
            if col == 8:
                return ("%.2f (акт.)" % p.trail_dist) if p.trail_active() else \
                       (("%.2f" % p.trail_dist) if p.trail_dist > 0 else "—")
        if role == QtCore.Qt.ForegroundRole and idx.column() == 5:
            return QtGui.QColor(BUY) if p.pnl() >= 0 else QtGui.QColor(SELL)
        if role == QtCore.Qt.ForegroundRole and idx.column() == 1:
            return QtGui.QColor(BUY) if p.direction == "LONG" else QtGui.QColor(SELL)
        return None

    def flags(self, idx):
        return QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable


class CloseButton(QtWidgets.QToolButton):
    def __init__(self, table, row, cb):
        super().__init__("✕")
        self.table = table
        self.row = row
        self.cb = cb
        self.setToolTip("Закрыть позицию")

    def mousePressEvent(self, ev):
        self.cb(self.row)


class MainWindow(QtWidgets.QMainWindow):
    price_sig = QtCore.Signal(object)
    candle_sig = QtCore.Signal(object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("AlphaTrader")
        self.resize(1400, 820)
        self.setStyleSheet(STYLE)

        self.tf = "M1"
        self.symbol = None
        self.figi = None
        self.lot_size = 1
        self.instruments = {"share": [], "etf": [], "future": []}
        self.instruments_ready = False
        self.live = False
        self._hold_until = 0.0

        paths = [
            os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"),
        ]
        token = token_from_env(paths)
        if token:
            self.client = TInvestClient(token)
            self.api = AsyncApi(self.client)
        else:
            self.client = None
            self.api = AsyncApi(None)

        self.engine = TradingEngine(live=False, api=self.api)
        self.engine.positionsChanged.connect(self.refresh_positions)
        self.engine.positionClosed.connect(self._pos_closed)
        self.engine.statusMessage.connect(self.status_msg)

        self._build_ui()
        self._poll = QtCore.QTimer(self)
        self._poll.timeout.connect(self._tick_prices)
        self._candles_timer = QtCore.QTimer(self)
        self._candles_timer.timeout.connect(self.load_candles)

        if token:
            self.status_msg("Токен найден, подключаюсь…")
            self.api.run(self.client.get_accounts, self._accounts_ok, self._accounts_err)
            self.api.run(self.client.instruments, self._instruments_ok, self._instruments_err)
        else:
            self.status_msg("Токен не найден — создайте .env (см. .env.example). DEMO-режим.")

    # ---------- интерфейс ----------
    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # тулбар
        tb = QtWidgets.QToolBar()
        tb.setMovable(False)
        self.addToolBar(tb)
        self.lbl_symbol = QtWidgets.QLabel("—")
        f = self.lbl_symbol.font(); f.setBold(True); f.setPointSize(11)
        self.lbl_symbol.setFont(f)
        tb.addWidget(self.lbl_symbol)
        tb.addSeparator()
        self.tf_btns = []
        for tf in TF_LIST:
            b = QtWidgets.QPushButton(tf)
            b.setCheckable(True)
            b.setChecked(tf == self.tf)
            b.clicked.connect(lambda _=False, t=tf: self.switch_tf(t))
            tb.addWidget(b)
            self.tf_btns.append(b)
        tb.addSeparator()
        self.btn_sma = QtWidgets.QPushButton("SMA 14")
        self.btn_sma.setCheckable(True)
        self.btn_sma.setChecked(True)
        self.btn_sma.clicked.connect(self._toggle_sma)
        self.btn_ema = QtWidgets.QPushButton("EMA 20")
        self.btn_ema.setCheckable(True)
        self.btn_ema.clicked.connect(self._toggle_ema)
        self.btn_boll = QtWidgets.QPushButton("Bollinger")
        self.btn_boll.setCheckable(True)
        self.btn_boll.clicked.connect(self._toggle_boll)
        self.btn_rsi = QtWidgets.QPushButton("RSI")
        self.btn_rsi.setCheckable(True)
        self.btn_rsi.clicked.connect(self._toggle_rsi)
        for b in (self.btn_ema, self.btn_boll, self.btn_rsi):
            tb.addWidget(b)
        tb.addSeparator()
        self.mode_btn = QtWidgets.QPushButton("DEMO")
        self.mode_btn.setToolTip("Переключить DEMO/LIVE (реальные сделки)")
        self.mode_btn.clicked.connect(self.toggle_live)
        tb.addWidget(self.mode_btn)
        self.reset_btn = QtWidgets.QPushButton("Сброс счёта")
        self.reset_btn.clicked.connect(self.reset_account)
        tb.addWidget(self.reset_btn)

        split = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        root.addWidget(split, 1)

        # обзор рынка
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(4, 4, 0, 4)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Поиск тикера…")
        self.search.textChanged.connect(self._filter_market)
        lv.addWidget(self.search)
        self.mkt_tabs = QtWidgets.QTabWidget()
        self.mkt_lists = {}
        for key, title in (("share", "Акции"), ("etf", "Фонды"), ("future", "Фьючерсы")):
            lw = QtWidgets.QListWidget()
            lw.itemClicked.connect(self._pick_symbol)
            self.mkt_tabs.addTab(lw, title)
            self.mkt_lists[key] = lw
        lv.addWidget(self.mkt_tabs, 1)
        split.addWidget(left)

        # центр: график + торговля
        center = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        split.addWidget(center)
        split.setSizes([220, 1180])

        self.chart = ChartWidget()
        center.addWidget(self.chart)

        # торговая панель
        trade = QtWidgets.QWidget()
        tv = QtWidgets.QVBoxLayout(trade)
        tv.setContentsMargins(4, 4, 4, 4)
        form_row = QtWidgets.QHBoxLayout()
        def field(label, widget):
            box = QtWidgets.QVBoxLayout()
            box.addWidget(QtWidgets.QLabel(label))
            box.addWidget(widget)
            form_row.addLayout(box)
        self.sp_lots = QtWidgets.QSpinBox()
        self.sp_lots.setRange(1, 100000)
        self.sp_lots.setValue(1)
        field("Лоты", self.sp_lots)
        self.sp_sl = QtWidgets.QDoubleSpinBox()
        self.sp_sl.setRange(0, 1e9); self.sp_sl.setDecimals(2)
        self.sp_sl.setSpecialValueText("нет")
        field("Stop-Loss", self.sp_sl)
        self.sp_tp = QtWidgets.QDoubleSpinBox()
        self.sp_tp.setRange(0, 1e9); self.sp_tp.setDecimals(2)
        self.sp_tp.setSpecialValueText("нет")
        field("Take-Profit", self.sp_tp)
        self.sp_trail = QtWidgets.QDoubleSpinBox()
        self.sp_trail.setRange(0, 1e9); self.sp_trail.setDecimals(2)
        self.sp_trail.setToolTip("Дистанция трейлинг-стопа в пунктах цены")
        field("Трейлинг", self.sp_trail)
        self.sp_trail_min = QtWidgets.QDoubleSpinBox()
        self.sp_trail_min.setRange(0, 1e9); self.sp_trail_min.setDecimals(2)
        self.sp_trail_min.setToolTip("Минимальная прибыль для активации трейлинга")
        field("Акт. трейлинга", self.sp_trail_min)
        form_row.addStretch(1)
        self.btn_buy = QtWidgets.QPushButton("КУПИТЬ  (B)")
        self.btn_buy.setStyleSheet(
            "background:%s;color:#fff;font-weight:bold;padding:10px 28px;" % BUY)
        self.btn_buy.clicked.connect(lambda: self.trade("LONG"))
        self.btn_sell = QtWidgets.QPushButton("ПРОДАТЬ  (S)")
        self.btn_sell.setStyleSheet(
            "background:%s;color:#fff;font-weight:bold;padding:10px 28px;" % SELL)
        self.btn_sell.clicked.connect(lambda: self.trade("SHORT"))
        form_row.addWidget(self.btn_buy)
        form_row.addWidget(self.btn_sell)
        tv.addLayout(form_row)

        self.pos_table = QtWidgets.QTableWidget()
        self.pos_model = PositionsModel(self.engine)
        self.pos_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.pos_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        tv.addWidget(self.pos_table, 1)
        self.pos_table.verticalHeader().setVisible(False)
        center.addWidget(trade)
        center.setSizes([560, 240])

        self.statusBar().showMessage("Инициализация…")
        self._last_price = {}
        self._sma_on = True
        self.wallet = Wallet(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "wallet.json"))
        self.price_sig.connect(self._on_prices)
        self.candle_sig.connect(self._on_candles)

    # ---------- загрузка ----------
    def _accounts_ok(self, accs):
        self.engine.account_id = accs[0] if accs else None
        self.status_msg("Счёт подключён: %s" % (self.engine.account_id or "?"))

    def _accounts_err(self, e):
        self.status_msg("Счета не получены: %s" % e)

    def _instruments_ok(self, data):
        self.instruments = data
        for key, lw in self.mkt_lists.items():
            lw.clear()
            for i in sorted(data.get(key, []), key=lambda x: x["ticker"]):
                lw.addItem("%s — %s" % (i["ticker"], i["name"][:40]))
        self.instruments_ready = True
        self.status_msg("Инструменты загружены: акции %d, фонды %d, фьючерсы %d" % (
            len(data["share"]), len(data["etf"]), len(data["future"])))
        self._poll.start(3000)
        self._candles_timer.start(5000)
        if not self.symbol:
            self._select_symbol("TMOS")

    def _instruments_err(self, e):
        self.status_msg("Список инструментов недоступен: %s" % e)

    # ---------- выбор символа ----------
    def _pick_symbol(self, item):
        self._select_symbol(item.text().split(" — ")[0].strip())

    def _select_symbol(self, ticker):
        found = None
        for lst in self.instruments.values():
            for i in lst:
                if i["ticker"] == ticker:
                    found = i
                    break
            if found:
                break
        if not found:
            if self.api.client:
                self.api.run(self.client.find_instrument,
                             lambda r: self._found_instrument(r, ticker),
                             self._instruments_err, ticker)
            return
        self._apply_symbol(found)

    def _found_instrument(self, res, ticker):
        if res:
            self._apply_symbol(res[0])

    def _apply_symbol(self, inst):
        self.symbol = inst["ticker"]
        self.figi = inst["figi"]
        self.lot_size = inst.get("lot", 1)
        self.lbl_symbol.setText("%s@" % self.symbol)
        self.load_candles()

    def _filter_market(self, text):
        text = text.strip().lower()
        for key, lw in self.mkt_lists.items():
            for r in range(lw.count()):
                it = lw.item(r)
                it.setHidden(bool(text) and text not in it.text().lower())

    # ---------- данные ----------
    def switch_tf(self, tf):
        self.tf = tf
        for b in self.tf_btns:
            b.setChecked(b.text() == tf)
        self.load_candles()

    def load_candles(self):
        if not (self.figi and self.api.client):
            return
        sym, figi, tf = self.symbol, self.figi, self.tf
        self.api.run(self.client.get_candles,
                     lambda c: self.candle_sig.emit((sym, c)),
                     lambda e: self.status_msg("Свечи: %s" % e),
                     figi, tf, TF_MINUTES[tf])

    def _on_candles(self, payload):
        sym, candles = payload
        if candles:
            self._apply_price(sym, candles[-1]["c"])
        if sym == self.symbol and candles:
            self.chart.set_candles(candles)
            self._apply_overlays(candles)
            self._draw_levels()
        self._update_status()

    def _apply_price(self, sym, price):
        self._last_price[sym] = price
        self.engine.on_price(sym, price)

    def _draw_levels(self):
        price = self._last_price.get(self.symbol)
        if price is not None:
            self.chart.set_level("last", price, ACCENT, "")
        for p in self.engine.positions:
            if p.symbol == self.symbol:
                self.chart.set_level("entry", p.entry, "#8892a0", "вход")
                self.chart.set_level("sl", p.sl, SELL, "SL")
                self.chart.set_level("tp", p.tp, BUY, "TP")

    def _apply_overlays(self, candles):
        closes = [c["c"] for c in candles]
        from indicators import bollinger, ema, rsi, sma
        self.chart.clear_overlay("sma")
        self.chart.clear_overlay("ema")
        self.chart.clear_overlay("boll_up")
        self.chart.clear_overlay("boll_low")
        self.chart.clear_panel("rsi")
        if self._sma_on:
            self.chart.set_overlay("sma", sma(closes, 14), "#ffd54f")
        if self.btn_ema.isChecked():
            self.chart.set_overlay("ema", ema(closes, 20), "#40c4ff")
        if self.btn_boll.isChecked():
            mid, up, low = bollinger(closes, 20, 2.0)
            self.chart.set_overlay("boll_up", up, "#b39ddb")
            self.chart.set_overlay("boll_low", low, "#b39ddb")
        if self.btn_rsi.isChecked():
            self.chart.set_panel("rsi", rsi(closes, 14), "#e040fb", "RSI 14")

    def _toggle_sma(self):
        self._sma_on = self.btn_sma.isChecked()
        if not self._sma_on:
            self.chart.clear_overlay("sma")
        self._refresh_overlays()

    def _toggle_ema(self):
        if not self.btn_ema.isChecked():
            self.chart.clear_overlay("ema")
        self._refresh_overlays()

    def _toggle_boll(self):
        if not self.btn_boll.isChecked():
            self.chart.clear_overlay("boll_up")
            self.chart.clear_overlay("boll_low")
        self._refresh_overlays()

    def _toggle_rsi(self):
        if not self.btn_rsi.isChecked():
            self.chart.clear_panel("rsi")
        self._refresh_overlays()

    def _refresh_overlays(self):
        if self.chart.candle_item.candles:
            self._apply_overlays(self.chart.candle_item.candles)

    # ---------- котировки ----------
    def _tick_prices(self):
        if not (self.api.client and self.instruments_ready):
            return
        figis = []
        if self.figi:
            figis.append(self.figi)
        figis += [p.figi for p in self.engine.positions]
        if figis:
            self.api.run(self.client.last_prices,
                         lambda pr: self.price_sig.emit(pr),
                         lambda e: self.price_sig.emit({"__err__": str(e)}),
                         figis)

    def _on_prices(self, payload):
        if "__err__" in payload:
            self.status_msg("Цены: %s" % payload["__err__"])
            return
        for figi, price in payload.items():
            self._apply_price(self._figi2symbol(figi), price)
        if self.figi:
            self._draw_levels()
        self._update_status()

    def _update_status(self):
        if time.monotonic() < self._hold_until:
            return
        floating = sum(p.pnl() for p in self.engine.positions)
        capital = (self.wallet.free + self.wallet.frozen()
                   + self.wallet.realized + floating)
        parts = [
            "Капитал %.2f руб." % capital,
            "свободно %.2f" % self.wallet.free,
            "реализ. P&L %+.2f" % self.wallet.realized,
            "плавающий P&L %+.2f" % floating,
            "позиций: %d" % len(self.engine.positions),
        ]
        price = self._last_price.get(self.symbol)
        if price is not None and self.symbol:
            parts.append("Цена %s: %.2f" % (self.symbol, price))
        parts.append("обновлено " + time.strftime("%H:%M:%S"))
        self.statusBar().showMessage(" • ".join(parts))

    def reset_account(self):
        ret = QtWidgets.QMessageBox.question(
            self, "Сброс счёта",
            "Закрыть все позиции по текущим ценам и вернуть баланс к 1 000 000 руб.?",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        if ret != QtWidgets.QMessageBox.Yes:
            return
        for row in reversed(range(len(self.engine.positions))):
            self.engine.close_position(row)
        self.wallet.reset()
        self._hold_until = 0.0
        self.status_msg("Счёт сброшен: 1 000 000 руб.")

    def _figi2symbol(self, figi):
        for lst in self.instruments.values():
            for i in lst:
                if i["figi"] == figi:
                    return i["ticker"]
        return figi

    # ---------- сделки ----------
    def trade(self, direction):
        if not self.symbol:
            self.status_msg("Сначала выберите инструмент")
            return
        if self.live and not self.engine.account_id:
            self.status_msg("LIVE недоступен: счёт не получен")
            return
        price = self._last_price.get(self.symbol)
        if price is None and self.chart.candle_item.candles:
            price = self.chart.candle_item.candles[-1]["c"]
            self._last_price[self.symbol] = price
        if price is None:
            self.status_msg("Нет текущей цены")
            return
        d = 1.0 if direction == "LONG" else -1.0
        sl = self.sp_sl.value() or None
        tp = self.sp_tp.value() or None
        if tp == 0:
            tp = None
        if sl is None:
            sl = price * (1 - 0.01 * d)  # дефолт: 1% от входа
        trail = self.sp_trail.value() or 0.0
        trail_min = self.sp_trail_min.value() or trail
        if not self.live:
            cost = self.sp_lots.value() * self.lot_size * price
            ok, msg = self.wallet.try_open(self.symbol, cost)
            if not ok:
                self.status_msg(msg)
                return
        before = len(self.engine.positions)
        self.engine.open_position(
            self.symbol, self.figi, direction, self.sp_lots.value(), price,
            self.lot_size, sl, tp, trail, trail_min)
        if not self.live:
            if len(self.engine.positions) > before:
                self.wallet.register(self.symbol, self.sp_lots.value(), price, cost)
            else:
                self.wallet.free += cost  # позиция не открылась — возвращаем деньги
                self.wallet.save()
            self._update_status()

    def refresh_positions(self):
        self.pos_table.setRowCount(len(self.engine.positions))
        for r in range(len(self.engine.positions)):
            for c in range(len(PositionsModel.HEAD) - 1):
                item = self.pos_table.item(r, c)
                if not item:
                    item = QtWidgets.QTableWidgetItem()
                    self.pos_table.setItem(r, c, item)
                item.setText(str(self.pos_model.data(self.pos_model.index(r, c)) or ""))
                fg = self.pos_model.data(self.pos_model.index(r, c), QtCore.Qt.ForegroundRole)
                if fg:
                    item.setForeground(fg)
                item.setTextAlignment(QtCore.Qt.AlignCenter)
            btn = self.pos_table.cellWidget(r, 9)
            if not btn:
                btn = CloseButton(self.pos_table, r, self._close_row)
                self.pos_table.setCellWidget(r, 9, btn)
        self.pos_table.resizeColumnsToContents()
        self._update_status()

    def _close_row(self, row):
        self.engine.close_position(row)

    def _pos_closed(self, info):
        pnl = info.get("pnl", 0.0)
        if not self.live:
            self.wallet.close_by_symbol(info["symbol"], pnl)
        self._hold_until = time.monotonic() + 20
        self.status_msg("Позиция %s закрыта: P&L %+.2f руб." % (info["symbol"], pnl))
        self._update_status()

    # ---------- режим ----------
    def toggle_live(self):
        if not self.live:
            ret = QtWidgets.QMessageBox.warning(
                self, "LIVE режим",
                "Включить реальный режим? Ордера будут отправляться брокеру "
                "реальными деньгами. Продолжить?",
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
            if ret != QtWidgets.QMessageBox.Yes:
                return
            self.live = True
            self.engine.live = True
            self.mode_btn.setText("● LIVE")
            self.mode_btn.setStyleSheet("color:#fff;background:%s;font-weight:bold;" % SELL)
            self.status_msg("LIVE режим: реальные ордера включены")
        else:
            self.live = False
            self.engine.live = False
            self.mode_btn.setText("DEMO")
            self.mode_btn.setStyleSheet("")
            self.status_msg("DEMO режим: сделки бумажные")

    def status_msg(self, s):
        self._hold_until = time.monotonic() + 15
        self.statusBar().showMessage(s)

    def keyPressEvent(self, ev):
        if ev.key() == QtCore.Qt.Key_B:
            self.trade("LONG")
        elif ev.key() == QtCore.Qt.Key_S:
            self.trade("SHORT")
        super().keyPressEvent(ev)


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
