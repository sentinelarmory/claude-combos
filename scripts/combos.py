#!/usr/bin/env python3
"""Show Claude Code model routing and toggle the Fable (oracle) agent.

Usage: combos.py [status] | fable on|off | usage | rate up|down [note]
"""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HOME = Path.home()
SETTINGS = HOME / ".claude/settings.json"
AGENTS = HOME / ".claude/agents"
ARCHIVE = HOME / ".claude/agents-archive"
TEMPLATE = Path(__file__).with_name("oracle.md.template")
ORACLE = AGENTS / "oracle.md"
DATA = HOME / ".claude/combos"   # runtime data: caches, readings, ratings
LIMITS = DATA / "limits.json"
HISTORY = DATA / "limits-history.jsonl"
CONFIG = DATA / "config.json"   # optional user settings, see README "Configuration"


def atomic_write(path, text):
    """Write via a temp file of this process, then rename: safe when sessions write at once."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def config():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def mode_line():
    """Optional: a command whose output has a "Mode: <x>" line, e.g. a proxy switch (config mode_command)."""
    cmd = config().get("mode_command")
    if not cmd:
        return None
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return next((l.split(":", 1)[1].strip() for l in res.stdout.splitlines() if l.startswith("Mode:")), None)
WINDOW_HOURS = {"five_hour": 5, "seven_day": 168}
# How far back the "current pace" looks, and the least span it needs.
PACE_LOOKBACK_H = {"five_hour": 1.0}
PACE_MIN_SPAN_H = {"five_hour": 10 / 60}
# Least time into a window before its average is trusted as a pace.
MIN_AVG_ELAPSED_H = {"five_hour": 0.5, "seven_day": 12.0}


def frontmatter(path):
    """Return the simple key: value pairs of a markdown file's frontmatter."""
    lines = path.read_text(encoding="utf-8").splitlines()
    out = {}
    if not lines or lines[0].strip() != "---":
        return out
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if ":" in line:
            key, value = line.split(":", 1)
            out[key.strip()] = value.strip()
    return out


def status():
    try:
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        settings = {}
        print(f"! could not read {SETTINGS}: {exc}")
    print("Main session")
    print(f"  model   {settings.get('model') or '(default)'}")
    print(f"  effort  {settings.get('effortLevel') or '(model default)'}")
    print()
    print("Agents (~/.claude/agents)")
    files = sorted(AGENTS.glob("*.md")) if AGENTS.is_dir() else []
    if not files:
        print("  (none)")
    for f in files:
        fm = frontmatter(f)
        name = fm.get("name", f.stem)
        print(f"  {name:<10} {fm.get('model', 'inherit'):<18} {fm.get('effort', '-')}")
    print()
    print(f"Fable (oracle)  {'ON' if ORACLE.exists() else 'OFF'}")
    print()
    mode = mode_line()
    if mode:
        print(f"Mode            {mode}")


def fable(state):
    if state == "on":
        if ORACLE.exists():
            print("Fable (oracle) is already ON.")
            return
        AGENTS.mkdir(parents=True, exist_ok=True)
        shutil.copy2(TEMPLATE, ORACLE)
        print(f"Fable (oracle) ON: {ORACLE}")
        print("Note: the oracle uses the full model ID claude-fable-5-2; a proxy or gateway may not know it.")
    elif state == "off":
        if not ORACLE.exists():
            print("Fable (oracle) is already OFF.")
            return
        ARCHIVE.mkdir(parents=True, exist_ok=True)
        dest = ARCHIVE / f"oracle.md.{datetime.now():%Y-%m-%d_%H%M%S}"
        shutil.move(str(ORACLE), dest)
        print(f"Fable (oracle) OFF: archived to {dest}")
    else:
        sys.exit("usage: combos.py fable on|off")



def as_json():
    """Everything the menu shows, as one JSON object."""
    import usage
    try:
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        settings = {}
    agents = []
    for f in sorted(AGENTS.glob("*.md")) if AGENTS.is_dir() else []:
        fm = frontmatter(f)
        desc = fm.get("description", "")
        short = desc.split(".")[0].split(":")[0].strip()          # first phrase of the description
        agents.append({"name": fm.get("name", f.stem), "model": fm.get("model", "inherit"),
                       "effort": fm.get("effort", "-"), "about": short[:40]})
    mode = mode_line() or "not available"
    print(json.dumps({"model": settings.get("model") or "(default)",
                      "effort": settings.get("effortLevel") or "model default",
                      "agents": agents, "fable": ORACLE.exists(), "mode": mode,
                      "alert_percent": int(config().get("alert_percent", 80)),
                      "usage": usage.data(), "limits": saved_limits(),
                      "pace": pace()}))


def saved_limits():
    """Last plan-limit reading any session saved, or None."""
    try:
        return json.loads(LIMITS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_limits(raw):
    """Store a reading from the mod: a JSON list of rate-limit windows."""
    try:
        wins = json.loads(raw)
    except json.JSONDecodeError:
        sys.exit("limits-save: not JSON")
    if not isinstance(wins, list) or not wins:
        return
    DATA.mkdir(parents=True, exist_ok=True)
    atomic_write(LIMITS, json.dumps({"saved_at": datetime.now().isoformat(timespec="seconds"),
                                     "windows": wins}))
    now = time.time()
    keep = []
    try:
        for line in HISTORY.read_text(encoding="utf-8").splitlines():
            if json.loads(line).get("t", 0) >= now - 8 * 86400:
                keep.append(line)
    except (OSError, json.JSONDecodeError):
        keep = []
    keep.append(json.dumps({"t": now, "windows": wins}))
    atomic_write(HISTORY, "\n".join(keep) + "\n")


def iso_ts(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def pace():
    """Usage pace per window in percent per hour: recent samples, else the window average."""
    samples = []
    try:
        for line in HISTORY.read_text(encoding="utf-8").splitlines():
            samples.append(json.loads(line))
    except (OSError, json.JSONDecodeError):
        pass
    last = saved_limits() or {}
    now = time.time()
    out = {}
    for w in last.get("windows", []):
        kind, p, reset = w.get("kind"), float(w.get("percentUsed") or 0), w.get("resetsAt")
        pts = [(s["t"], float(x.get("percentUsed") or 0)) for s in samples for x in s.get("windows", [])
               if x.get("kind") == kind and x.get("resetsAt") == reset
               and s["t"] >= now - PACE_LOOKBACK_H.get(kind, 1) * 3600]
        rate, source = None, None
        # The week always uses its own average: one busy day should not be stretched over the
        # whole week. The session uses the last hour, which is what "right now" means there.
        if len(pts) >= 2 and kind != "seven_day":
            (t0, p0), (t1, p1) = min(pts), max(pts)
            span = (t1 - t0) / 3600
            if span >= PACE_MIN_SPAN_H.get(kind, 1) and p1 > p0:
                rate, source = (p1 - p0) / span, "recent"
        reset_t = iso_ts(reset) if reset else None
        if rate is None and reset_t and kind in WINDOW_HOURS:
            elapsed = (now - (reset_t - WINDOW_HOURS[kind] * 3600)) / 3600
            # Too early in a window the average is noise (3% after 5 minutes is not 36%/h).
            if elapsed >= MIN_AVG_ELAPSED_H.get(kind, 1) and p > 0:
                rate, source = p / elapsed, "window average"
        out[kind] = {"rate": rate, "source": source}
    return out




def alerts():
    """Warnings for the status line: a window past alert_percent (default 80), or empty before reset at the current pace."""
    alert_percent = float(config().get("alert_percent", 80))
    last = saved_limits() or {}
    rates = pace()
    names = {"five_hour": "Session", "seven_day": "Week"}
    out = []
    now = time.time()
    for w in last.get("windows", []):
        kind = w.get("kind")
        p = float(w.get("percentUsed") or 0)
        reset_t = iso_ts(w.get("resetsAt")) if w.get("resetsAt") else None
        if reset_t and reset_t <= now:      # the window has reset since this reading
            continue
        name = names.get(kind, kind)
        rate = (rates.get(kind) or {}).get("rate")
        empty_t = now + (100 - p) / rate * 3600 if rate and rate > 0 and p < 100 else None
        if empty_t and reset_t and empty_t < reset_t:
            when = datetime.fromtimestamp(empty_t).strftime("%a %H:%M")
            hours = round((reset_t - empty_t) / 3600)
            out.append({"key": f"{kind}-pace", "level": "warning",
                        "text": f"{name} {p:.0f}%: empty {when}, {hours}h before reset"})
        elif p >= alert_percent:
            out.append({"key": f"{kind}-80", "level": "warning", "text": f"{name} at {p:.0f}%"})
    return out


BACKUPS = DATA / "backups"
AGENT_MODELS = ["haiku", "sonnet", "opus"]
MAIN_MODELS = ["opusplan", "opus", "sonnet"]
EFFORTS = [None, "low", "medium", "high"]          # None = the model's default
ALERT_STEPS = [70, 80, 90]


def backup(path):
    """Copy a file to ~/.claude/combos/backups/ with a timestamp before it is changed."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y-%m-%d_%H%M%S}"
    dest = BACKUPS / f"{path.name}.{stamp}"
    n = 1
    while dest.exists():                  # several changes in the same second
        dest = BACKUPS / f"{path.name}.{stamp}-{n}"
        n += 1
    shutil.copy2(path, dest)
    return dest


def next_in(cycle, current):
    return cycle[(cycle.index(current) + 1) % len(cycle)] if current in cycle else cycle[0]


def write_json(path, data):
    atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def cycle_agent_model(name):
    path = AGENTS / f"{name}.md"
    if not path.is_file():
        sys.exit(f"no agent {name} in {AGENTS}")
    text = path.read_text(encoding="utf-8")
    current = frontmatter(path).get("model", "inherit")
    new = next_in(AGENT_MODELS, current)
    lines, done, in_fm = text.splitlines(keepends=True), False, False
    for i, line in enumerate(lines):
        if line.strip() == "---":
            if in_fm:
                if not done:                      # no model line yet: add one before the end
                    lines.insert(i, f"model: {new}\n")
                    done = True
                break
            in_fm = True
            continue
        if in_fm and line.startswith("model:"):
            lines[i] = f"model: {new}\n"
            done = True
    backup(path)
    atomic_write(path, "".join(lines))
    print(f"{name}: {current} -> {new}")


def cycle_settings(key, cycle, label):
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    current = settings.get(key)
    new = next_in(cycle, current)
    backup(SETTINGS)
    if new is None:
        settings.pop(key, None)
    else:
        settings[key] = new
    write_json(SETTINGS, settings)
    print(f"{label}: {current or 'default'} -> {new or 'default'} (new sessions)")


def cycle_alert():
    cfg = config()
    current = int(cfg.get("alert_percent", 80))
    cfg["alert_percent"] = next_in(ALERT_STEPS, current)
    DATA.mkdir(parents=True, exist_ok=True)
    write_json(CONFIG, cfg)
    print(f"alert: {current}% -> {cfg['alert_percent']}%")


def main(argv):
    if not argv or argv[0] == "status":
        status()
    elif argv[0] == "fable" and len(argv) == 2:
        fable(argv[1].lower())
    elif argv[0] == "limits-save" and len(argv) == 2:
        save_limits(argv[1])
    elif argv[0] == "set" and len(argv) >= 2:
        if argv[1] == "agent" and len(argv) == 3:
            cycle_agent_model(argv[2])
        elif argv[1] == "main":
            cycle_settings("model", MAIN_MODELS, "main model")
        elif argv[1] == "effort":
            cycle_settings("effortLevel", EFFORTS, "effort")
        elif argv[1] == "alert":
            cycle_alert()
        else:
            sys.exit("usage: combos.py set agent <name> | main | effort | alert")
    elif argv[0] == "alert":
        print(json.dumps(alerts()))
    elif argv[0] == "json":
        as_json()
    elif argv[0] == "usage":
        import usage
        usage.main(["report"])
    elif argv[0] == "rate" and len(argv) >= 2:
        import usage
        usage.main(argv)
    else:
        sys.exit("usage: combos.py [status] | fable on|off | usage | rate up|down [note]")


if __name__ == "__main__":
    main(sys.argv[1:])
