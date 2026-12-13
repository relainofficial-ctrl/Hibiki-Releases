from dataclasses import dataclass

SCALE = 60
SOURCES = {"valid_message": "メッセージ", "valid_voice": "VC", "check": "デイリー報酬",
           "quest_day": "デイリーミッション", "quest_week": "ウィークリーミッション",
           "quest_month": "シーズンミッション"}
RANKS = {"balance": "所持金", "earned": "累計獲得", "season": "シーズン獲得"}


class InsufficientFunds(ValueError):
    pass


class DuplicateConflict(ValueError):
    pass


class EconomyDisabled(RuntimeError):
    pass


@dataclass(frozen=True)
class Config:
    revision: int = 0
    enabled: bool = True
    name: str = "コイン"
    unit: str = "C"
    icon: str = "🪙"
    message_rate: int = 3
    voice_rate: int = 1

    def validate(self):
        for text, size in ((self.name, 24), (self.unit, 8), (self.icon, 16)):
            if not text.strip() or len(text) > size or any(c in text for c in "\n\r@<>*~`|"):
                raise ValueError("Invalid currency label")
        if self.enabled not in (0, 1) or any(type(n) is not int or not 0 <= n <= 100000
                                             for n in (self.message_rate, self.voice_rate)):
            raise ValueError("Invalid reward rate")


@dataclass(frozen=True)
class Wallet:
    balance: int = 0
    earned: int = 0
    spent: int = 0
    fraction: int = 0

    def apply(self, direction, units):
        if min(units, self.balance, self.spent) < 0 or self.earned - self.spent != self.balance:
            raise ValueError("Wallet integrity")
        if direction == "credit":
            value, fraction = divmod(self.fraction + units, SCALE)
            return Wallet(self.balance + value, self.earned + value, self.spent, fraction), value
        if direction != "debit" or units % SCALE:
            raise ValueError("Invalid debit")
        value = units // SCALE
        if value > self.balance:
            raise InsufficientFunds()
        return Wallet(self.balance - value, self.earned, self.spent + value, self.fraction), value


@dataclass(frozen=True)
class Receipt:
    reference: str
    amount: int
    balance: int
    duplicate: bool = False
