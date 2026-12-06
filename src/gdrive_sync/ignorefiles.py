"""Translate per-folder `.gdsignore` files into one rclone filter file.

A `.gdsignore` uses gitignore-like syntax and applies to its own folder and everything
below it. rclone has only global filter files, with patterns relative to the folder being
synced, where the first matching rule wins. gitignore lets the last matching line win and
lets deeper files override their parents. So the rules are emitted deepest file first,
and the lines of each file in reverse order.
"""

import itertools
import os
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Literal

IGNORE_FILE = ".gdsignore"
HIDDEN_RULES = ("- .*", "- .*/**")
_RCLONE_SPECIAL = "\\*?[{}"

type Action = Literal["+", "-"]


class IgnoreFileError(ValueError):
    """An ignore file cannot be read."""


@dataclass(frozen=True)
class IgnoreFile:
    directory: PurePosixPath
    """Folder of the file, relative to the sync root (`~/GDrive`)."""
    text: str


@dataclass(frozen=True)
class Rule:
    action: Action
    pattern: str
    """rclone pattern, relative to the folder being synced."""
    source: str
    """`<folder>/.gdsignore:<line>` the rule comes from."""


@dataclass(frozen=True)
class _Line:
    action: Action
    body: str
    anchored: bool
    dir_only: bool
    regex: bool


def _parse(line: str) -> _Line | None:
    line = line.rstrip()
    if not line or line.startswith("#"):
        return None
    action: Action = "-"
    if line.startswith("!"):
        action, line = "+", line[1:]
    elif line.startswith(("\\#", "\\!")):
        line = line[1:]
    if line.startswith("{{") and line.endswith("}}"):
        return _Line(action, line, anchored=False, dir_only=False, regex=True)
    dir_only = line.endswith("/")
    line = line.rstrip("/")
    for any_depth in ("**/", "/**/"):
        if line.startswith(any_depth):
            body = _escape_braces(line[len(any_depth) :])
            return _Line(action, body, anchored=False, dir_only=dir_only, regex=False)
    return _Line(action, _escape_braces(line.lstrip("/")), "/" in line, dir_only, regex=False)


def _escape_braces(glob: str) -> str:
    """`{` and `}` are literal in gitignore but special in rclone; keep escapes the user wrote."""
    out: list[str] = []
    escaped = False
    for c in glob:
        out.append(f"\\{c}" if c in "{}" and not escaped else c)
        escaped = c == "\\" and not escaped
    return "".join(out)


def _escape_literal(text: str) -> str:
    return "".join(f"\\{c}" if c in _RCLONE_SPECIAL else c for c in text)


def _zero_dir_variants(body: str) -> list[str]:
    """gitignore's `a/**/b` also matches `a/b`; rclone's does not. One variant per combination."""
    pieces = body.split("/**/")
    variants = []
    for joins in itertools.product(["/", "/**/"], repeat=len(pieces) - 1):
        variants.append(pieces[0] + "".join(j + p for j, p in zip(joins, pieces[1:], strict=True)))
    return variants


def _with_contents(patterns: list[str], dir_only: bool) -> list[str]:
    """A gitignore name matches a file or a folder with all its contents."""
    out: list[str] = []
    for pattern in patterns:
        out += [f"{pattern}/**"] if dir_only else [pattern, f"{pattern}/**"]
    return out


def _inside(line: _Line, sub: PurePosixPath) -> list[str]:
    """Patterns for a file in folder `sub` of the synced folder (`.` = the folder itself)."""
    prefix = "/" + "/".join(_escape_literal(p) for p in sub.parts) if sub.parts else ""
    if line.regex:
        return [f"{prefix}/{line.body}", f"{prefix}/**/{line.body}"] if prefix else [line.body]
    bodies = _zero_dir_variants(line.body)
    if line.anchored:
        return _with_contents([f"{prefix}/{b}" for b in bodies], line.dir_only)
    if not prefix:
        return _with_contents(bodies, line.dir_only)
    return _with_contents([f"{prefix}/{b}" for b in bodies] + [f"{prefix}/**/{b}" for b in bodies], line.dir_only)


def _from_parent(line: _Line, down: PurePosixPath) -> list[str]:
    """Patterns for a file in a parent folder; `down` leads from there to the synced folder."""
    if line.regex or not line.anchored:
        return _inside(line, PurePosixPath("."))
    out: list[str] = []
    for rest in _remainders(line.body.split("/"), down.parts):
        any_depth = bool(rest) and rest[0] == "**"
        rest = list(itertools.dropwhile(lambda part: part == "**", rest))
        if not rest:
            # The line matches the synced folder or a parent of it: it covers everything.
            # A re-include of the folder itself does not re-include what other lines exclude in it.
            if line.action == "-":
                out.append("/**")
        elif any_depth:
            unanchored = _Line(line.action, "/".join(rest), anchored=False, dir_only=line.dir_only, regex=False)
            out += _inside(unanchored, PurePosixPath("."))
        else:
            out += _with_contents(["/" + p for p in _zero_dir_variants("/".join(rest))], line.dir_only)
    return list(dict.fromkeys(out))


def _remainders(parts: list[str], down: tuple[str, ...]) -> list[list[str]]:
    """What is left of an anchored pattern once it has matched the folders in `down`.

    An empty remainder means the pattern matches `down` itself or a parent of it.
    """
    out: list[list[str]] = []

    def walk(i: int, j: int) -> None:
        if j == len(down):
            out.append(parts[i:])
        elif i == len(parts):
            out.append([])
        elif parts[i] == "**":
            walk(i + 1, j)
            walk(i, j + 1)
        elif fnmatchcase(down[j], parts[i]):
            walk(i + 1, j + 1)

    walk(0, 0)
    return out


def _source(directory: PurePosixPath, lineno: int) -> str:
    return f"{PurePosixPath(directory, IGNORE_FILE)}:{lineno}"


def rules_for_target(files: list[IgnoreFile], target: PurePosixPath) -> list[Rule]:
    """rclone rules for syncing `target`, from the ignore files in it and in its parents."""
    out: list[Rule] = []
    for file in sorted(files, key=lambda f: (-len(f.directory.parts), str(f.directory))):
        if file.directory.is_relative_to(target):
            translate = _inside
            offset = file.directory.relative_to(target)
        elif target.is_relative_to(file.directory):
            translate = _from_parent
            offset = target.relative_to(file.directory)
        else:
            continue
        numbered = list(enumerate(file.text.splitlines(), start=1))
        for lineno, raw in reversed(numbered):
            line = _parse(raw)
            if line is None:
                continue
            source = _source(file.directory, lineno)
            out += [Rule(line.action, p, source) for p in translate(line, offset)]
    return out


def filter_text(rules: list[Rule]) -> str:
    """Content of the rclone `--filter-from` file. Hidden paths are always excluded."""
    lines = ["# Generated by gds from .gdsignore files. Hidden paths are never synced.", *HIDDEN_RULES]
    for rule in rules:
        lines += [f"# {rule.source}", f"{rule.action} {rule.pattern}"]
    return "\n".join(lines) + "\n"


def find_ignore_files(root: Path, target: PurePosixPath) -> list[IgnoreFile]:
    """All ignore files that apply to `target`: in its parents and anywhere below it.

    Symlinked folders are followed, as rclone does with `-L`; each real folder is read once.
    """
    found: list[IgnoreFile] = []
    parents = [PurePosixPath(*target.parts[:i]) for i in range(len(target.parts))]
    for directory in parents:
        _read_into(found, root, directory)
    # Real folders along each walked path; a folder that is its own ancestor is a symlink loop.
    chains: dict[str, frozenset[str]] = {}
    top = root / target
    for current, dirnames, _ in os.walk(top, followlinks=True):
        real = os.path.realpath(current)
        chain = chains.get(os.path.dirname(current), frozenset())
        if real in chain:
            dirnames.clear()
            continue
        chains[current] = chain | {real}
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        directory = PurePosixPath(target, Path(current).relative_to(top).as_posix())
        _read_into(found, root, directory)
    return found


def _read_into(found: list[IgnoreFile], root: Path, directory: PurePosixPath) -> None:
    path = root / directory / IGNORE_FILE
    if path.is_file():
        try:
            found.append(IgnoreFile(directory, path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError) as error:
            raise IgnoreFileError(f"cannot read {path}: {error}") from error


_GITIGNORE_SPECIAL = "\\*?["


def entry_for(name: str, *, is_dir: bool) -> str:
    """The `.gdsignore` line that excludes exactly `name` in the folder of the file."""
    escaped = "".join(f"\\{c}" if c in _GITIGNORE_SPECIAL else c for c in name)
    return f"/{escaped}/" if is_dir else f"/{escaped}"


def add_line(text: str, line: str) -> str:
    lines = text.splitlines()
    if line not in lines:
        lines.append(line)
    return "\n".join(lines) + "\n"


def remove_line(text: str, line: str) -> tuple[str, bool]:
    lines = text.splitlines()
    kept = [existing for existing in lines if existing != line]
    if len(kept) == len(lines):
        return text, False
    return ("\n".join(kept) + "\n") if kept else "", True
