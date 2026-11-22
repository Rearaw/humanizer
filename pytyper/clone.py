"""Clone a GitHub repository into a workspace (git, with a ZIP fallback)."""

import glob
import os
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlparse

from . import workspace

CREATE_NO_WINDOW = 0x08000000
MAX_ARCHIVE_BYTES = 200 * 1024 * 1024
CLONE_TIMEOUT = 300

_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")

_GIT_CANDIDATES = (
    r"%ProgramFiles%\Git\cmd\git.exe",
    r"%ProgramFiles(x86)%\Git\cmd\git.exe",
    r"%LOCALAPPDATA%\Programs\Git\cmd\git.exe",
    r"%LOCALAPPDATA%\GitHubDesktop\app-*\resources\app\git\cmd\git.exe",
)


def find_git():
    found = shutil.which("git")
    if found:
        return found
    for candidate in _GIT_CANDIDATES:
        expanded = os.path.expandvars(candidate)
        matches = sorted(glob.glob(expanded)) if "*" in expanded else [expanded]
        for match in matches:
            if os.path.isfile(match):
                return match
    return None


def parse_repo(value: str):
    """Turn a GitHub URL or owner/repo shorthand into (owner, repo, https_url)."""
    value = (value or "").strip()
    if not value:
        raise ValueError("Enter a GitHub repository URL or owner/repo.")
    if value.startswith("-"):
        raise ValueError("Invalid repository URL.")

    if value.lower().startswith("git@"):
        match = re.match(r"^git@github\.com:([^/]+)/([^/]+?)(?:\.git)?$", value, re.IGNORECASE)
        if not match:
            raise ValueError("Only github.com repositories are supported.")
        owner, repo = match.group(1), match.group(2)
    elif "://" in value:
        parsed = urlparse(value)
        if parsed.scheme not in ("https", "http"):
            raise ValueError("Use an https://github.com/... URL.")
        if parsed.netloc.lower() not in ("github.com", "www.github.com"):
            raise ValueError("Only github.com repositories are supported.")
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 2:
            raise ValueError("The URL must point to a repository, e.g. https://github.com/owner/repo.")
        owner, repo = parts[0], parts[1]
    else:
        cleaned = value.strip("/")
        if cleaned.lower().startswith("github.com/"):
            cleaned = cleaned[len("github.com/"):]
        parts = [part for part in cleaned.split("/") if part]
        if len(parts) < 2:
            raise ValueError("Use owner/repo or a full GitHub URL.")
        owner, repo = parts[0], parts[1]

    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not _NAME_RE.match(owner) or not _NAME_RE.match(repo):
        raise ValueError("Invalid GitHub owner or repository name.")
    return owner, repo, f"https://github.com/{owner}/{repo}.git"


def _validate_branch(branch: str) -> str:
    branch = (branch or "").strip()
    if not branch:
        return ""
    if branch.startswith("-") or not _BRANCH_RE.match(branch):
        raise ValueError("Invalid branch name.")
    return branch


def _force_rmtree(path: Path):
    """Remove a tree even when Git left read-only pack files behind."""
    if not path.exists():
        return
    for root, dirs, files in os.walk(path):
        for name in files:
            try:
                os.chmod(os.path.join(root, name), stat.S_IWRITE)
            except OSError:
                pass
        for name in dirs:
            try:
                os.chmod(os.path.join(root, name), stat.S_IWRITE)
            except OSError:
                pass
    shutil.rmtree(path, ignore_errors=True)


def _target_dir(repo: str) -> Path:
    workspace.UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = workspace.UPLOAD_ROOT / f"{stamp}-{repo}"
    target = base
    counter = 1
    while target.exists():
        counter += 1
        target = workspace.UPLOAD_ROOT / f"{stamp}-{repo}-{counter}"
    return target


def _git_clone(git: str, url: str, branch: str, dest: Path):
    args = [git, "-c", "credential.helper=", "clone", "--depth", "1"]
    if branch:
        args += ["--branch", branch]
    args += ["--", url, str(dest)]
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(args, capture_output=True, text=True, timeout=CLONE_TIMEOUT,
                            creationflags=CREATE_NO_WINDOW, env=env)
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "git clone failed").strip()
        lines = [line.strip() for line in message.splitlines() if line.strip()]
        raise RuntimeError(lines[-1] if lines else "git clone failed")


def _download_archive(owner: str, repo: str, branch: str, dest: Path):
    ref = f"refs/heads/{quote(branch, safe='')}" if branch else "HEAD"
    url = f"https://codeload.github.com/{owner}/{repo}/zip/{ref}"
    request = urllib.request.Request(url, headers={"User-Agent": "pytyper"})
    descriptor, name = tempfile.mkstemp(prefix="pytyper-", suffix=".zip")
    os.close(descriptor)
    archive = Path(name)
    try:
        with urllib.request.urlopen(request, timeout=120) as response, open(archive, "wb") as handle:
            total = 0
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ARCHIVE_BYTES:
                    raise RuntimeError("Repository archive is larger than 200 MB.")
                handle.write(chunk)
        _extract_archive(archive, dest)
    finally:
        archive.unlink(missing_ok=True)


def _extract_archive(archive: Path, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        roots = {member.filename.replace("\\", "/").split("/")[0]
                 for member in members if member.filename.strip("/")}
        strip = next(iter(roots)) if len(roots) == 1 else ""
        for member in members:
            if member.is_dir():
                continue
            name = member.filename.replace("\\", "/")
            if strip:
                if not name.startswith(strip + "/"):
                    continue
                name = name[len(strip) + 1:]
            parts = [part for part in name.split("/") if part and part != ".."]
            if not parts:
                continue
            target = dest.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as source, open(target, "wb") as output:
                shutil.copyfileobj(source, output)


def clone(url: str, branch: str = ""):
    """Clone a public GitHub repository and return (Workspace, method)."""
    owner, repo, https_url = parse_repo(url)
    branch = _validate_branch(branch)
    dest = _target_dir(repo)

    git = find_git()
    if git:
        try:
            _git_clone(git, https_url, branch, dest)
            _force_rmtree(dest / ".git")
            return workspace.Workspace(dest, repo), "git"
        except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
            _force_rmtree(dest)
            git_error = str(exc)
    else:
        git_error = "git is not installed"

    try:
        _download_archive(owner, repo, branch, dest)
    except (urllib.error.URLError, urllib.error.HTTPError, RuntimeError, OSError,
            ValueError, zipfile.BadZipFile) as exc:
        _force_rmtree(dest)
        raise RuntimeError(f"Could not clone {owner}/{repo}: {exc} (git: {git_error})") from exc

    return workspace.Workspace(dest, repo), "zip"
