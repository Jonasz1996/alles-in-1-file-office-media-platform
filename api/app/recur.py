"""Herhalende afspraken uitrekenen (BACKLOG punt 47): de keren dat een VEVENT met een RRULE
(RFC 5545 §3.3.10) in een periode valt.

Wat het kent: FREQ DAILY, WEEKLY, MONTHLY en YEARLY, met INTERVAL, COUNT, UNTIL, BYDAY (ook
2MO of -1FR bij maand en jaar), BYMONTHDAY (ook -1 voor de laatste dag), BYMONTH, BYSETPOS en
WKST; daarnaast EXDATE, RDATE en een gewijzigde keer (een tweede VEVENT met RECURRENCE-ID).
De tijd van de dag is die van DTSTART, in de zone van DTSTART: een afspraak om 9 uur blijft om 9
uur, ook na de overgang naar zomer- of wintertijd. Wat het niet kent (HOURLY, BYWEEKNO,
BYYEARDAY, ...) geeft alleen de eerste keer, zoals vroeger.

Grenzen: hoogstens `MAX_PERIODS` perioden (dagen, weken, maanden, jaren) en `MAX_HITS` keren per
afspraak, zodat een kapotte regel de server niet ophoudt.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app import ical

MAX_PERIODS = 20000
MAX_HITS = 2000
DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
FREQS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
BYDAY = re.compile(r"^([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)$")


@dataclass
class Rule:
    freq: str
    interval: int = 1
    count: int | None = None
    until: datetime | None = None
    byday: list[tuple[int, int]] = field(default_factory=list)  # (n of 0, weekdag 0=ma)
    bymonthday: list[int] = field(default_factory=list)
    bymonth: list[int] = field(default_factory=list)
    bysetpos: list[int] = field(default_factory=list)
    wkst: int = 0


def _ints(value: str, low: int, high: int) -> list[int]:
    out = []
    for part in value.split(","):
        n = int(part)
        if n == 0 or not low <= abs(n) <= high:
            raise ValueError(part)
        out.append(n)
    return out


def parse_rule(value: str, default_tz: str = "UTC") -> Rule | None:
    """Een RRULE-waarde, of None als die er niet is of iets bevat dat deze module niet kent."""
    parts: dict[str, str] = {}
    for item in value.strip().split(";"):
        k, _, v = item.partition("=")
        if k:
            parts[k.upper()] = v.upper()
    freq = parts.get("FREQ")
    if freq not in FREQS:
        return None
    if any(k in parts for k in ("BYWEEKNO", "BYYEARDAY", "BYHOUR", "BYMINUTE", "BYSECOND")):
        return None
    try:
        rule = Rule(freq=freq, interval=max(1, int(parts.get("INTERVAL", "1"))))
        if "COUNT" in parts:
            rule.count = max(0, int(parts["COUNT"]))
        if "UNTIL" in parts:
            rule.until = ical.when(parts["UNTIL"], {}, default_tz)
            if rule.until is None:
                return None
        for item in filter(None, parts.get("BYDAY", "").split(",")):
            m = BYDAY.match(item)
            if not m:
                return None
            n = int(m.group(1) or 0)
            if abs(n) > 53:
                return None
            rule.byday.append((n, DAYS.index(m.group(2))))
        if parts.get("BYMONTHDAY"):
            rule.bymonthday = _ints(parts["BYMONTHDAY"], 1, 31)
        if parts.get("BYMONTH"):
            rule.bymonth = [n for n in _ints(parts["BYMONTH"], 1, 12) if n > 0]
        if parts.get("BYSETPOS"):
            rule.bysetpos = _ints(parts["BYSETPOS"], 1, 366)
        if parts.get("WKST") in DAYS:
            rule.wkst = DAYS.index(parts["WKST"])
    except ValueError:
        return None
    return rule


def _month_days(year: int, month: int, rule: Rule, first: date) -> list[date]:
    """De dagen van een maand die bij BYMONTHDAY en BYDAY passen (of de dag van DTSTART)."""
    last = calendar.monthrange(year, month)[1]
    days: set[int] = set()
    if rule.bymonthday:
        days = {d if d > 0 else last + 1 + d for d in rule.bymonthday}
        days = {d for d in days if 1 <= d <= last}
    if rule.byday:
        hits: set[int] = set()
        for n, wd in rule.byday:
            all_wd = [d for d in range(1, last + 1) if date(year, month, d).weekday() == wd]
            if n == 0:
                hits.update(all_wd)
            elif abs(n) <= len(all_wd):
                hits.add(all_wd[n - 1] if n > 0 else all_wd[n])
        days = days & hits if rule.bymonthday else hits
    if not rule.bymonthday and not rule.byday:
        if first.day <= last:
            days = {first.day}
    return [date(year, month, d) for d in sorted(days)]


def _only_monthday(rule: Rule) -> Rule:
    return Rule("MONTHLY", bymonthday=rule.bymonthday)


def _setpos(days: list[date], rule: Rule) -> list[date]:
    if not rule.bysetpos:
        return days
    out = {days[p - 1] if p > 0 else days[p] for p in rule.bysetpos if abs(p) <= len(days)}
    return sorted(out)


def _period(rule: Rule, first: date, k: int) -> list[date]:
    """De dagen in de k-de periode (0 = die van DTSTART), voor de filters BYMONTH."""
    step = k * rule.interval
    if rule.freq == "DAILY":
        d = first + timedelta(days=step)
        if rule.bymonth and d.month not in rule.bymonth:
            return []
        if rule.byday and d.weekday() not in {wd for _, wd in rule.byday}:
            return []
        if rule.bymonthday and d not in _month_days(d.year, d.month, _only_monthday(rule), d):
            return []
        return [d]
    if rule.freq == "WEEKLY":
        start = first - timedelta(days=(first.weekday() - rule.wkst) % 7) + timedelta(weeks=step)
        wds = {wd for _, wd in rule.byday} or {first.weekday()}
        days = [start + timedelta(days=i) for i in range(7)]
        days = [d for d in days if d.weekday() in wds]
        if rule.bymonth:
            days = [d for d in days if d.month in rule.bymonth]
        return _setpos(days, rule)
    if rule.freq == "MONTHLY":
        total = first.year * 12 + first.month - 1 + step
        year, month = divmod(total, 12)
        month += 1
        if year > 9999 or (rule.bymonth and month not in rule.bymonth):
            return []
        return _setpos(_month_days(year, month, rule, first), rule)
    # YEARLY
    year = first.year + step
    if year > 9999:
        return []
    months = rule.bymonth or [first.month]
    if not rule.bymonth and rule.byday and not rule.bymonthday:
        # FREQ=YEARLY;BYDAY=20MO (de 20e maandag van het jaar) of elke maandag van het jaar
        all_days = [date(year, 1, 1) + timedelta(days=i) for i in range(366)]
        all_days = [d for d in all_days if d.year == year]
        hits: set[date] = set()
        for n, wd in rule.byday:
            same = [d for d in all_days if d.weekday() == wd]
            if n == 0:
                hits.update(same)
            elif abs(n) <= len(same):
                hits.add(same[n - 1] if n > 0 else same[n])
        return _setpos(sorted(hits), rule)
    days: list[date] = []
    for m in months:
        days += _month_days(year, m, rule, first)
    return _setpos(days, rule)


def _skip(rule: Rule, first: date, before: date) -> int:
    """Hoeveel perioden we zonder COUNT mogen overslaan om dicht bij `before` te beginnen."""
    if rule.count is not None or before <= first:
        return 0
    days = (before - first).days
    size = {"DAILY": 1, "WEEKLY": 7, "MONTHLY": 28, "YEARLY": 365}[rule.freq] * rule.interval
    return max(0, days // size - 2)


@dataclass
class Master:
    start_value: str
    start_params: dict[str, str]
    rrule: str | None = None
    exdates: list[datetime] = field(default_factory=list)
    rdates: list[datetime] = field(default_factory=list)


@dataclass
class Override:
    recurrence_id: datetime
    start: datetime | None
    end: datetime | None
    cancelled: bool
    summary: str | None


class Occurrence(NamedTuple):
    start: datetime
    end: datetime
    # Een gewijzigde keer met een eigen titel
    summary: str | None = None


def _read(data: str, default_tz: str) -> tuple[Master | None, list[Override]]:
    """De eerste VEVENT zonder RECURRENCE-ID en de gewijzigde keren."""
    events: list[list[tuple[str, dict[str, str], str]]] = []
    current: list[tuple[str, dict[str, str], str]] | None = None
    depth = inside = 0
    for line in ical.unfold(data):
        name, params, value = ical.split(line)
        if name == "BEGIN":
            depth += 1
            if value.upper() == "VEVENT" and current is None:
                current = []
                inside = depth
            continue
        if name == "END":
            if current is not None and depth == inside and value.upper() == "VEVENT":
                events.append(current)
                current = None
            depth -= 1
            continue
        if current is not None and depth == inside:
            current.append((name, params, value))
    master: Master | None = None
    overrides: list[Override] = []
    for props in events:
        names = {n for n, _, _ in props}
        if "RECURRENCE-ID" in names:
            rid = start = end = summary = None
            length = None
            cancelled = False
            for n, p, v in props:
                if n == "RECURRENCE-ID":
                    rid = ical.when(v, p, default_tz)
                elif n == "DTSTART":
                    start = ical.when(v, p, default_tz)
                elif n == "DTEND":
                    end = ical.when(v, p, default_tz)
                elif n == "DURATION":
                    length = ical.duration(v)
                elif n == "SUMMARY":
                    summary = ical.unescape(v)[:300]
                elif n == "STATUS" and v.strip().upper() == "CANCELLED":
                    cancelled = True
            if start is not None and end is None and length is not None:
                try:
                    end = start + length
                except OverflowError:
                    end = start
            if rid is not None:
                overrides.append(Override(rid, start, end, cancelled, summary))
            continue
        if master is not None:
            continue
        for n, p, v in props:
            if n == "DTSTART":
                master = Master(v.strip(), p)
                break
        if master is None:
            continue
        for n, p, v in props:
            if n == "RRULE" and master.rrule is None:
                master.rrule = v
            elif n in ("EXDATE", "RDATE"):
                if p.get("VALUE", "").upper() == "PERIOD":
                    continue
                target = master.exdates if n == "EXDATE" else master.rdates
                for one in v.split(","):
                    at = ical.when(one, p, default_tz)
                    if at is not None:
                        target.append(at)
    return master, overrides


def _zone(master: Master, default_tz: str) -> tzinfo:
    """De zone waarin de herhaling loopt: die van DTSTART (Z of een datum: UTC)."""
    value = master.start_value
    if value.endswith("Z") or "T" not in value:
        return UTC
    try:
        return ZoneInfo(master.start_params.get("TZID") or default_tz)
    except (ZoneInfoNotFoundError, ValueError):
        return UTC


def repeats(data: str) -> bool:
    return "\nRRULE" in data or "\rRRULE" in data


def occurrences(
    data: str,
    starts_at: datetime,
    ends_at: datetime,
    window_start: datetime,
    window_end: datetime,
    default_tz: str = "UTC",
) -> list[Occurrence]:
    """De keren (begin, einde, eventueel een eigen titel) in UTC die de periode raken: een keer
    telt als hij voor window_end begint en na window_start eindigt (of, zonder duur, op of na
    window_start begint). starts_at en ends_at zijn die van de eerste keer, zoals in
    dav_object."""
    starts_at = _utc(starts_at)
    ends_at = _utc(ends_at)
    length = ends_at - starts_at

    def hits_window(s: datetime, e: datetime) -> bool:
        return s < window_end and (e > window_start or s >= window_start)

    master, overrides = _read(data, default_tz)
    rule = parse_rule(master.rrule, default_tz) if master and master.rrule else None
    first_only = [Occurrence(starts_at, ends_at)] if hits_window(starts_at, ends_at) else []
    if master is None or rule is None:
        return first_only
    try:
        return _expand(master, overrides, rule, starts_at, length, window_start, window_end,
                       default_tz, hits_window)  # fmt: skip
    except OverflowError:  # rond het jaar 1 of 9999 (BACKLOG punt 52)
        return first_only


def _expand(
    master: Master,
    overrides: list[Override],
    rule: Rule,
    starts_at: datetime,
    length: timedelta,
    window_start: datetime,
    window_end: datetime,
    default_tz: str,
    hits_window,
) -> list[Occurrence]:

    zone = _zone(master, default_tz)
    local = starts_at.astimezone(zone)
    first, clock = local.date(), local.timetz().replace(tzinfo=None)
    excluded = {_utc(x) for x in master.exdates} | {_utc(o.recurrence_id) for o in overrides}

    starts: list[datetime] = []
    seen = 0
    last_day = window_end.astimezone(zone).date()
    begin = _skip(rule, first, (window_start - length).astimezone(zone).date())
    for k in range(begin, begin + MAX_PERIODS):
        if _period_start(rule, first, k) > last_day:
            break
        days = _period(rule, first, k)
        stop = False
        for d in days:
            if d < first:
                continue
            at = datetime.combine(d, clock, tzinfo=zone).astimezone(UTC)
            if rule.until is not None and at > rule.until:
                stop = True
                break
            seen += 1
            if rule.count is not None and seen > rule.count:
                stop = True
                break
            if at >= window_end:
                stop = True
                break
            if hits_window(at, at + length):
                starts.append(at)
        if stop or len(starts) > MAX_HITS:
            break
    # DTSTART is altijd de eerste keer, ook als hij niet bij de regel past (RFC 5545 §3.8.5.3)
    starts += [starts_at, *(_utc(r) for r in master.rdates)]
    out = {
        (s, s + length): Occurrence(s, s + length)
        for s in starts
        if s not in excluded and hits_window(s, s + length)
    }
    for o in overrides:
        if o.cancelled or o.start is None:
            continue
        s = _utc(o.start)
        e = _utc(o.end) if o.end is not None else s + length
        if hits_window(s, e):
            out[(s, e)] = Occurrence(s, e, o.summary)
    return [out[k] for k in sorted(out)][:MAX_HITS]


def _period_start(rule: Rule, first: date, k: int) -> date:
    """De eerste dag van de k-de periode (date.max voorbij het jaar 9999)."""
    step = k * rule.interval
    try:
        if rule.freq == "DAILY":
            return first + timedelta(days=step)
        if rule.freq == "WEEKLY":
            monday = first - timedelta(days=(first.weekday() - rule.wkst) % 7)
            return monday + timedelta(weeks=step)
        if rule.freq == "MONTHLY":
            year, month = divmod(first.year * 12 + first.month - 1 + step, 12)
            return date(year, month + 1, 1)
        return date(first.year + step, 1, 1)
    except (OverflowError, ValueError):
        return date.max


def next_date(value: str, first: date, after: date) -> date | None:
    """De eerste dag na `after` volgens de RRULE `value`, gerekend vanaf `first` (plugin taken:
    de vervaldag van een herhalende taak). COUNT telt hier niet (dat houdt de taak zelf bij),
    UNTIL wel. None: de regel is op, of niet te lezen."""
    rule = parse_rule(value)
    if rule is None:
        return None
    rule.count = None
    until = rule.until.date() if rule.until is not None else None
    begin = _skip(rule, first, after)
    try:
        for k in range(begin, begin + MAX_PERIODS):
            start = _period_start(rule, first, k)
            if start == date.max or (until is not None and start > until):
                return None
            for d in _period(rule, first, k):
                if d < first or d <= after:
                    continue
                return None if until is not None and d > until else d
    except (OverflowError, ValueError):  # rond het jaar 9999
        return None
    return None


def aware(at: datetime) -> datetime:
    """SQLite geeft een tijd zonder zone terug; hier is alles UTC."""
    return _utc(at)


def _utc(at: datetime) -> datetime:
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
