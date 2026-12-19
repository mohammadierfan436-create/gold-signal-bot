#!/usr/bin/env python3
"""
Daily Gold Signal Bot
- Fetch prices, append Google Sheet
- Path A simple signals + Path B Advisor (computed)
- Telegram: message 1 = prices, message 2 = signals only
"""

import os
import sys
import traceback
import json

import requests
import gspread
from google.oauth2.service_account import Credentials
import jdatetime

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
GOOGLE_CREDENTIALS_JSON = os.getenv("GOOGLE_CREDENTIALS_JSON")
SHEET_ID = (os.getenv("SHEET_ID") or "").strip()
SHEET_NAME = (os.getenv("SHEET_NAME") or "Gold_Sheet_Improved_Logic").strip()
WORKSHEET_NAME = (os.getenv("WORKSHEET_NAME") or "Daily_Data").strip()
RISK_PROFILE = (os.getenv("RISK_PROFILE") or "medium").strip().lower()

OZ = 31.1035
COST_GOLD18 = 0.01
COST_COIN = 0.018
COST_DOLLAR = 0.004
COST_USD_GOLD = 0.008
COST_COIN_GOLD = 0.012
MAZANEH_FACTOR = 4.6083 * 0.705
COIN_VS_G18 = 8.133 * 0.9 / 0.75
SHIFT = 0.05

BASE_WEIGHTS = {
    "low": {"gold": 0.30, "coin": 0.05, "dollar": 0.15, "equity": 0.10, "fixed": 0.40},
    "medium": {"gold": 0.35, "coin": 0.10, "dollar": 0.15, "equity": 0.25, "fixed": 0.15},
    "high": {"gold": 0.30, "coin": 0.10, "dollar": 0.10, "equity": 0.45, "fixed": 0.05},
}
CAPS = {"gold": 0.50, "coin": 0.20, "dollar": 0.30, "equity": 0.45, "fixed": 0.70}


def persian_date():
    return jdatetime.datetime.now().strftime("%Y/%m/%d")


def clean_number(val):
    if val is None or val == "":
        return None
    try:
        return float(str(val).replace(",", "").replace(" ", "").replace("٬", ""))
    except Exception:
        return None


def pct(x):
    if x is None:
        return "—"
    return f"{x * 100:.2f}%"


def fetch_prices():
    prices = {
        "ons": None,
        "dollar": None,
        "dirham": None,
        "eurusd": None,
        "euro": None,
        "gold18": None,
        "mazaneh": None,
        "coin": None,
        "usdt_nobitex": None,
    }

    try:
        r = requests.get("https://api.gold-api.com/price/XAU", timeout=10)
        if r.status_code == 200:
            prices["ons"] = float(r.json().get("price", 0))
    except Exception as e:
        print("Gold API:", e)

    try:
        r = requests.get("https://api.exchangerate-api.com/v4/latest/EUR", timeout=10)
        if r.status_code == 200:
            rates = r.json().get("rates", {})
            if "USD" in rates:
                prices["eurusd"] = float(rates["USD"])
    except Exception as e:
        print("EURUSD:", e)

    try:
        r = requests.get("https://call.tgju.org/ajax.json", timeout=15)
        if r.status_code == 200:
            current = r.json().get("current", {})

            def toman(key):
                if key not in current:
                    return None
                raw = clean_number(current[key].get("p"))
                return None if raw is None else raw / 10

            prices["dollar"] = toman("price_dollar_rl")
            prices["gold18"] = toman("geram18")
            prices["coin"] = toman("sekee")
            prices["mazaneh"] = toman("mesghal")
            prices["dirham"] = toman("price_aed")
            prices["euro"] = toman("price_eur")
    except Exception as e:
        print("TGJU:", e)

    try:
        r = requests.get(
            "https://apiv2.nobitex.ir/market/stats",
            params={"srcCurrency": "usdt", "dstCurrency": "rls"},
            timeout=12,
        )
        if r.status_code == 200:
            stats = (r.json().get("stats") or {}).get("usdt-rls") or {}
            latest = clean_number(stats.get("latest"))
            if latest:
                prices["usdt_nobitex"] = latest / 10 if latest > 1_000_000 else latest
    except Exception as e:
        print("Nobitex:", e)

    if prices["euro"] is None and prices["dollar"] and prices["eurusd"]:
        prices["euro"] = round(prices["dollar"] * prices["eurusd"])

    return prices


def simple_signals(prices):
    out = {
        "gold18_signal": "نامشخص",
        "gold18_bubble": None,
        "coin_signal": "نامشخص",
        "coin_bubble": None,
        "dollar_signal": "نامشخص",
        "dollar_bubble": None,
    }
    ons = prices.get("ons")
    dollar = prices.get("dollar")
    gold18 = prices.get("gold18")
    coin = prices.get("coin")
    dirham = prices.get("dirham")

    if ons and dollar and gold18 and ons > 0 and dollar > 0:
        fair = ons * dollar / OZ * 0.75
        b = (gold18 / fair) - 1 - COST_GOLD18
        out["gold18_bubble"] = b
        if b < -0.025:
            out["gold18_signal"] = "خرید قوی"
        elif b < -0.015:
            out["gold18_signal"] = "خرید"
        elif b > 0.03:
            out["gold18_signal"] = "فروش قوی"
        elif b > 0.015:
            out["gold18_signal"] = "فروش"
        else:
            out["gold18_signal"] = "نگهداری"

    if ons and dollar and coin and ons > 0 and dollar > 0:
        fair = ons * dollar / OZ * 7.322382
        b = (coin / fair) - 1 - COST_COIN
        out["coin_bubble"] = b
        if b <= -0.005:
            out["coin_signal"] = "خرید قوی"
        elif b <= 0:
            out["coin_signal"] = "خرید"
        elif b > 0.08:
            out["coin_signal"] = "فروش قوی"
        elif b > 0.05:
            out["coin_signal"] = "فروش"
        else:
            out["coin_signal"] = "نگهداری"

    if dirham and dollar and dirham > 0:
        fair = dirham * 3.673
        b = (dollar / fair) - 1 - COST_DOLLAR
        out["dollar_bubble"] = b
        if b < -0.025:
            out["dollar_signal"] = "خرید قوی"
        elif b < -0.015:
            out["dollar_signal"] = "خرید"
        elif b > 0.025:
            out["dollar_signal"] = "فروش قوی"
        elif b > 0.015:
            out["dollar_signal"] = "فروش"
        else:
            out["dollar_signal"] = "نگهداری"

    return out


def expected_band(gap_abs, cost):
    return gap_abs / 2 - cost, gap_abs - cost


def advisor(prices, risk_profile="medium"):
    profile = risk_profile if risk_profile in BASE_WEIGHTS else "medium"
    weights = dict(BASE_WEIGHTS[profile])
    out = {
        "mazaneh_parity": None,
        "coin_bubble": None,
        "summary": [],
    }

    ons = prices.get("ons")
    dollar = prices.get("dollar")
    gold18 = prices.get("gold18")
    mazaneh = prices.get("mazaneh")
    coin = prices.get("coin")

    if not (ons and dollar and gold18 and mazaneh and ons > 0 and dollar > 0):
        out["summary"].append("داده ناکافی Advisor")
        return out

    fair_m = (ons / OZ) * MAZANEH_FACTOR * dollar
    mp = (mazaneh / fair_m) - 1 if fair_m else None
    out["mazaneh_parity"] = mp
    if mp is not None:
        _, high = expected_band(abs(mp), COST_USD_GOLD)
        if mp <= -0.015 and high > 0:
            out["summary"].append(f"مظنه ارزان ({pct(mp)}) → دلار→طلا")
        elif mp >= 0.03 and high > 0:
            out["summary"].append(f"مظنه گران ({pct(mp)}) → طلا→دلار")

    if coin and gold18 and gold18 > 0:
        fair_c = COIN_VS_G18 * gold18
        cb = (coin / fair_c) - 1
        out["coin_bubble"] = cb
        _, high = expected_band(abs(cb), COST_COIN_GOLD)
        if cb >= 0.15 and high > 0:
            out["summary"].append(f"حباب سکه {pct(cb)} → سکه→طلا")
        elif cb <= 0.04 and high > 0:
            out["summary"].append(f"حباب سکه کم ({pct(cb)}) → طلا→سکه")

    if not out["summary"]:
        out["summary"].append("بدون جابه‌جایی فعال — نگهداری")
    return out


def gs_client():
    if not GOOGLE_CREDENTIALS_JSON:
        raise ValueError("GOOGLE_CREDENTIALS_JSON missing")
    raw = GOOGLE_CREDENTIALS_JSON.strip()
    if raw.startswith("'") and raw.endswith("'"):
        raw = raw[1:-1]
    if "\\n" in raw and "\n" not in raw:
        raw = raw.replace("\\n", "\n")
    info = json.loads(raw)
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    creds = Credentials.from_service_account_info(info, scopes=scopes)
    return gspread.authorize(creds), info.get("client_email", "?")


def append_daily(prices):
    client, sa = gs_client()
    if SHEET_ID:
        ss = client.open_by_key(SHEET_ID)
    else:
        ss = client.open(SHEET_NAME)
    sheet = ss.worksheet(WORKSHEET_NAME)
    row = [
        persian_date(),
        prices.get("ons"),
        prices.get("dollar"),
        prices.get("dirham"),
        prices.get("eurusd"),
        prices.get("euro"),
        prices.get("gold18"),
        prices.get("mazaneh"),
        prices.get("coin"),
    ]
    sheet.append_row(row, value_input_option="USER_ENTERED")
    return True, sa


def send_telegram(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram creds missing")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    r = requests.post(
        url,
        json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text,
            "parse_mode": "Markdown",
        },
        timeout=20,
    )
    print("Telegram", r.status_code)
    if r.status_code != 200:
        r2 = requests.post(
            url,
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text},
            timeout=20,
        )
        print("Telegram plain", r2.status_code)
        return r2.status_code == 200
    return True


def msg_prices(prices, sheet_status):
    return (
        f"📊 *گزارش روزانه طلا و ارز*\n"
        f"📅 {persian_date()}\n\n"
        f"*قیمت‌ها:*\n"
        f"• انس: `{prices.get('ons')}`\n"
        f"• دلار: `{prices.get('dollar')}`\n"
        f"• درهم: `{prices.get('dirham')}`\n"
        f"• یورو/دلار: `{prices.get('eurusd')}`\n"
        f"• یورو: `{prices.get('euro')}`\n"
        f"• طلای ۱۸: `{prices.get('gold18')}`\n"
        f"• مظنه: `{prices.get('mazaneh')}`\n"
        f"• سکه: `{prices.get('coin')}`\n"
        f"• تتر نوبیتکس: `{prices.get('usdt_nobitex')}`\n\n"
        f"*وضعیت شیت:* {sheet_status}"
    )


def msg_signals(simple, adv):
    lines = [
        f"📡 *سیگنال‌ها* — {persian_date()}",
        "",
        "*مسیر ساده:*",
        f"• طلای ۱۸: *{simple['gold18_signal']}* (حباب: {pct(simple['gold18_bubble'])})",
        f"• سکه: *{simple['coin_signal']}* (حباب: {pct(simple['coin_bubble'])})",
        f"• دلار: *{simple['dollar_signal']}* (حباب: {pct(simple['dollar_bubble'])})",
        "",
        "*Advisor:*",
        f"• برابری مظنه: {pct(adv.get('mazaneh_parity'))}",
        f"• حباب سکه/۱۸: {pct(adv.get('coin_bubble'))}",
    ]
    for s in adv.get("summary") or []:
        lines.append(f"• {s}")
    lines.append("")
    lines.append("_فقط پیشنهادی — معامله خودکار ندارد_")
    return "\n".join(lines)


def notify_failure(msg):
    try:
        send_telegram(f"⚠️ *خطا در ربات طلا*\n📅 {persian_date()}\n`{msg}`")
    except Exception as e:
        print("fail notify", e)


def main():
    print("=== Gold signal bot ===")
    prices = fetch_prices()
    print("prices", prices)

    simple = simple_signals(prices)
    adv = advisor(prices, RISK_PROFILE)
    print("simple", simple)
    print("advisor", adv)

    sheet_status = "نامشخص"
    try:
        _, sa = append_daily(prices)
        sheet_status = f"✅ آپدیت شد"
    except Exception as e:
        sheet_status = f"❌ {type(e).__name__}: {e}"
        print("sheet error", e)

    # دو پیام جدا: قیمت‌ها، بعد سیگنال
    send_telegram(msg_prices(prices, sheet_status))
    send_telegram(msg_signals(simple, adv))
    print("=== done ===")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        traceback.print_exc()
        notify_failure(f"{type(e).__name__}: {e}")
        sys.exit(1)
