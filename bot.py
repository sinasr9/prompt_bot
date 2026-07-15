# -*- coding: utf-8 -*-
"""
ربات خودکار خبر هوش مصنوعی/تکنولوژی + پرامپت‌های جالب برای تلگرام.

این اسکریپت یک‌بار اجرا می‌شود و کارهای زیر را انجام می‌دهد:
1. از چند فید RSS خبر معتبر AI/Tech می‌خواند (TechCrunch AI, Ars Technica AI,
   VentureBeat AI)
2. از فید رسمی و رایگان Reddit، پست‌های برتر امروز چند ساب‌ردیت مرتبط با
   پرامپت‌نویسی را می‌خواند (r/ChatGPT, r/PromptEngineering)
3. در صورت وجود GROQ_API_KEY، متن را با یک بازنویسی کوتاه و جذاب انگلیسی
   بهبود می‌دهد (اختیاری - چون محتوا از اول انگلیسی است)
4. پست (همراه با عکس در صورت وجود) را به کانال(های) تلگرام ارسال می‌کند
5. با ذخیره‌ی شناسه‌ی موارد قبلی، از تکرار پست جلوگیری می‌کند

طراحی‌شده برای GitHub Actions - خودش زمان‌بند ندارد و یک‌بار اجرا می‌شود؛
تکرار توسط cron در .github/workflows/ai-news-bot.yml انجام می‌شود.
"""

import asyncio
import html
import json
import logging
import os
import re
import sys
import urllib.parse
from datetime import datetime

import feedparser
import requests
from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import TelegramError

import config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def load_posted_items():
    """خواندن لیست شناسه‌ی موارد قبلاً پست‌شده."""
    path = os.path.join(os.path.dirname(__file__), config.POSTED_LOG_FILE)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            try:
                return set(json.load(f))
            except json.JSONDecodeError:
                return set()
    return set()


def save_posted_items(items):
    """ذخیره‌ی لیست شناسه‌های پست‌شده روی دیسک."""
    path = os.path.join(os.path.dirname(__file__), config.POSTED_LOG_FILE)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(list(items)[-1000:], f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# تشخیص متن خراب (زبان قاطی‌شده) - همان منطق بات‌های قبلی
# ---------------------------------------------------------------------------
CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
CJK_RE = re.compile(r"[\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF]")


def contains_garbled_text(text):
    """تشخیص کاراکترهای سیریلیک/چینی/ژاپنی/کره‌ای که نشانه‌ی خروجی خراب مدل است."""
    if not text:
        return True
    if CYRILLIC_RE.search(text) or CJK_RE.search(text):
        return True
    return False


# ---------------------------------------------------------------------------
# استخراج عکس از فید RSS (با fallback به og:image برای کیفیت بهتر)
# ---------------------------------------------------------------------------
def extract_image_url(entry):
    MIN_ACCEPTABLE_WIDTH = 500
    best_url = None
    best_width = 0

    def _consider(url, width):
        nonlocal best_url, best_width
        if url and width > best_width:
            best_url = url
            best_width = width

    for media in entry.get("media_content", []) or []:
        url = media.get("url")
        try:
            width = int(media.get("width", 0))
        except (TypeError, ValueError):
            width = 0
        _consider(url, width)

    for media in entry.get("media_thumbnail", []) or []:
        url = media.get("url")
        try:
            width = int(media.get("width", 0))
        except (TypeError, ValueError):
            width = 0
        _consider(url, width)

    if not best_url:
        for link_info in entry.get("links", []):
            if link_info.get("rel") == "enclosure" and "image" in link_info.get(
                "type", ""
            ):
                _consider(link_info.get("href"), 200)

    if not best_url:
        summary_html = entry.get("summary", "")
        match = re.search(r'<img[^>]+src="([^"]+)"', summary_html)
        if match:
            _consider(match.group(1), 200)

    if best_width < MIN_ACCEPTABLE_WIDTH:
        og_image = fetch_og_image(entry.get("link"))
        if og_image:
            return og_image

    return best_url


def fetch_og_image(article_url):
    """گرفتن تگ og:image از صفحه‌ی اصلی خبر برای کیفیت بهتر."""
    if not article_url:
        return None
    try:
        response = requests.get(
            article_url,
            timeout=10,
            headers={"User-Agent": "Mozilla/5.0 (compatible; AINewsBot/1.0)"},
        )
        response.raise_for_status()
        html = response.text[:200000]
        match = re.search(
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            html,
            re.IGNORECASE,
        )
        if not match:
            match = re.search(
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
                html,
                re.IGNORECASE,
            )
        if match:
            return match.group(1)
    except Exception as exc:  # noqa: BLE001
        logger.warning("خطا در گرفتن og:image از %s: %s", article_url, exc)
    return None


# ---------------------------------------------------------------------------
# خواندن اخبار AI/Tech از RSS
# ---------------------------------------------------------------------------
def fetch_news_items(posted_items):
    new_items = []
    for feed_url in config.RSS_FEEDS:
        logger.info("در حال خواندن فید خبری: %s", feed_url)
        try:
            parsed = feedparser.parse(feed_url)
        except Exception as exc:  # noqa: BLE001
            logger.error("خطا در خواندن فید %s: %s", feed_url, exc)
            continue

        for entry in parsed.entries[: config.MAX_ITEMS_PER_FEED]:
            link = entry.get("link")
            unique_key = f"news-{link}"
            if not link or unique_key in posted_items:
                continue
            new_items.append(
                {
                    "type": "news",
                    "unique_key": unique_key,
                    "title": entry.get("title", ""),
                    "summary": entry.get("summary", entry.get("description", "")),
                    "link": link,
                    "image_url": extract_image_url(entry),
                }
            )
    return new_items


# ---------------------------------------------------------------------------
# خواندن پرامپت‌های برتر امروز از Reddit (فید رسمی و رایگان خود ردیت)
# ---------------------------------------------------------------------------
def fetch_prompt_items(posted_items):
    new_items = []
    for subreddit in config.PROMPT_SUBREDDITS:
        feed_url = f"https://www.reddit.com/r/{subreddit}/top/.rss?limit={config.MAX_PROMPTS_PER_SUBREDDIT}&t=day"
        logger.info("در حال خواندن پرامپت‌های برتر: r/%s", subreddit)
        try:
            parsed = feedparser.parse(
                feed_url,
                agent="Mozilla/5.0 (compatible; AINewsBot/1.0; +https://github.com)",
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("خطا در خواندن ردیت r/%s: %s", subreddit, exc)
            continue

        if getattr(parsed, "status", 200) == 429:
            logger.warning("ردیت درخواست را رد کرد (rate limit) برای r/%s", subreddit)
            continue

        for entry in parsed.entries[: config.MAX_PROMPTS_PER_SUBREDDIT]:
            link = entry.get("link")
            unique_key = f"prompt-{link}"
            if not link or unique_key in posted_items:
                continue
            new_items.append(
                {
                    "type": "prompt",
                    "unique_key": unique_key,
                    "title": entry.get("title", ""),
                    "summary": entry.get("summary", ""),
                    "link": link,
                    "subreddit": subreddit,
                    "image_url": extract_image_url(entry),
                }
            )
    return new_items


# ---------------------------------------------------------------------------
# "پرامپت هنری روز" - همیشه به‌عنوان آخرین پست هر اجرا ارسال می‌شود
# ---------------------------------------------------------------------------
def fetch_image_prompt_of_the_run(posted_items, max_posts_to_scan=None):
    """
    جستجوی هدفمند در چند ساب‌ردیت برای پیدا کردن پستی که یک "پرامپت ویرایش
    عکس" (مثل پرامپت‌های بهبود کیفیت که با ChatGPT/Gemini روی عکس آپلودی
    کار می‌کنند) به اشتراک گذاشته و عکس هم دارد. از JSON عمومی و رایگان
    خود ردیت استفاده می‌شود.
    """
    if not config.ENABLE_IMAGE_PROMPT_OF_THE_RUN:
        return None

    candidates = []

    for subreddit in config.IMAGE_PROMPT_SUBREDDITS:
        url = f"https://www.reddit.com/r/{subreddit}/top.json"
        try:
            response = requests.get(
                url,
                params={
                    "t": config.IMAGE_PROMPT_TIME_FILTER,
                    "limit": config.IMAGE_PROMPT_LIMIT_PER_SUBREDDIT,
                },
                headers={"User-Agent": "Mozilla/5.0 (compatible; AINewsBot/1.0)"},
                timeout=15,
            )
            if response.status_code == 429:
                logger.warning("ردیت rate-limit کرد برای r/%s", subreddit)
                continue
            response.raise_for_status()
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("خطا در خواندن ردیت r/%s: %s", subreddit, exc)
            continue

        for child in data.get("data", {}).get("children", []):
            post = child.get("data", {})
            permalink = post.get("permalink")
            if not permalink:
                continue
            unique_key = f"imgprompt-{permalink}"
            if unique_key in posted_items:
                continue

            title = post.get("title", "")
            selftext = post.get("selftext", "")
            combined_text = f"{title} {selftext}".lower()

            # باید حداقل یکی از کلمات کلیدی پرامپت ویرایش عکس را داشته باشد
            if not any(kw in combined_text for kw in config.IMAGE_PROMPT_KEYWORDS):
                continue

            # باید عکس هم داشته باشد (وگرنه به‌دردمون نمی‌خورد)
            image_url = extract_reddit_image_url(post)
            if not image_url:
                continue

            candidates.append(
                {
                    "type": "image_prompt",
                    "unique_key": unique_key,
                    "title": title,
                    "selftext": selftext,
                    "link": f"https://reddit.com{permalink}",
                    "subreddit": subreddit,
                    "image_url": image_url,
                    "score": post.get("score", 0),
                }
            )

    if not candidates:
        logger.info("پست جدیدی برای «پرامپت ویرایش عکس» پیدا نشد.")
        return None

    # موردی که بیشترین امتیاز/لایک را دارد انتخاب می‌شود
    candidates.sort(key=lambda c: c["score"], reverse=True)
    best = candidates[0]

    # تلاش برای استخراج متن دقیق پرامپت از داخل متن پست
    best["prompt_text"] = extract_prompt_text(best["selftext"]) or best["title"]
    return best


def extract_reddit_image_url(post):
    """استخراج لینک عکس از یک پست ردیت (چند فرمت مختلف را پوشش می‌دهد)."""
    # حالت ۱: پست مستقیماً یک عکس است
    if post.get("post_hint") == "image" and post.get("url"):
        return post["url"]

    # حالت ۲: از فیلد preview.images
    preview = post.get("preview", {})
    images = preview.get("images", [])
    if images:
        source_url = images[0].get("source", {}).get("url")
        if source_url:
            # ردیت کاراکترهای HTML entity را escape می‌کند (&amp; به‌جای &)
            return source_url.replace("&amp;", "&")

    # حالت ۳: گالری چند-عکسی - اولین عکس را برمی‌داریم
    gallery_meta = post.get("media_metadata")
    if gallery_meta:
        for media in gallery_meta.values():
            source = media.get("s", {})
            if source.get("u"):
                return source["u"].replace("&amp;", "&")

    return None


def extract_prompt_text(selftext):
    """
    تلاش برای پیدا کردن متن دقیق پرامپت داخل متن پست - معمولاً بین
    نقل‌قول یا بلاک کد نوشته می‌شود. اگر پیدا نشد، خود selftext (کوتاه‌شده)
    برگردانده می‌شود.
    """
    if not selftext:
        return None

    # حالت ۱: داخل بلاک کد مارک‌داون (```...```)
    code_block_match = re.search(r"```(.*?)```", selftext, re.DOTALL)
    if code_block_match:
        return code_block_match.group(1).strip()[:600]

    # حالت ۲: داخل نقل‌قول بلند (بین دو "")
    quote_match = re.search(r'"([^"]{40,600})"', selftext)
    if quote_match:
        return quote_match.group(1).strip()

    # حالت ۳: خود متن پست (اگر به اندازه‌ی کافی طولانی باشد که یک پرامپت باشد)
    clean_text = selftext.strip()
    if len(clean_text) >= 40:
        return clean_text[:600]

    return None


# ---------------------------------------------------------------------------
# تولید عکس رایگان (بدون نیاز به کلید) برای پست‌هایی که عکس واقعی ندارند
# ---------------------------------------------------------------------------
def generate_fallback_image_url(title, style_suffix):
    """
    ساخت لینک یک عکس تولیدشده با هوش مصنوعی از طریق Pollinations.ai -
    یک سرویس کاملاً رایگان و بدون نیاز به کلید یا ثبت‌نام که فقط با ساختن
    یک URL، عکس تولید می‌کند. برای پست‌هایی که هیچ عکسی از منبع اصلی
    (RSS/Reddit) پیدا نشده استفاده می‌شود تا کانال خشک و بدون تصویر نباشد.
    """
    prompt = f"{title}, {style_suffix}"
    encoded_prompt = urllib.parse.quote(prompt)
    seed = abs(hash(title)) % 1000000  # برای اینکه هر خبر عکس ثابت و متفاوت خودش را داشته باشد
    return (
        f"https://image.pollinations.ai/prompt/{encoded_prompt}"
        f"?width=1024&height=1024&seed={seed}&nologo=true"
    )


def ensure_image(item):
    """
    اگر آیتم عکس واقعی نداشته باشد، یک عکس تولیدشده با AI (متناسب با نوع
    محتوا) برایش می‌سازد تا کانال خشک و بدون تصویر به نظر نرسد.
    """
    if item.get("image_url"):
        return item["image_url"]

    if item["type"] == "news":
        style = "digital illustration, tech news concept art, futuristic, blue and purple gradient, minimalist, high quality"
    elif item["type"] == "prompt":
        style = "abstract AI concept art, colorful gradient, digital art, minimalist"
    else:
        style = "digital illustration, minimalist"

    return generate_fallback_image_url(item["title"], style)


# ---------------------------------------------------------------------------
# ساخت پیام نهایی (با بازنویسی اختیاری Groq)
# ---------------------------------------------------------------------------
def generate_catchy_post_groq(item, attempt=0):
    clean_summary = re.sub(r"<[^>]+>", "", item["summary"])[:600]

    if item["type"] == "news":
        system_prompt = (
            "You are a professional admin of an English-language AI/tech news "
            "Telegram channel. Rewrite the given news into a short, punchy "
            "Telegram post. Rules: "
            "1) One short catchy headline with a relevant emoji on the first "
            "line (max 10 words). "
            "2) 2-3 clear sentences summarizing the key point (not a literal "
            "copy, an editorial rewrite). "
            "3) End with 2-3 relevant hashtags. "
            "4) Keep the entire message under 600 characters. "
            "5) Output ONLY the final message, no extra explanation or quotes. "
            "6) The output must be entirely in English - do not include any "
            "Cyrillic, Chinese, Japanese, or Korean characters under any "
            "circumstances."
        )
        user_prompt = f"Title: {item['title']}\n\nSummary: {clean_summary}"
    else:
        system_prompt = (
            "You are a professional admin of an English-language Telegram "
            "channel that shares interesting/trending AI prompts from Reddit. "
            "Rewrite the given Reddit post into a short, catchy Telegram post "
            "presenting it as an interesting prompt/discussion worth checking "
            "out. Rules: "
            "1) One short catchy headline with a relevant emoji on the first "
            "line (max 10 words), e.g. '🔥 Prompt of the day'. "
            "2) 2-3 sentences describing what makes this prompt/post "
            "interesting. "
            "3) End with 2-3 relevant hashtags. "
            "4) Keep the entire message under 600 characters. "
            "5) Output ONLY the final message, no extra explanation or quotes. "
            "6) The output must be entirely in English - do not include any "
            "Cyrillic, Chinese, Japanese, or Korean characters under any "
            "circumstances."
        )
        user_prompt = (
            f"Subreddit: r/{item['subreddit']}\n"
            f"Post title: {item['title']}\n\n"
            f"Content: {clean_summary}"
        )

    temperature_by_attempt = [0.4, 0.2, 0.0]
    temperature = temperature_by_attempt[min(attempt, len(temperature_by_attempt) - 1)]
    max_attempts = len(temperature_by_attempt)

    try:
        response = requests.post(
            config.GROQ_API_URL,
            headers={
                "Authorization": f"Bearer {config.GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": config.GROQ_MODEL,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
                "max_tokens": 300,
            },
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        text = data["choices"][0]["message"]["content"].strip()

        if contains_garbled_text(text):
            logger.warning(
                "خروجی خراب Groq تشخیص داده شد (تلاش %d/%d)", attempt + 1, max_attempts
            )
            if attempt + 1 < max_attempts:
                return generate_catchy_post_groq(item, attempt=attempt + 1)
            return None

        return text
    except Exception as exc:  # noqa: BLE001
        logger.warning("خطا در فراخوانی Groq: %s", exc)
        return None


def build_message(item):
    # پرامپت ویرایش عکس را از Groq رد نمی‌کنیم، چون بازنویسی می‌تواند
    # پرامپت واقعی و کاربردی را خراب کند - خواننده باید بتواند دقیقاً همان
    # متن را کپی کند.
    if item["type"] == "image_prompt":
        prompt_text = html.escape(item["prompt_text"])
        return (
            f"🖼️ <b>Image Prompt of the Run</b>\n\n"
            f"<code>{prompt_text}</code>\n\n"
            f"👆 Copy this prompt, upload your photo to ChatGPT or Gemini, "
            f"and try it yourself!\n\n"
            f"#AIPrompts #ChatGPT #Gemini #PhotoEditing"
        )

    body = None
    if config.GROQ_API_KEY:
        body = generate_catchy_post_groq(item)

    if not body:
        # fallback ساده بدون Groq
        clean_summary = re.sub(r"<[^>]+>", "", item["summary"])[:400]
        if item["type"] == "news":
            body = f"🤖 <b>{item['title']}</b>\n\n{clean_summary}\n\n#AI #TechNews"
        else:
            body = (
                f"💡 <b>{item['title']}</b>\n\n"
                f"{clean_summary}\n\n"
                f"r/{item['subreddit']} #AIPrompts #ChatGPT"
            )

    return body


async def send_to_channels(bot: Bot, message: str, image_url: str = None):
    for channel_id in config.CHANNEL_IDS:
        try:
            if image_url:
                try:
                    await bot.send_photo(
                        chat_id=channel_id,
                        photo=image_url,
                        caption=message,
                        parse_mode=ParseMode.HTML,
                    )
                except TelegramError as photo_exc:
                    logger.warning(
                        "ارسال عکس ناموفق بود (%s)، فقط متن ارسال می‌شود.", photo_exc
                    )
                    await bot.send_message(
                        chat_id=channel_id, text=message, parse_mode=ParseMode.HTML
                    )
            else:
                await bot.send_message(
                    chat_id=channel_id, text=message, parse_mode=ParseMode.HTML
                )
            logger.info("پیام با موفقیت به %s ارسال شد.", channel_id)
        except TelegramError as exc:
            logger.error("خطا در ارسال به %s: %s", channel_id, exc)
        await asyncio.sleep(1)


def interleave_and_cap(news_items, prompt_items, max_total):
    """
    ترکیب اخبار و پرامپت‌ها به‌صورت متناوب (یکی‌درمیان) تا هر دو نوع محتوا
    در پست‌های نهایی حضور داشته باشند، و محدود کردن تعداد کل به سقف تعیین‌شده.
    موارد باقی‌مانده (که به‌خاطر سقف پست نمی‌شوند) برگردانده نمی‌شوند و
    چون posted علامت نمی‌خورند، در اجرای بعدی دوباره در نظر گرفته می‌شوند.
    """
    combined = []
    i = j = 0
    while i < len(news_items) or j < len(prompt_items):
        if i < len(news_items):
            combined.append(news_items[i])
            i += 1
        if j < len(prompt_items):
            combined.append(prompt_items[j])
            j += 1
    return combined[:max_total]


async def run_once():
    logger.info("=== شروع اجرا در %s ===", datetime.now())

    bot = Bot(token=config.BOT_TOKEN)
    posted_items = load_posted_items()

    news_items = fetch_news_items(posted_items)
    prompt_items = fetch_prompt_items(posted_items)
    image_prompt_item = fetch_image_prompt_of_the_run(posted_items)

    if not news_items and not prompt_items and not image_prompt_item:
        logger.info("مورد جدیدی برای پست پیدا نشد.")
        return

    logger.info(
        "تعداد %d خبر و %d پرامپت جدید پیدا شد (قبل از اعمال سقف).",
        len(news_items),
        len(prompt_items),
    )

    items_to_post = interleave_and_cap(
        news_items, prompt_items, config.MAX_TOTAL_ITEMS_PER_RUN
    )
    skipped_count = len(news_items) + len(prompt_items) - len(items_to_post)
    if skipped_count > 0:
        logger.info(
            "%d مورد به‌خاطر سقف %d پستی در این اجرا، به اجرای بعدی موکول شد.",
            skipped_count,
            config.MAX_TOTAL_ITEMS_PER_RUN,
        )

    # پرامپت ویرایش عکس همیشه به‌عنوان آخرین پست این اجرا اضافه می‌شود
    # (خارج از سقف بالا)، تا هر اجرا با یک پرامپت جالب + عکس نمونه تمام شود.
    if image_prompt_item:
        items_to_post.append(image_prompt_item)

    for item in items_to_post:
        message = build_message(item)
        image_url = ensure_image(item)
        await send_to_channels(bot, message, image_url=image_url)
        posted_items.add(item["unique_key"])

    save_posted_items(posted_items)
    logger.info("=== پایان اجرا (%d پست ارسال شد) ===", len(items_to_post))


def main():
    if not config.BOT_TOKEN or config.BOT_TOKEN == "PUT_YOUR_BOT_TOKEN_HERE":
        logger.error("BOT_TOKEN تنظیم نشده است. آن را در GitHub Secrets قرار دهید.")
        sys.exit(1)

    if not config.GROQ_API_KEY:
        logger.warning(
            "GROQ_API_KEY تنظیم نشده؛ از حالت ساده‌ی متن استفاده می‌شود."
        )

    asyncio.run(run_once())


if __name__ == "__main__":
    main()
