# -*- coding: utf-8 -*-
"""Торговый движок AlphaTrader: позиции, P&L, стоп/тейк, трейлинг-стоп.

Режимы:
  PAPER — сделка фиксируется локально по последней цене (без реального ордера).
  LIVE  — реальный рыночный ордер через T-Invest API.

Трейлинг-стоп реализован на клиенте: дистанция в пунктах цены,
активация после минимальной прибыли. Работает, пока запущен терминал.
"""
import json
import os

from PySide6.QtCore import QObject, Signal

STORE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "positions.json")


class Position:
    def __init__(self, symbol, figi, direction, lots, entry, lot_size=1,
                 sl=None, tp=None, trail_dist=0.0, trail_min_profit=0.0):
        self.symbol = symbol
        self.figi = figi
        self.direction = direction          # LONG / SHORT
        self.lots = int(lots)
        self.entry = float(entry)
        self.lot_size = int(lot_size) or 1
        self.sl = float(sl) if sl else None
        self.tp = float(tp) if tp else None
        self.trail_dist = float(trail_dist or 0.0)
        self.trail_min_profit = float(trail_min_profit or 0.0)
        self.extreme = float(entry)         # максимум (лонг) / минимум (шорт)
        self.last = float(entry)

    def pnl(self):
        d = 1.0 if self.direction == "LONG" else -1.0
        return (self.last - self.entry) * d * self.lots * self.lot_size

    def trail_active(self):
        if self.trail_dist <= 0:
            return False
        d = 1.0 if self.direction == "LONG" else -1.0
        return (self.last - self.entry) * d >= self.trail_min_profit

    def to_dict(self):
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, d):
        p = cls(
            d.get("symbol", ""), d.get("figi", ""), d.get("direction", "LONG"),
            d.get("lots", 1), d.get("entry", 0.0), d.get("lot_size", 1),
            d.get("sl"), d.get("tp"), d.get("trail_dist", 0.0),
            d.get("trail_min_profit", 0.0),
        )
        p.extreme = float(d.get("extreme", p.entry))
        p.last = float(d.get("last", p.entry))
        return p


class TradingEngine(QObject):
    positionsChanged = Signal()
    priceUpdated = Signal(str, float)           # symbol, price
    positionClosed = Signal(dict)               # итог закрытия
    statusMessage = Signal(str)

    def __init__(self, live=False, api=None, account_id=None, parent=None):
        super().__init__(parent)
        self.live = live
        self.api = api            # AsyncApi
        self.account_id = account_id
        self.positions = []
        self.closed_history = []
        self._load()

    # ---------- хранение ----------
    try:
        with open('wallet.json', 'r') as f:
            data = json.load(f)

            # Обработка разных форматов данных
            if isinstance(data, dict):
                self.positions = [Position.from_dict(d) for d in data.get("positions", [])]
                self.balance = data.get("balance", 1000000.0)
            elif isinstance(data, list):
                # Обрабатываем старый формат
                self.positions = [Position.from_dict(d) for d in data]
                self.balance = 1000000.0  # Устанавливаем баланс по умолчанию
            else:
                raise ValueError("Неверный формат данных в wallet.json")

    except (FileNotFoundError, json.JSONDecodeError, ValueError) as e:
        print(f"Ошибка загрузки кошелька: {str(e)}. Создаем новый.")
        self.positions = []
        self.balance = 1000000.0
        try:
            with open(STORE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.positions = [Position.from_dict(d) for d in data.get("positions", [])]
            self.closed_history = data.get("closed", [])
        except (OSError, ValueError):
            self.positions = []

    def save(self):
        try:
            with open(STORE_FILE, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "positions": [p.to_dict() for p in self.positions],
                        "closed": self.closed_history[-100:],
                    },
                    f, ensure_ascii=False, indent=1,
                )
        except OSError:
            pass

    # ---------- сделки ----------
    def open_position(self, symbol, figi, direction, lots, price, lot_size,
                      sl=None, tp=None, trail_dist=0.0, trail_min_profit=0.0):
        if self.live and self.api and self.api.client:
            d = "ORDER_DIRECTION_BUY" if direction == "LONG" else "ORDER_DIRECTION_SELL"
            acc = self.account_id

            def _ok(resp):
                self.statusMessage.emit(
                    "LIVE: ордер отправлен (%s), id=%s" % (
                        direction, resp.get("orderId", "?")))
                pos = Position(symbol, figi, direction, lots, price, lot_size,
                               sl, tp, trail_dist, trail_min_profit)
                self.positions.append(pos)
                self.save()
                self.positionsChanged.emit()

            def _err(e):
                self.statusMessage.emit("LIVE: ордер отклонён — %s" % e)
            self.api.run(self.api.client.post_market_order, _ok, _err,
                         acc, figi, lots, d)
        else:
            pos = Position(symbol, figi, direction, lots, price, lot_size,
                           sl, tp, trail_dist, trail_min_profit)
            self.positions.append(pos)
            self.save()
            self.statusMessage.emit("PAPER: %s %s x%s по %.2f" % (
                direction, symbol, lots, price))
            self.positionsChanged.emit()

    def close_position(self, idx, price=None):
        if idx < 0 or idx >= len(self.positions):
            return
        p = self.positions[idx]
        price = price or p.last
        pnl = p.pnl()
        self.closed_history.append({
            "symbol": p.symbol, "direction": p.direction, "lots": p.lots,
            "entry": p.entry, "exit": price, "pnl": round(pnl, 2),
        })
        if self.live and self.api and self.api.client:
            d = "ORDER_DIRECTION_SELL" if p.direction == "LONG" else "ORDER_DIRECTION_BUY"
            acc = self.account_id

            def _ok(resp):
                self.statusMessage.emit("LIVE: позиция %s закрыта" % p.symbol)

            def _err(e):
                self.statusMessage.emit("LIVE: закрытие отклонено — %s" % e)
            self.api.run(self.api.client.post_market_order, _ok, _err,
                         acc, p.figi, p.lots, d)
        self.positions.pop(idx)
        self.save()
        self.positionClosed.emit({"symbol": p.symbol, "pnl": pnl})
        self.positionsChanged.emit()

    def clear_all(self):
        self.positions = []
        self.save()
        self.positionsChanged.emit()

    # ---------- тики ----------
    def on_price(self, symbol, price):
        self.priceUpdated.emit(symbol, price)
        changed = False
        for i, p in enumerate(list(self.positions)):
            if p.symbol != symbol:
                continue
            p.last = price
            d = 1.0 if p.direction == "LONG" else -1.0
            if d > 0:
                p.extreme = max(p.extreme, price)
            else:
                p.extreme = min(p.extreme, price)
            # трейлинг-стоп
            if p.trail_dist > 0 and p.trail_active():
                if d > 0:
                    new_sl = p.extreme - p.trail_dist
                    if p.sl is None or new_sl > p.sl:
                        p.sl = new_sl
                        self.statusMessage.emit(
                            "%s: трейлинг подтянул SL до %.2f" % (symbol, new_sl))
                else:
                    new_sl = p.extreme + p.trail_dist
                    if p.sl is None or new_sl < p.sl:
                        p.sl = new_sl
                        self.statusMessage.emit(
                            "%s: трейлинг подтянул SL до %.2f" % (symbol, new_sl))
            # срабатывания
            close_reason = None
            if p.sl is not None and d * (price - p.sl) <= 0:
                close_reason = "SL %.2f" % p.sl
            elif p.tp is not None and d * (price - p.tp) >= 0:
                close_reason = "TP %.2f" % p.tp
            if close_reason:
                self.statusMessage.emit("%s: закрытие по %s" % (symbol, close_reason))
                self.close_position(i, price if self.live else p.sl or p.tp or price)
            changed = True
        if changed:
            self.positionsChanged.emit()
