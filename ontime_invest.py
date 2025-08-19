# -*- coding: utf-8 -*-
"""
ONTIME Invest – PyQt5 Dashboard

- چیدمان حرفه‌ای و فشرده: نام راست‌چین؛ قیمت/درصد چپ‌چین؛ بدون فضای اضافی
- منابع: TGJU (دلار، طلای ۱۸، سکه، شاخص کل) + CoinGecko (بیت‌کوین 24h/30d + قیمت دلاری)
          + Yahoo Finance (WTI, XAUUSD, S&P 500) برای قیمت و درصد 24h و تقریب 30d
- آپدیت دستی + خودکار هر 30 دقیقه با QTimer (گارد جلوگیری از تداخل)
- دکمه the Best Investments:
    * اگر prices.csv کنار اسکریپت باشد → از InvestmentEngine (الگوریتم) استفاده می‌کند
    * در غیر این‌صورت → رتبه‌بندی سبک مبتنی بر 24h/30d
- امضاء پایین صفحه
"""

import sys, re, math, os, json
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup

# تلاش برای بارگذاری وابستگی‌های الگوریتم
PANDAS_OK = True
try:
    import numpy as np
    import pandas as pd
except Exception:
    PANDAS_OK = False

from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton,
    QGridLayout, QHBoxLayout, QVBoxLayout, QSizePolicy
)

# ------------------ تنظیمات اندازه ------------------
APP_MIN_WIDTH = 460
BTN_H = 30
AUTO_UPDATE_MINUTES = 30

# ------------------ Session با Retry ------------------
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}
TIMEOUT = 12.0


def make_session():
    s = requests.Session()
    retries = Retry(total=3, backoff_factor=0.4, status_forcelist=(429, 500, 502, 503, 504))
    s.mount("https://", HTTPAdapter(max_retries=retries))
    s.mount("http://", HTTPAdapter(max_retries=retries))
    s.headers.update(HEADERS)
    return s


SESSION = make_session()

# ------------------ ارقام فارسی/عربی → انگلیسی ------------------
FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٬٫", "0123456789,.")
AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٬٫", "0123456789,.")


def fa_to_en(s: str) -> str:
    return s.translate(FA_DIGITS).translate(AR_DIGITS)


def first_num(text: str):
    if not text:
        return None
    t = fa_to_en(text.replace("\u200c", ""))
    m = re.search(r"-?\d{1,3}(?:[,\d]{0,})?(?:\.\d+)?", t)
    if not m:
        return None
    try:
        return float(m.group().replace(",", ""))
    except Exception:
        return None


# ------------------ واکشی و پارس TGJU ------------------
def fetch_html(url: str):
    try:
        r = SESSION.get(url, timeout=TIMEOUT)
        r.raise_for_status()
        return r.text
    except Exception as e:
        print(f"[fetch_html] {url} -> {e}")
        return None


def parse_tgju(html: str, labels=None):
    if not html:
        return {"last": math.nan, "pct24": math.nan, "pct30d": math.nan}
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text)

    patterns = [
        r"نرخ\s*فعلی[^0-9۰-۹]{0,40}([0-9۰-۹٬,\.]+)",
        r"قیمت\s*ریالی[^0-9۰-۹]{0,40}([0-9۰-۹٬,\.]+)",
        r"قیمت\s*هر\s*[^0-9۰-۹]{0,40}([0-9۰-۹٬,\.]+)\s*ریال",
        r"قیمت\s*[^0-9۰-۹]{0,40}([0-9۰-۹٬,\.]+)\s*(?:تومان|ریال)",
    ]
    if labels:
        for lab in labels:
            patterns.append(re.escape(lab) + r"[^0-9۰-۹]{0,40}([0-9۰-۹٬,\.]+)")

    last = None
    for p in patterns:
        m = re.search(p, text)
        if m:
            last = first_num(m.group(1))
            if last is not None:
                break

    pct24 = None
    for p in [
        r"(?:%|درصد)\s*تغییر(?:\s*روز(?:ی|انه)?)?[:\s\-–]*([\-0-9۰-۹\.,]+)",
        r"درصد\s*تغییر\s*نسبت\s*به\s*روز\s*گذشته\s*([\-0-9۰-۹\.,]+)",
    ]:
        m = re.search(p, text)
        if m:
            try:
                pct24 = float(fa_to_en(m.group(1)).replace(",", ""))
                break
            except Exception:
                pass

    pct30d = None
    for p in [
        r"درصد\s*تغییر\s*(?:ماه(?:انه)?|ماه\s*گذشته)[:\s\-–]*([\-0-9۰-۹\.,]+)",
        r"تغییر\s*ماهیانه[:\s\-–]*([\-0-9۰-۹\.,]+)",
        r"(?:30|۳۰)\s*روز\s*گذشته[:\s\-–]*([\-0-9۰-۹\.,]+)\s*%?",
    ]:
        m = re.search(p, text)
        if m:
            try:
                pct30d = float(fa_to_en(m.group(1)).replace(",", ""))
                break
            except Exception:
                pass

    return {
        "last": last if last is not None else math.nan,
        "pct24": pct24 if pct24 is not None else math.nan,
        "pct30d": pct30d if pct30d is not None else math.nan,
    }


URLS = {
    "dollar": "https://www.tgju.org/profile/price_dollar_rl",
    "gold18": "https://www.tgju.org/profile/geram18",
    "coin": "https://www.tgju.org/profile/retail_sekeb",
    "tse": "https://www.tgju.org/profile/bourse",
    # CoinGecko: 24h & 30d
    "btc": (
        "https://api.coingecko.com/api/v3/coins/markets"
        "?vs_currency=usd&ids=bitcoin&price_change_percentage=24h,30d"
    ),
    # Yahoo Finance chart endpoint for 30d approx and quote endpoint
    "yahoo_chart": "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=2mo&interval=1d",
    "yahoo_quote": "https://query1.finance.yahoo.com/v7/finance/quote?symbols={symbols}",
}


# ------------------ خواندن هر آیتم (TGJU + CoinGecko) ------------------
def get_dollar_tmn():
    h = fetch_html(URLS["dollar"])
    d = (
        parse_tgju(h, labels=["دلار", "دلار آزاد"]) if h else {"last": math.nan, "pct24": math.nan, "pct30d": math.nan}
    )
    if not math.isnan(d["last"]):
        d["last"] /= 10.0  # ریال → تومان
    return d


def get_gold_tmn():
    h = fetch_html(URLS["gold18"])
    d = (
        parse_tgju(h, labels=["طلای ۱۸", "گرم ۱۸", "گرم طلای ۱۸"]) if h else {"last": math.nan, "pct24": math.nan, "pct30d": math.nan}
    )
    if not math.isnan(d["last"]):
        d["last"] /= 10.0
    return d


def get_coin_tmn():
    h = fetch_html(URLS["coin"])
    d = (
        parse_tgju(h, labels=["سکه", "سکه بهار", "بهار آزادی"]) if h else {"last": math.nan, "pct24": math.nan, "pct30d": math.nan}
    )
    if not math.isnan(d["last"]):
        d["last"] /= 10.0
    return d


def get_tse_index():
    h = fetch_html(URLS["tse"])
    return parse_tgju(h, labels=["شاخص کل", "شاخص"]) if h else {"last": math.nan, "pct24": math.nan, "pct30d": math.nan}


def get_btc(usd_to_tmn=None):
    try:
        r = SESSION.get(URLS["btc"], timeout=TIMEOUT)
        r.raise_for_status()
        arr = r.json()
        if not arr:
            return {"last_tmn": math.nan, "last_usd": math.nan, "pct24": math.nan, "pct30d": math.nan}
        o = arr[0]
        price_usd = float(o.get("current_price", math.nan))
        pct24 = float(o.get("price_change_percentage_24h_in_currency", math.nan))
        pct30d = (
            float(o.get("price_change_percentage_30d_in_currency", math.nan))
            if o.get("price_change_percentage_30d_in_currency") is not None
            else math.nan
        )
        last_tmn = (price_usd * usd_to_tmn) if (usd_to_tmn and not math.isnan(price_usd)) else math.nan
        return {"last_tmn": last_tmn, "last_usd": price_usd, "pct24": pct24, "pct30d": pct30d}
    except Exception as e:
        print("[get_btc]", e)
        return {"last_tmn": math.nan, "last_usd": math.nan, "pct24": math.nan, "pct30d": math.nan}


# ------------------ Yahoo Finance: WTI / XAUUSD / S&P500 ------------------
def _yahoo_quote(symbols):
    try:
        url = URLS["yahoo_quote"].format(symbols=",".join(symbols))
        r = SESSION.get(url, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        results = data.get("quoteResponse", {}).get("result", [])
        out = {}
        for it in results:
            sym = it.get("symbol")
            last = it.get("regularMarketPrice")
            pct24 = it.get("regularMarketChangePercent")
            out[sym] = {
                "last": float(last) if last is not None else math.nan,
                "pct24": float(pct24) if pct24 is not None else math.nan,
            }
        return out
    except Exception as e:
        print("[_yahoo_quote]", e)
        return {}


def _yahoo_pct30d(symbol):
    """برآورد درصد 30 روز اخیر از روی دیتای روزانه 2 ماه اخیر."""
    try:
        url = URLS["yahoo_chart"].format(symbol=symbol)
        r = SESSION.get(url, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
        res = data.get("chart", {}).get("result", [])
        if not res:
            return math.nan
        ind = res[0]
        closes = ind.get("indicators", {}).get("quote", [{}])[0].get("close", [])
        closes = [c for c in closes if c is not None]
        if len(closes) < 25:
            return math.nan
        last = closes[-1]
        base = closes[-22] if len(closes) >= 22 else closes[0]
        if not base or base == 0:
            return math.nan
        return (last / base - 1.0) * 100.0
    except Exception as e:
        print("[_yahoo_pct30d]", e)
        return math.nan


def get_wti_usd():
    # Front-month WTI futures
    sym = "CL=F"
    q = _yahoo_quote([sym]).get(sym, {})
    last = q.get("last", math.nan)
    pct24 = q.get("pct24", math.nan)
    pct30d = _yahoo_pct30d(sym)
    return {"last": last, "pct24": pct24, "pct30d": pct30d}


def get_xauusd_usd():
    # Gold spot in USD
    sym = "XAUUSD=X"
    q = _yahoo_quote([sym]).get(sym, {})
    last = q.get("last", math.nan)
    pct24 = q.get("pct24", math.nan)
    pct30d = _yahoo_pct30d(sym)
    return {"last": last, "pct24": pct24, "pct30d": pct30d}


def get_spx_index():
    sym = "^GSPC"
    q = _yahoo_quote([sym]).get(sym, {})
    last = q.get("last", math.nan)
    pct24 = q.get("pct24", math.nan)
    pct30d = _yahoo_pct30d(sym)
    return {"last": last, "pct24": pct24, "pct30d": pct30d}


# ------------------ Thread واکشی ------------------
class FetchThread(QThread):
    done = pyqtSignal(dict)

    def run(self):
        res = {}
        d = get_dollar_tmn()
        res["dollar"] = d
        g = get_gold_tmn()
        res["gold18"] = g
        c = get_coin_tmn()
        res["coin"] = c
        t = get_tse_index()
        res["tse"] = t
        usd_to_tmn = d["last"] if not math.isnan(d["last"]) else None
        b = get_btc(usd_to_tmn)
        res["bitcoin"] = b

        # New items: WTI, XAUUSD, S&P 500
        res["wti"] = get_wti_usd()
        res["xauusd"] = get_xauusd_usd()
        res["spx"] = get_spx_index()

        self.done.emit(res)


# ------------------ قالب نمایش ------------------
def toman_fmt(x):
    if x is None or math.isnan(x):
        return "—"
    return f"{int(round(x)):,} تومان"


def usd_fmt(x):
    if x is None or math.isnan(x):
        return "—"
    return f"${x:,.2f}"


def num_fmt(x):
    if x is None or math.isnan(x):
        return "—"
    return f"{int(round(x)):,}"


def pct_fmt(x):
    if x is None or math.isnan(x):
        return "—"
    return f"{x:+.2f}%"


def pct_color(x):
    if x is None or math.isnan(x):
        return "color:#777;"
    return "color:#0a8a0a;" if x > 0 else ("color:#c20d0d;" if x < 0 else "color:#666;")


# امتیاز سبک در صورت نبود داده‌ی تاریخی
def quick_score(pct24, pct30d):
    p24 = 0.0 if (pct24 is None or math.isnan(pct24)) else pct24
    p30 = p24 if (pct30d is None or math.isnan(pct30d)) else pct30d
    return 0.7 * p24 + 0.3 * p30


# ------------------ الگوریتم کامل (در صورت وجود pandas + فایل) ------------------
if PANDAS_OK:
    from dataclasses import dataclass
    from typing import Optional, Dict

    def ema(series: pd.Series, span: int) -> pd.Series:
        return series.ewm(span=span, adjust=False).mean()

    def sma(series: pd.Series, window: int) -> pd.Series:
        return series.rolling(window=window, min_periods=window).mean()

    def rsi(series: pd.Series, period: int = 14) -> pd.Series:
        delta = series.diff()
        up = np.where(delta > 0, delta, 0.0)
        down = np.where(delta < 0, -delta, 0.0)
        roll_up = pd.Series(up, index=series.index).ewm(alpha=1 / period, adjust=False).mean()
        roll_down = pd.Series(down, index=series.index).ewm(alpha=1 / period, adjust=False).mean()
        rs = roll_up / (roll_down + 1e-12)
        return 100 - (100 / (1 + rs))

    def macd(price: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
        macd_line = ema(price, fast) - ema(price, slow)
        signal_line = ema(macd_line, signal)
        hist = macd_line - signal_line
        return macd_line, signal_line, hist

    @dataclass
    class FundamentalInputs:
        earnings_yield: float = None
        dividend_yield: float = None
        quality: float = None
        growth: float = None
        inflation_expectation: float = None
        real_rates: float = None
        inventory_change: float = None
        fx_gap_domestic_vs_global: float = None

    class FundamentalScorer:
        def __init__(self, weights: Dict[str, float] = None):
            self.weights = weights or {}

        def _z(self, x: pd.Series) -> pd.Series:
            return (x - x.mean()) / (x.std(ddof=0) + 1e-12)

        def score(self, fundamentals: Dict[str, FundamentalInputs]) -> pd.Series:
            df = pd.DataFrame.from_dict({k: vars(v) for k, v in fundamentals.items()}, orient="index")
            cols = []
            for c in df.columns:
                if df[c].notna().sum() == 0:
                    continue
                zc = self._z(df[c].fillna(df[c].median()))
                w = self.weights.get(c, 1.0)
                df[c] = zc * w
                cols.append(c)
            if not cols:
                return pd.Series(0.0, index=df.index)
            return df[cols].sum(axis=1)

    class TechnicalScorer:
        def __init__(self, trend_window: int = 200):
            self.weights = {1: 0.5, 7: 1.0, 30: 2.0, 90: 2.0, 180: 1.0, 365: 0.5}
            self.trend_window = trend_window

        def _mom(self, price: pd.Series, d: int) -> pd.Series:
            return price.pct_change(d)

        def score_one(self, price: pd.Series) -> pd.Series:
            moms = []
            for d, w in self.weights.items():
                m = self._mom(price, d)
                moms.append((m / (m.rolling(252).std() + 1e-12)) * w)
            mom_score = sum(moms)
            r = rsi(price, 14)
            rsi_adj = pd.Series(np.where(r < 30, 0.5, np.where(r > 70, -0.5, 0.0)), index=price.index)
            trend_ok = (price > sma(price, self.trend_window)).astype(float)
            macd_line, signal_line, _ = macd(price)
            macd_signal = (macd_line - signal_line)
            tech_score = (mom_score + 0.2 * macd_signal + rsi_adj) * trend_ok
            return tech_score

        def score(self, prices: pd.DataFrame) -> pd.DataFrame:
            return prices.apply(self.score_one)

    def combine_scores(fundamental: pd.Series, technical: pd.Series, alpha_f=0.4, alpha_t=0.6) -> pd.Series:
        f = (fundamental - fundamental.mean()) / (fundamental.std(ddof=0) + 1e-12)
        t = (technical - technical.mean()) / (technical.std(ddof=0) + 1e-12)
        return alpha_f * f + alpha_t * t

    def volatility_target_positions(
        signals: pd.Series, returns: pd.DataFrame, target_annual_vol=0.12, lookback=20
    ) -> pd.Series:
        recent_vol = returns.rolling(lookback).std().iloc[-1] * np.sqrt(252)
        scale = target_annual_vol / (recent_vol.replace(0, np.nan))
        scale = scale.clip(upper=5.0).fillna(0.0)
        return signals * scale

    def risk_parity_weights(cov: pd.DataFrame, max_iter=5000, tol=1e-8) -> pd.Series:
        n = cov.shape[0]
        w = np.ones(n) / n
        cov_m = cov.values
        for _ in range(max_iter):
            port_var = w @ cov_m @ w
            mrc = cov_m @ w
            rc = w * mrc
            target = port_var / n
            grad = rc - target
            w = w * (target / (rc + 1e-12))
            w = np.maximum(w, 0)
            s = w.sum()
            if s == 0:
                w = np.ones(n) / n
            else:
                w /= s
            if np.linalg.norm(grad) < tol:
                break
        return pd.Series(w, index=cov.index)

    class InvestmentEngine:
        def __init__(
            self,
            prices: pd.DataFrame,
            fundamentals: Dict[str, FundamentalInputs] = None,
            target_annual_vol: float = 0.12,
            trend_window: int = 200,
            vol_lookback: int = 20,
            alpha_f: float = 0.4,
            alpha_t: float = 0.6,
        ):
            self.prices = prices.sort_index()
            self.returns = self.prices.pct_change().dropna(how="all")
            self.fundamentals = fundamentals or {c: FundamentalInputs() for c in prices.columns}
            self.target_annual_vol = target_annual_vol
            self.trend_window = trend_window
            self.vol_lookback = vol_lookback
            self.alpha_f = alpha_f
            self.alpha_t = alpha_t
            self.fund = FundamentalScorer()
            self.tech = TechnicalScorer(trend_window=self.trend_window)

        def build_signals(self, when=None) -> pd.Series:
            tech_df = self.tech.score(self.prices)
            tech_last = tech_df.iloc[-1] if when is None else tech_df.loc[: when].iloc[-1]
            fscore = self.fund.score(self.fundamentals).reindex(tech_last.index).fillna(0.0)
            comb = combine_scores(fscore, tech_last, alpha_f=self.alpha_f, alpha_t=self.alpha_t)
            comb = comb / (comb.abs().max() + 1e-12)
            return comb

        def allocate(self, when=None) -> pd.Series:
            signals = self.build_signals(when)
            recent_returns = self.returns if when is None else self.returns.loc[: when]
            vt_pos = volatility_target_positions(signals, recent_returns, self.target_annual_vol, self.vol_lookback)
            cov = recent_returns.tail(252).cov()
            rp_w = risk_parity_weights(cov)
            w = (vt_pos.abs() / (vt_pos.abs().sum() + 1e-12)) * np.sign(vt_pos)
            mag = 0.5 * w.abs() + 0.5 * rp_w
            final_w = mag * np.sign(w)
            gross = final_w.abs().sum()
            if gross > 0:
                final_w = final_w / gross
            return final_w


# ------------------ UI ------------------
class App(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ONTIME Invest.")
        self.setLayoutDirection(Qt.RightToLeft)

        # ریشه با حداکثر فشردگی
        root = QVBoxLayout()
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # دکمه‌ها
        top = QHBoxLayout()
        top.setSpacing(6)
        self.btn_update = QPushButton("Update All")
        self.btn_update.setFixedHeight(BTN_H)
        self.btn_best = QPushButton("the Best Investments")
        self.btn_best.setFixedHeight(BTN_H)
        self.btn_update.clicked.connect(self.update_all)
        self.btn_best.clicked.connect(self.on_best)
        top.addWidget(self.btn_update)
        top.addWidget(self.btn_best)
        root.addLayout(top)

        # جدول: سه ستون فشرده (نام راست، قیمت چپ، درصد چپ)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 5)
        grid.setColumnStretch(1, 4)
        grid.setColumnStretch(2, 3)

        small = QFont()
        small.setPointSize(10)
        tiny = QFont()
        tiny.setPointSize(9)

        self.rows = [
            ("dollar", "دلار آزاد"),
            ("gold18", "طلای ۱۸ عیار"),
            ("coin", "سکه"),
            ("bitcoin", "بیت‌کوین"),
            ("xauusd", "طلای جهانی"),
            ("wti", "نفت WTI"),
            ("spx", "S&P 500"),
            ("tse", "شاخص کل بورس"),
        ]

        self.name_labels = {}
        self.price_labels = {}
        self.pct_labels = {}
        self.btc_usd_inline = QLabel("")

        bitcoin_row_index = None
        for r, (key, title) in enumerate(self.rows):
            name = QLabel(title)
            name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            name.setFont(small)
            price = QLabel("—")
            price.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            price.setFont(small)
            pct = QLabel("—")
            pct.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            pct.setFont(small)
            pct.setStyleSheet("color:#777;")

            grid.addWidget(name, r, 0)
            grid.addWidget(price, r, 1)
            grid.addWidget(pct, r, 2)

            self.name_labels[key] = name
            self.price_labels[key] = price
            self.pct_labels[key] = pct
            if key == "bitcoin":
                bitcoin_row_index = r

        # قیمت دلاری بیت‌کوین به صورت متن کوچک کنار قیمت تومانی (بدون ردیف اضافه)
        self.btc_usd_inline.setFont(tiny)
        self.btc_usd_inline.setStyleSheet("color:#888;")
        if bitcoin_row_index is None:
            bitcoin_row_index = 3
        grid.addWidget(self.btc_usd_inline, bitcoin_row_index, 1, alignment=Qt.AlignLeft)

        root.addLayout(grid)

        # پیام پایین + امضاء، فشرده
        self.msg = QLabel("آماده.")
        self.msg.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.msg.setStyleSheet("color:#555; border-top:1px solid #ddd; padding-top:4px; font-size:11px;")
        root.addWidget(self.msg)

        signature = QLabel("Developed by Farid AttarHamidi")
        signature.setAlignment(Qt.AlignCenter)
        signature.setStyleSheet("color:#999; font-size:10px; padding-top:2px;")
        root.addWidget(signature)

        self.setLayout(root)

        # اجازه بده ارتفاع بر اساس محتوا تنظیم شود؛ فقط حداقل عرض را ثابت می‌کنیم
        self.setMinimumWidth(APP_MIN_WIDTH)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.adjustSize()

        # وضعیت
        self._results = None
        self._busy = False

        # تایمر آپدیت خودکار
        self.timer = QTimer(self)
        self.timer.setInterval(AUTO_UPDATE_MINUTES * 60 * 1000)
        self.timer.timeout.connect(self._auto_update_tick)
        self.timer.start()

        # موتور سرمایه‌گذاری (وقتی فایل باشد لود می‌شود)
        self.engine_ready = False
        self.engine_error = None

        self.update_all()

    # ------------------ بروزرسانی همه ------------------
    def update_all(self):
        if self._busy:
            self.set_msg("در حال بروزرسانی قبلی…")
            return
        self._busy = True
        self.set_msg("در حال بروزرسانی…")
        self.btn_update.setEnabled(False)
        self.btn_best.setEnabled(False)
        self.th = FetchThread()
        self.th.done.connect(self.on_fetch_done)
        self.th.start()

    def _auto_update_tick(self):
        if not self._busy:
            self.set_msg(f"آپدیت خودکار {AUTO_UPDATE_MINUTES} دقیقه‌ای…")
            self.update_all()

    def on_fetch_done(self, res: dict):
        self._results = res

        # دلار
        d = res.get("dollar", {})
        self.price_labels["dollar"].setText(toman_fmt(d.get("last")))
        self.pct_labels["dollar"].setText(pct_fmt(d.get("pct24")))
        self.pct_labels["dollar"].setStyleSheet(pct_color(d.get("pct24")))

        # طلا ۱۸ عیار
        g = res.get("gold18", {})
        self.price_labels["gold18"].setText(toman_fmt(g.get("last")))
        self.pct_labels["gold18"].setText(pct_fmt(g.get("pct24")))
        self.pct_labels["gold18"].setStyleSheet(pct_color(g.get("pct24")))

        # سکه
        c = res.get("coin", {})
        self.price_labels["coin"].setText(toman_fmt(c.get("last")))
        self.pct_labels["coin"].setText(pct_fmt(c.get("pct24")))
        self.pct_labels["coin"].setStyleSheet(pct_color(c.get("pct24")))

        # بیت‌کوین (تومانی + دلاری کوچک)
        b = res.get("bitcoin", {})
        self.price_labels["bitcoin"].setText(toman_fmt(b.get("last_tmn")))
        self.pct_labels["bitcoin"].setText(pct_fmt(b.get("pct24")))
        self.pct_labels["bitcoin"].setStyleSheet(pct_color(b.get("pct24")))
        if not (b.get("last_usd") is None or math.isnan(b.get("last_usd"))):
            self.btc_usd_inline.setText(f"(~ ${int(round(b['last_usd'])):,})")
        else:
            self.btc_usd_inline.setText("")

        # طلای جهانی (USD)
        gx = res.get("xauusd", {})
        self.price_labels["xauusd"].setText(usd_fmt(gx.get("last")))
        self.pct_labels["xauusd"].setText(pct_fmt(gx.get("pct24")))
        self.pct_labels["xauusd"].setStyleSheet(pct_color(gx.get("pct24")))

        # نفت WTI (USD)
        w = res.get("wti", {})
        self.price_labels["wti"].setText(usd_fmt(w.get("last")))
        self.pct_labels["wti"].setText(pct_fmt(w.get("pct24")))
        self.pct_labels["wti"].setStyleSheet(pct_color(w.get("pct24")))

        # شاخص S&P 500
        s = res.get("spx", {})
        self.price_labels["spx"].setText(usd_fmt(s.get("last")))
        self.pct_labels["spx"].setText(pct_fmt(s.get("pct24")))
        self.pct_labels["spx"].setStyleSheet(pct_color(s.get("pct24")))

        # شاخص کل بورس
        t = res.get("tse", {})
        self.price_labels["tse"].setText(num_fmt(t.get("last")))
        self.pct_labels["tse"].setText(pct_fmt(t.get("pct24")))
        self.pct_labels["tse"].setStyleSheet(pct_color(t.get("pct24")))

        self.btn_update.setEnabled(True)
        self.btn_best.setEnabled(True)
        self._busy = False
        self.set_msg("بروزرسانی انجام شد.")

        # بعد از اولین بروزرسانی اندازه را با توجه به محتوا تنظیم کن
        self.adjustSize()

        # تلاش برای آماده‌سازی موتور (یک بار)
        if not self.engine_ready and self.engine_error is None:
            self._prepare_engine_once()

    # ------------------ موتور سرمایه‌گذاری ------------------
    def _prepare_engine_once(self):
        """اگر pandas نصب باشد و فایل prices.csv موجود، موتور را آماده می‌کنیم."""
        if not PANDAS_OK:
            self.engine_error = "pandas/numpy نصب نیست."
            return
        csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prices.csv")
        if not os.path.exists(csv_path):
            self.engine_error = "prices.csv یافت نشد."
            return
        try:
            df = pd.read_csv(csv_path)
            date_col = None
            for c in df.columns:
                if "date" in c.lower():
                    date_col = c
                    break
            if date_col is None:
                raise ValueError("ستون تاریخ (date) در فایل پیدا نشد.")
            df[date_col] = pd.to_datetime(df[date_col])
            df = df.set_index(date_col).sort_index()

            cols_possible = [
                "XAUUSD",
                "BTCUSD",
                "SPX",
                "WTI",
                "USDIRR",
                "IR_Gold18",
                "Tehran_Stock",
            ]
            cols = [c for c in cols_possible if c in df.columns]
            if not cols:
                raise ValueError("ستون‌های قیمتی معتبر در فایل وجود ندارد.")
            prices = df[cols].ffill().bfill()

            fundamentals = {
                "XAUUSD": FundamentalInputs(inflation_expectation=3.0, real_rates=-1.0),
                "BTCUSD": FundamentalInputs(growth=0.5),
                "SPX": FundamentalInputs(earnings_yield=0.05, dividend_yield=0.015, quality=0.2, growth=0.1),
                "WTI": FundamentalInputs(inventory_change=-0.1, growth=0.05),
                "USDIRR": FundamentalInputs(inflation_expectation=40.0, fx_gap_domestic_vs_global=10.0),
                "IR_Gold18": FundamentalInputs(inflation_expectation=40.0, fx_gap_domestic_vs_global=5.0),
                "Tehran_Stock": FundamentalInputs(
                    earnings_yield=0.15, dividend_yield=0.08, quality=0.1, growth=0.05
                ),
            }

            self.engine = InvestmentEngine(
                prices=prices,
                fundamentals=fundamentals,
                target_annual_vol=0.12,
                trend_window=200,
                vol_lookback=20,
                alpha_f=0.4,
                alpha_t=0.6,
            )
            self.engine_ready = True
            self.engine_error = None
            self.set_msg("موتور سرمایه‌گذاری آماده شد.")
        except Exception as e:
            self.engine_ready = False
            self.engine_error = str(e)
            self.set_msg("موتور سرمایه‌گذاری غیرفعال: " + self.engine_error)

    # ------------------ بهترین سرمایه‌گذاری ------------------
    def on_best(self):
        """
        اگر موتور آماده باشد:
            - وزن‌های پیشنهادی را محاسبه می‌کند و ۳ مورد برتر را نشان می‌دهد.
        اگر آماده نباشد:
            - از داده‌های سبک (24h/30d) همین داشبورد استفاده می‌کند.
        """
        if not self.engine_ready and self.engine_error is None:
            self._prepare_engine_once()

        # مسیر ۱: موتور کامل
        if PANDAS_OK and self.engine_ready:
            try:
                w = self.engine.allocate()
                label_map = {
                    "USDIRR": "دلار آزاد",
                    "IR_Gold18": "طلای ۱۸ عیار",
                    "Tehran_Stock": "شاخص کل بورس",
                    "BTCUSD": "بیت‌کوین (USD)",
                    "XAUUSD": "طلای جهانی",
                    "SPX": "S&P 500",
                    "WTI": "نفت WTI",
                }
                top = w.sort_values(ascending=False).head(3)
                parts = [f"{label_map.get(k, k)}: {v*100:.1f}%" for k, v in top.items()]
                self.set_msg("Best (Engine): " + " | ".join(parts))
                return
            except Exception as e:
                self.set_msg(f"Engine error → fallback: {e}")

        # مسیر ۲: رتبه‌بندی سبک
        if not self._results:
            self.set_msg("ابتدا «Update All» را بزنید.")
            return

        names = {
            "dollar": "دلار آزاد",
            "gold18": "طلای ۱۸ عیار",
            "coin": "سکه",
            "bitcoin": "بیت‌کوین",
            "tse": "شاخص کل بورس",
            "xauusd": "طلای جهانی",
            "wti": "نفت WTI",
            "spx": "S&P 500",
        }

        keys_for_ranking = ("dollar", "gold18", "coin", "bitcoin", "xauusd", "wti", "spx", "tse")

        scores = []
        for k in keys_for_ranking:
            info = self._results.get(k, {})
            if k == "bitcoin":
                s = quick_score(info.get("pct24"), info.get("pct30d"))
            else:
                s = quick_score(info.get("pct24", math.nan), info.get("pct30d", math.nan))
            scores.append((s, k, info))

        scores.sort(reverse=True, key=lambda x: x[0])
        best = scores[:3]
        parts = []
        for s, k, info in best:
            if k == "bitcoin":
                p24, p30 = info.get("pct24"), info.get("pct30d")
            else:
                p24, p30 = info.get("pct24", math.nan), info.get("pct30d", math.nan)
            parts.append(f"{names[k]} ({pct_fmt(p24)} / {pct_fmt(p30)})")
        self.set_msg("Best (Quick): " + " | ".join(parts))

    # ------------------ ابزارها ------------------
    def set_msg(self, text: str):
        self.msg.setText(text)


# ------------------ اجرا ------------------
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setLayoutDirection(Qt.RightToLeft)
    w = App()
    w.show()
    sys.exit(app.exec_())

