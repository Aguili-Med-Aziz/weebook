import requests
from bs4 import BeautifulSoup
import logging
import time
import random
from tenacity import retry, wait_exponential, stop_after_attempt, retry_if_exception_type

logger = logging.getLogger(__name__)

class WebookClient:
    def __init__(self, base_url, headers=None, proxies=None):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update(headers or {})
        self.proxies = proxies
        self.session.trust_env = False

    def set_proxy(self, proxy_url):
        if proxy_url:
            self.session.proxies = {'http': proxy_url, 'https': proxy_url}
            logger.info(f"Using proxy {proxy_url}")
        else:
            self.session.proxies = {}
            logger.info("No proxy used")

    def get_login_csrf(self, login_page_path):
        url = self.base_url + login_page_path
        r = self.session.get(url, timeout=15)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "lxml")
        # find hidden inputs and attempt to pick CSRF by name heuristics
        for inp in soup.find_all("input", {"type":"hidden"}):
            name = inp.get("name","").lower()
            if "csrf" in name or "_token" in name or "csrfmiddlewaretoken" in name:
                return name, inp.get("value","")
        # fallback: return first hidden input if no obvious csrf
        hidden = soup.find("input", {"type":"hidden"})
        if hidden:
            return hidden.get("name",""), hidden.get("value","")
        return None, None

    @retry(wait=wait_exponential(multiplier=1, min=2, max=30), stop=stop_after_attempt(4), retry=retry_if_exception_type(Exception))
    def login(self, login_page, login_post, username, password, csrf_field_name=None, csrf_value=None):
        # If csrf_field_name/value not provided, try to fetch
        if not csrf_field_name or not csrf_value:
            csrf_field_name, csrf_value = self.get_login_csrf(login_page)

        payload = {
            "email": username,
            "password": password
        }
        if csrf_field_name:
            payload[csrf_field_name] = csrf_value or ""
        # choice: some sites accept json, others form-encoded. Use form-encoded first.
        url = self.base_url + login_post
        logger.debug("Login payload keys: %s", list(payload.keys()))
        r = self.session.post(url, data=payload, timeout=15, allow_redirects=True)
        r.raise_for_status()
        # heuristics: login success if redirect to dashboard or keywords
        text = r.text.lower()
        if "/dashboard" in r.url or "mon compte" in text or "logout" in text or r.status_code == 200 and ("success" in text or "welcome" in text):
            logger.info("Login appears successful.")
            return True
        # else check json
        try:
            j = r.json()
            if j.get("status") in ("success", True) or j.get("errmsg","").lower().find("ok") != -1:
                logger.info("Login JSON success.")
                return True
        except Exception:
            pass
        logger.warning("Login uncertain. Response URL: %s", r.url)
        return False

    def check_availability(self, service_id, target_date, target_time):
        # Adjust to the site's API — this is an example using a query endpoint.
        # Many sites expose an endpoint returning availability in JSON.
        check_url = f"{self.base_url}/api/service/{service_id}/availability"
        params = {"date": target_date, "time": target_time}
        r = self.session.get(check_url, params=params, timeout=12)
        if r.status_code == 200:
            try:
                return r.json()  # caller decides how to interpret availability
            except Exception:
                logger.debug("Non JSON availability response.")
                return {"raw": r.text, "status_code": r.status_code}
        else:
            logger.warning("Availability check returned %s", r.status_code)
            return {"status_code": r.status_code, "raw": r.text}

    def attempt_booking(self, service_id, target_date, target_time, quantity=1, extra_data=None):
        book_url = f"{self.base_url}/api/service/{service_id}/book"
        payload = {
            "date": target_date,
            "time": target_time,
            "quantity": quantity
        }
        if extra_data:
            payload.update(extra_data)
        r = self.session.post(book_url, json=payload, timeout=15)
        try:
            return r.json(), r.status_code
        except Exception:
            return {"raw": r.text}, r.status_code
