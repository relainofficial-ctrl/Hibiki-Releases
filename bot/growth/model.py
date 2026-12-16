from bot.content import DATA, UI
from bisect import bisect_right
from dataclasses import dataclass, replace, field

UNIT = 60
CURRENT = DATA["growth"]["current"]


def thresholds(target, initial):
    # 99 steps. The cumulative quadratic has a gently rising marginal cost.
    return tuple((initial*n + ((target-99*initial)*n*n + 4900)//9801)*UNIT for n in range(100))


# Append future versions here. Existing cycles stay pinned until prestige.
CURVES = {int(k): thresholds(*args) for k,args in DATA["growth"]["curves"].items()}


def bind_growth(growth):
    """Bind the approved definition at boot, including modules imported by maintenance."""
    global CURRENT
    curves={int(k): thresholds(*args) for k,args in growth["curves"].items()}
    if growth["current"] not in curves:
        raise ValueError("curve")
    CURVES.clear()
    CURVES.update(curves)
    CURRENT=growth["current"]


@dataclass(frozen=True)
class Player:
    progress: int = 0
    prestige: int = 0
    level: int = 1
    automatic: bool = False
    curve: int = field(default_factory=lambda: CURRENT)
    revision: int = 0


def advance(player, units=0, *, manual=False):
    if units < 0:
        raise ValueError("Negative XP")
    xp = player.progress + units
    version = player.curve
    cost = CURVES[version][-1]
    count = 0
    if manual and (player.automatic or xp < cost):
        raise ValueError("Not eligible")
    if (manual or player.automatic) and xp >= cost:
        count = 1
        xp -= cost
        version = CURRENT
        if player.automatic:
            extra, xp = divmod(xp, CURVES[version][-1])
            count += extra
    level = max(1 if count else player.level, bisect_right(CURVES[version], xp))
    return replace(player, progress=xp, prestige=player.prestige+count, level=level,
                   curve=version, revision=player.revision+1)


def number(value):
    text = f"{value:,}"
    return text if len(text) <= 24 else f"{str(value)[:5]}…（{len(str(value))}桁）"


def xp_text(units):
    whole, fraction = divmod(units, UNIT)
    return number(whole) + (f".{(fraction*100+30)//60:02}" if fraction else "")


def gauge(part, total):
    filled = min(12, max(0, part * 12 // total))
    return "▰" * filled + "▱" * (12-filled)
