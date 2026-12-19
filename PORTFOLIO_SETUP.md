# فعال‌سازی NAV در گزارش تلگرام

در همان گوگل‌شیت دو تب بساز:

## تب `Portfolio`
ردیف اول هدر:

| asset | qty |
|-------|-----|
| gold18 | 12.5 |
| coin | 2 |
| dollar | 5000 |
| usdt | 100 |
| cash | 20000000 |

مقادیر مجاز asset: `gold18`, `coin`, `dollar`, `usdt`, `cash`, `euro`, `mazaneh`

- `qty` برای طلا = گرم
- برای سکه = تعداد
- برای دلار/تتر/یورو = مقدار ارز
- برای cash = تومان

## تب `Investors` (اختیاری)

| name | units |
|------|-------|
| Ali | 100 |
| Sara | 50 |

اگر این تب نباشد، کل صندوق ۱ واحد فرض می‌شود و NAV = ارزش کل.

## Secrets اختیاری
- `RISK_PROFILE` = low | medium | high
- `FRED_API_KEY` = کلید رایگان FRED برای نفت و USD/EUR
- `PORTFOLIO_SHEET` / `INVESTORS_SHEET` اگر نام تب فرق دارد
