#!/usr/bin/env python3
"""
msh-review MCP server: read-only access to Odoo tasks and GitHub pull requests.

Run it yourself, outside Claude Code's sandbox, so the agent never sees the tokens:

    python3 server.py                          # config: ~/.config/msh-review/mcp.json
    python3 server.py --config /path/to/mcp.json
    python3 server.py --check                  # test both tokens and exit

The server reads the two token files once at start, keeps them in memory, and listens on
http://<host>:<port>/mcp (MCP "Streamable HTTP" transport, JSON responses, no sessions).
Claude Code connects to that URL through the plugin's .mcp.json.

The tools are fixed, read-only calls: one Odoo task with its messages, and a GitHub PR, its
commits and its review threads. Nothing here forwards arbitrary Odoo or GitHub requests.
It can also run scripts/fetch_reviews.py --reviewer <login> in a background thread, to build the
persona dataset in the data folder.
Standard library only.
"""
import argparse
import contextlib
import html.parser
import json
import os
import re
import stat
import sys
import threading
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from common import API, DEFAULT_CONFIG, GitHub, TokenError, trim_hunk, truncate  # noqa: E402
from fetch_pr import fetch_github_pr, parse_pr_ref  # noqa: E402
import fetch_reviews  # noqa: E402

SERVER_INFO = {"name": "msh-review", "version": "0.2.0"}
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_CONFIG_PATH = Path("~/.config/msh-review/mcp.json")
MAX_PATCH_CHARS = 20_000       # per file
MAX_TOTAL_PATCH_CHARS = 200_000
MAX_MESSAGES = 100

# task-1234567, Task: 1234567, task id 1234567, .../tasks/1234567, ?id=1234567&model=project.task
TASK_PATTERNS = [
    re.compile(r"\btask(?:[\s_-]*id)?\s*[:#-]?\s*(\d{4,})", re.I),
    re.compile(r"/tasks/(\d+)"),
    re.compile(r"[?&#]id=(\d+)\S*?model=project\.task"),
    re.compile(r"model=project\.task\S*?[?&#]id=(\d+)"),
]


def extract_task_ids(text):
    ids = []
    for pattern in TASK_PATTERNS:
        for m in pattern.finditer(text or ""):
            if int(m.group(1)) not in ids:
                ids.append(int(m.group(1)))
    return ids


class ToolError(Exception):
    """An error the agent should see as a tool result (isError), not a protocol failure."""


# ---------------------------------------------------------------- config / secrets

def read_secret(path, label):
    path = Path(path).expanduser()
    if not path.is_file():
        sys.exit(f"{label}: no file at {path}")
    if os.name == "posix" and path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(f"warning: {path} is readable by other users; run: chmod 600 {path}", file=sys.stderr)
    secret = path.read_text().strip()
    if not secret:
        sys.exit(f"{label}: {path} is empty")
    return secret


def load_config(path):
    path = Path(path).expanduser()
    if not path.is_file():
        sys.exit(f"No config at {path}. Copy {Path(__file__).parent / 'config.example.json'} there.")
    cfg = json.loads(path.read_text())
    odoo, github = cfg.get("odoo"), cfg.get("github")
    if not odoo and not github:
        sys.exit(f"{path}: configure 'odoo', 'github' or both")
    if odoo:
        missing = [k for k in ("url", "db", "login", "api_key_file") if not odoo.get(k)]
        if missing:
            sys.exit(f"{path}: odoo is missing {', '.join(missing)}")
    if github:
        if not github.get("token_file"):
            sys.exit(f"{path}: github is missing token_file")
        github.setdefault("repos", ["odoo/odoo", "odoo/enterprise"])
        github.setdefault("data_dir", os.environ.get("ODOO_REVIEW_DATA") or "~/odoo-review-data")
        github.setdefault("bot_logins", DEFAULT_CONFIG["bot_logins"])
    return cfg


# ---------------------------------------------------------------- HTML -> text

class _TextExtractor(html.parser.HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.href = [], None

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKS:
            self.out.append("\n")
        if tag == "li":
            self.out.append("- ")
        if tag == "a":
            self.href = dict(attrs).get("href")
        if tag == "img":
            self.out.append(f"[image: {dict(attrs).get('alt') or dict(attrs).get('src') or ''}]")

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            if not self.href.startswith(("#", "mailto:")):
                self.out.append(f" ({self.href})")
            self.href = None
        if tag in self.BLOCKS:
            self.out.append("\n")

    def handle_data(self, data):
        self.out.append(data)


def html_to_text(value):
    if not value:
        return ""
    parser = _TextExtractor()
    parser.feed(value)
    text = "".join(parser.out).replace("\xa0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------------------------------------------------------------- Odoo (JSON-RPC)

class Odoo:
    TASK_FIELDS = ["name", "description", "project_id", "stage_id", "parent_id", "child_ids",
                   "user_ids", "tag_ids", "priority", "date_deadline", "create_date", "write_date"]

    def __init__(self, cfg):
        self.url = cfg["url"].rstrip("/") + "/jsonrpc"
        self.web_url = cfg["url"].rstrip("/")
        self.db, self.login = cfg["db"], cfg["login"]
        self.key = read_secret(cfg["api_key_file"], "odoo.api_key_file")
        self.uid = None
        self._task_fields = None

    def _call(self, service, method, *args):
        payload = {"jsonrpc": "2.0", "method": "call", "id": 1,
                   "params": {"service": service, "method": method, "args": list(args)}}
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json",
                                              "User-Agent": "msh-review-mcp"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                reply = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise ToolError(f"Odoo returned HTTP {e.code} for {self.url}") from None
        except urllib.error.URLError as e:
            raise ToolError(f"Cannot reach Odoo at {self.url}: {e.reason}") from None
        if reply.get("error"):
            err = reply["error"]
            message = (err.get("data") or {}).get("message") or err.get("message")
            raise ToolError(f"Odoo error: {message}")
        return reply.get("result")

    def authenticate(self):
        self.uid = self._call("common", "authenticate", self.db, self.login, self.key, {})
        if not self.uid:
            raise ToolError("Odoo rejected the login or API key")
        return self.uid

    def execute(self, model, method, *args, **kwargs):
        if not self.uid:
            self.authenticate()
        return self._call("object", "execute_kw", self.db, self.uid, self.key, model, method, list(args), kwargs)

    def task_fields(self):
        if self._task_fields is None:
            available = self.execute("project.task", "fields_get", attributes=["type"])
            self._task_fields = [f for f in self.TASK_FIELDS if f in available]
        return self._task_fields

    def get_task(self, task_id, include_messages=True):
        rows = self.execute("project.task", "read", [task_id], fields=self.task_fields())
        if not rows:
            raise ToolError(f"Task {task_id} not found, or not readable with this Odoo user")
        task = rows[0]
        name = lambda v: v[1] if isinstance(v, list) and len(v) == 2 else v  # noqa: E731
        result = {
            "id": task_id,
            "url": f"{self.web_url}/odoo/project.task/{task_id}",
            "name": task.get("name"),
            "project": name(task.get("project_id")),
            "stage": name(task.get("stage_id")),
            "parent": name(task.get("parent_id")),
            "priority": task.get("priority"),
            "deadline": task.get("date_deadline") or None,
            "created": task.get("create_date"),
            "updated": task.get("write_date"),
            "description": html_to_text(task.get("description")),
        }
        for many2many, model, key in (("user_ids", "res.users", "assignees"), ("tag_ids", "project.tags", "tags")):
            if task.get(many2many):
                result[key] = [r["display_name"] for r in
                               self.execute(model, "read", task[many2many], fields=["display_name"])]
        if task.get("child_ids"):
            result["subtasks"] = [{"id": r["id"], "name": r["name"], "stage": name(r.get("stage_id"))}
                                  for r in self.execute("project.task", "read", task["child_ids"],
                                                        fields=["name", "stage_id"])]
        if include_messages:
            messages = self.execute(
                "mail.message", "search_read",
                [("model", "=", "project.task"), ("res_id", "=", task_id),
                 ("message_type", "in", ["comment", "email"])],
                fields=["body", "author_id", "date", "subtype_id", "attachment_ids"],
                order="date asc", limit=MAX_MESSAGES)
            attachment_ids = sorted({a for m in messages for a in m.get("attachment_ids") or []})
            names = {}
            if attachment_ids:
                names = {a["id"]: f"{a['name']} ({a.get('mimetype')})" for a in self.execute(
                    "ir.attachment", "read", attachment_ids, fields=["name", "mimetype"])}
            result["messages"] = [
                {"date": m["date"], "author": name(m.get("author_id")), "type": name(m.get("subtype_id")),
                 "body": html_to_text(m.get("body")),
                 "attachments": [names[a] for a in m.get("attachment_ids") or [] if a in names]}
                for m in messages if (m.get("body") or m.get("attachment_ids"))]
        return result


# ---------------------------------------------------------------- GitHub

THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isResolved isOutdated path line originalLine
          resolvedBy { login }
          comments(first: 100) {
            nodes {
              author { login } body createdAt url diffHunk
              originalCommit { oid } commit { oid }
            }
          }
        }
      }
    }
  }
}"""


class GitHubTools:
    def __init__(self, cfg):
        self.gh = GitHub(read_secret(cfg["token_file"], "github.token_file"))
        self.repos = cfg["repos"]
        self.bots = set(cfg["bot_logins"])
        self.data_dir = Path(cfg["data_dir"]).expanduser()
        os.environ["ODOO_REVIEW_DATA"] = str(self.data_dir)  # read by the scripts' data_dir()
        self.jobs, self.jobs_lock = {}, threading.Lock()

    # ------------------------------------------------ persona dataset fetch (background)

    def start_fetch(self, login, full=False):
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", login or ""):
            raise ToolError(f"Not a GitHub login: {login!r}")
        config = self.data_dir / "config.json"
        if not config.is_file():
            raise ToolError(f"No {config}: run scripts/init_data.py and set 'first_reviewer' first")
        repo = json.loads(config.read_text()).get("repo", DEFAULT_CONFIG["repo"])
        if repo not in self.repos:
            raise ToolError(f"{config} has repo {repo}, which is not in github.repos of the server config")
        with self.jobs_lock:
            running = [l for l, j in self.jobs.items() if j["thread"].is_alive()]
            if running:
                raise ToolError(f"A fetch is already running for {running[0]}; "
                                "wait for it with github_fetch_reviews_status")
            log = self.data_dir / "logs" / f"fetch-{login}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            job = {"log": log, "exit_code": None}
            argv = ["--reviewer", login] + (["--full"] if full else [])
            # In-process, with the code loaded at server start: the token is never put in an
            # environment, and edits to the scripts after start do not run with it.
            job["thread"] = threading.Thread(target=self._run_fetch, args=(job, argv), daemon=True)
            self.jobs[login] = job
            job["thread"].start()
        return {"status": "started", "login": login, "data_dir": str(self.data_dir), "log": str(log)}

    def _run_fetch(self, job, argv):
        with open(job["log"], "w", buffering=1) as out, contextlib.redirect_stdout(out):
            try:
                fetch_reviews.main(argv, gh=GitHub(self.gh.token))
                job["exit_code"] = 0
            except SystemExit as e:
                job["exit_code"] = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
                if e.code not in (None, 0):
                    print(e.code)
            except Exception:  # noqa: BLE001 - report every failure in the log
                traceback.print_exc(file=out)
                job["exit_code"] = 1

    def fetch_status(self, login, wait_seconds=0):
        job = self.jobs.get(login)
        if not job:
            raise ToolError(f"No fetch was started for {login} since the server started")
        job["thread"].join(timeout=max(0, min(int(wait_seconds or 0), 55)))
        code = None if job["thread"].is_alive() else job["exit_code"]
        tail = job["log"].read_text(errors="replace").splitlines()[-25:] if job["log"].exists() else []
        return {"login": login, "status": "running" if code is None else ("done" if code == 0 else "failed"),
                "exit_code": code, "data_dir": str(self.data_dir), "log": str(job["log"]), "log_tail": tail}

    def resolve(self, pr, repo=None):
        parsed = parse_pr_ref(pr, repo or self.repos[0])
        if not parsed:
            raise ToolError(f"Not a PR number or URL: {pr}")
        repo, number = parsed
        if repo not in self.repos:
            raise ToolError(f"Repository {repo} is not in github.repos of the server config: {self.repos}")
        return repo, number

    def get_pr(self, pr, repo=None, include_patches=True):
        repo, number = self.resolve(pr, repo)
        meta, files = fetch_github_pr(self.gh, repo, number, body_chars=20_000)
        commits = [{"sha": c["sha"], "author": (c.get("author") or {}).get("login") or c["commit"]["author"]["name"],
                    "message": c["commit"]["message"]}
                   for c in self.gh.paginate(f"/repos/{repo}/pulls/{number}/commits", max_pages=3)]
        budget = MAX_TOTAL_PATCH_CHARS
        for f in files:
            patch = f.pop("patch")
            if not include_patches or patch is None:
                continue
            if len(patch) > MAX_PATCH_CHARS or len(patch) > budget:
                f["patch_truncated"] = True
                patch = patch[:min(MAX_PATCH_CHARS, budget)]
            budget -= len(patch)
            f["patch"] = patch
        meta.update(
            commits=commits,
            files=files,
            task_ids=extract_task_ids("\n".join([meta["title"], meta["body"] or ""]
                                                + [c["message"] for c in commits])),
        )
        return meta

    def get_review_threads(self, pr, repo=None):
        repo, number = self.resolve(pr, repo)
        owner, name = repo.split("/")
        pr_data, _ = self.gh.request(f"{API}/repos/{repo}/pulls/{number}")
        threads, after = [], None
        while True:
            data, _ = self.gh.request(f"{API}/graphql", body={
                "query": THREADS_QUERY,
                "variables": {"owner": owner, "name": name, "number": number, "after": after}})
            if data.get("errors"):
                raise ToolError("GitHub GraphQL: " + "; ".join(e.get("message", "") for e in data["errors"]))
            page = data["data"]["repository"]["pullRequest"]["reviewThreads"]
            for t in page["nodes"]:
                comments = t["comments"]["nodes"]
                first = comments[0] if comments else {}
                threads.append({
                    "path": t["path"], "line": t["line"], "original_line": t["originalLine"],
                    "is_resolved": t["isResolved"], "is_outdated": t["isOutdated"],
                    "resolved_by": (t.get("resolvedBy") or {}).get("login"),
                    "commented_on_commit": (first.get("originalCommit") or {}).get("oid"),
                    "diff_hunk": trim_hunk(first.get("diffHunk"), 15),
                    "comments": [{"author": (c.get("author") or {}).get("login"), "body": c["body"],
                                  "created_at": c["createdAt"], "url": c["url"]} for c in comments],
                })
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = page["pageInfo"]["endCursor"]
        reviews = [{"author": (r.get("user") or {}).get("login"), "state": r["state"],
                    "body": r.get("body") or "", "submitted_at": r.get("submitted_at"),
                    "commit": r.get("commit_id")}
                   for r in self.gh.paginate(f"/repos/{repo}/pulls/{number}/reviews")
                   if r.get("body") or r["state"] in ("APPROVED", "CHANGES_REQUESTED")]
        conversation = [{"author": c["user"]["login"], "body": c["body"], "created_at": c["created_at"],
                         "url": c["html_url"]}
                        for c in self.gh.paginate(f"/repos/{repo}/issues/{number}/comments")
                        if c["user"]["login"] not in self.bots and c["user"].get("type") != "Bot"]
        return {"repo": repo, "number": number, "url": pr_data["html_url"],
                "pr_author": pr_data["user"]["login"], "head_sha": pr_data["head"]["sha"],
                "reviews": reviews, "threads": threads, "conversation": conversation}

    def find_pr(self, branch, repo=None):
        repo = repo or self.repos[0]
        if repo not in self.repos:
            raise ToolError(f"Repository {repo} is not in github.repos of the server config: {self.repos}")
        branch = branch.split(":")[-1]
        if not re.fullmatch(r"[\w./-]+", branch):
            raise ToolError(f"Not a branch name: {branch}")
        data = self.gh.search(f"repo:{repo} is:pr head:{branch}", 1)
        return [{"number": i["number"], "title": i["title"], "url": i["html_url"], "state": i["state"],
                 "author": i["user"]["login"]} for i in data.get("items", [])]


# ---------------------------------------------------------------- MCP tools

def build_tools(odoo, github):
    tools = {}

    def tool(name, description, properties, required, handler):
        tools[name] = {"spec": {"name": name, "description": description,
                                "inputSchema": {"type": "object", "properties": properties,
                                                "required": required, "additionalProperties": False}},
                       "handler": handler}

    repo_prop = {"type": "string", "description": "owner/name; defaults to the first configured repo (odoo/odoo)"}
    pr_prop = {"type": "string", "description": "PR number, #number or full PR URL"}

    if odoo:
        def get_task(args):
            ids = extract_task_ids(str(args["task"])) or (
                [int(args["task"])] if str(args["task"]).strip().isdigit() else [])
            if not ids:
                raise ToolError(f"No task id in {args['task']!r}")
            return odoo.get_task(ids[0], args.get("include_messages", True))

        tool("odoo_get_task",
             "Read one Odoo project task (the PR's specification): name, project, stage, description, "
             "subtasks, assignees, tags, and its chatter messages and log notes as plain text.",
             {"task": {"type": "string",
                       "description": "Task id, 'task-1234567', or an Odoo task URL"},
              "include_messages": {"type": "boolean", "default": True}},
             ["task"], get_task)

    if github:
        tool("github_get_pr",
             "Read a GitHub PR: title, description, base/head, every commit with its full message, "
             "changed files with patches (capped), and task ids found in the description and commits.",
             {"pr": pr_prop, "repo": repo_prop,
              "include_patches": {"type": "boolean", "default": True,
                                  "description": "false when the branch is checked out locally"}},
             ["pr"], lambda a: github.get_pr(a["pr"], a.get("repo"), a.get("include_patches", True)))
        tool("github_get_pr_reviews",
             "Read the existing review of a GitHub PR: review summaries, inline review threads "
             "(resolved/outdated state, file, line, diff hunk, every reply) and conversation comments "
             "without bots. Use for re-reviews.",
             {"pr": pr_prop, "repo": repo_prop},
             ["pr"], lambda a: github.get_review_threads(a["pr"], a.get("repo")))
        tool("github_fetch_reviews",
             "Start fetching, in the background, the review comments a GitHub user left on website "
             "PRs of the configured repo into the persona dataset (data_dir/dataset). Incremental "
             "after the first run. The first run can take hours. Poll github_fetch_reviews_status.",
             {"login": {"type": "string", "description": "GitHub login of the reviewer, e.g. sobo-odoo"},
              "full": {"type": "boolean", "default": False, "description": "refetch from 'since'"}},
             ["login"], lambda a: github.start_fetch(a["login"], a.get("full", False)))
        tool("github_fetch_reviews_status",
             "Status of the background review fetch for a login: running, done or failed, with the "
             "last log lines and the data folder. Waits up to wait_seconds (max 55) for it to finish.",
             {"login": {"type": "string"},
              "wait_seconds": {"type": "integer", "default": 0, "minimum": 0, "maximum": 55}},
             ["login"], lambda a: github.fetch_status(a["login"], a.get("wait_seconds", 0)))
        tool("github_find_pr",
             "Find the PRs whose head branch has this name, to get the PR number of a local branch.",
             {"branch": {"type": "string", "description": "head branch name, e.g. master-website-foo-msh"},
              "repo": repo_prop},
             ["branch"], lambda a: github.find_pr(a["branch"], a.get("repo")))
    return tools


def handle_rpc(message, tools):
    """One JSON-RPC message -> response dict, or None for notifications and responses."""
    method, msg_id = message.get("method"), message.get("id")
    if method is None or msg_id is None:
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def err(code, text):
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": text}}

    params = message.get("params") or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return ok({"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": SERVER_INFO,
                   "instructions": "Read-only Odoo task and GitHub PR data for msh-review. "
                                   "Tokens stay in this server; never ask the user for them."})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [t["spec"] for t in tools.values()]})
    if method == "tools/call":
        entry = tools.get(params.get("name"))
        if not entry:
            return err(-32602, f"Unknown tool: {params.get('name')}")
        try:
            result = entry["handler"](params.get("arguments") or {})
            return ok({"content": [{"type": "text", "text": json.dumps(result, indent=1, ensure_ascii=False)}],
                       "isError": False})
        except (ToolError, TokenError) as e:
            text = str(e.code if isinstance(e, TokenError) else e)
        except urllib.error.HTTPError as e:
            text = f"HTTP {e.code} from {e.url.split('?')[0]}"
        except (KeyError, TypeError, ValueError) as e:
            traceback.print_exc()
            text = f"Bad arguments or unexpected response: {e!r}"
        return ok({"content": [{"type": "text", "text": text}], "isError": True})
    return err(-32601, f"Method not found: {method}")


# ---------------------------------------------------------------- HTTP transport

def make_handler(tools, path):
    class Handler(BaseHTTPRequestHandler):
        server_version = "msh-review-mcp"

        def _send(self, code, body=None):
            data = json.dumps(body).encode() if body is not None else b""
            self.send_response(code)
            if body is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _origin_ok(self):
            # DNS-rebinding guard: browsers send Origin; only local pages may call us.
            origin = self.headers.get("Origin")
            return not origin or re.match(r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$", origin)

        def do_POST(self):
            if self.path.split("?")[0] != path:
                return self._send(404, {"error": "not found"})
            if not self._origin_ok():
                return self._send(403, {"error": "origin not allowed"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                message = json.loads(self.rfile.read(length) or b"null")
            except ValueError:
                return self._send(400, {"jsonrpc": "2.0", "id": None,
                                        "error": {"code": -32700, "message": "Parse error"}})
            batch = message if isinstance(message, list) else [message]
            if not all(isinstance(m, dict) for m in batch):
                return self._send(400, {"jsonrpc": "2.0", "id": None,
                                        "error": {"code": -32600, "message": "Invalid request"}})
            replies = [r for r in (handle_rpc(m, tools) for m in batch) if r is not None]
            if not replies:
                return self._send(202)
            self._send(200, replies if isinstance(message, list) else replies[0])

        def do_GET(self):
            # No server-initiated messages: no SSE stream.
            self._send(405, {"error": "method not allowed"})

        do_DELETE = do_GET

        def log_message(self, fmt, *args):
            sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=os.environ.get("MSH_REVIEW_MCP_CONFIG") or str(DEFAULT_CONFIG_PATH))
    ap.add_argument("--check", action="store_true", help="test the Odoo and GitHub credentials, then exit")
    args = ap.parse_args()

    cfg = load_config(args.config)
    odoo = Odoo(cfg["odoo"]) if cfg.get("odoo") else None
    github = GitHubTools(cfg["github"]) if cfg.get("github") else None

    if args.check:
        failed = False
        if odoo:
            try:
                print(f"Odoo: logged in to {odoo.web_url} (db {odoo.db}) as uid {odoo.authenticate()}")
            except ToolError as e:
                failed = True
                print(f"Odoo: {e}")
        if github:
            try:
                data, _ = github.gh.request(f"{API}/rate_limit")
                core = data["resources"]["core"]
                print(f"GitHub: token works, {core['remaining']}/{core['limit']} calls left this hour")
            except TokenError as e:
                failed = True
                print(f"GitHub: {e.code}")
        sys.exit(1 if failed else 0)

    host, port = cfg.get("host", "127.0.0.1"), int(cfg.get("port", 8765))
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"warning: listening on {host}; anyone who reaches it can read your tasks and PRs",
              file=sys.stderr)
    tools = build_tools(odoo, github)
    server = ThreadingHTTPServer((host, port), make_handler(tools, "/mcp"))
    print(f"msh-review MCP server on http://{host}:{port}/mcp  tools: {', '.join(tools)}", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
