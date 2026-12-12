MINIMUM_CENTS = 100


def charge_status(cents: int) -> str:
    if cents <= 0:
        return "invalid_amount"
    if cents < MINIMUM_CENTS:
        return "below_minimum"
    return "accepted"
