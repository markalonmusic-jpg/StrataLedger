"""The month shift (sample company spec section 3): mockup dates move by whole months to the month of `as_of`.

The mockups' demo "today" is 11/12/2026. The day of the month is kept (a day past the month's end becomes its last
day). Nothing is dated after `as_of`: a shifted date past it is held at `as_of` (planning reading: the spec's
acceptance check 3 says nothing is dated after `as_of`, and a shifted 11/12 would pass a 3 March `as_of`).
"""
import calendar
from datetime import date, datetime

MOCKUP_TODAY = date(2026, 11, 12)


def month_shift(as_of):
    """Whole months from the mockups' month (November 2026) to the month of `as_of`."""
    return (as_of.year * 12 + as_of.month) - (MOCKUP_TODAY.year * 12 + MOCKUP_TODAY.month)


def shift_date(day, as_of):
    """`day` (a date) moved by the month shift, its day of month kept or clipped, never later than `as_of`."""
    index = day.year * 12 + day.month - 1 + month_shift(as_of)
    year, month = divmod(index, 12)
    month += 1
    last = calendar.monthrange(year, month)[1]
    month_end = day.day == calendar.monthrange(day.year, day.month)[1]
    shifted = date(year, month, last if month_end else min(day.day, last))
    return min(shifted, as_of)


def parse_date(text):
    """A mockup date such as '10/31/2026'."""
    return datetime.strptime(text, "%m/%d/%Y").date()


def parse_time(text):
    """A mockup timestamp such as '11/02/2026 5:30 PM' (the mockups show it without a zone: it is read as UTC)."""
    return datetime.strptime(text, "%m/%d/%Y %I:%M %p")


def shift_time(moment, as_of):
    """A datetime moved the same way; held at `as_of`'s end of day if it would fall after it."""
    shifted_day = shift_date(moment.date(), as_of)
    return datetime.combine(shifted_day, moment.time())


def iso_utc(moment):
    """The UTC ISO 8601 text the ServiceContext takes."""
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + "+00:00"
