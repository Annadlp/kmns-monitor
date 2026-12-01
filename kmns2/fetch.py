"""HTTP с повторами. Таймауты короткие: недоступный источник не должен тормозить остальные."""
from __future__ import annotations

import logging
import time

import requests

from . import config

log = logging.getLogger("kmns.fetch")
_session = requests.Session()
_session.headers.update({
    "User-Agent": config.USER_AGENT,
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.5",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
})


class FetchError(Exception):
    pass


def get(url: str, *, params=None, timeout=25, retries=2, method="GET", json=None, headers=None) -> requests.Response:
    last = None
    for attempt in range(retries):
        try:
            r = _session.request(method, url, params=params, json=json, headers=headers, timeout=timeout,
                                 allow_redirects=True)
            if r.status_code >= 500:
                last = f"HTTP {r.status_code}"
            elif r.status_code >= 400:
                raise FetchError(f"HTTP {r.status_code} {url}")
            else:
                if not r.encoding or r.encoding.lower() == "iso-8859-1":
                    r.encoding = r.apparent_encoding
                return r
        except requests.RequestException as e:
            last = f"{type(e).__name__}: {e}"
        time.sleep(1.5 * (attempt + 1))
    raise FetchError(f"{url}: {last}")
