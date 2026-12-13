import logging
from logging.handlers import RotatingFileHandler


class SafeFormatter(logging.Formatter):
    def __init__(self, token):
        super().__init__("%(asctime)s %(levelname)s %(name)s %(message)s")
        self.token = token

    def format(self, record):
        return super().format(record).replace(self.token, "[REDACTED]")


def configure(config):
    logging.raiseExceptions = False
    config.logs.mkdir(parents=True, exist_ok=True)
    handlers = [logging.StreamHandler(), RotatingFileHandler(
        config.logs / "bot.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")]
    for handler in handlers:
        handler.setFormatter(SafeFormatter(config.token))
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)
    logging.getLogger("discord").setLevel(logging.WARNING)
