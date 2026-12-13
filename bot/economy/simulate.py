"""Standalone projections. No connection to live awards."""
from math import ceil

MODELS = (("低活動", 10, 30), ("標準", 30, 120), ("高活動", 60, 240))
TARGETS = (("一般プロフィール装飾", 3), ("高級プロフィール装飾", 15),
           ("限定ロール", 30), ("コレクションアイテム", 5), ("転生限定アイテム", 60))


def simulate(messages, minutes):
    activity = (messages * 3 + minutes) * 30
    future = 30 * (100 + 150) + (30 // 7) * 1000 + 5000
    return activity, activity + future


def prices():
    standard = simulate(30, 120)[0] // 30
    for item, target in TARGETS:
        price = round(standard * target / 100) * 100
        yield item, price, ceil(price / standard)


if __name__ == "__main__":
    print("活動モデル,有効投稿数/日,有効VC分/日,活動のみ30日,将来報酬込み30日")
    for name, messages, minutes in MODELS:
        print(name, messages, minutes, *simulate(messages, minutes), sep=",")
    print()
    print("価格案,価格,標準活動での必要日数")
    for row in prices():
        print(*row, sep=",")
