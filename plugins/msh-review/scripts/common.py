"""Shared helpers for the odoo-review plugin scripts (standard library only)."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.github.com"

DEFAULT_CONFIG = {
    "repo": "odoo/odoo",
    "reviewers": [],
    "first_reviewer": None,
    "since": "2024-04-01",
    "min_branch": None,
    "module_prefixes": ["website", "html_editor", "html_builder", "web_editor"],
    "check_files": True,
    "bot_logins": ["robodoo", "fw-bot", "C3POBot"],
    "overlap_days": 7,
    "keychain_service": "github-mcp",
    "min_comment_chars": 15,
    "batch_chars": 60000,
}

# category -> rule ID prefix. Rules outside this list use "other" / GEN.
CATEGORIES = {
    "orm-performance": "ORM",
    "data-model": "MODEL",
    "security": "SEC",
    "controllers-routes": "ROUTE",
    "qweb-templates": "QWEB",
    "views-xml": "VIEW",
    "frontend-js": "JS",
    "scss-ui": "CSS",
    "translations": "I18N",
    "stable-policy": "STABLE",
    "tests": "TEST",
    "commit-pr-hygiene": "GIT",
    "other": "GEN",
}


# ---------------------------------------------------------------- paths / config

def data_dir():
    return Path(os.environ.get("ODOO_REVIEW_DATA") or Path.home() / "odoo-review-data").expanduser()


def load_config():
    path = data_dir() / "config.json"
    if not path.exists():
        sys.exit(f"No config at {path}. Run: python {Path(__file__).parent / 'init_data.py'}")
    cfg = dict(DEFAULT_CONFIG, **json.loads(path.read_text()))
    if not cfg["reviewers"]:
        sys.exit(f"{path}: 'reviewers' is empty")
    return cfg


# ---------------------------------------------------------------- file IO

def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    tmp.replace(path)


def read_json(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


# ---------------------------------------------------------------- text helpers

def trim_hunk(hunk, max_lines):
    """GitHub's diff_hunk ends at the commented line, so keep the tail."""
    if not hunk:
        return None
    lines = hunk.splitlines()
    return "\n".join(lines[-max_lines:])


def truncate(text, n):
    text = (text or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


# ---------------------------------------------------------------- branches

def branch_key(name):
    if name == "master":
        return (999, 0)
    m = re.match(r"^(?:saas-)?(\d+)\.(\d+)$", name or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def branch_ok(base, min_branch):
    if not min_branch:
        return True
    k = branch_key(base)
    return k is not None and k >= branch_key(min_branch)


def branch_matches(spec, base):
    """spec: 'all', '>=18.0', '<=17.0', '==saas-18.3' (or missing)."""
    if not spec or spec == "all":
        return True
    m = re.match(r"^(>=|<=|==)\s*(\S+)$", spec.strip())
    k, ref = branch_key(base), branch_key(m.group(2)) if m else None
    if not m or k is None or ref is None:
        return True  # unknown spec or branch: don't filter out
    return {"<=": k <= ref, ">=": k >= ref, "==": k == ref}[m.group(1)]


# ---------------------------------------------------------------- GitHub

def get_token(service):
    if os.environ.get("GITHUB_TOKEN"):
        return os.environ["GITHUB_TOKEN"]
    for cmd in (["secret-tool", "lookup", "service", service],
                ["security", "find-generic-password", "-s", service, "-w"]):
        if shutil.which(cmd[0]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
    return None


def next_link(link):
    for part in (link or "").split(","):
        m = re.match(r'\s*<([^>]+)>;\s*rel="next"', part)
        if m:
            return m.group(1)
    return None


class TokenError(SystemExit):
    """GitHub rejected the token. Scripts exit with the message; the MCP server catches it."""


class GitHub:
    def __init__(self, token):
        self.token = token
        self.calls = 0
        self._last_search = 0.0

    def request(self, url, params=None, accept="application/vnd.github+json", raw=False, body=None):
        """GET url, or POST `body` as JSON when given (GraphQL)."""
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "odoo-review-plugin"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        for attempt in range(6):
            try:
                req = urllib.request.Request(url, data=data, headers=headers)
                with urllib.request.urlopen(req, timeout=60) as r:
                    self.calls += 1
                    body = r.read().decode()
                    return (body if raw else json.loads(body)), r.headers
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="replace")
                if e.code in (403, 429) and "rate limit" in body.lower():
                    if e.headers.get("Retry-After"):
                        wait = int(e.headers["Retry-After"])
                    elif e.headers.get("X-RateLimit-Remaining") == "0":
                        wait = max(int(e.headers.get("X-RateLimit-Reset", 0)) - int(time.time()), 0) + 2
                    else:
                        wait = 60
                    print(f"  rate limited, waiting {wait}s", file=sys.stderr)
                    time.sleep(wait)
                    continue
                if e.code == 401:
                    raise TokenError("GitHub returned 401: the token is missing, expired or revoked. "
                                     "Store a new one (see README, 'Token').")
                if e.code >= 500 and attempt < 5:
                    time.sleep(2 ** attempt)
                    continue
                raise
            except urllib.error.URLError:
                if attempt < 5:
                    time.sleep(2 ** attempt)
                    continue
                raise
        raise RuntimeError(f"giving up on {url}")

    def paginate(self, path, max_pages=None):
        url, params, pages = API + path, {"per_page": 100}, 0
        while url:
            data, headers = self.request(url, params)
            params = None
            yield from data
            pages += 1
            if max_pages and pages >= max_pages:
                return
            url = next_link(headers.get("Link"))

    def search(self, query, page):
        wait = 2.1 - (time.time() - self._last_search)  # search API: 30 req/min
        if wait > 0:
            time.sleep(wait)
        self._last_search = time.time()
        data, _ = self.request(API + "/search/issues",
                               {"q": query, "per_page": 100, "page": page,
                                "sort": "updated", "order": "asc"})
        return data
