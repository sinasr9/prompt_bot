# -*- coding: utf-8 -*-
"""
فایل تنظیمات بات خبر هوش مصنوعی/تکنولوژی + پرامپت‌های جالب.
محتوا کاملاً انگلیسی است، پس نیازی به ترجمه نیست؛ Groq فقط برای
کوتاه و جذاب‌تر کردن متن استفاده می‌شود (اختیاری).
"""

import os

BOT_TOKEN = os.environ.get("BOT_TOKEN", "PUT_YOUR_BOT_TOKEN_HERE")

_channel_ids_raw = os.environ.get("CHANNEL_IDS", "")
if _channel_ids_raw:
    CHANNEL_IDS = [c.strip() for c in _channel_ids_raw.split(",") if c.strip()]
else:
    CHANNEL_IDS = ["@your_ai_tech_channel"]

# کلید رایگان Groq (اختیاری - می‌تواند همان کلید بات‌های قبلی باشد)
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL = "llama-3.3-70b-versatile"
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

# فیدهای خبری معتبر AI/Tech
RSS_FEEDS = [
    "https://techcrunch.com/category/artificial-intelligence/feed/",
    "https://arstechnica.com/ai/feed/",
    "https://venturebeat.com/category/ai/feed/",
]

# ساب‌ردیت‌هایی که پرامپت‌های جالب/پرطرفدار از آن‌ها گرفته می‌شود.
# از فید رسمی و رایگان RSS خود ردیت استفاده می‌شود (نیازی به کلید یا لاگین نیست).
PROMPT_SUBREDDITS = ["ChatGPT", "PromptEngineering"]

# چند تا پست برتر امروز از هر ساب‌ردیت بررسی شود
# (چون الان هر ۴ ساعت یک‌بار اجرا می‌شود، بازه‌ی بررسی را کمی بازتر می‌گیریم)
MAX_PROMPTS_PER_SUBREDDIT = 8

# حداکثر تعداد خبر که از هر فید RSS بررسی می‌شود
MAX_ITEMS_PER_FEED = 8

# حداکثر تعداد کل پستی که در یک اجرا (یعنی هر ۴ ساعت) واقعاً به کانال
# ارسال می‌شود. اگر مورد جدید بیشتر از این تعداد پیدا شود، باقی‌مانده‌ها
# پست نمی‌شوند و به‌عنوان "پست‌نشده" باقی می‌مانند تا در اجرای بعدی دوباره
# بررسی و در صورت جا بودن پست شوند (چیزی گم نمی‌شود، فقط به تعویق می‌افتد).
MAX_TOTAL_ITEMS_PER_RUN = 6

# نام فایلی که شناسه‌ی موارد قبلاً پست‌شده را ذخیره می‌کند
POSTED_LOG_FILE = "posted_items.json"

# ---------------------------------------------------------------------------
# تنظیمات "پرامپت ویرایش عکس روز" - همیشه به‌عنوان آخرین پست هر اجرا ارسال می‌شود
# ---------------------------------------------------------------------------
# به‌جای تولید عکس با هوش مصنوعی (که از قبل روی Civitai بود)، اینجا دنبال
# پست‌هایی می‌گردیم که پرامپت‌های ویرایش/بهبود عکس (که با ChatGPT یا Gemini
# روی یک عکس آپلودی کار می‌کنند، مثل نمونه‌ای که فرستادید) به اشتراک
# گذاشته‌اند. از JSON عمومی و رایگان خود ردیت استفاده می‌شود (کامل‌تر از
# RSS چون متن کامل پست را هم می‌دهد، بدون نیاز به کلید یا لاگین).
IMAGE_PROMPT_SUBREDDITS = ["ChatGPT", "Bard", "GeminiAI", "OpenAI", "aivideo"]

# بازه‌ی زمانی برای "برترین‌ها" - چون این نوع محتوا کمیاب‌تر از خبر معمولیه،
# بازه‌ی هفتگی شانس پیدا کردن مورد مناسب رو بیشتر می‌کنه
IMAGE_PROMPT_TIME_FILTER = "week"

# چند تا پست برتر از هر ساب‌ردیت بررسی شود
IMAGE_PROMPT_LIMIT_PER_SUBREDDIT = 25

# کلمات کلیدی که نشان می‌دهند پست احتمالاً یک "پرامپت ویرایش عکس" است
# (باید حداقل یکی از این‌ها در عنوان یا متن پست باشد)
IMAGE_PROMPT_KEYWORDS = [
    "prompt", "before and after", "before/after", "enhance", "restore",
    "upgrade", "cinematic", "transform", "hd quality", "4k",
]

# فعال/غیرفعال کردن این قابلیت
ENABLE_IMAGE_PROMPT_OF_THE_RUN = True
