"""Uploaded workspaces: safe file storage, code file detection and the file tree."""

import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

UPLOAD_ROOT = Path(__file__).resolve().parent.parent / "uploads"

MAX_FILES = 3000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_DEPTH = 12

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".mypy_cache",
    ".pytest_cache", ".venv", "venv", "env", ".pio", ".idea", ".vs",
    ".vscode", "dist", "build", ".next", ".nuxt", ".cache", "target", "vendor",
}

BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svgz", ".psd",
    ".exe", ".dll", ".so", ".dylib", ".a", ".lib", ".obj", ".o", ".class", ".jar",
    ".zip", ".rar", ".7z", ".gz", ".tar", ".bz2", ".xz",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".mp3", ".mp4", ".wav", ".avi", ".mkv", ".mov", ".flac",
    ".pyc", ".pyo", ".pyd", ".wasm", ".bin", ".dat", ".db", ".sqlite",
    ".ttf", ".otf", ".woff", ".woff2", ".eot",
}

RECOMMENDED_EXTS = {
    ".py", ".pyw", ".pyi", ".ipynb",
    ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".ino",
    ".cs", ".java", ".kt", ".kts", ".scala", ".groovy",
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".vue", ".svelte",
    ".go", ".rs", ".rb", ".php", ".swift", ".m", ".mm", ".dart", ".lua",
    ".pl", ".pm", ".r", ".jl", ".hs", ".clj", ".ex", ".exs", ".erl",
    ".zig", ".nim", ".v", ".sv", ".vhd", ".vhdl", ".asm", ".s", ".sql",
    ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
}

LANGUAGE_BY_EXT = {
    ".py": "Python", ".pyw": "Python", ".pyi": "Python", ".ipynb": "Notebook",
    ".c": "C", ".h": "C/C++ header", ".cpp": "C++", ".cc": "C++", ".cxx": "C++",
    ".hpp": "C++ header", ".hh": "C++ header", ".hxx": "C++ header", ".ino": "Arduino",
    ".cs": "C#", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin",
    ".scala": "Scala", ".groovy": "Groovy", ".js": "JavaScript", ".jsx": "JavaScript",
    ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".vue": "Vue", ".svelte": "Svelte", ".go": "Go", ".rs": "Rust", ".rb": "Ruby",
    ".php": "PHP", ".swift": "Swift", ".m": "Objective-C", ".mm": "Objective-C++",
    ".dart": "Dart", ".lua": "Lua", ".pl": "Perl", ".pm": "Perl", ".r": "R",
    ".jl": "Julia", ".hs": "Haskell", ".clj": "Clojure", ".ex": "Elixir",
    ".exs": "Elixir", ".erl": "Erlang", ".zig": "Zig", ".nim": "Nim", ".v": "V",
    ".sv": "SystemVerilog", ".vhd": "VHDL", ".vhdl": "VHDL", ".asm": "Assembly",
    ".s": "Assembly", ".sql": "SQL", ".sh": "Shell", ".bash": "Shell",
    ".zsh": "Shell", ".ps1": "PowerShell", ".bat": "Batch", ".cmd": "Batch",
    ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "SCSS", ".sass": "Sass",
    ".less": "Less", ".json": "JSON", ".yaml": "YAML", ".yml": "YAML",
    ".toml": "TOML", ".ini": "INI", ".cfg": "Config", ".xml": "XML",
    ".md": "Markdown", ".txt": "Text", ".env": "Env", ".gitignore": "Git",
    ".cmake": "CMake", ".mk": "Makefile", ".dockerfile": "Docker",
}

_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}

_VISIBLE_DOTFILES = {".gitignore", ".dockerignore", ".env", ".editorconfig"}


def _visible(name: str) -> bool:
    return not name.startswith(".") or name in _VISIBLE_DOTFILES

_lock = threading.Lock()
_current = None


def _slug(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", (value or "").strip())
    return value.strip("-._")[:60] or "upload"


def clean_relative(name: str):
    """Split an uploaded filename into safe path parts (never escapes the root)."""
    name = (name or "").replace("\\", "/")
    if re.match(r"^[A-Za-z]:", name):
        name = name[2:]
    parts = []
    for part in name.split("/"):
        part = part.strip()
        if not part or part in (".", ".."):
            continue
        part = re.sub(r'[<>:"|?*\x00-\x1f]', "_", part).strip(" .")
        if not part:
            continue
        if part.split(".")[0].lower() in _RESERVED_NAMES:
            part = "_" + part
        parts.append(part[:120])
        if len(parts) >= MAX_DEPTH:
            break
    return parts


def _looks_binary(name: str, data: bytes) -> bool:
    if Path(name).suffix.lower() in BINARY_EXTS:
        return True
    head = data[:2048]
    if b"\x00" in head:
        return True
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        # Accept legacy single-byte encodings, reject data full of control bytes.
        controls = sum(1 for byte in head if byte < 9 or 13 < byte < 32)
        return controls > len(head) // 50
    return False


def _language(path: str) -> str:
    name = Path(path).name.lower()
    if name in ("makefile", "gnumakefile"):
        return "Makefile"
    if name == "dockerfile":
        return "Docker"
    if name in (".gitignore", ".dockerignore", ".editorconfig"):
        return "Config"
    suffix = Path(path).suffix.lower()
    return LANGUAGE_BY_EXT.get(suffix, suffix.lstrip(".").upper() or "File")


class Workspace:
    def __init__(self, root: Path, name: str, skipped=None):
        self.root = Path(root)
        self.name = name
        self.created_at = time.time()
        self.skipped = list(skipped or [])

    def resolve(self, relative: str, must_exist: bool = True) -> Path:
        relative = (relative or "").replace("\\", "/").strip("/")
        root = self.root.resolve()
        target = (root / relative).resolve() if relative else root
        if target != root and root not in target.parents:
            raise ValueError("Path is outside the workspace.")
        if must_exist and not target.exists():
            raise FileNotFoundError(relative)
        return target

    def _node(self, path: Path):
        relative = path.relative_to(self.root).as_posix()
        if path.is_dir():
            children = []
            for child in path.iterdir():
                if child.name in SKIP_DIRS or child.is_symlink() or not _visible(child.name):
                    continue
                children.append(self._node(child))
            children.sort(key=lambda n: (n["type"] != "dir", not n.get("recommended", False),
                                         n["name"].lower()))
            return {"name": path.name, "path": relative, "type": "dir", "children": children}
        suffix = path.suffix.lower()
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        return {
            "name": path.name,
            "path": relative,
            "type": "file",
            "size": size,
            "ext": suffix,
            "language": _language(path.name),
            "recommended": suffix in RECOMMENDED_EXTS,
        }

    def tree(self):
        children = []
        for child in self.root.iterdir():
            if child.name in SKIP_DIRS or child.is_symlink() or not _visible(child.name):
                continue
            children.append(self._node(child))
        children.sort(key=lambda n: (n["type"] != "dir", not n.get("recommended", False),
                                     n["name"].lower()))
        return {"name": self.name, "path": "", "type": "dir", "children": children}

    def stats(self):
        files = code = recommended = 0
        total_bytes = 0
        for path in self.root.rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            parts = path.relative_to(self.root).parts
            if any(part in SKIP_DIRS or not _visible(part) for part in parts):
                continue
            files += 1
            total_bytes += path.stat().st_size
            suffix = path.suffix.lower()
            if suffix in RECOMMENDED_EXTS:
                recommended += 1
                code += 1
            elif suffix in LANGUAGE_BY_EXT:
                code += 1
        return {
            "files": files,
            "code_files": code,
            "recommended_files": recommended,
            "bytes": total_bytes,
        }

    def read(self, relative: str):
        path = self.resolve(relative)
        if not path.is_file():
            raise ValueError("Not a file.")
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise ValueError("File is too large to preview.")
        raw = path.read_bytes()
        if _looks_binary(path.name, raw):
            raise ValueError("Binary files cannot be retyped.")
        text = raw.decode("utf-8", errors="replace")
        suffix = path.suffix.lower()
        return {
            "path": path.relative_to(self.root).as_posix(),
            "name": path.name,
            "language": _language(path.name),
            "size": size,
            "lines": text.count("\n") + 1,
            "recommended": suffix in RECOMMENDED_EXTS,
            "content": text,
        }

    def create(self, relative: str, kind: str = "file"):
        parts = clean_relative(relative)
        if not parts:
            raise ValueError("A name is required.")
        target = self.root.joinpath(*parts)
        if kind == "folder":
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch(exist_ok=False)
        return target.relative_to(self.root).as_posix()

    def summary(self):
        return {
            "name": self.name,
            "root": str(self.root),
            "created_at": self.created_at,
            "tree": self.tree(),
            "stats": self.stats(),
            "skipped": self.skipped,
        }


def create_from_uploads(files, workspace_name: str = "") -> Workspace:
    """Persist Flask uploads into a fresh workspace directory."""
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base_slug = _slug(workspace_name or "upload")
    root = UPLOAD_ROOT / f"{stamp}-{base_slug}"
    counter = 1
    while root.exists():
        counter += 1
        root = UPLOAD_ROOT / f"{stamp}-{base_slug}-{counter}"
    root.mkdir(parents=True)

    skipped = []
    saved = 0
    total_bytes = 0
    top_level = set()

    for storage in files:
        parts = clean_relative(getattr(storage, "filename", "") or "")
        if not parts:
            skipped.append({"name": getattr(storage, "filename", "?"), "reason": "invalid name"})
            continue
        if saved >= MAX_FILES:
            skipped.append({"name": "/".join(parts), "reason": "too many files"})
            continue
        data = storage.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            skipped.append({"name": "/".join(parts), "reason": "larger than 2 MB"})
            continue
        if total_bytes + len(data) > MAX_TOTAL_BYTES:
            skipped.append({"name": "/".join(parts), "reason": "upload is too large"})
            continue
        if _looks_binary(parts[-1], data):
            skipped.append({"name": "/".join(parts), "reason": "binary file"})
            continue

        target = root.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        total_bytes += len(data)
        saved += 1
        top_level.add(parts[0])

    if saved == 0:
        shutil.rmtree(root, ignore_errors=True)
        raise ValueError("No text or source files were uploaded.")

    if workspace_name:
        name = workspace_name.strip()
    elif len(top_level) == 1:
        name = next(iter(top_level))
    else:
        name = base_slug

    # A folder upload lands as one top-level directory: make it the workspace root.
    entries = [entry for entry in root.iterdir()]
    if len(entries) == 1 and entries[0].is_dir():
        root = entries[0]
        name = entries[0].name

    return Workspace(root, name, skipped)


def set_current(workspace: Workspace):
    global _current
    with _lock:
        _current = workspace
    try:
        (UPLOAD_ROOT / ".current").write_text(str(workspace.root), encoding="utf-8")
    except OSError:
        pass


def load_last():
    """Restore the last uploaded workspace after a server restart."""
    global _current
    if _current is not None:
        return _current
    try:
        saved = (UPLOAD_ROOT / ".current").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    path = Path(saved)
    if not path.is_dir():
        return None
    try:
        path.relative_to(UPLOAD_ROOT.resolve())
    except ValueError:
        return None
    with _lock:
        _current = Workspace(path, path.name)
    return _current


def get_current():
    return _current
