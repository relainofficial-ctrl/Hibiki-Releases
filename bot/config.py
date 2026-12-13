import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    token: str = field(repr=False)
    guild_id: int
    name: str
    data: Path
    logs: Path

    @classmethod
    def load(cls):
        load_dotenv(Path(".env"), encoding="utf-8-sig")
        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token:
            raise ConfigError("DISCORD_TOKEN が未設定です。")
        guild = os.getenv("GUILD_ID", "").strip()
        if not (guild.isascii() and guild.isdigit() and len(guild) <= 20
                and 0 < int(guild) < 2**64):
            raise ConfigError("GUILD_ID に対象サーバーの数値 ID を指定してください。")
        name = os.getenv("BOT_NAME", "").strip() or "Hibiki"
        if len(name) > 64:
            raise ConfigError("BOT_NAME は64文字以内で指定してください。")
        return cls(token, int(guild), name, Path(os.getenv("DATA_DIR") or "data"),
                   Path(os.getenv("LOG_DIR") or "logs"))
