"""AI-assisted offline comparison of a GitHub source ZIP with a trusted plan.

Run python3 -B release_check.py ZIP SHA PLAN. PLAN is a UTF-8 JSON file
containing an ordered array of complete path-to-SHA256 objects. Success
prints one zero-based stage number. Failure exits with status 2.

Obtain the full commit ID independently. The ZIP comment is editable and
cannot authenticate a commit or establish the current branch tip. Only the
exported paths and bytes are compared, not history or executable permissions.
Use ordinary stored/deflated source exports. This is not a general-purpose
ZIP validator. Never execute the checker or read the plan from the export.
"""
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
import zipfile


MAX_ENTRIES = 1000
MAX_BYTES = 16 * 1024 * 1024


def _parts(name):
    # Check before normalization so aliases such as a//b cannot disappear.
    if (type(name) is not str or not name.isprintable()
            or "\\" in name or ":" in name):
        raise ValueError("Invalid path")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("Invalid component")
    return parts


def _validate(stages):
    if type(stages) is not list or not stages:
        raise ValueError("Expected an ordered plan")
    previous = {}
    seen = set()
    for stage in stages:
        if (type(stage) is not dict or not 0 < len(stage) <= MAX_ENTRIES
                or not previous.keys() <= stage.keys()):
            raise ValueError("Expected cumulative file manifests")
        for digest in stage.values():
            if type(digest) is not str or not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError("Invalid SHA256")
        signature = frozenset(stage.items())
        if signature in seen:
            raise ValueError("Duplicate stage")
        seen.add(signature)
        previous = stage

    # The final stage contains every path. A file cannot also be a directory.
    paths = sorted(_parts(name) for name in previous)
    for parent, child in zip(paths, paths[1:]):
        if child[:len(parent)] == parent:
            raise ValueError("Conflicting paths")


def _members(source, allowed):
    entries = source.infolist()
    if len(entries) > MAX_ENTRIES or sum(i.file_size for i in entries) > MAX_BYTES:
        raise ValueError("Export exceeds limits")
    root = None
    files = {}
    directories = set()
    for item in entries:
        directory = item.is_dir()
        mode = stat.S_IFMT(item.external_attr >> 16)
        if (item.orig_filename != item.filename or item.flag_bits & 0x41
                or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or mode not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                or item.external_attr & 0x400  # DOS reparse point
                or (not directory and item.external_attr & 0x10)):
            raise ValueError("Unsupported member")
        parts = _parts(item.filename.removesuffix("/"))
        if root is None:
            root = parts[0]
        if parts[0] != root:
            raise ValueError("Multiple roots")
        path = "/".join(parts[1:])
        if path in directories or path in files:
            raise ValueError("Duplicate member")
        if directory:
            if item.file_size or item.CRC:
                raise ValueError("Nonempty directory entry")
            directories.add(path)
        elif path in allowed:
            files[path] = item
        else:
            raise ValueError("Unexpected file")
    for path in directories:
        if path and not any(name.startswith(path + "/") for name in files):
            raise ValueError("Unexpected directory")
    return files


def _digest(source, item):
    result = hashlib.sha256()
    size = 0
    with source.open(item) as stream:
        while block := stream.read(65536):
            size += len(block)
            if size > item.file_size:
                raise ValueError("Excess data")
            result.update(block)
    if size != item.file_size:
        raise ValueError("Truncated file")
    return result.hexdigest()


def check(archive: Path, observed: str, stages: list) -> int:
    """Return the unique exact stage index or raise ValueError without file details."""
    if not isinstance(archive, Path) or type(observed) is not str or not re.fullmatch(
            "[0-9a-f]{40}", observed):
        raise ValueError("Expected a ZIP path and full lowercase commit ID")
    _validate(stages)
    try:
        with zipfile.ZipFile(archive, "r") as source:
            if source.comment != observed.encode("ascii"):
                raise ValueError("Commit mismatch")
            files = _members(source, stages[-1])
            actual = {name: _digest(source, item) for name, item in files.items()}
    except Exception:
        # ZIP parsing, decompression and OS errors can expose untrusted names.
        raise ValueError("Invalid export or mismatched commit") from None
    for index, stage in enumerate(stages):
        if stage == actual:
            return index
    raise ValueError("No matching release stage")


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def main(argv=None):
    try:
        archive, observed, plan = sys.argv[1:] if argv is None else argv
        with Path(plan).open(encoding="utf-8") as stream:
            stages = json.load(stream, object_pairs_hook=_unique_object)
        index = check(Path(archive), observed, stages)
    except (OSError, ValueError, RecursionError):
        print("Release check failed. Verify ZIP, SHA and PLAN.", file=sys.stderr)
        return 2
    print(index)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
