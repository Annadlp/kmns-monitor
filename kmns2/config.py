"""Настройки. Секреты берутся только из переменных окружения (на сервере: /etc/kmns-monitor.env)."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.getenv("KMNS_TZ", "Asia/Yerevan"))

BOT_TOKEN = os.getenv("KMNS_BOT_TOKEN", "")
CHANNEL_ID = os.getenv("KMNS_CHAT_ID", "")          # канал, куда идут уведомления о статусах
ADMIN_ID = os.getenv("KMNS_ADMIN_ID", "")           # личный чат: команды и обзоры
DATA_DIR = Path(os.getenv("KMNS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
DB_PATH = DATA_DIR / "kmns.sqlite3"

CHECK_INTERVAL_MIN = int(os.getenv("KMNS_INTERVAL_MIN", "120"))
QUIET_HOURS = (0, 7)                                  # ночью в канал не пишем, события копятся
WEEKLY_DIGEST = ("mon", 9, 0)                        # понедельник 09:00 по Еревану
MONTHLY_DIGEST_DAY = 1                               # 1-го числа, 09:30

# Прямой доступ к сайтам Думы, правительства и СФ появится после настройки VPN на сервере.
RU_DIRECT = os.getenv("KMNS_RU_DIRECT", "0") == "1"

# Публичные Telegram-каналы (веб-версия t.me/s/... читается без входа в Telegram)
TELEGRAM_CHANNELS = {
    "duma_gov_ru": "Госдума",
    "government_rus": "Правительство РФ",
    "sovfedinfo": "Совет Федерации",
}
# Каналы RAIPON задаются отдельно, чтобы их публикации размечались как реакции
RAIPON_TELEGRAM = [c for c in os.getenv("KMNS_RAIPON_TG", "").split(",") if c]

RSS_FEEDS = {
    "pnp.ru": ["https://www.pnp.ru/rss/index.xml", "https://www.pnp.ru/"],   # второй адрес: поиск RSS на странице
    "interfax.ru": ["https://www.interfax.ru/rss.asp"],
    "tass.ru": ["https://tass.ru/rss/v2.xml"],
    "rg.ru": ["https://rg.ru/xml/index.xml"],
}

RAIPON_SITE = "https://raipon.info"
RAIPON_NEWS = "https://raipon.info/press-tsentr/novosti/"

USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0 Safari/537.36 KMNS-Monitor/2.0")
