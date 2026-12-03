import logging
import aiohttp
import re
import calendar
from datetime import datetime, timezone, timedelta, tzinfo
from typing import List, Dict, Any, Optional

try:
    from dateutil.rrule import rrulestr
    HAS_DATEUTIL = True
except ImportError:
    HAS_DATEUTIL = False

from config import Config

logger = logging.getLogger("RVIS_GoogleCalendarRouter")

def _parse_until_date(until_str: str) -> Optional[datetime]:
    if not until_str:
        return None
    clean = until_str.rstrip("Z")
    if "T" in clean:
        dt = datetime.strptime(clean, "%Y%m%dT%H%M%S")
    elif len(clean) == 8:
        dt = datetime.strptime(clean, "%Y%m%d")
    else:
        return None
    return dt.replace(tzinfo=timezone.utc)

def _get_nth_weekday_of_month(year: int, month: int, weekday_num: int, n: int) -> Optional[int]:
    cal = calendar.monthcalendar(year, month)
    matching_days = [week[weekday_num] for week in cal if week[weekday_num] != 0]
    if n > 0 and n <= len(matching_days):
        return matching_days[n - 1]
    elif n < 0 and abs(n) <= len(matching_days):
        return matching_days[n]
    return None

def _expand_rrule_fallback(start_dt: datetime, rrule_str: str, from_dt: datetime, to_dt: datetime) -> List[datetime]:
    parts = rrule_str.replace("RRULE:", "").split(";")
    rule_dict = {}
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            rule_dict[k.upper()] = v.upper()

    freq = rule_dict.get("FREQ")
    until_dt = _parse_until_date(rule_dict.get("UNTIL", ""))
    if until_dt and until_dt.tzinfo is not None:
        until_dt = until_dt.astimezone(EASTERN_TZ).replace(tzinfo=None)

    byday = rule_dict.get("BYDAY", "")

    occurrences = []
    weekday_map = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}

    if freq == "MONTHLY":
        m = re.match(r"^([+-]?\d+)?([A-Z]{2})$", byday)
        if m:
            n_str, wd_str = m.groups()
            n = int(n_str) if n_str else 1
            wd = weekday_map.get(wd_str)

            if wd is not None:
                curr_year = max(start_dt.year, from_dt.year - 1)
                curr_month = 1

                while curr_year <= to_dt.year + 1:
                    day_of_month = _get_nth_weekday_of_month(curr_year, curr_month, wd, n)
                    if day_of_month:
                        try:
                            occ = datetime(
                                curr_year, curr_month, day_of_month,
                                start_dt.hour, start_dt.minute, start_dt.second
                            )
                            if until_dt and occ > until_dt:
                                break
                            if occ >= from_dt and occ <= to_dt:
                                occurrences.append(occ)
                            if occ > to_dt:
                                break
                        except ValueError:
                            pass

                    curr_month += 1
                    if curr_month > 12:
                        curr_month = 1
                        curr_year += 1

    elif freq == "DAILY":
        interval = int(rule_dict.get("INTERVAL", 1))
        curr = start_dt
        if curr < from_dt:
            days_behind = (from_dt - curr).days
            steps = days_behind // interval
            curr += timedelta(days=steps * interval)
        while curr <= to_dt:
            if until_dt and curr > until_dt:
                break
            if curr >= from_dt:
                occurrences.append(curr)
            curr += timedelta(days=interval)

    elif freq == "WEEKLY":
        interval = int(rule_dict.get("INTERVAL", 1))
        curr = start_dt
        if curr < from_dt:
            weeks_behind = (from_dt - curr).days // 7
            steps = weeks_behind // interval
            curr += timedelta(weeks=steps * interval)
        while curr <= to_dt:
            if until_dt and curr > until_dt:
                break
            if curr >= from_dt:
                occurrences.append(curr)
            curr += timedelta(weeks=interval)

    return occurrences

def expand_rrule_instances(start_dt: datetime, rrule_str: str, from_dt: datetime, to_dt: datetime) -> List[datetime]:
    start_local = start_dt.astimezone(EASTERN_TZ).replace(tzinfo=None)
    from_local = from_dt.astimezone(EASTERN_TZ).replace(tzinfo=None)
    to_local = to_dt.astimezone(EASTERN_TZ).replace(tzinfo=None)

    occurrences_utc = []

    if HAS_DATEUTIL:
        try:
            clean_rule = rrule_str.replace("RRULE:", "")
            clean_rule = re.sub(r"UNTIL=(\d{8}T\d{6})Z?", r"UNTIL=\1", clean_rule)
            rule = rrulestr(clean_rule, dtstart=start_local)
            occurrences_naive = rule.between(from_local, to_local, inc=True)
            if occurrences_naive:
                for occ_naive in occurrences_naive:
                    occ_eastern = occ_naive.replace(tzinfo=EASTERN_TZ)
                    occurrences_utc.append(occ_eastern.astimezone(timezone.utc))
                return occurrences_utc
        except Exception as e:
            logger.warning(f"dateutil.rrule failed for '{rrule_str}': {e}. Falling back to standard library.")

    fallback_naive = _expand_rrule_fallback(start_local, rrule_str, from_local, to_local)
    for occ_naive in fallback_naive:
        occ_eastern = occ_naive.replace(tzinfo=EASTERN_TZ)
        occurrences_utc.append(occ_eastern.astimezone(timezone.utc))

    return occurrences_utc

class EasternTimezone(tzinfo):
    """Zero-dependency timezone implementation for US Eastern Time (EST/EDT)."""
    def utcoffset(self, dt: Optional[datetime]) -> timedelta:
        return timedelta(hours=-4 if self._is_dst(dt) else -5)

    def dst(self, dt: Optional[datetime]) -> timedelta:
        return timedelta(hours=1) if self._is_dst(dt) else timedelta(0)

    def tzname(self, dt: Optional[datetime]) -> str:
        return "EDT" if self._is_dst(dt) else "EST"

    def _is_dst(self, dt: Optional[datetime]) -> bool:
        if dt is None:
            return False
        year = dt.year
        m_first_sun = (6 - datetime(year, 3, 1).weekday()) % 7 + 1
        dst_start = datetime(year, 3, m_first_sun + 7, 2, 0)
        n_first_sun = (6 - datetime(year, 11, 1).weekday()) % 7 + 1
        dst_end = datetime(year, 11, n_first_sun, 2, 0)
        naive = dt.replace(tzinfo=None)
        return dst_start <= naive < dst_end

try:
    from dateutil import tz
    EASTERN_TZ = tz.gettz("America/New_York") or EasternTimezone()
except ImportError:
    EASTERN_TZ = EasternTimezone()

def parse_ical_datetime(dt_str: str) -> Optional[datetime]:
    """Parses iCal DTSTART/DTEND string into a timezone-aware UTC datetime object."""
    if not dt_str:
        return None
    
    # Strip any parameters like TZID=...:
    if ":" in dt_str:
        dt_str = dt_str.split(":")[-1]
    
    dt_str = dt_str.strip()

    try:
        # 1. UTC format: 20260915T230000Z
        if dt_str.endswith("Z") and "T" in dt_str:
            clean = dt_str.rstrip("Z")
            dt = datetime.strptime(clean, "%Y%m%dT%H%M%S")
            return dt.replace(tzinfo=timezone.utc)
        
        # 2. Local ISO format with T: 20260915T150000 (Interpret in Eastern Time)
        if "T" in dt_str:
            dt = datetime.strptime(dt_str, "%Y%m%dT%H%M%S")
            dt = dt.replace(tzinfo=EASTERN_TZ)
            return dt.astimezone(timezone.utc)
        
        # 3. All-day date: 20260915
        if len(dt_str) == 8 and dt_str.isdigit():
            dt = datetime.strptime(dt_str, "%Y%m%d")
            dt = dt.replace(tzinfo=EASTERN_TZ)
            return dt.astimezone(timezone.utc)
    except Exception as e:
        logger.warning(f"Could not parse iCal datetime '{dt_str}': {e}")
    
    return None

def unescape_ical_text(text: str) -> str:
    """Unescapes special characters in iCal text fields and strips HTML markup for clean Discord output."""
    if not text:
        return ""
    text = text.replace("\\,", ",").replace("\\;", ";").replace("\\n", "\n").replace("\\N", "\n").replace("\\\\", "\\")
    # Replace HTML line breaks with newlines
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    # Strip remaining HTML tags
    text = re.sub(r"<[^>]+>", "", text)
    return text.strip()

def _get_base_uid(uid: str) -> str:
    """Strips Google Calendar series revision suffixes like _R20261017T170000 to get canonical base UID."""
    if not uid:
        return ""
    return re.sub(r"_R\d+T?\d*(@|$)", r"\1", uid)

class GoogleCalendarRouter:
    """Handles fetching and parsing of public Google Calendar ICS feeds."""

    @classmethod
    async def fetch_upcoming_events(cls, ics_url: Optional[str] = None, max_days_ahead: int = 90) -> List[Dict[str, Any]]:
        """
        Fetches the public Google Calendar .ics feed and returns upcoming VEVENT objects.
        """
        url = ics_url or Config.GOOGLE_CALENDAR_ICS_URL
        if not url:
            logger.info("Google Calendar ICS URL not configured in .env.")
            return []

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=15) as resp:
                    if resp.status != 200:
                        logger.error(f"Failed to fetch Google Calendar ICS feed (HTTP {resp.status})")
                        return []
                    ics_data = await resp.text()

            # Process unfold long lines in iCal (lines starting with space/tab are continuations)
            lines = []
            for line in ics_data.splitlines():
                if line.startswith(" ") or line.startswith("\t"):
                    if lines:
                        lines[-1] += line[1:]
                else:
                    lines.append(line)

            # Pass 1: Parse all raw VEVENT dictionaries and collect RECURRENCE-ID / EXDATE override dates
            raw_vevents = []
            in_vevent = False
            curr_event: Dict[str, str] = {}

            for line in lines:
                line_str = line.strip()
                if line_str == "BEGIN:VEVENT":
                    in_vevent = True
                    curr_event = {}
                    continue
                elif line_str == "END:VEVENT":
                    in_vevent = False
                    if curr_event:
                        raw_vevents.append(curr_event)
                    continue

                if in_vevent and ":" in line_str:
                    parts = line_str.split(":", 1)
                    key_param = parts[0]
                    val = parts[1]
                    key = key_param.split(";")[0]
                    curr_event[key] = val
                    if key == "RECURRENCE-ID":
                        curr_event["_recurrence_id_raw"] = key_param + ":" + val
                    elif key == "EXDATE":
                        curr_event.setdefault("_exdate_raws", []).append(key_param + ":" + val)

            # Map UIDs to their set of overridden/excluded occurrence datetimes (UTC)
            overridden_occurrences: Dict[str, set] = {}
            explicit_event_dates: set = set()

            for evt in raw_vevents:
                uid = evt.get("UID", "")
                base_uid = _get_base_uid(uid)
                rec_id_raw = evt.get("_recurrence_id_raw", evt.get("RECURRENCE-ID", ""))
                start_dt = parse_ical_datetime(evt.get("DTSTART", ""))

                if start_dt and (rec_id_raw or not evt.get("RRULE")):
                    start_east = start_dt.astimezone(EASTERN_TZ) if start_dt.tzinfo else start_dt.replace(tzinfo=EASTERN_TZ)
                    explicit_event_dates.add(start_east.date())

                if rec_id_raw and uid:
                    rec_dt = parse_ical_datetime(rec_id_raw)
                    if rec_dt:
                        overridden_occurrences.setdefault(uid, set()).add(rec_dt)
                        if base_uid and base_uid != uid:
                            overridden_occurrences.setdefault(base_uid, set()).add(rec_dt)

                exdate_raws = evt.get("_exdate_raws", [])
                for ex_raw in exdate_raws:
                    if ":" in ex_raw:
                        param_part, val_part = ex_raw.split(":", 1)
                        for part in val_part.split(","):
                            ex_dt = parse_ical_datetime(f"{param_part}:{part.strip()}")
                            if ex_dt and uid:
                                overridden_occurrences.setdefault(uid, set()).add(ex_dt)
                                if base_uid and base_uid != uid:
                                    overridden_occurrences.setdefault(base_uid, set()).add(ex_dt)

            now_utc = datetime.now(timezone.utc)
            cutoff_utc = now_utc + timedelta(days=max_days_ahead)
            events = []

            # Pass 2: Expand events and apply RECURRENCE-ID / EXDATE suppression
            for evt in raw_vevents:
                if evt.get("STATUS", "").upper() == "CANCELLED":
                    continue

                rrule_str = evt.get("RRULE", "")

                # Skip past expired recurring rules immediately
                if "UNTIL=" in rrule_str:
                    until_parts = [p for p in rrule_str.replace("RRULE:", "").split(";") if p.startswith("UNTIL=")]
                    if until_parts:
                        until_dt = _parse_until_date(until_parts[0].split("=", 1)[1])
                        if until_dt and until_dt < (now_utc - timedelta(hours=6)):
                            continue

                summary = unescape_ical_text(evt.get("SUMMARY", "LUG Event"))
                description = unescape_ical_text(evt.get("DESCRIPTION", ""))
                location = unescape_ical_text(evt.get("LOCATION", Config.LUG_DEFAULT_LOCATION))
                uid = evt.get("UID", "")
                rec_id_raw = evt.get("_recurrence_id_raw", evt.get("RECURRENCE-ID", ""))

                # Enforce safe character limits for Discord compatibility
                if len(summary) > 100:
                    summary = summary[:97] + "..."
                if len(description) > 1000:
                    description = description[:997] + "..."
                if len(location) > 100:
                    location = location[:97] + "..."

                start_dt = parse_ical_datetime(evt.get("DTSTART", ""))
                end_dt = parse_ical_datetime(evt.get("DTEND", ""))

                if not start_dt:
                    continue

                duration = (end_dt - start_dt) if end_dt else timedelta(hours=2)

                # Case A: Explicitly overridden occurrence (RECURRENCE-ID present)
                if rec_id_raw:
                    if start_dt >= (now_utc - timedelta(hours=6)) and start_dt <= cutoff_utc:
                        events.append({
                            "uid": f"{uid}_{int(start_dt.timestamp())}",
                            "summary": summary,
                            "description": description,
                            "location": location,
                            "start_time": start_dt,
                            "end_time": end_dt or (start_dt + duration)
                        })
                # Case B: Recurring parent series (RRULE present)
                elif rrule_str:
                    try:
                        occurrences = expand_rrule_instances(start_dt, rrule_str, now_utc - timedelta(hours=6), cutoff_utc)
                        base_uid = _get_base_uid(uid)
                        uid_overrides = overridden_occurrences.get(uid, set()) | overridden_occurrences.get(base_uid, set())

                        for occ in occurrences:
                            if occ.tzinfo is None:
                                occ = occ.replace(tzinfo=timezone.utc)

                            # Suppress if this specific occurrence date was overridden or excluded
                            is_overridden = False
                            occ_east = occ.astimezone(EASTERN_TZ) if occ.tzinfo else occ.replace(tzinfo=EASTERN_TZ)
                            for ov in uid_overrides:
                                ov_east = ov.astimezone(EASTERN_TZ) if ov.tzinfo else ov.replace(tzinfo=EASTERN_TZ)
                                if occ_east.date() == ov_east.date():
                                    is_overridden = True
                                    break

                            # Suppress parent recurring meeting if a specific event (e.g. Barbecue) occurs on same Eastern date
                            if not is_overridden and "monthly meeting" in summary.lower() and occ_east.date() in explicit_event_dates:
                                logger.info(f"Suppressing parent recurring meeting '{summary}' on {occ_east.date()} due to explicit event override on same date.")
                                is_overridden = True

                            if not is_overridden:
                                events.append({
                                    "uid": f"{uid}_{int(occ.timestamp())}",
                                    "summary": summary,
                                    "description": description,
                                    "location": location,
                                    "start_time": occ,
                                    "end_time": occ + duration
                                })
                    except Exception as e:
                        logger.warning(f"Could not parse RRULE '{rrule_str}' for event '{summary}': {e}")
                # Case C: Standalone single event
                else:
                    if start_dt >= (now_utc - timedelta(hours=6)) and start_dt <= cutoff_utc:
                        events.append({
                            "uid": uid,
                            "summary": summary,
                            "description": description,
                            "location": location,
                            "start_time": start_dt,
                            "end_time": end_dt or (start_dt + duration)
                        })

            # Sort all events chronologically
            events.sort(key=lambda x: x["start_time"])

            logger.info(f"Fetched {len(events)} upcoming events from Google Calendar ICS feed.")
            return events

        except Exception as e:
            logger.error(f"Error fetching Google Calendar ICS feed: {e}", exc_info=True)
            return []
