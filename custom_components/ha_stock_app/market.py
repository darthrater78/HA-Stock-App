from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_LOGGER = logging.getLogger(__name__)

ET = ZoneInfo("America/New_York")

# Extended-hours session boundaries (23/5 trading), in market time.
PRE_MARKET_START = time(4, 0)
POST_MARKET_END = time(20, 0)
OVERNIGHT_START = time(21, 0)

# Market Status sensor states. "Open" and "Early Close" predate 23/5 trading
# and are kept as-is so existing templates keep working.
STATUS_OPEN = "Open"
STATUS_EARLY_CLOSE = "Early Close"
STATUS_PRE_MARKET = "Pre-Market"
STATUS_AFTER_HOURS = "After Hours"
STATUS_OVERNIGHT = "Overnight"
STATUS_CLOSED = "Closed"
STATUS_CLOSED_WEEKEND = "Closed - Weekend"
STATUS_CLOSED_HOLIDAY = "Closed - Holiday"


def market_tz(name: str | None = None) -> ZoneInfo:
    """Resolve a configured IANA zone name, falling back to Eastern."""
    if not name:
        return ET
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        _LOGGER.warning(
            "Unknown market timezone %r; falling back to America/New_York", name
        )
        return ET


def market_now(hass, tz: ZoneInfo | None = None) -> datetime:
    from homeassistant.util import dt as dt_util
    return dt_util.now().astimezone(tz or ET)


def market_today(hass, tz: ZoneInfo | None = None) -> date:
    return market_now(hass, tz).date()


def in_quiet_hours(now: time, start: time, end: time) -> bool:
    """Whether now falls inside the quiet window.

    The window wraps past midnight when start > end, which the default
    22:00 -> 08:35 does. Compares full times so the minute component counts.
    """
    if start == end:
        return False
    if start < end:
        return start <= now < end
    return now >= start or now < end


def next_market_time(
    now: datetime, hour: int, minute: int, tz: ZoneInfo
) -> datetime:
    """Next absolute instant at which the market clock reads hour:minute.

    Resolved a calendar day at a time in the market zone rather than by adding
    24 hours, so the result stays correct across DST transitions -- in either
    the market's zone or Home Assistant's, which need not shift on the same
    date. A wall time that does not exist on a spring-forward day resolves to
    the following instant rather than being skipped.
    """
    local = now.astimezone(tz)
    for offset in range(3):
        day = (local + timedelta(days=offset)).date()
        candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
        if candidate > now:
            return candidate
    return now + timedelta(days=1)


def parse_time_of_day(value: str, default: str = "00:00") -> time:
    """Parse "HH:MM" from a free-form config field.

    The options flow accepts these as plain text, so a typo must not be able to
    take the integration down: an unparseable value falls back to the supplied
    default with a warning rather than raising during setup.
    """
    for candidate, is_fallback in ((value, False), (default, True)):
        parts = str(candidate or "").strip().split(":")
        try:
            return time(int(parts[0]), int(parts[1]))
        except (IndexError, ValueError):
            if not is_fallback:
                _LOGGER.warning(
                    "Invalid time of day %r; falling back to %r", value, default
                )
    return time(0, 0)


def parse_pay_windows(windows_str: str) -> list[tuple[int, int]]:
    """Parse "27-5,11-19" into inclusive day-of-month ranges.

    Also free-form, so a malformed segment is skipped with a warning rather
    than raising. Days are range-checked too: "99-200" parsed cleanly before
    but could never match a real date, silently disabling pay-window matching.
    """
    result: list[tuple[int, int]] = []
    for part in str(windows_str or "").split(","):
        part = part.strip()
        if not part:
            continue
        bits = part.split("-")
        if len(bits) != 2:
            _LOGGER.warning("Ignoring malformed pay window %r", part)
            continue
        try:
            start, end = int(bits[0].strip()), int(bits[1].strip())
        except ValueError:
            _LOGGER.warning("Ignoring malformed pay window %r", part)
            continue
        if not (1 <= start <= 31 and 1 <= end <= 31):
            _LOGGER.warning("Ignoring out-of-range pay window %r", part)
            continue
        result.append((start, end))
    return result


def in_pay_window(day: int, windows: list[tuple[int, int]]) -> bool:
    for start, end in windows:
        if start <= end:
            if start <= day <= end:
                return True
        else:
            if day >= start or day <= end:
                return True
    return False


def _easter(year: int) -> date:
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def _observed(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


class NYSECalendar:
    @staticmethod
    def holidays(year: int) -> set[date]:
        days = set()
        days.add(_observed(date(year, 1, 1)))
        days.add(_nth_weekday(year, 1, 0, 3))
        days.add(_nth_weekday(year, 2, 0, 3))
        days.add(_easter(year) - timedelta(days=2))
        days.add(_last_weekday(year, 5, 0))
        days.add(_observed(date(year, 6, 19)))
        days.add(_observed(date(year, 7, 4)))
        days.add(_nth_weekday(year, 9, 0, 1))
        days.add(_nth_weekday(year, 11, 3, 4))
        days.add(_observed(date(year, 12, 25)))
        return days

    @staticmethod
    def early_closes(year: int) -> set[date]:
        days = set()
        thanksgiving = _nth_weekday(year, 11, 3, 4)
        days.add(thanksgiving + timedelta(days=1))
        christmas = date(year, 12, 25)
        christmas_obs = _observed(christmas)
        eve = christmas - timedelta(days=1)
        if eve.weekday() < 5 and eve != christmas_obs:
            days.add(eve)
        july4 = date(year, 7, 4)
        july4_obs = _observed(july4)
        day_before = july4 - timedelta(days=1)
        if day_before.weekday() < 5 and day_before != july4_obs:
            days.add(day_before)
        return days

    @staticmethod
    def is_trading_day(d: date) -> bool:
        if d.weekday() >= 5:
            return False
        return d not in NYSECalendar.holidays(d.year)

    @staticmethod
    def market_close_time(d: date) -> time:
        if d in NYSECalendar.early_closes(d.year):
            return time(13, 0)
        return time(16, 0)

    @staticmethod
    def market_open_time() -> time:
        return time(9, 30)

    @staticmethod
    def is_market_open(dt: datetime, tz: ZoneInfo | None = None) -> bool:
        local = dt.astimezone(tz or ET)
        d = local.date()
        if not NYSECalendar.is_trading_day(d):
            return False
        t = local.time()
        return NYSECalendar.market_open_time() <= t < NYSECalendar.market_close_time(d)

    @staticmethod
    def post_market_end_time(d: date) -> time:
        """End of the after-hours session: 20:00, or 17:00 on early-close days."""
        if d in NYSECalendar.early_closes(d.year):
            return time(17, 0)
        return POST_MARKET_END

    @staticmethod
    def session(dt: datetime, tz: ZoneInfo | None = None) -> str:
        """Which trading session dt falls in, as a Market Status label.

        Since 2026-12-06 Nasdaq and NYSE Arca trade 23 hours a day, five days
        a week: pre-market 04:00-09:30, regular 09:30-16:00, after hours
        16:00-20:00, then a one-hour pause and an overnight session from
        21:00 that counts toward the next trading day. The week runs from
        Sunday 21:00 to Friday 20:00, and there is no overnight session into
        a holiday. The regular session and the holiday calendar are unchanged.
        """
        local = dt.astimezone(tz or ET)
        d = local.date()
        t = local.time()
        trading_today = NYSECalendar.is_trading_day(d)

        if trading_today:
            if t < PRE_MARKET_START:
                return STATUS_OVERNIGHT
            if t < NYSECalendar.market_open_time():
                return STATUS_PRE_MARKET
            close = NYSECalendar.market_close_time(d)
            if t < close:
                return STATUS_EARLY_CLOSE if close < time(16, 0) else STATUS_OPEN
            if t < NYSECalendar.post_market_end_time(d):
                return STATUS_AFTER_HOURS

        if t >= OVERNIGHT_START and NYSECalendar.is_trading_day(d + timedelta(days=1)):
            return STATUS_OVERNIGHT

        if not trading_today:
            return STATUS_CLOSED_WEEKEND if d.weekday() >= 5 else STATUS_CLOSED_HOLIDAY
        if d.weekday() == 4:
            return STATUS_CLOSED_WEEKEND
        return STATUS_CLOSED
