"""Shared plain-text HTTP GET for the keyless feed scripts."""
from urllib.request import Request, urlopen

from config import MAX_RESPONSE_BYTES, TIMEOUT_DEFAULT, UA_BROWSER, UA_KAIROS


def http_get(url, timeout=TIMEOUT_DEFAULT, browser=False, limit=MAX_RESPONSE_BYTES):
    """GET url and decode it as UTF-8 (BOM stripped). browser=True sends a browser user agent."""
    headers = {'User-Agent': UA_BROWSER if browser else UA_KAIROS}
    with urlopen(Request(url, headers=headers), timeout=timeout) as r:
        return r.read(limit).decode('utf-8-sig', 'ignore')
