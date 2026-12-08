#!/usr/bin/env python3
"""Token usage per model from Claude Code session logs, for the /combos menu.

Reads ~/.claude/projects/**/*.jsonl incrementally (byte offsets kept in a cache),
so only new lines are parsed after the first run.

Usage: usage.py [report] | usage.py rate up|down [note]
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path.home()
PROJECTS = HOME / ".claude/projects"
BASE = HOME / ".claude/combos"
CACHE = BASE / "usage-cache.json"
RATINGS = BASE / "ratings.jsonl"
WINDOW_DAYS = 60         # files untouched longer than this are skipped
KEEP_DAYS = 120          # hour buckets older than this are dropped
CACHE_VERSION = 4   # 4: hour buckets plus per-project totals by working directory
FAMILIES = ("haiku", "sonnet", "opus", "fable")


def family(model):
    for fam in FAMILIES:
        if model.startswith("claude-") and fam in model:
            return fam
    return "other"


def load_cache():
    try:
        data = json.loads(CACHE.read_text(encoding="utf-8"))
        if data.get("version") == CACHE_VERSION:
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": CACHE_VERSION, "files": {}, "days": {}, "agents": {}, "proj": {}}


def save_cache(cache):
    BASE.mkdir(parents=True, exist_ok=True)
    # A temp name of its own per process: several sessions may refresh at the same moment.
    tmp = CACHE.with_name(f"{CACHE.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(cache), encoding="utf-8")
    tmp.replace(CACHE)


def add_project(cache, day, proj, usage):
    tokens = ((usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0)
              + (usage.get("output_tokens") or 0))
    hour = cache["proj"].setdefault(day, {})
    hour[proj] = hour.get(proj, 0) + tokens


def add(cache, day, fam, side, usage):
    bucket = cache["days"].setdefault(day, {}).setdefault(fam, {}).setdefault(
        "sub" if side else "main", [0, 0, 0, 0, 0])
    bucket[0] += usage.get("input_tokens") or 0
    bucket[1] += usage.get("cache_creation_input_tokens") or 0
    bucket[2] += usage.get("cache_read_input_tokens") or 0
    bucket[3] += usage.get("output_tokens") or 0
    bucket[4] += 1


def scan_file(cache, path):
    key = str(path)
    try:
        proj = path.relative_to(PROJECTS).parts[0]
    except (ValueError, IndexError):
        proj = "?"
    state = cache["files"].get(key, {"offset": 0, "last_id": None})
    size = path.stat().st_size
    if size < state["offset"]:           # file was rewritten: start over
        state = {"offset": 0, "last_id": None}
    if size == state["offset"]:
        return
    with path.open("rb") as fh:
        fh.seek(state["offset"])
        chunk = fh.read()
    end = chunk.rfind(b"\n")
    if end < 0:
        return                            # no complete line yet
    last_id = state["last_id"]
    for raw in chunk[: end + 1].splitlines():
        if b'"usage"' not in raw:
            continue
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError:
            continue
        msg = rec.get("message") or {}
        usage = msg.get("usage")
        model = msg.get("model") or ""
        if not usage or not model or model == "<synthetic>":
            continue
        mid = msg.get("id") or rec.get("requestId")
        if mid and mid == last_id:        # one response is split over several lines
            continue
        last_id = mid
        day = (rec.get("timestamp") or "")[:13] or "unknown"   # UTC hour bucket
        add(cache, day, family(model), bool(rec.get("isSidechain")), usage)
        add_project(cache, day, project_of(rec.get("cwd"), proj), usage)
    state["offset"] += end + 1
    state["last_id"] = last_id
    cache["files"][key] = state


def scan_agents(cache, cutoff):
    """Count subagent runs per agent type from the .meta.json files."""
    for meta in PROJECTS.glob("*/*/subagents/*.meta.json"):
        key = str(meta)
        if key in cache["agents"]:
            continue
        try:
            if meta.stat().st_mtime < cutoff:
                continue
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        day = datetime.fromtimestamp(meta.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H")
        cache["agents"][key] = [day, data.get("agentType", "?")]


def refresh():
    cache = load_cache()
    cutoff = time.time() - WINDOW_DAYS * 86400
    for path in PROJECTS.glob("**/*.jsonl"):
        try:
            if path.stat().st_mtime >= cutoff:
                scan_file(cache, path)
        except OSError:
            continue
    scan_agents(cache, cutoff)
    # Drop old buckets to keep the cache small.
    oldest = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%dT%H")
    cache["days"] = {d: v for d, v in cache["days"].items() if d >= oldest}
    cache["proj"] = {d: v for d, v in cache["proj"].items() if d >= oldest}
    cache["agents"] = {k: v for k, v in cache["agents"].items() if v[0] >= oldest[:10]}
    save_cache(cache)
    return cache


def human(n):
    for unit, size in (("G", 1e9), ("M", 1e6), ("k", 1e3)):
        if n >= size:
            return f"{n / size:.1f}{unit}"
    return str(int(n))


def utc_hour(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H")


def week_start():
    """Start of the current plan week (last seven_day reset), from the saved reading."""
    try:
        data = json.loads((BASE / "limits.json").read_text(encoding="utf-8"))
        for w in data.get("windows", []):
            if w.get("kind") == "seven_day" and w.get("resetsAt"):
                reset = datetime.fromisoformat(w["resetsAt"].replace("Z", "+00:00"))
                start = reset - timedelta(days=7)
                while start > datetime.now(timezone.utc):   # reading is from an older week
                    start -= timedelta(days=7)
                while start + timedelta(days=7) <= datetime.now(timezone.utc):
                    start += timedelta(days=7)
                return start
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return None


def summarize(cache, days=None, since_dt=None):
    if since_dt is None:
        since_dt = datetime.now(timezone.utc) - timedelta(days=days)
    since = utc_hour(since_dt)
    per = {}
    main_t = sub_t = fresh = cread = 0
    for day, fams in cache["days"].items():
        if day < since:
            continue
        for fam, sides in fams.items():
            for side, (inp, cw, cr, out, _n) in sides.items():
                total = inp + cw + out      # cache reads are counted apart
                per[fam] = per.get(fam, 0) + total
                if side == "sub":
                    sub_t += total
                else:
                    main_t += total
                fresh += inp + cw
                cread += cr
    agents = {}
    for day, kind in cache["agents"].values():
        if day >= since:
            agents[kind] = agents.get(kind, 0) + 1
    return per, main_t, sub_t, fresh, cread, agents


# Folders that hold projects: their child is the project (~/workspace/<project>).
CONTAINERS = {"workspace", "github", "projects", "src", "code", "repos", "dev", "claudes"}


def project_of(cwd, fallback):
    """The project a record belongs to: its working directory, cut to the project folder."""
    if not cwd:
        return fallback
    try:
        rel = Path(cwd).relative_to(HOME).parts
    except ValueError:
        return cwd
    if not rel:
        return "~ (home)"
    depth = 2 if rel[0] in CONTAINERS and len(rel) > 1 else 1
    return "~/" + "/".join(rel[:depth])


def project_name(folder):
    if folder.startswith("~") or folder.startswith("/"):
        return folder
    """Turn a ~/.claude/projects folder name (the cwd with / as -) back into a short label."""
    home = str(HOME).replace("/", "-")
    if folder == home:
        return "~ (home)"
    if folder.startswith(home + "-"):
        return "~/" + folder[len(home) + 1:]
    return folder


def projects(cache, since_dt, top=4):
    since = utc_hour(since_dt)
    totals = {}
    for hour, per in cache["proj"].items():
        if hour >= since:
            for proj, n in per.items():
                totals[proj] = totals.get(proj, 0) + n
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])
    rows = [{"name": project_name(k), "tokens": v} for k, v in ranked[:top]]
    rest = sum(v for _, v in ranked[top:])
    if rest:
        rows.append({"name": f"{len(ranked) - top} others", "tokens": rest})
    return rows


SINCE_FILE = BASE / "routing-since"


def routing_since():
    """When routing started: kept in a file, first written as the time the menu first ran."""
    try:
        return datetime.fromisoformat(SINCE_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        now = datetime.now().astimezone()
        try:
            BASE.mkdir(parents=True, exist_ok=True)
            SINCE_FILE.write_text(now.isoformat(timespec="minutes"), encoding="utf-8")
        except OSError:
            pass
        return now


def trend(cache, weeks=4):
    """Saved share per plan week (or per calendar week when no reset time is known), newest first."""
    start = week_start()
    if start is None:
        now = datetime.now().astimezone()
        start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    since = routing_since()
    out = []
    for i in range(weeks):
        a, b = start - timedelta(days=7 * i), start - timedelta(days=7 * (i - 1))
        lo, hi = utc_hour(a), utc_hour(b)
        per = {}
        for hour, fams in cache["days"].items():
            if lo <= hour < hi:
                for fam, sides in fams.items():
                    for inp, cw, _cr, o, _n in sides.values():
                        per[fam] = per.get(fam, 0) + inp + cw + o
        total = sum(per.values())
        saved = per.get("haiku", 0) + per.get("sonnet", 0) + per.get("other", 0)
        out.append({"start": a.astimezone().strftime("%d %b"), "total": total, "saved": saved,
                    "current": i == 0, "before": b <= since})
    return out


def ratings(days):
    since = time.time() - days * 86400
    up = down = 0
    try:
        for line in RATINGS.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec.get("t", 0) >= since:
                up += rec.get("v") == "up"
                down += rec.get("v") == "down"
    except (OSError, json.JSONDecodeError):
        pass
    return up, down


def windows_spec():
    """Today from local midnight, and the last 7 days rolling back from now."""
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return [("Today", midnight), ("Last 7 days", datetime.now(timezone.utc) - timedelta(days=7))]


def report():
    cache = refresh()
    lines = ["Usage (all Claude Code sessions)"]
    for label, since_dt in windows_spec():
        per, main_t, sub_t, fresh, cread, agents = summarize(cache, since_dt=since_dt)
        total = sum(per.values())
        lines.append(f"  {label}: {human(total)} tokens (+{human(cread)} cache reads)")
        if not total:
            continue
        mix = "  ".join(f"{fam} {per.get(fam, 0) * 100 / total:.0f}%"
                        for fam in FAMILIES + ("other",) if per.get(fam))
        lines.append(f"    mix        {mix}")
        lines.append(f"    delegated  {sub_t * 100 / total:.0f}% of tokens by subagents")
        if fresh + cread:
            lines.append(f"    cache      {cread * 100 / (fresh + cread):.0f}% of input read from cache")
        saved = per.get("haiku", 0) + per.get("sonnet", 0)
        lines.append(f"    saved      {human(saved)} tokens ran on Haiku/Sonnet, not Opus")
        if agents:
            runs = "  ".join(f"{k} {v}" for k, v in sorted(agents.items(), key=lambda kv: -kv[1]))
            lines.append(f"    agent runs {runs}")
    up, down = ratings(7)
    lines.append(f"  ratings (7 days): {up} up, {down} down")
    print("\n".join(lines))



def data():
    """Structured usage for the menu: one entry per window, plus ratings."""
    cache = refresh()
    windows = []
    for label, since_dt in windows_spec():
        per, main_t, sub_t, fresh, cread, agents = summarize(cache, since_dt=since_dt)
        windows.append({"label": label, "per": per, "total": sum(per.values()),
                        "sub": sub_t, "fresh": fresh, "cread": cread, "agents": agents})
    up, down = ratings(7)
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    return {"windows": windows, "ratings": {"up": up, "down": down},
            "projects": projects(cache, week_ago), "trend": trend(cache),
            "routing_since": routing_since().strftime("%d %b %H:%M")}


def rate(value, note):
    if value not in ("up", "down"):
        sys.exit("usage: usage.py rate up|down [note]")
    BASE.mkdir(parents=True, exist_ok=True)
    with RATINGS.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"t": time.time(), "v": value, "note": note}) + "\n")
    print(f"Rating saved: {value}")


def main(argv):
    if not argv or argv[0] == "report":
        report()
    elif argv[0] == "rate" and len(argv) >= 2:
        rate(argv[1], " ".join(argv[2:]))
    elif argv[0] == "json":
        print(json.dumps(data()))
    else:
        sys.exit("usage: usage.py [report] | usage.py rate up|down [note]")


if __name__ == "__main__":
    main(sys.argv[1:])
