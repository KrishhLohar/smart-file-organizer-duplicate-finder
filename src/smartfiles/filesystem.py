"""Descriptor-relative access to a selected local tree."""

import hashlib
import os
import stat
from contextlib import contextmanager
from pathlib import Path

STATE = ".smartfiles"
OUTPUT = "_Organized"
DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
FILE_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
METADATA = ("size", "mtime_ns", "dev", "ino")


class StaleSource(OSError):
    """A file no longer matches its recorded snapshot."""


def metadata(info):
    return tuple(getattr(info, f"st_{name}") for name in METADATA)


def validate_root(path, broad=False):
    try:
        root = Path(path).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Invalid root: {path!r}") from exc
    if not root.is_dir():
        raise ValueError(f"Root must be a directory: {str(root)!r}")
    home = Path.home().resolve()
    if not broad and (
        root == Path(root.anchor) or root == home or root in home.parents
    ):
        raise ValueError("Broad root requires --allow-broad-root")
    return root


@contextmanager
def directory(parts, start=None, create=False):
    """Open each component independently, rejecting symlinks."""
    fd = os.open("/", DIR_FLAGS) if start is None else os.dup(start)
    try:
        for name in parts:
            if create:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    pass
            child = os.open(name, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def fingerprint(parent, name, expected):
    fd = os.open(name, FILE_FLAGS, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or metadata(before) != expected:
            raise StaleSource("File changed before hashing")
        digest = hashlib.sha256()
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
        after = os.fstat(stream.fileno())
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if metadata(after) != expected or metadata(current) != expected:
            raise StaleSource("File changed while hashing")
    return digest.hexdigest()


def scan(root_fd, progress=None):
    files = {}
    errors = []
    visited = set()
    pending = [()]
    while pending:
        parts = pending.pop()
        try:
            with directory(parts, root_fd) as folder:
                info = os.fstat(folder)
                identity = (info.st_dev, info.st_ino)
                if identity in visited:
                    errors.append(issue("/".join(parts), "repeated_directory"))
                    continue
                visited.add(identity)
                with os.scandir(folder) as entries:
                    for entry in sorted(entries, key=lambda item: item.name):
                        path = (*parts, entry.name)
                        relative = "/".join(path)
                        if entry.name.casefold() == STATE or (
                            not parts and entry.name.casefold() == OUTPUT.casefold()
                        ):
                            continue
                        try:
                            info = entry.stat(follow_symlinks=False)
                            if stat.S_ISDIR(info.st_mode):
                                pending.append(path)
                            elif stat.S_ISREG(info.st_mode):
                                files[relative] = metadata(info)
                                if progress:
                                    progress(len(files))
                            else:
                                errors.append(issue(relative, "unsupported_entry"))
                        except OSError as exc:
                            errors.append(issue(relative, "stat_error", exc))
        except OSError as exc:
            if not parts:
                raise
            errors.append(issue("/".join(parts), "directory_error", exc))
    return dict(sorted(files.items())), errors


def issue(path, code, exc=None):
    return {"path": path, "code": code, "detail": str(exc) if exc else ""}


def read_local_file(path, limit):
    fd = os.open(path, FILE_FLAGS)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Input must be a regular file")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input exceeds supported size")
    return data
