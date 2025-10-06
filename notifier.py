import smtplib
import logging
from email.message import EmailMessage

try:
    from telegram import Bot
except Exception:
    Bot = None

logger = logging.getLogger(__name__)

class Notifier:
    def __init__(self, config):
        self.cfg = config.get("telegram", {})
        self.email_cfg = config.get("email", {})
        self.enabled_telegram = self.cfg.get("enabled", False) and Bot is not None
        if self.enabled_telegram:
            self.bot = Bot(token=self.cfg["bot_token"])
            self.chat_id = self.cfg["chat_id"]
        else:
            self.bot = None

    def send_telegram(self, text):
        if not self.enabled_telegram:
            logger.debug("Telegram disabled or bot lib missing.")
            return False
        try:
            self.bot.send_message(chat_id=self.chat_id, text=text)
            logger.info("Telegram sent.")
            return True
        except Exception as e:
            logger.exception("Telegram send failed: %s", e)
            return False

    def send_email(self, subject, body):
        if not self.email_cfg.get("enabled", False):
            return False
        try:
            msg = EmailMessage()
            msg['Subject'] = subject
            msg['From'] = self.email_cfg['username']
            msg['To'] = self.email_cfg.get('to', self.email_cfg['username'])
            msg.set_content(body)
            with smtplib.SMTP(self.email_cfg['smtp_host'], self.email_cfg['smtp_port']) as smtp:
                smtp.starttls()
                smtp.login(self.email_cfg['username'], self.email_cfg['password'])
                smtp.send_message(msg)
            return True
        except Exception as e:
            logger.exception("Email failed: %s", e)
            return False

    def notify_success(self, account, details):
        text = f"🎉 Booking success for {account}: {details}"
        self.send_telegram(text)
        self.send_email("Booking success", text)

    def notify_problem(self, title, body):
        self.send_telegram(f"⚠️ {title}\n{body}")
        self.send_email(title, body)
