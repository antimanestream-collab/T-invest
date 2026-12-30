# -*- coding: utf-8 -*-
"""Клиент T-Invest REST API + загрузчик .env для AlphaTrader PY."""
import json
import os
import ssl
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

# Проверка SSL-сертификатов через системное хранилище Windows.
# Решает ошибку SSLCertVerificationError, когда антивирус или корпоративный
# прокси подменяют сертификаты, а набор certifi их не признаёт.
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass  # truststore не установлен - работаем через стандартный ssl

import requests

BASE_URL = "https://invest-public-api.tinkoff.ru/rest"

INTERVALS = {
    "M1": "CANDLE_INTERVAL_1_MIN",
    "M5": "CANDLE_INTERVAL_5_MIN",
    "M15": "CANDLE_INTERVAL_15_MIN",
    "H1": "CANDLE_INTERVAL_HOUR",
    "D1": "CANDLE_INTERVAL_DAY",
}


def load_env(paths):
    """Ищет и читает .env. Возвращает dict ключ=значение."""
    for p in paths:
        if os.path.isfile(p):
            env = {}
            try:
                with open(p, "r", encoding="utf-8-sig") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#") or "=" not in line:
                            continue
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip('"').strip("'")
                        if k and v:
                            env[k] = v
            except OSError:
                continue
            if env:
                return env
    return {}


def token_from_env(paths):
    env = load_env(paths)
    if "TINVEST_TOKEN" in env:
        return env["TINVEST_TOKEN"]
    for p in paths:
        tok_file = os.path.join(os.path.dirname(p), "token.txt")
        if os.path.isfile(tok_file):
            try:
                with open(tok_file, "r", encoding="utf-8") as f:
                    tok = f.read().strip()
                if tok:
                    return tok
            except OSError:
                pass
    return None


def q2f(q):
    """Кванты T-Invest (units + nano) -> float."""
    if q is None:
        return 0.0
    if isinstance(q, (int, float)):
        return float(q)
    try:
        units = float(q.get("units", 0) or 0)
        nano = float(q.get("nano", 0) or 0)
        return units + nano / 1e9
    except (TypeError, ValueError):
        return 0.0


class ApiError(Exception):
    pass


class TInvestClient:
    """Синхронный REST-клиент. Вызывается из фоновых потоков."""

    def __init__(self, token, timeout=15):
        self.token = token
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        })

    def post(self, path, body=None):
        url = BASE_URL + path
        r = self.s.post(url, data=json.dumps(body or {}), timeout=self.timeout)
        if r.status_code >= 400:
            raise ApiError("HTTP %s: %s" % (r.status_code, r.text[:300]))
        if not r.text:
            return {}
        return r.json()

    # ---- сервисы ----
    def get_accounts(self):
        d = self.post("/tinkoff.public.invest.api.contract.v1.UsersService/GetAccounts")
        accs = [a["id"] for a in d.get("accounts", [])]
        return accs

    def find_instrument(self, query):
        d = self.post(
            "/tinkoff.public.invest.api.contract.v1.InstrumentsService/FindInstrument",
            {"query": query},
        )
        out = []
        for i in d.get("instruments", []):
            out.append({
                "ticker": i.get("ticker", ""),
                "figi": i.get("figi", ""),
                "class_code": i.get("classCode", ""),
                "name": i.get("name", ""),
                "instrument_type": i.get("instrumentType", ""),
                "lot": int(i.get("lot", 1) or 1),
            })
        return out

    def shares_list(self):
        d = self.post(
            "/tinkoff.public.invest.api.contract.v1.InstrumentsService/Shares",
            {"instrumentStatus": "INSTRUMENT_STATUS_BASE"},
        )
        return [i for i in self._norm_instruments(d.get("instruments", []), "share")]

    def etfs_list(self):
        d = self.post(
            "/tinkoff.public.invest.api.contract.v1.InstrumentsService/Etfs",
            {"instrumentStatus": "INSTRUMENT_STATUS_BASE"},
        )
        return [i for i in self._norm_instruments(d.get("instruments", []), "etf")]

    def futures_list(self):
        d = self.post(
            "/tinkoff.public.invest.api.contract.v1.InstrumentsService/Futures",
            {"instrumentStatus": "INSTRUMENT_STATUS_BASE"},
        )
        return [i for i in self._norm_instruments(d.get("instruments", []), "future")]

    def _norm_instruments(self, items, ttype):
        for i in items:
            yield {
                "ticker": i.get("ticker", ""),
                "figi": i.get("figi", ""),
                "class_code": i.get("classCode", ""),
                "name": i.get("name", ""),
                "instrument_type": ttype,
                "lot": int(i.get("lot", 1) or 1),
            }

    def get_candles(self, figi, interval="M1", minutes=120):
        iv = INTERVALS.get(interval, "CANDLE_INTERVAL_1_MIN")
        now = datetime.now(timezone.utc).replace(microsecond=0)
        from_dt = now - timedelta(minutes=minutes)
        d = self.post(
            "/tinkoff.public.invest.api.contract.v1.MarketDataService/GetCandles",
            {
                "figi": figi,
                "interval": iv,
                "from": from_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        )
        out = []
        for c in d.get("candles", []):
            ts = c.get("time", "")
            try:
                t = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
            except ValueError:
                t = 0
            out.append({
                "t": t,
                "o": q2f(c.get("open")),
                "h": q2f(c.get("high")),
                "l": q2f(c.get("low")),
                "c": q2f(c.get("close")),
                "v": int(c.get("volume", 0) or 0),
            })
        out.sort(key=lambda x: x["t"])
        return out

    def last_price(self, figi):
        d = self.post(
            "/tinkoff.public.invest.api.contract.v1.MarketDataService/GetLastPrice",
            {"figi": [figi]},
        )
        lp = d.get("lastPrices", [])
        if not lp:
            return None
        return q2f(lp[0].get("price"))

    def last_prices(self, figis):
        d = self.post(
            "/tinkoff.public.invest.api.contract.v1.MarketDataService/GetLastPrice",
            {"figi": list(figis)},
        )
        return {x["figi"]: q2f(x.get("price")) for x in d.get("lastPrices", []) if x.get("figi")}

    def portfolio_positions(self, account_id):
        d = self.post(
            "/tinkoff.public.invest.api.contract.v1.OperationsService/GetPortfolio",
            {"accountId": account_id},
        )
        out = []
        for p in d.get("positions", []):
            qty = q2f(p.get("quantity"))
            if qty == 0:
                continue
            out.append({
                "figi": p.get("figi", ""),
                "qty": qty,
                "avg": q2f(p.get("averagePositionPrice")),
                "instrument_type": p.get("instrumentType", ""),
            })
        return out

    def post_market_order(self, account_id, figi, lots, direction):
        body = {
            "accountId": account_id,
            "figi": figi,
            "quantity": int(lots),
            "direction": direction,  # ORDER_DIRECTION_BUY / SELL
            "orderType": "ORDER_TYPE_MARKET",
        }
        return self.post(
            "/tinkoff.public.invest.api.contract.v1.OrdersService/PostOrder", body
        )

    def instruments(self):
        """Собирает списки акций/фондов/фьючерсов для обзора рынка."""
        out = {"share": [], "etf": [], "future": []}
        try:
            out["share"] = self.shares_list()
        except ApiError as e:
            print("shares err:", e)
        try:
            out["etf"] = self.etfs_list()
        except ApiError as e:
            print("etfs err:", e)
        try:
            out["future"] = self.futures_list()
        except ApiError as e:
            print("futures err:", e)
        return out


class AsyncApi:
    """Обёртка: выполняет вызовы клиента в фоновом пуле и возвращает
    результат/ошибку обратно в главный поток через колбэк-функции."""

    def __init__(self, client=None):
        self.client = client
        self.pool = ThreadPoolExecutor(max_workers=4)

    def run(self, fn, on_ok, on_err, *args, **kwargs):
        if self.client is None:
            on_err(ApiError("нет токена"))
            return

        def job():
            try:
                res = fn(*args, **kwargs)
                on_ok(res)
            except Exception as e:  # noqa
                on_err(e)

        self.pool.submit(job)
