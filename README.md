# Gold Signal Bot (Iran Market)

ربات روزانه سیگنال طلا و ارز بر اساس منطق حباب بهبودیافته.

## قابلیت‌ها

- دریافت قیمت انس، دلار آزاد، درهم، طلای ۱۸، مظنه و سکه
- ثبت خودکار در Google Sheet
- محاسبه سیگنال (خرید قوی / خرید / نگهداری / فروش / فروش قوی)
- ارسال گزارش به تلگرام

## راه‌اندازی سریع

### ۱. Secrets مورد نیاز در GitHub Actions

در Settings → Secrets and variables → Actions این موارد را اضافه کنید:

| Secret | توضیح |
|--------|--------|
| `TELEGRAM_BOT_TOKEN` | توکن ربات تلگرام |
| `TELEGRAM_CHAT_ID` | شناسه چت شما |
| `GOOGLE_CREDENTIALS_JSON` | کل محتوای فایل JSON سرویس اکانت گوگل |
| `SHEET_NAME` | نام فایل گوگل‌شیت (اختیاری) |

### ۲. Google Service Account

1. در Google Cloud یک Service Account بسازید
2. فایل JSON را دانلود کنید
3. ایمیل سرویس اکانت را به عنوان Editor به گوگل‌شیت اضافه کنید
4. کل محتوای JSON را در Secret به نام `GOOGLE_CREDENTIALS_JSON` قرار دهید

### ۳. زمان اجرا

به صورت پیش‌فرض هر روز ساعت **۰۸:۳۰ به وقت تهران** (۰۵:۰۰ UTC) اجرا می‌شود.

## منطق سیگنال

- طلای ۱۸: حباب واقعی = حباب خام − ۱٪
- سکه: حباب واقعی = حباب خام − ۱٫۸٪
- دلار: حباب واقعی = حباب خام − ۰٫۴٪

## اجرای دستی

```bash
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN=...
export TELEGRAM_CHAT_ID=...
export GOOGLE_CREDENTIALS_JSON='{...}'
python gold_signal_bot.py
```
