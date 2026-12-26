"""Date rules for the trip form."""

from datetime import date, timedelta

MAX_TRIP_DAYS = 14


def return_window(departure: date, previous: date | None = None):
    """Return (earliest, latest, selected) for the Return date picker."""
    latest = departure + timedelta(days=MAX_TRIP_DAYS - 1)
    if previous is None or not departure <= previous <= latest:
        previous = departure + timedelta(days=3)
    return departure, latest, previous
