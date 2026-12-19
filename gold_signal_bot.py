#!/usr/bin/env python3
"""
Daily Gold & Currency Signal Bot (Iran Market)

Two independent paths:
  A) Simple bubble signals (existing logic)
  B) Advisor fa-1.1 style rules (mazaneh parity, coin bubble, costs, target weights)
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

# Risk profile for Advisor path: low | medium | high
RISK_PROFILE = (os.getenv("RISK_PROFILE") or "medium").strip().lower()

# Path A costs (simple)
COST_GOLD18 = 0.01
COST_COIN = 0.018
COST_DOLLAR = 0.004

# Path B round-trip costs (Advisor fa-1.1)
COST_USD_GOLD = 0.008
COST_COIN_GOLD = 0.012
COST_GRAM18_MELTED = 0.004

# Advisor constants
OZ_TO_GRAM = 31.1035
MAZANEH_FACTOR = 4.6083 * 0.705  # from fa-1.1 formula
COIN_VS_GRAM18_FACTOR = 8.133 * 0.9 / 0.75  # = 9.7596

BASE_WEIGHTS = {
    "low": {"gold": 0.30, "coin": 0.05, "dollar": 0.15, "equity": 0.10, "fixed": 0.40},
    "medium": {"gold": 0.35, "coin": 0.10, "dollar": 0.15, "equity": 0.25, "fixed": 0.15},
    "high": {"gold": 0.30, "coin": 0.10, "dollar": 0.10, "equity": 0.45, "fixed": 0.05},
}
CAPS = {"gold": 0.50, "coin": 0.20, "dollar": 0.30, "equity": 0.45, "fixed": 0.70}
SHIFT = 0.05  # 5 percentage points per active rule

BUY_PLAN_MEDIUM = [0.25, 0.15, 0.15, 0.15, 0.10, 0.10, 0.10]


def get_persian_date():
    return jdatetime.datetime.now().strftime("%Y/%m/%d")


def clean_number(val):
    if val is None:
        return None
    try:
        return float(str(val).replace(",", "").replace(" ", ""))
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


# ---------------------------------------------------------------------------
# PATH A — Simple bubble signals (existing)
# ---------------------------------------------------------------------------
def calculate_simple_signals(prices):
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
        theoretical = ons * dollar / OZ_TO_GRAM * 0.75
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
        theoretical = ons * dollar / OZ_TO_GRAM * 7.322382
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


# ---------------------------------------------------------------------------
# PATH B — Advisor fa-1.1 style
# ---------------------------------------------------------------------------
def expected_profit_band(gap_abs, cost):
    """Returns (low, high) expected profit after cost; reject if high <= 0."""
    low = gap_abs / 2 - cost
    high = gap_abs - cost
    return low, high


def calculate_advisor(prices, risk_profile="medium"):
    """Advisor path based on fa-1.1 rules available from daily prices.

    Not fully identical to server Advisor (no multi-source median age check,
    no TSE fund trends, no live portfolio NAV). Implements core decision rules
    and target-weight construction.
    """
    out = {
        "version": "fa-1.1-lite",
        "risk_profile": risk_profile if risk_profile in BASE_WEIGHTS else "medium",
        "mazaneh_parity": None,
        "coin_bubble": None,
        "gram18_vs_fair": None,
        "actions": [],  # list of {rule, direction, note, accepted}
        "target_weights": {},
        "rebalance": [],
        "buy_plan": [],
        "summary": [],
    }

    profile = out["risk_profile"]
    weights = dict(BASE_WEIGHTS[profile])

    ons = prices.get("ons")
    dollar = prices.get("dollar")
    gold18 = prices.get("gold18")
    mazaneh = prices.get("mazaneh")
    coin = prices.get("coin")

    # Required inputs for Advisor core
    if not (ons and dollar and gold18 and mazaneh and ons > 0 and dollar > 0):
        out["summary"].append("داده ناکافی برای Advisor (انس/دلار/۱۸/مظنه الزامی)")
        out["target_weights"] = weights
        return out

    # 1) MAZANEH_PARITY
    # mazaneh / (ons/31.1035 * 4.6083 * 0.705 * dollar) - 1
    fair_mazaneh = (ons / OZ_TO_GRAM) * MAZANEH_FACTOR * dollar
    mazaneh_parity = (mazaneh / fair_mazaneh) - 1 if fair_mazaneh else None
    out["mazaneh_parity"] = mazaneh_parity

    if mazaneh_parity is not None:
        gap = abs(mazaneh_parity)
        low, high = expected_profit_band(gap, COST_USD_GOLD)
        if mazaneh_parity <= -0.015 and high > 0:
            out["actions"].append({
                "rule": "MAZANEH_PARITY",
                "direction": "dollar→gold",
                "note": f"مظنه ارزان ({pct(mazaneh_parity)}) → جابه‌جایی دلار به طلا",
                "accepted": True,
            })
            weights["dollar"] = max(0.0, weights["dollar"] - SHIFT)
            weights["gold"] = weights["gold"] + SHIFT
        elif mazaneh_parity >= 0.03 and high > 0:
            out["actions"].append({
                "rule": "MAZANEH_PARITY",
                "direction": "gold→dollar",
                "note": f"مظنه گران ({pct(mazaneh_parity)}) → جابه‌جایی طلا به دلار",
                "accepted": True,
            })
            weights["gold"] = max(0.0, weights["gold"] - SHIFT)
            weights["dollar"] = weights["dollar"] + SHIFT
        else:
            out["actions"].append({
                "rule": "MAZANEH_PARITY",
                "direction": "hold",
                "note": f"مظنه خنثی/رد هزینه ({pct(mazaneh_parity)}; سود سقف {pct(high)})",
                "accepted": False,
            })

    # 2) COIN_BUBBLE vs gold18
    # coin / (8.133 * 0.9 * gold18 / 0.75) - 1
    if coin and gold18 and gold18 > 0:
        fair_coin = COIN_VS_GRAM18_FACTOR * gold18
        coin_bubble = (coin / fair_coin) - 1
        out["coin_bubble"] = coin_bubble
        gap = abs(coin_bubble)
        low, high = expected_profit_band(gap, COST_COIN_GOLD)

        if coin_bubble >= 0.15 and high > 0:
            risk_note = " (پرریسک>۲۵٪)" if coin_bubble >= 0.25 else ""
            out["actions"].append({
                "rule": "COIN_BUBBLE",
                "direction": "coin→gold",
                "note": f"حباب سکه {pct(coin_bubble)}{risk_note} → سکه به طلا",
                "accepted": True,
            })
            weights["coin"] = max(0.0, weights["coin"] - SHIFT)
            weights["gold"] = weights["gold"] + SHIFT
        elif coin_bubble <= 0.04 and high > 0:
            out["actions"].append({
                "rule": "COIN_BUBBLE",
                "direction": "gold→coin",
                "note": f"حباب سکه کم ({pct(coin_bubble)}) → طلا به سکه",
                "accepted": True,
            })
            weights["gold"] = max(0.0, weights["gold"] - SHIFT)
            weights["coin"] = weights["coin"] + SHIFT
        else:
            out["actions"].append({
                "rule": "COIN_BUBBLE",
                "direction": "hold",
                "note": f"حباب سکه خنثی/رد هزینه ({pct(coin_bubble)})",
                "accepted": False,
            })

    # 3) GRAM18 vs theoretical melted/fair (proxy with 18k fair value)
    fair_gold18 = ons * dollar / OZ_TO_GRAM * 0.75
    if fair_gold18 > 0:
        g18_gap = (gold18 / fair_gold18) - 1
        out["gram18_vs_fair"] = g18_gap
        # Only affects gold internal choice in full Advisor; here we note it
        if abs(g18_gap) >= 0.015:
            preference = "ترجیح آب‌شده نسبت به ۱۸" if g18_gap > 0 else "ترجیح ۱۸ نسبت به آب‌شده/منصفانه"
            out["actions"].append({
                "rule": "GRAM18_VS_FAIR",
                "direction": "inside_gold",
                "note": f"اختلاف ۱۸ با منصفانه {pct(g18_gap)} → {preference}",
                "accepted": True,
            })

    # Apply caps and renormalize lightly if needed
    for k, cap in CAPS.items():
        if weights.get(k, 0) > cap:
            weights[k] = cap
    total = sum(weights.values()) or 1.0
    if abs(total - 1.0) > 0.01:
        weights = {k: v / total for k, v in weights.items()}

    out["target_weights"] = {k: round(v, 4) for k, v in weights.items()}

    # Rebalance suggestions vs base medium snapshot (no live portfolio → vs base)
    base = BASE_WEIGHTS[profile]
    for k in base:
        diff = weights[k] - base[k]
        if abs(diff) >= 0.05:
            if diff > 0:
                out["rebalance"].append(f"افزایش {k}: {pct(base[k])} → {pct(weights[k])}")
            else:
                out["rebalance"].append(f"کاهش {k}: {pct(base[k])} → {pct(weights[k])}")

    # 7-day buy plan for excess cash (illustrative; no NAV input)
    # Uses gold18 as default buy target when gold weight is elevated
    band = 0.01  # simplified 1% band (full version uses 0.75 * daily vol)
    band = max(0.005, min(0.03, band))
    if gold18:
        for i, share in enumerate(BUY_PLAN_MEDIUM, start=1):
            ceil_px = gold18 * (1 + band)
            opp_px = gold18 * (1 - 2 * band)
            out["buy_plan"].append({
                "day": i,
                "share": share,
                "ceiling": round(ceil_px),
                "opportunity": round(opp_px),
            })

    # Summary lines
    accepted = [a for a in out["actions"] if a.get("accepted")]
    if not accepted:
        out["summary"].append("پیشنهاد فعال Advisor: نگهداری / بدون جابه‌جایی")
    else:
        for a in accepted:
            out["summary"].append(a["note"])

    return out


# ---------------------------------------------------------------------------
# Google Sheet / Telegram
# ---------------------------------------------------------------------------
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
    # Telegram message limit ~4096; split if needed
    if len(text) > 4000:
        text = text[:3990] + "\n…"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "Markdown",
    }
    r = requests.post(url, json=payload, timeout=15)
    print("Telegram status:", r.status_code)
    return r.status_code == 200


def format_report(prices, simple, advisor, sheet_status):
    lines = []
    lines.append("📊 *گزارش روزانه طلا و ارز*")
    lines.append(f"📅 {get_persian_date()}")
    lines.append("")
    lines.append("*قیمت‌ها:*")
    lines.append(f"• انس: `{prices.get('ons')}`")
    lines.append(f"• دلار: `{prices.get('dollar')}`")
    lines.append(f"• درهم: `{prices.get('dirham')}`")
    lines.append(f"• یورو/دلار: `{prices.get('eurusd')}`")
    lines.append(f"• یورو: `{prices.get('euro')}`")
    lines.append(f"• طلای ۱۸: `{prices.get('gold18')}`")
    lines.append(f"• مظنه: `{prices.get('mazaneh')}`")
    lines.append(f"• سکه: `{prices.get('coin')}`")
    lines.append("")

    # PATH A
    lines.append("*مسیر A — سیگنال ساده:*")
    lines.append(
        f"• طلای ۱۸: *{simple['gold18_signal']}* (حباب: {pct(simple['gold18_bubble_real'])})"
    )
    lines.append(
        f"• سکه: *{simple['coin_signal']}* (حباب: {pct(simple['coin_bubble_real'])})"
    )
    lines.append(
        f"• دلار: *{simple['dollar_signal']}* (حباب: {pct(simple['dollar_bubble_real'])})"
    )
    lines.append("")

    # PATH B
    lines.append(f"*مسیر B — Advisor ({advisor.get('version')}, ریسک: {advisor.get('risk_profile')}):*")
    lines.append(f"• برابری مظنه: {pct(advisor.get('mazaneh_parity'))}")
    lines.append(f"• حباب سکه/۱۸: {pct(advisor.get('coin_bubble'))}")
    lines.append(f"• ۱۸ نسبت به منصفانه: {pct(advisor.get('gram18_vs_fair'))}")

    if advisor.get("summary"):
        lines.append("*پیشنهادها:*")
        for s in advisor["summary"]:
            lines.append(f"• {s}")

    tw = advisor.get("target_weights") or {}
    if tw:
        lines.append("*وزن هدف:*")
        lines.append(
            " / ".join(
                f"{k}:{pct(v)}" for k, v in tw.items()
            )
        )

    if advisor.get("rebalance"):
        lines.append("*بازتوازن:*")
        for r in advisor["rebalance"][:6]:
            lines.append(f"• {r}")

    plan = advisor.get("buy_plan") or []
    if plan:
        lines.append("*برنامه خرید ۷روزه (روی طلای ۱۸):*")
        for p in plan[:3]:
            lines.append(
                f"• روز{p['day']}: {pct(p['share'])} | سقف `{p['ceiling']}` | فرصت `{p['opportunity']}`"
            )
        if len(plan) > 3:
            lines.append(f"• … و {len(plan) - 3} روز بعد")

    lines.append("")
    lines.append(f"*وضعیت شیت:* {sheet_status}")
    return "\n".join(lines)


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
    print("=== Gold Signal Bot started (dual path) ===")
    print("RISK_PROFILE=", RISK_PROFILE)

    prices = fetch_prices()
    print("Prices:", prices)

    simple = calculate_simple_signals(prices)
    print("Simple signals:", simple)

    advisor = calculate_advisor(prices, RISK_PROFILE)
    print("Advisor:", json.dumps(advisor, ensure_ascii=False, default=str))

    sheet_status = "نامشخص"
    try:
        ok, sa_email = append_to_sheet(prices)
        sheet_status = f"✅ آپدیت شد (SA: {sa_email})"
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        print("Sheet error:", err)
        sheet_status = f"❌ خطا: {err}"

    try:
        report = format_report(prices, simple, advisor, sheet_status)
        send_telegram_text(report)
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
