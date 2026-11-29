import random


def roll_single(kind) -> int:
    """One die of ``kind`` sides. Only a W6 explodes: each 6 adds another
    W6, and the die is the sum of its throws (6 + 5 = 11). Other dice
    (d10, d12, d20, ...) are a single throw."""
    throw = random.randint(1, kind)
    result = throw
    while kind == 6 and throw == 6:
        throw = random.randint(1, kind)
        result += throw
    return result


def roll(dice_string):
    amount, kind = dice_string.split("d")
    modifier = 0

    if "+" in kind:
        kind, modifier = kind.split("+")

    if "-" in kind:
        kind, modifier = kind.split("-")
        modifier = int(modifier) * -1

    result = list(
        reversed(sorted([roll_single(int(kind)) for r in range(int(amount))]))
    )
    return {
        "list": result,
        "modifier": int(modifier),
    }


if __name__ == "__main__":
    print(roll("12d6"))
    print(roll("12d6+3"))
    print(roll("1d6+3"))
    print(roll("1d6-3"))
