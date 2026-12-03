"""Parsers shared by event_reaction, surprise_index and fx_scorecards (leaf module: no project imports)."""
from datetime import date
import calendar as cal
import re

MONTHS = {m: i for i, m in enumerate(cal.month_name) if m}


def parse_fomc(html):
    """Decision (second) day of each scheduled FOMC meeting, by year section."""
    out = []
    sections = re.split(r'(\d{4}) FOMC Meetings', html)
    for i in range(1, len(sections) - 1, 2):
        year = int(sections[i])
        for month, days in re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<', sections[i + 1], re.S):
            spans_months = '/' in month
            month = month.split('/')[-1].strip()
            month = {'Apr': 'April', 'Oct': 'October', 'Jan': 'January', 'Feb': 'February', 'Mar': 'March', 'May': 'May', 'Jun': 'June', 'Jul': 'July', 'Aug': 'August', 'Sep': 'September', 'Nov': 'November', 'Dec': 'December'}.get(month, month)
            if month not in MONTHS:
                continue
            last = re.findall(r'\d+', days)
            if not last:
                continue
            day = int(last[-1])
            month_no = MONTHS[month]
            if not spans_months and '-' in days and int(last[0]) > day:   # meeting spans a month end, e.g. "30-1"
                month_no = month_no % 12 + 1
            try:
                out.append(date(year, month_no, day).isoformat())
            except ValueError:
                continue
    return sorted(set(out))


def parse_number(text):
    m = re.search(r'-?\d+(\.\d+)?', str(text or '').replace(',', ''))
    if not m:
        return None
    value = float(m.group(0))
    scale = {'K': 1e3, 'M': 1e6, 'B': 1e9}.get(str(text).strip()[-1:].upper(), 1)
    return value * scale
