#!/usr/bin/env python3
"""
Fund Daily Report Bot (Phase 1)
- Multi-source prices (TGJU, Gold API, Nobitex, optional FRED/World Bank)
- Path A simple signals + Path B Advisor fa-1.1-lite
- Optional portfolio/NAV from Google Sheet tabs
- Full daily report to Telegram (advisory only; no trade execution)
"""

import os
import sys
import traceback
import json
from datetime import datetime, timezone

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
PORTFOLIO_SHEET = (os.getenv("PORTFOLIO_SHEET") or "Portfolio").strip()
INVESTORS_SHEET = (os.getenv("INVESTORS_SHEET") or "Investors").strip()
RISK_PROFILE = (os.getenv("RISK_PROFILE") or "medium").strip().lower()
FRED_API_KEY = (os.getenv("FRED_API_KEY") or "").strip()

OZ = 31.1035
COST_GOLD18 = 0.01
COST_COIN = 0.018
COST_DOLLAR = 0.004
COST_USD_GOLD = 0.008
COST_COIN_GOLD = 0.012
MAZANEH_FACTOR = 4.6083 * 0.705
COIN_VS_G18 = 8.133 * 0.9 / 0.75

BASE_WEIGHTS = {
    "low": {"gold": 0.30, "coin": 0.05, "dollar": 0.15, "equity": 0.10, "fixed": 0.40},
    "medium": {"gold": 0.35, "coin": 0.10, "dollar": 0.15, "equity": 0.25, "fixed": 0.15},
    "high": {"gold": 0.30, "coin": 0.10, "dollar": 0.10, "equity": 0.45, "fixed": 0.05},
}
CAPS = {"gold": 0.50, "coin": 0.20, "dollar": 0.30, "equity": 0.45, "fixed": 0.70}
SHIFT = 0.05
BUY_PLAN = [0.25, 0.15, 0.15, 0.15, 0.10, 0.10, 0.10]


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


def fmt_num(x, digits=0):
    if x is None:
        return "—"
    try:
        if digits == 0:
            return f"{float(x):,.0f}"
        return f"{float(x):,.{digits}f}"
    except Exception:
        return str(x)


# -------------------- Prices --------------------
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
        "usdt_change": None,
        "sources": [],
    }

    try:
        r = requests.get("https://api.gold-api.com/price/XAU", timeout=10)
        if r.status_code == 200:
            prices["ons"] = float(r.json().get("price", 0))
            prices["sources"].append("gold-api")
    except Exception as e:
        print("Gold API:", e)

    try:
        r = requests.get("https://api.exchangerate-api.com/v4/latest/EUR", timeout=10)
        if r.status_code == 200:
            rates = r.json().get("rates", {})
            if "USD" in rates:
                prices["eurusd"] = float(rates["USD"])
                prices["sources"].append("exchangerate-api")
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
            prices["sources"].append("tgju")
    except Exception as e:
        print("TGJU:", e)

    # Nobitex USDT-IRT (public)
    try:
        r = requests.get(
            "https://apiv2.nobitex.ir/market/stats",
            params={"srcCurrency": "usdt", "dstCurrency": "rls"},
            timeout=12,
        )
        if r.status_code == 200:
            data = r.json()
            stats = (data.get("stats") or {}).get("usdt-rls") or {}
            latest = clean_number(stats.get("latest"))
            if latest:
                # Nobitex often in Rials
                prices["usdt_nobitex"] = latest / 10 if latest > 1_000_000 else latest
                ch = clean_number(stats.get("dayChange"))
                prices["usdt_change"] = (ch / 100.0) if ch is not None and abs(ch) > 1 else ch
                prices["sources"].append("nobitex")
    except Exception as e:
        print("Nobitex:", e)

    if prices["euro"] is None and prices["dollar"] and prices["eurusd"]:
        prices["euro"] = round(prices["dollar"] * prices["eurusd"])

    return prices


def fetch_macro():
    """Optional macro snapshot (FRED key optional, World Bank public)."""
    macro = {"wti": None, "brent": None, "usdeur": None, "iran_cpi_yoy": None, "notes": []}

    if FRED_API_KEY:
        def fred_last(series_id):
            try:
                url = "https://api.stlouisfed.org/fred/series/observations"
                r = requests.get(
                    url,
                    params={
                        "series_id": series_id,
                        "api_key": FRED_API_KEY,
                        "file_type": "json",
                        "sort_order": "desc",
                        "limit": 5,
                    },
                    timeout=12,
                )
                if r.status_code != 200:
                    return None
                obs = r.json().get("observations") or []
                for o in obs:
                    v = o.get("value")
                    if v not in (None, "."):
                        return float(v)
            except Exception as e:
                print("FRED", series_id, e)
            return None

        macro["wti"] = fred_last("DCOILWTICO")
        macro["brent"] = fred_last("DCOILBRENTEU")
        macro["usdeur"] = fred_last("DEXUSEU")
        macro["notes"].append("FRED")
    else:
        macro["notes"].append("FRED بدون کلید — رد شد")

    # World Bank Iran inflation (annual %)
    try:
        url = (
            "https://api.worldbank.org/v2/country/IRN/indicator/"
            "FP.CPI.TOTL.ZG?format=json&per_page=5&mrnev=1"
        )
        r = requests.get(url, timeout=12)
        if r.status_code == 200:
            payload = r.json()
            if isinstance(payload, list) and len(payload) > 1:
                rows = payload[1] or []
                for row in rows:
                    if row and row.get("value") is not None:
                        macro["iran_cpi_yoy"] = float(row["value"])
                        macro["notes"].append("WorldBank")
                        break
    except Exception as e:
        print("WorldBank:", e)

    return macro


# -------------------- Signals --------------------
def simple_signals(prices):
    out = {
        "gold18_signal": "نامشخص",
        "gold18_bubble": None,
        "coin_signal": "نامشخص",
        "coin_bubble": None,
        "dollar_signal": "نامشخص",
        "dollar_bubble": None,
    }
    ons, dollar, gold18, coin, dirham = (
        prices.get("ons"),
        prices.get("dollar"),
        prices.get("gold18"),
        prices.get("coin"),
        prices.get("dirham"),
    )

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
        "version": "fa-1.1-lite",
        "risk_profile": profile,
        "mazaneh_parity": None,
        "coin_bubble": None,
        "gram18_vs_fair": None,
        "summary": [],
        "target_weights": {},
        "rebalance": [],
        "buy_plan": [],
    }

    ons, dollar, gold18, mazaneh, coin = (
        prices.get("ons"),
        prices.get("dollar"),
        prices.get("gold18"),
        prices.get("mazaneh"),
        prices.get("coin"),
    )

    if not (ons and dollar and gold18 and mazaneh and ons > 0 and dollar > 0):
        out["summary"].append("داده ناکافی Advisor")
        out["target_weights"] = weights
        return out

    fair_m = (ons / OZ) * MAZANEH_FACTOR * dollar
    mp = (mazaneh / fair_m) - 1 if fair_m else None
    out["mazaneh_parity"] = mp
    if mp is not None:
        _, high = expected_band(abs(mp), COST_USD_GOLD)
        if mp <= -0.015 and high > 0:
            out["summary"].append(f"مظنه ارزان ({pct(mp)}) → دلار→طلا")
            weights["dollar"] = max(0, weights["dollar"] - SHIFT)
            weights["gold"] += SHIFT
        elif mp >= 0.03 and high > 0:
            out["summary"].append(f"مظنه گران ({pct(mp)}) → طلا→دلار")
            weights["gold"] = max(0, weights["gold"] - SHIFT)
            weights["dollar"] += SHIFT

    if coin and gold18 and gold18 > 0:
        fair_c = COIN_VS_G18 * gold18
        cb = (coin / fair_c) - 1
        out["coin_bubble"] = cb
        _, high = expected_band(abs(cb), COST_COIN_GOLD)
        if cb >= 0.15 and high > 0:
            tag = " پرریسک" if cb >= 0.25 else ""
            out["summary"].append(f"حباب سکه {pct(cb)}{tag} → سکه→طلا")
            weights["coin"] = max(0, weights["coin"] - SHIFT)
            weights["gold"] += SHIFT
        elif cb <= 0.04 and high > 0:
            out["summary"].append(f"حباب سکه کم ({pct(cb)}) → طلا→سکه")
            weights["gold"] = max(0, weights["gold"] - SHIFT)
            weights["coin"] += SHIFT

    fair_g = ons * dollar / OZ * 0.75
    if fair_g > 0:
        g = (gold18 / fair_g) - 1
        out["gram18_vs_fair"] = g
        if abs(g) >= 0.015:
            pref = "ترجیح آب‌شده" if g > 0 else "ترجیح ۱۸ عیار"
            out["summary"].append(f"۱۸/منصفانه {pct(g)} → {pref}")

    for k, cap in CAPS.items():
        weights[k] = min(weights.get(k, 0), cap)
    s = sum(weights.values()) or 1
    weights = {k: round(v / s, 4) for k, v in weights.items()}
    out["target_weights"] = weights

    base = BASE_WEIGHTS[profile]
    for k, bv in base.items():
        d = weights[k] - bv
        if abs(d) >= 0.05:
            out["rebalance"].append(
                f"{'افزایش' if d > 0 else 'کاهش'} {k}: {pct(bv)}→{pct(weights[k])}"
            )

    if gold18:
        band = 0.01
        for i, share in enumerate(BUY_PLAN, 1):
            out["buy_plan"].append(
                {
                    "day": i,
                    "share": share,
                    "ceiling": round(gold18 * (1 + band)),
                    "opportunity": round(gold18 * (1 - 2 * band)),
                }
            )

    if not out["summary"]:
        out["summary"].append("بدون جابه‌جایی فعال — نگهداری")
    return out


# -------------------- Sheet / NAV --------------------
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


def open_spreadsheet(client):
    if SHEET_ID:
        return client.open_by_key(SHEET_ID)
    return client.open(SHEET_NAME)


def append_daily(prices):
    client, sa = gs_client()
    ss = open_spreadsheet(client)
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
        prices.get("usdt_nobitex"),
    ]
    sheet.append_row(row, value_input_option="USER_ENTERED")
    return True, sa, ss


def compute_nav(ss, prices):
    """Read optional Portfolio / Investors tabs.

    Portfolio columns (header row):
      asset | qty
      asset in: gold18, coin, dollar, usdt, cash, euro, mazaneh

    Investors columns:
      name | units
    If Investors empty, units_outstanding defaults to 1 (fund as whole).
    """
    result = {
        "ok": False,
        "total_value": None,
        "units": None,
        "nav": None,
        "holdings": [],
        "investors": [],
        "message": "",
    }

    price_map = {
        "gold18": prices.get("gold18"),
        "coin": prices.get("coin"),
        "dollar": prices.get("dollar"),
        "usdt": prices.get("usdt_nobitex") or prices.get("dollar"),
        "cash": 1.0,
        "euro": prices.get("euro"),
        "mazaneh": prices.get("mazaneh"),
    }

    try:
        titles = [w.title for w in ss.worksheets()]
    except Exception as e:
        result["message"] = f"لیست شیت: {e}"
        return result

    holdings = []
    if PORTFOLIO_SHEET in titles:
        try:
            ws = ss.worksheet(PORTFOLIO_SHEET)
            rows = ws.get_all_records()
            for row in rows:
                # flexible keys
                asset = str(row.get("asset") or row.get("Asset") or row.get("دارایی") or "").strip().lower()
                qty = clean_number(row.get("qty") or row.get("Qty") or row.get("مقدار") or row.get("quantity"))
                if not asset or qty is None:
                    continue
                px = price_map.get(asset)
                if px is None:
                    holdings.append({"asset": asset, "qty": qty, "price": None, "value": None})
                    continue
                val = qty * px
                holdings.append({"asset": asset, "qty": qty, "price": px, "value": val})
        except Exception as e:
            result["message"] = f"Portfolio: {e}"
            return result
    else:
        result["message"] = f"تب {PORTFOLIO_SHEET} نیست — NAV محاسبه نشد"
        return result

    total = sum(h["value"] for h in holdings if h.get("value") is not None)
    result["holdings"] = holdings
    result["total_value"] = total

    units = 1.0
    investors = []
    if INVESTORS_SHEET in titles:
        try:
            ws = ss.worksheet(INVESTORS_SHEET)
            rows = ws.get_all_records()
            for row in rows:
                name = str(row.get("name") or row.get("Name") or row.get("نام") or "").strip()
                u = clean_number(row.get("units") or row.get("Units") or row.get("واحد"))
                if name and u is not None and u > 0:
                    investors.append({"name": name, "units": u})
            if investors:
                units = sum(i["units"] for i in investors)
        except Exception as e:
            print("Investors sheet:", e)

    result["units"] = units
    result["nav"] = (total / units) if units else None
    result["investors"] = investors
    result["ok"] = True
    result["message"] = "OK"
    return result


# -------------------- Telegram --------------------
def send_telegram(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram creds missing")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    # split long messages
    chunks = []
    while text:
        if len(text) <= 4000:
            chunks.append(text)
            break
        cut = text.rfind("\n", 0, 3900)
        if cut < 1000:
            cut = 3900
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")

    ok = True
    for ch in chunks:
        r = requests.post(
            url,
            json={"chat_id": TELEGRAM_CHAT_ID, "text": ch, "parse_mode": "Markdown"},
            timeout=20,
        )
        print("Telegram", r.status_code)
        if r.status_code != 200:
            # retry without markdown
            r2 = requests.post(
                url,
                json={"chat_id": TELEGRAM_CHAT_ID, "text": ch},
                timeout=20,
            )
            print("Telegram plain", r2.status_code)
            ok = ok and r2.status_code == 200
        else:
            ok = ok and True
    return ok


def build_report(prices, simple, adv, macro, nav, sheet_status):
    lines = []
    lines.append("📊 *گزارش روزانه صندوق / طلا*")
    lines.append(f"📅 {persian_date()}")
    lines.append("_فقط پیشنهادی — معامله خودکار ندارد_")
    lines.append("")

    lines.append("*۱) قیمت‌ها*")
    lines.append(f"• انس: `{fmt_num(prices.get('ons'), 2)}`")
    lines.append(f"• دلار آزاد: `{fmt_num(prices.get('dollar'))}`")
    lines.append(f"• تتر نوبیتکس: `{fmt_num(prices.get('usdt_nobitex'))}`")
    if prices.get("usdt_change") is not None:
        lines.append(f"• تغییر تتر ۱روز: `{pct(prices.get('usdt_change'))}`")
    lines.append(f"• درهم: `{fmt_num(prices.get('dirham'))}`")
    lines.append(f"• یورو: `{fmt_num(prices.get('euro'))}` (EURUSD `{fmt_num(prices.get('eurusd'), 4)}`)")
    lines.append(f"• طلای ۱۸: `{fmt_num(prices.get('gold18'))}`")
    lines.append(f"• مظنه: `{fmt_num(prices.get('mazaneh'))}`")
    lines.append(f"• سکه: `{fmt_num(prices.get('coin'))}`")
    lines.append(f"• منابع: `{', '.join(prices.get('sources') or [])}`")
    lines.append("")

    lines.append("*۲) سیگنال ساده (مسیر A)*")
    lines.append(f"• طلای ۱۸: *{simple['gold18_signal']}* ({pct(simple['gold18_bubble'])})")
    lines.append(f"• سکه: *{simple['coin_signal']}* ({pct(simple['coin_bubble'])})")
    lines.append(f"• دلار: *{simple['dollar_signal']}* ({pct(simple['dollar_bubble'])})")
    lines.append("")

    lines.append(f"*۳) Advisor ({adv['version']} / {adv['risk_profile']})*")
    lines.append(f"• برابری مظنه: {pct(adv.get('mazaneh_parity'))}")
    lines.append(f"• حباب سکه/۱۸: {pct(adv.get('coin_bubble'))}")
    lines.append(f"• ۱۸/منصفانه: {pct(adv.get('gram18_vs_fair'))}")
    for s in adv.get("summary") or []:
        lines.append(f"• {s}")
    tw = adv.get("target_weights") or {}
    if tw:
        lines.append("• وزن هدف: " + " | ".join(f"{k}:{pct(v)}" for k, v in tw.items()))
    for r in (adv.get("rebalance") or [])[:5]:
        lines.append(f"• بازتوازن: {r}")
    plan = adv.get("buy_plan") or []
    if plan:
        p0 = plan[0]
        lines.append(
            f"• خرید پله‌ای روز۱: {pct(p0['share'])} سقف `{fmt_num(p0['ceiling'])}` فرصت `{fmt_num(p0['opportunity'])}`"
        )
    lines.append("")

    lines.append("*۴) NAV / سبد*")
    if nav.get("ok"):
        lines.append(f"• ارزش کل: `{fmt_num(nav.get('total_value'))}` تومان")
        lines.append(f"• واحدها: `{fmt_num(nav.get('units'), 4)}`")
        lines.append(f"• NAV هر واحد: `{fmt_num(nav.get('nav'))}` تومان")
        for h in (nav.get("holdings") or [])[:8]:
            lines.append(
                f"  – {h['asset']}: qty `{fmt_num(h['qty'], 4)}` × `{fmt_num(h.get('price'))}` = `{fmt_num(h.get('value'))}`"
            )
        for inv in (nav.get("investors") or [])[:5]:
            share_val = (nav.get("nav") or 0) * inv["units"]
            lines.append(f"  – سرمایه‌گذار {inv['name']}: `{fmt_num(inv['units'], 4)}` واحد ≈ `{fmt_num(share_val)}`")
    else:
        lines.append(f"• {nav.get('message') or 'بدون داده سبد'}")
        lines.append("• برای فعال‌سازی تب‌های `Portfolio` و `Investors` را در شیت بساز")
    lines.append("")

    lines.append("*۵) کلان*")
    lines.append(f"• نفت WTI: `{fmt_num(macro.get('wti'), 2)}`")
    lines.append(f"• نفت Brent: `{fmt_num(macro.get('brent'), 2)}`")
    lines.append(f"• USD/EUR (FRED): `{fmt_num(macro.get('usdeur'), 4)}`")
    lines.append(f"• تورم ایران (WB %): `{fmt_num(macro.get('iran_cpi_yoy'), 2)}`")
    lines.append(f"• منابع کلان: `{', '.join(macro.get('notes') or [])}`")
    lines.append("")

    lines.append(f"*۶) وضعیت شیت:* {sheet_status}")
    lines.append(f"_تولید: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC_")
    return "\n".join(lines)


def notify_failure(msg):
    try:
        send_telegram(
            f"⚠️ *خطا در گزارش روزانه صندوق*\n📅 {persian_date()}\n`{msg}`"
        )
    except Exception as e:
        print("fail notify", e)


def main():
    print("=== Fund daily report started ===")
    prices = fetch_prices()
    print("prices", prices)
    simple = simple_signals(prices)
    adv = advisor(prices, RISK_PROFILE)
    macro = fetch_macro()

    sheet_status = "نامشخص"
    nav = {"ok": False, "message": "شیت باز نشد"}
    try:
        ok, sa, ss = append_daily(prices)
        sheet_status = f"✅ Daily_Data آپدیت ({sa})"
        nav = compute_nav(ss, prices)
    except Exception as e:
        sheet_status = f"❌ {type(e).__name__}: {e}"
        print("sheet error", e)
        # try nav-only if possible
        try:
            client, _ = gs_client()
            ss = open_spreadsheet(client)
            nav = compute_nav(ss, prices)
        except Exception as e2:
            print("nav fallback", e2)

    report = build_report(prices, simple, adv, macro, nav, sheet_status)
    send_telegram(report)
    print("=== done ===")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        traceback.print_exc()
        notify_failure(f"{type(e).__name__}: {e}")
        sys.exit(1)
