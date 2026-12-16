"""Small Linux process samples. Use the same PID and cwd identity as run recovery."""

import os
import time
from pathlib import Path

TICKS = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")
default_samples = {}


def usage(records, state, previous=None):
    if previous is None:
        previous = default_samples
    now = time.monotonic()
    wanted = {os.getpid(): ("Deck API", None)}
    for run in records:
        if run["phase"] in ("running", "starting", "stale", "paused"):
            wanted[run["pid"]] = (
                run["mode"] + " · " + run["strategy"]["symbol"],
                run["id"],
            )
    result = []
    for pid, (name, uid) in wanted.items():
        path = Path(f"/proc/{pid}")
        try:
            if uid and (path / "cwd").resolve(strict=True) != state / uid:
                continue
            # The command name may contain spaces and parentheses. The remaining fields start at 3.
            fields = (path / "stat").read_text().rsplit(")", 1)[1].split()
            cpu = (int(fields[11]) + int(fields[12])) / TICKS
            start = fields[19]
            rss = round(int(fields[21]) * PAGE / 2**20, 1)
        except (OSError, ValueError, IndexError):
            continue
        last = previous.get(pid)
        if not last or start != last[0]:
            percent = None
            previous[pid] = (start, now, cpu, percent)
        elif now - last[1] >= 1:
            percent = round(100 * (cpu - last[2]) / (now - last[1]), 2)
            previous[pid] = (start, now, cpu, percent)
        else:
            percent = last[3]
        result.append(dict(name=name, pid=pid, run=uid, rss=rss, cpu=percent))
    for pid in previous.keys() - wanted.keys():
        del previous[pid]
    return result


def headroom(
    available_mib, root=Path("/sys/fs/cgroup"), membership=Path("/proc/self/cgroup")
):
    """Conservative headroom under host and all visible cgroup v2 hard limits."""
    try:
        group = next(
            line[3:]
            for line in membership.read_text().splitlines()
            if line.startswith("0::")
        )
    except (StopIteration, OSError):
        return available_mib
    relative = Path(group.lstrip("/"))
    if ".." in relative.parts:
        return available_mib
    directory = root / relative
    while True:
        try:
            cap = (directory / "memory.max").read_text().strip()
            if cap != "max":
                used = int((directory / "memory.current").read_text())
                available_mib = min(available_mib, max(0, int(cap) - used) // 2**20)
        except (OSError, ValueError):
            pass
        if directory == root:
            break
        directory = directory.parent
    return available_mib


def storage(path, reserve_mib):
    """Only unprivileged blocks on DECK_HOME's filesystem are available to Deck."""
    try:
        stats = os.statvfs(path)
        free = max(0, stats.f_bavail) * stats.f_frsize
        total = stats.f_blocks * stats.f_frsize
        if not total:
            free = total = None
    except OSError:
        free = total = None
    return dict(
        free=free,
        total=total,
        reserve=reserve_mib,
        warning=free is None or free < max(512, reserve_mib) * 2**20,
        blocked=bool(reserve_mib and (free is None or free < reserve_mib * 2**20)),
    )


def inventory(root, *, max_entries=50000, seconds=3):
    """On-demand file sizes only. No path names, symlink traversal or file reads."""
    import stat

    groups = dict(database=0, profiles=0, catalogs=0, runs=0, other=0)
    deadline = time.monotonic() + seconds
    entries = files = skipped = 0
    truncated = False

    def scan(fd, depth=0, group=None):
        nonlocal entries, files, skipped, truncated
        with os.scandir(fd) as children:
            for child in children:
                if entries >= max_entries or time.monotonic() >= deadline:
                    truncated = True
                    return
                entries += 1
                try:
                    info = child.stat(follow_symlinks=False)
                    key = group
                    if not depth:
                        if child.name in (
                            "deck.db",
                            "deck.db-shm",
                            "deck.db-wal",
                            "deck.db-journal",
                        ):
                            key = "database"
                        elif child.name in ("profiles", "catalogs"):
                            key = child.name
                        elif len(child.name) == 36 and stat.S_ISDIR(info.st_mode):
                            key = "runs"
                        else:
                            key = "other"
                    elif depth == 1 and group == "runs" and child.name == "data":
                        key = "catalogs"
                    if stat.S_ISREG(info.st_mode):
                        groups[key] += info.st_size
                        files += 1
                    elif stat.S_ISDIR(info.st_mode):
                        if depth >= 24:
                            skipped += 1
                            continue
                        sub = os.open(
                            child.name,
                            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=fd,
                        )
                        try:
                            scan(sub, depth + 1, key)
                        finally:
                            os.close(sub)
                        if truncated:
                            return
                    elif stat.S_ISLNK(info.st_mode):
                        skipped += 1
                except OSError:
                    skipped += 1

    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        scan(fd)
    finally:
        os.close(fd)
    return dict(
        groups=groups,
        files=files,
        skipped=skipped,
        truncated=truncated,
        at=int(time.time()),
    )
