"""Read-only GitHub adapter for the Career Journey pilot.

No mutation methods, network calls at import time, or stored credentials.
"""
from dataclasses import dataclass
import json
import base64
import hashlib
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, build_opener, HTTPHandler, HTTPSHandler, HTTPRedirectHandler

from .policy import Action, allowed

PILOT_REPOSITORY = "Inzicht-Analytics/career-journey"
_REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class GitHubReadError(RuntimeError):
    """Read request failed without leaking credentials."""


class TransientReadExhausted(GitHubReadError):
    """Explicitly transient server failure after the retry budget is exhausted."""


class RepositoryNotAllowed(ValueError):
    """Repository is not explicitly authorized for the pilot."""


@dataclass(frozen=True)
class GitHubItem:
    number: int
    title: str
    state: str
    url: str


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def _transport(request, timeout):
    # Redirects are deliberately disabled to avoid forwarding bearer credentials.
    return build_opener(HTTPHandler(), HTTPSHandler(), _NoRedirect()).open(
        request, timeout=timeout
    )


class GitHubReadAdapter:
    def __init__(self, token: str, repository: str = PILOT_REPOSITORY,
                 transport=None, *, sleep=None, public_read=False):
        if not isinstance(repository, str) or not _REPO_PATTERN.fullmatch(repository):
            raise RepositoryNotAllowed("invalid repository identifier")
        if repository != PILOT_REPOSITORY:
            raise RepositoryNotAllowed("repository is outside the pilot allowlist")
        if not isinstance(token, str) or (not token.strip() and not public_read):
            raise ValueError("a read-only GitHub token is required")
        self._token = None if public_read else token
        self.repository = repository
        self._transport = transport or _transport
        self._sleep = sleep if sleep is not None else time.sleep

    def _request(self, endpoint):
        if not allowed(Action.READ):
            raise GitHubReadError("read policy denied")
        url = "https://api.github.com/repos/" + "/".join(
            quote(part, safe="") for part in self.repository.split("/")
        ) + endpoint
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "DevPilot-read-only",
        }
        if self._token is not None:
            headers["Authorization"] = "Bearer " + self._token
        return Request(url, method="GET", headers=headers)

    def _get(self, endpoint):
        request = self._request(endpoint)
        # Retry only explicitly transient server responses. Never retry
        # authorization, redirects, malformed payloads or policy failures.
        for attempt in range(3):
            try:
                with self._transport(request, timeout=10) as response:
                    raw = response.read(1_000_001)
                    if len(raw) > 1_000_000:
                        raise GitHubReadError("response exceeds size limit")
                    return json.loads(raw.decode("utf-8"))
            except HTTPError as exc:
                retryable = exc.code in (502, 503, 504)
                exc.close()
                if not retryable:
                    raise GitHubReadError("GitHub read failed") from None
                if attempt == 2:
                    raise TransientReadExhausted("GitHub transient retry budget exhausted") from None
                self._sleep(0.25 * (2 ** attempt))
            except (URLError, OSError, ValueError, UnicodeError):
                raise GitHubReadError("GitHub read failed") from None

    @staticmethod
    def _positive_id(value):
        if type(value) is not int or not 1 <= value <= 2**63 - 1:
            raise GitHubReadError("invalid GitHub identity")
        return str(value)

    def read_pilot_run(self, run_id):
        return self._get("/actions/runs/" + self._positive_id(run_id))

    def read_pilot_jobs(self, run_id):
        return self._get("/actions/runs/" + self._positive_id(run_id) + "/attempts/1/jobs?per_page=30")

    def read_pilot_pr(self, number):
        return self._get("/pulls/" + self._positive_id(number))

    def read_pilot_commit(self, sha):
        if type(sha) is not str or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise GitHubReadError("invalid commit")
        return self._get("/git/commits/" + sha)

    def read_pilot_job_log(self, job_id):
        """One authenticated GET and one credential-free signed download.

        GitHub's job log endpoint redirects to a short-lived signed URL.
        Do not change the default no-redirect policy or forward credentials.
        """
        req = self._request("/actions/jobs/" + self._positive_id(job_id) + "/logs")
        try:
            with self._transport(req, timeout=10):
                raise GitHubReadError("expected job log redirect")
        except HTTPError as error:
            location = error.headers.get("Location") if error.headers is not None else None
            code = error.code
            error.close()
            if code != 302 or not location:
                raise GitHubReadError("job log unavailable") from None
        except (URLError, OSError, ValueError):
            raise GitHubReadError("job log unavailable") from None
        try:
            if not location.isascii() or any(c.isspace() or ord(c) < 32 for c in location) or "\\" in location:
                raise ValueError()
            target = urlsplit(location)
            host = target.hostname or ""
            if (target.scheme != "https" or target.username is not None
                    or target.password is not None or target.port not in (None, 443)
                    or target.fragment or not target.query
                    or not (re.fullmatch(r"productionresultssa[0-9]+\.blob\.core\.windows\.net", host)
                            or host == "results-receiver.actions.githubusercontent.com")):
                raise ValueError()
            # No auth header, cookies, or secondary redirects.
            with self._transport(Request(location, method="GET"), timeout=10) as response:
                raw = response.read(1_000_001)
                if len(raw) > 1_000_000:
                    raise ValueError()
                return raw.decode("utf-8")
        except (HTTPError, URLError, OSError, ValueError, UnicodeError):
            raise GitHubReadError("job log download rejected or unavailable") from None

    @staticmethod
    def _items(data, *, exclude_pull_requests=False):
        if not isinstance(data, list):
            raise GitHubReadError("unexpected GitHub response")
        items = []
        for entry in data:
            if not isinstance(entry, dict):
                raise GitHubReadError("unexpected GitHub item")
            if exclude_pull_requests and "pull_request" in entry:
                continue
            try:
                items.append(GitHubItem(
                    number=int(entry["number"]),
                    title=str(entry["title"]),
                    state=str(entry["state"]),
                    url=str(entry["html_url"]),
                ))
            except (KeyError, TypeError, ValueError):
                raise GitHubReadError("unexpected GitHub item") from None
        return tuple(items)

    def list_issues(self):
        """Return up to 30 open issues, excluding PRs from GitHub's issues API."""
        return self._items(self._get("/issues?state=open&per_page=30"),
                           exclude_pull_requests=True)

    def list_pull_requests(self):
        """Return up to 30 open pull requests."""
        return self._items(self._get("/pulls?state=open&per_page=30"))

    def read_source(self, commit, path):
        """Read a regular file at an immutable commit, never a branch or URL."""
        from .code_generation import _path, file_byte_limit
        _path(path)
        if type(commit) is not str or not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise GitHubReadError("invalid commit")
        data = self._get("/git/commits/" + commit)
        if not isinstance(data, dict) or data.get("sha") != commit:
            raise GitHubReadError("commit mismatch")
        try:
            tree = data["tree"]["sha"]
            for index, part in enumerate(path.split("/")):
                if not re.fullmatch(r"[0-9a-f]{40}", tree):
                    raise ValueError()
                listing = self._get("/git/trees/" + tree)
                if listing["sha"] != tree or listing.get("truncated") is not False:
                    raise ValueError()
                matches = [entry for entry in listing["tree"] if entry["path"] == part]
                if len(matches) != 1:
                    raise ValueError()
                entry = matches[0]
                last = index == len(path.split("/")) - 1
                if (entry["type"], entry["mode"]) != (("blob", "100644") if last else ("tree", "040000")):
                    raise ValueError()
                tree = entry["sha"]
            if not re.fullmatch(r"[0-9a-f]{40}", tree):
                raise ValueError()
            blob = self._get("/git/blobs/" + tree)
            if blob["sha"] != tree or blob["encoding"] != "base64":
                raise ValueError()
            raw = base64.b64decode(blob["content"].replace("\n", ""), validate=True)
            if len(raw) > file_byte_limit(path) or blob["size"] != len(raw):
                raise ValueError()
            if hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest() != tree:
                raise ValueError()
            return raw.decode("utf-8")
        except (KeyError, TypeError, ValueError, AttributeError):
            raise GitHubReadError("source verification failed") from None
