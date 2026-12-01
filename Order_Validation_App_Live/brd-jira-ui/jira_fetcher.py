import base64
import json
import ssl
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import config

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

_b64 = base64.b64encode(f'{config.JIRA_EMAIL}:{config.JIRA_API_TOKEN}'.encode()).decode()
_HEADERS = {'Authorization': f'Basic {_b64}', 'Accept': 'application/json'}
_FIELDS = 'summary,description,parent,issuetype,customfield_10701,customfield_10702,customfield_10703'
_TIMEOUT = 30  # seconds; without it a stalled Jira call would hang the whole run


class JiraError(Exception):
    """A Jira call failed (as opposed to the ticket simply not existing)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _http_message(code: int) -> str:
    if code == 401:
        return 'HTTP 401: Jira rejected the credentials (check JIRA_EMAIL / JIRA_API_TOKEN)'
    if code == 403:
        return 'HTTP 403: no permission to view this in Jira'
    if code == 429:
        return 'HTTP 429: Jira rate limit reached, try again shortly'
    return f'HTTP {code}: Jira returned an error'


def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers=_HEADERS)
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=_TIMEOUT) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise JiraError(_http_message(e.code), e.code)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise JiraError(f'Could not reach Jira ({e})')


def _get(key: str) -> dict | None:
    """The raw issue, None if it does not exist (404). Raises JiraError for any other failure."""
    try:
        return _get_json(f'{config.JIRA_URL}/rest/api/3/issue/{key}?fields={_FIELDS}')
    except JiraError as e:
        if e.status == 404:
            return None
        raise


def get_project_keys() -> set:
    """Keys of every Jira project the configured account can browse. Raises JiraError."""
    keys: set = set()
    start = 0
    while True:
        data = _get_json(f'{config.JIRA_URL}/rest/api/3/project/search?startAt={start}&maxResults=100')
        values = data.get('values', [])
        keys.update(p['key'] for p in values if p.get('key'))
        if data.get('isLast', True) or not values:
            return keys
        start += len(values)


def _adf_to_text(node) -> str:
    if not node:
        return ''
    texts = []

    def walk(n):
        if isinstance(n, dict):
            if n.get('type') == 'text':
                texts.append(n.get('text', ''))
            elif n.get('type') in ('hardBreak', 'rule'):
                texts.append(' ')
            for c in n.get('content', []):
                walk(c)
        elif isinstance(n, list):
            for item in n:
                walk(item)

    walk(node)
    return ' '.join(t for t in texts if t.strip()).strip()


def _parse_issue(raw: dict | None, key: str) -> dict | None:
    if not raw:
        return None
    f = raw.get('fields', {})
    return {
        'key': key,
        'summary': f.get('summary', ''),
        'description': _adf_to_text(f.get('description')),
        'acceptance_criteria': _adf_to_text(f.get('customfield_10701')),
        'parent_key': (f.get('parent') or {}).get('key'),
        'issue_type': (f.get('issuetype') or {}).get('name', ''),
        'url': f'{config.JIRA_URL}/browse/{key}',
    }


def fetch_tickets(jira_ids: list[str]) -> tuple[dict, dict, dict]:
    """
    Fetch all tickets and their parents.
    Returns (ticket_cache, parent_cache, errors). The caches are keyed by Jira key; a ticket
    that does not exist is None. errors maps a key to a message for tickets that could not be
    read at all (bad credentials, no permission, network), so those are not shown as "not found".
    """
    ticket_cache: dict = {}
    errors: dict = {}
    parent_ids: set = set()

    def fetch_one(key):
        try:
            return key, _parse_issue(_get(key), key), None
        except JiraError as e:
            return key, None, str(e)

    with ThreadPoolExecutor(max_workers=8) as ex:
        for key, data, err in ex.map(fetch_one, jira_ids):
            ticket_cache[key] = data
            if err:
                errors[key] = err
            if data and data.get('parent_key'):
                parent_ids.add(data['parent_key'])

    # Fetch parents not already in cache
    parent_cache: dict = {}
    new_parent_ids = parent_ids - set(ticket_cache.keys())
    if new_parent_ids:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for key, data, err in ex.map(fetch_one, sorted(new_parent_ids)):
                parent_cache[key] = data
                if err:
                    errors[key] = err

    return ticket_cache, parent_cache, errors
