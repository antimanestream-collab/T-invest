# -*- coding: utf-8 -*-
"""Индикаторы для свечей: списки значений той же длины, что данные."""
import math


def sma(values, period=14):
    n = len(values)
    out = [None] * n
    if n < period:
        return out
    s = 0.0
    for i, v in enumerate(values):
        s += v
        if i >= period:
            s -= values[i - period]
        if i >= period - 1:
            out[i] = s / period
    return out


def ema(values, period=20):
    n = len(values)
    out = [None] * n
    if n == 0:
        return out
    k = 2.0 / (period + 1.0)
    prev = None
    for i, v in enumerate(values):
        if prev is None:
            if i >= period - 1:
                prev = sum(values[: period]) / period
                out[i] = prev
        else:
            prev = v * k + prev * (1 - k)
            out[i] = prev
    return out


def rsi(values, period=14):
    n = len(values)
    out = [None] * n
    if n <= period:
        return out
    gains, losses = [], []
    for i in range(1, n):
        d = values[i] - values[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    out[period] = _rsi_val(avg_gain, avg_loss)
    for i in range(period + 1, n):
        g = gains[i - 1]
        l = losses[i - 1]
        avg_gain = (avg_gain * (period - 1) + g) / period
        avg_loss = (avg_loss * (period - 1) + l) / period
        out[i] = _rsi_val(avg_gain, avg_loss)
    return out


def _rsi_val(avg_gain, avg_loss):
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - 100.0 / (1.0 + rs)


def macd(values, fast=12, slow=26, signal=9):
    ef = ema(values, fast)
    es = ema(values, slow)
    macd_line = [
        (f - s) if (f is not None and s is not None) else None
        for f, s in zip(ef, es)
    ]
    # EMA по macd-линии с учётом None в начале
    first_idx = next((i for i, v in enumerate(macd_line) if v is not None), None)
    signal_line = [None] * len(values)
    if first_idx is not None:
        vals = macd_line[first_idx:]
        esig = ema(vals, signal)
        for j, v in enumerate(esig):
            signal_line[first_idx + j] = v
    return macd_line, signal_line


def bollinger(values, period=20, dev=2.0):
    n = len(values)
    mid = sma(values, period)
    up = [None] * n
    low = [None] * n
    for i in range(period - 1, n):
        window = values[i - period + 1 : i + 1]
        m = mid[i]
        if m is None:
            continue
        var = sum((x - m) ** 2 for x in window) / period
        sd = math.sqrt(var)
        up[i] = m + dev * sd
        low[i] = m - dev * sd
    return mid, up, low
