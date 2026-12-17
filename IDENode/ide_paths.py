"""
Path validation helpers for the IDENode code manager.

The code manager endpoints accept a language (the name of a sub-directory of
the codes folder) and a file name from an unauthenticated HTTP client. Both
values are used to build a filesystem path, so every path must be validated
here before it is opened, written, renamed or removed.

Rules:
  * ``language`` must be a single path segment that names an existing direct
    sub-directory of the codes root (no separators, no dot segments, no
    symlinks).
  * ``filename`` must be a plain file name: no separators, no dot segments,
    no control characters, no characters that are illegal on Windows.
  * The fully resolved path must stay inside the language directory, which
    also blocks symlinks that point outside of it.
"""

import os
import re
from pathlib import Path


VALID_FILE_CODE_EXTENSIONS = (".json",)
MAX_FILENAME_LEN = 200
LANGUAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

# Characters that are illegal in file names on Windows (and are never needed
# in a code file name on POSIX either).
_FILENAME_ILLEGAL_CHARS = frozenset('/\\:*?"<>|')

# Windows reserved device names: opening e.g. "CON.json" writes to the console
# device instead of creating a file.
_WINDOWS_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + ["COM{}".format(i) for i in range(1, 10)]
    + ["LPT{}".format(i) for i in range(1, 10)]
)


class IdePathError(ValueError):
    """Raised when a client supplied language or file name is not acceptable."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def normalize_path(path):
    """Return a case-normalized absolute path with symlinks resolved."""
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def is_inside(path, root):
    """Return True when ``path`` is ``root`` itself or lives below it."""
    normalized_path = normalize_path(path)
    normalized_root = normalize_path(root)
    try:
        return os.path.commonpath([normalized_path, normalized_root]) == normalized_root
    except ValueError:
        # Different drives on Windows, no common path.
        return False


def available_languages(root):
    """Return the names of the real (non symlink) sub-directories of ``root``."""
    try:
        return {
            entry.name
            for entry in Path(root).iterdir()
            if entry.is_dir() and not entry.is_symlink()
        }
    except OSError as error:
        raise IdePathError(
            "Codes directory is not available: {}".format(error), status=500
        )


def validate_language(language, root):
    """Validate ``language`` and return its canonical name."""
    if not isinstance(language, str):
        raise IdePathError("The programming language is incorrect!")

    name = language.strip()
    if not LANGUAGE_NAME_RE.fullmatch(name):
        raise IdePathError("The programming language is incorrect!")

    if name not in available_languages(root):
        raise IdePathError("The programming language is incorrect!")

    # Defence in depth: even an existing directory entry must resolve inside root.
    if not is_inside(Path(root) / name, root):
        raise IdePathError("The programming language is incorrect!")

    return name


def validate_filename(filename):
    """Validate a code file name and return it without surrounding spaces."""
    if not isinstance(filename, str):
        raise IdePathError("Filename code is incorrect!")

    name = filename.strip()
    if (
        not name
        or len(name) > MAX_FILENAME_LEN
        or name in (".", "..")
        or ".." in name
        or any(char in _FILENAME_ILLEGAL_CHARS for char in name)
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
    ):
        raise IdePathError("Filename code is incorrect!")

    if os.name == "nt":
        # Windows drops trailing dots/spaces and treats some names as devices.
        if name.rstrip(" .") != name:
            raise IdePathError("Filename code is incorrect!")
        if name.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
            raise IdePathError("Filename code is incorrect!")

    return name


def validate_code_extension(path):
    """Raise when ``path`` does not use one of the allowed extensions."""
    if path.suffix.lower() not in VALID_FILE_CODE_EXTENSIONS:
        raise IdePathError(
            "Invalid file '{}' extension! (valid extensions {})".format(
                path.suffix, ",".join(VALID_FILE_CODE_EXTENSIONS)
            )
        )


def resolve_code_path(language, filename, root, add_json_suffix=False):
    """Return the validated absolute path of a code file inside ``root``."""
    language = validate_language(language, root)
    filename = validate_filename(filename)

    language_dir = Path(root) / language
    path = language_dir / filename

    if add_json_suffix and not path.suffix:
        path = path.with_suffix(".json")

    validate_code_extension(path)

    real_path = Path(os.path.realpath(path))
    if normalize_path(real_path.parent) != normalize_path(language_dir):
        raise IdePathError("Filename code is incorrect!")

    if path.is_symlink() or real_path.is_symlink():
        raise IdePathError("Filename code is incorrect!")

    return real_path
