#!/usr/bin/env python3
"""
Daily Gold & Currency Signal Bot (Iran Market)
- Fetches prices including EUR/USD and Euro
- Appends to Google Sheet (by ID preferred)
- Calculates improved bubble signals
- Sends report to Telegram (includes sheet status)
"""

import os
import sys
import traceback
import requests
import gspread
from google.oauth2.service_account import Credentials
import jdatetime
import json

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
GOOGLE_CREDENTIALS_JSON = os.getenv("GOOGLE_CREDENTIALS_JSON")

SHEET_ID = (os.getenv("SHEET_ID") or "").strip()
SHEET_NAME = (os.getenv("SHEET_NAME") or "Gold_Sheet_Improved_Logic").strip()
WORKSHEET_NAME = (os.getenv("WORKSHEET_NAME") or "Daily_Data").strip()

COST_GOLD18 = 0.01
COST_COIN = 0.018
COST_DOLLAR = 0.004


def get_persian_date():
    return jdatetime.datetime.now().strftime("%Y/%m/%d")


def clean_number(val):
    if val is None:
        return None
    try:
        return float(str(val).replace(",", "").replace(" ", ""))
    except Exception:
        return None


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
    }

    try:
        r = requests.get("https://api.gold-api.com/price/XAU", timeout=10)
        if r.status_code == 200:
            prices["ons"] = float(r.json().get("price", 0))
    except Exception as e:
        print("Gold API error:", e)

    try:
        r = requests.get("https://api.exchangerate-api.com/v4/latest/EUR", timeout=10)
        if r.status_code == 200:
            data = r.json()
            if "rates" in data and "USD" in data["rates"]:
                prices["eurusd"] = float(data["rates"]["USD"])
    except Exception as e:
        print("EURUSD API error:", e)

    try:
        r = requests.get("https://call.tgju.org/ajax.json", timeout=15)
        if r.status_code == 200:
            data = r.json()
            current = data.get("current", {})

            def rial_to_toman(key):
                if key not in current:
                    return None
                raw = clean_number(current[key].get("p"))
                if raw is None:
                    return None
                return raw / 10

            prices["dollar"] = rial_to_toman("price_dollar_rl")
            prices["gold18"] = rial_to_toman("geram18")
            prices["coin"] = rial_to_toman("sekee")
            prices["mazaneh"] = rial_to_toman("mesghal")
            prices["dirham"] = rial_to_toman("price_aed")
            prices["euro"] = rial_to_toman("price_eur")
    except Exception as e:
        print("TGJU error:", e)

    if prices["euro"] is None and prices["dollar"] and prices["eurusd"]:
        prices["euro"] = round(prices["dollar"] * prices["eurusd"])

    return prices


def calculate_signals(prices):
    result = {
        "gold18_signal": "نامشخص",
        "gold18_bubble_real": None,
        "coin_signal": "نامشخص",
        "coin_bubble_real": None,
        "dollar_signal": "نامشخص",
        "dollar_bubble_real": None,
    }

    ons = prices.get("ons")
    dollar = prices.get("dollar")
    gold18 = prices.get("gold18")
    coin = prices.get("coin")
    dirham = prices.get("dirham")

    if ons and dollar and gold18 and ons > 0 and dollar > 0:
        theoretical = ons * dollar / 31.103431 * 0.75
        bubble_raw = (gold18 / theoretical) - 1
        bubble_real = bubble_raw - COST_GOLD18
        result["gold18_bubble_real"] = bubble_real

        if bubble_real < -0.025:
            result["gold18_signal"] = "خرید قوی"
        elif bubble_real < -0.015:
            result["gold18_signal"] = "خرید"
        elif bubble_real > 0.03:
            result["gold18_signal"] = "فروش قوی"
        elif bubble_real > 0.015:
            result["gold18_signal"] = "فروش"
        else:
            result["gold18_signal"] = "نگهداری"

    if ons and dollar and coin and ons > 0 and dollar > 0:
        theoretical = ons * dollar / 31.103431 * 7.322382
        bubble_raw = (coin / theoretical) - 1
        bubble_real = bubble_raw - COST_COIN
        result["coin_bubble_real"] = bubble_real

        if bubble_real <= -0.005:
            result["coin_signal"] = "خرید قوی"
        elif bubble_real <= 0:
            result["coin_signal"] = "خرید"
        elif bubble_real > 0.08:
            result["coin_signal"] = "فروش قوی"
        elif bubble_real > 0.05:
            result["coin_signal"] = "فروش"
        else:
            result["coin_signal"] = "نگهداری"

    if dirham and dollar and dirham > 0:
        theoretical = dirham * 3.673
        bubble_raw = (dollar / theoretical) - 1
        bubble_real = bubble_raw - COST_DOLLAR
        result["dollar_bubble_real"] = bubble_real

        if bubble_real < -0.025:
            result["dollar_signal"] = "خرید قوی"
        elif bubble_real < -0.015:
            result["dollar_signal"] = "خرید"
        elif bubble_real > 0.025:
            result["dollar_signal"] = "فروش قوی"
        elif bubble_real > 0.015:
            result["dollar_signal"] = "فروش"
        else:
            result["dollar_signal"] = "نگهداری"

    return result


def get_gspread_client():
    if not GOOGLE_CREDENTIALS_JSON:
        raise ValueError("GOOGLE_CREDENTIALS_JSON is missing")

    raw = GOOGLE_CREDENTIALS_JSON.strip()
    if raw.startswith("'") and raw.endswith("'"):
        raw = raw[1:-1]
    if "\\n" in raw and "\n" not in raw:
        raw = raw.replace("\\n", "\n")

    try:
        info = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"GOOGLE_CREDENTIALS_JSON is not valid JSON: {e}") from e

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    creds = Credentials.from_service_account_info(info, scopes=scopes)
    return gspread.authorize(creds), info.get("client_email", "(unknown service account)")


def append_to_sheet(prices):
    print(f"SHEET_ID={SHEET_ID!r} SHEET_NAME={SHEET_NAME!r} WORKSHEET={WORKSHEET_NAME!r}")
    client, sa_email = get_gspread_client()
    print("Service account:", sa_email)

    if SHEET_ID:
        spreadsheet = client.open_by_key(SHEET_ID)
    else:
        spreadsheet = client.open(SHEET_NAME)

    print("Opened spreadsheet:", spreadsheet.title, spreadsheet.id)
    sheet = spreadsheet.worksheet(WORKSHEET_NAME)

    row = [
        get_persian_date(),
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
    print("Row appended successfully:", row)
    return True, sa_email


def send_telegram_text(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram credentials missing")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "Markdown",
    }
    r = requests.post(url, json=payload, timeout=15)
    print("Telegram status:", r.status_code)
    return r.status_code == 200


def send_telegram(prices, signals, sheet_status):
    def fmt(x):
        return f"{x * 100:.2f}%" if x is not None else "—"

    text = (
        f"📊 *گزارش روزانه طلا و ارز*\n"
        f"📅 {get_persian_date()}\n\n"
        f"*قیمت‌ها:*\n"
        f"• انس: `{prices.get('ons')}`\n"
        f"• دلار: `{prices.get('dollar')}`\n"
        f"• درهم: `{prices.get('dirham')}`\n"
        f"• یورو/دلار: `{prices.get('eurusd')}`\n"
        f"• یورو: `{prices.get('euro')}`\n"
        f"• طلای ۱۸: `{prices.get('gold18')}`\n"
        f"• مظنه: `{prices.get('mazaneh')}`\n"
        f"• سکه: `{prices.get('coin')}`\n\n"
        f"*سیگنال‌ها:*\n"
        f"• طلای ۱۸: *{signals['gold18_signal']}* (حباب: {fmt(signals['gold18_bubble_real'])})\n"
        f"• سکه: *{signals['coin_signal']}* (حباب: {fmt(signals['coin_bubble_real'])})\n"
        f"• دلار: *{signals['dollar_signal']}* (حباب: {fmt(signals['dollar_bubble_real'])})\n\n"
        f"*وضعیت شیت:* {sheet_status}"
    )
    send_telegram_text(text)


def notify_failure(error_msg):
    text = (
        f"⚠️ *خطا در اجرای ربات طلا*\n"
        f"📅 {get_persian_date()}\n\n"
        f"`{error_msg}`\n\n"
        f"لطفاً لاگ Actions را چک کن."
    )
    try:
        send_telegram_text(text)
    except Exception as e:
        print("Failed to send failure notification:", e)


def main():
    print("=== Gold Signal Bot started ===")

    prices = fetch_prices()
    print("Prices:", prices)

    signals = calculate_signals(prices)
    print("Signals:", signals)

    sheet_status = "نامشخص"
    try:
        ok, sa_email = append_to_sheet(prices)
        sheet_status = f"✅ آپدیت شد (SA: {sa_email})"
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        print("Sheet error:", err)
        sheet_status = f"❌ خطا: {err}"

    try:
        send_telegram(prices, signals, sheet_status)
    except Exception as e:
        print("Telegram error:", type(e).__name__, str(e))
        raise

    print("=== Done ===")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("FATAL:", type(e).__name__, str(e))
        traceback.print_exc()
        notify_failure(f"{type(e).__name__}: {e}")
        sys.exit(1)
