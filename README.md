# Combos for Claude Code CLI

**Sentinel AI Systems presents... Combos** 🤠

The right model for the job, and proof that it pays off.

Combos is a `/combos` menu for [Claude Code](https://docs.claude.com/en/docs/claude-code). It shows
which model does which job, how many tokens run on cheaper models, which projects use your plan,
and when your session and weekly limits will run out at your current pace. It opens instantly and
**costs no tokens**: it is a Claude Code mod, so no model is called to draw it.

![The Combos menu](docs/combos.png)

*The screenshot uses made-up numbers.*

---

## Contents

- [Why](#why)
- [What it shows](#what-it-shows)
- [Install](#install)
- [Set up model routing](#set-up-model-routing)
- [Use](#use)
- [Settings in the menu](#settings-in-the-menu)
- [Configuration](#configuration)
- [How the numbers are counted](#how-the-numbers-are-counted)
- [FAQ](#faq)
- [Troubleshooting](#troubleshooting)
- [Uninstall](#uninstall)

## Why

Claude Code can give each subagent its own model: Haiku for searching, Sonnet for well-scoped
coding, Opus for planning and hard problems. Most people never see whether that routing works.
Combos makes it visible:

- **Is the routing used?** Which agents ran, on which model.
- **Does it save anything?** The share of tokens on cheaper models, week by week, against a
  baseline from before you started routing.
- **Will I hit the limit?** Your session (5h) and weekly limits, with a forecast of when they run
  out at your current pace, and a warning in the status line before they do.

## What it shows

| Section | What you see |
|---|---|
| **Routing & settings** | Main model and effort, every subagent in `~/.claude/agents` with its model, effort and role, Fable on/off, warning level |
| **Tokens · today / last 7 days** | Tokens per model: ✔ saved (Haiku, Sonnet, non-Claude) or ✘ not saved (Opus, Fable), with bars and totals |
| **Agent runs** | Your own agents versus built-in agents that run on the main model |
| **Projects** | Which projects used how many tokens in the last 7 days |
| **On cheaper models · week by week** | The cheaper share per plan week; weeks before routing are marked as baseline |
| **Plan limits** | Session (5h) and week bars, time to reset, and when you run out at your current pace |
| **Buttons** | Rate the routing 👍/👎, refresh, close |

Outside the menu, the **status line** shows a warning (and a toast, once) when the session or week
passes 80 %, or will run out before it resets at your current pace:

```
⚠ Session at 83% · Week 31%: empty Sat 21:43, 22h before reset
```

## Install

Requirements: Claude Code (a version with mods/plugins) and `python3` on the `PATH`.

At the prompt of a Claude Code terminal session:

```
/plugin install combos --marketplace sentinelarmory/claude-combos
```

Answer `y` to add the marketplace, then pick a scope (user scope is right for most people).
From a shell instead:

```
claude plugin install combos --marketplace sentinelarmory/claude-combos
```

Then type `/combos`.

## Set up model routing

Combos shows your routing; it does not create it. A setup that works well:

**1. Plan with Opus, execute with Sonnet.** In `~/.claude/settings.json`:

```json
{ "model": "opusplan" }
```

**2. Add subagents with their own model.** Copy the examples from
[`examples/agents/`](examples/agents) to `~/.claude/agents/`:

| Agent | Model | Effort | For |
|---|---|---|---|
| `scout` | Haiku | medium | searches, logs, lookups (read-only) |
| `builder` | Sonnet | high | well-scoped bugs and features from a clear spec |
| `architect` | Opus | high | architecture and hard problems; plans, does not edit |

```bash
mkdir -p ~/.claude/agents && cp examples/agents/*.md ~/.claude/agents/
```

Claude picks an agent from its `description`, so edit those to match how you work.

**3. Optional: Fable for the hardest problems.** `/combos fable on` adds an `oracle` agent on
Fable, the last step when the architect has failed. It is off by default and easy to turn off again.

**A sensible escalation ladder** when a result is wrong:

1. Give it a way to check itself (a test, a build command).
2. Raise effort one step before changing model.
3. Move one model up, and drop effort back to medium.
4. Start the stronger model from a short handoff (goal, done, remaining), not a long history.

## Use

| Command | Does |
|---|---|
| `/combos` | Opens the menu (Esc closes) |
| `/combos text` | Routing as plain text |
| `/combos usage` | Token usage as plain text |
| `/combos fable on` / `off` | Adds the `oracle` agent, or archives it |
| `/combos rate up` / `down` | Records a rating of how well routing worked |

## Settings in the menu

All settings sit in the **Routing & settings** section at the top, each with a short note on what
it does. Press a **blue** `[ value ]` to change it. Every changed file is backed up first, to
`~/.claude/combos/backups/`.

| Setting | Cycles through | Takes effect |
|---|---|---|
| Agent model (one per agent) | haiku → sonnet → opus | at once |
| Fable | OFF ↔ ON (adds or archives the `oracle` agent) | at once |
| Warn at | 70 % → 80 % → 90 % | at once |
| `Expert ▸` main model | opusplan → opus → sonnet (in `~/.claude/settings.json`) | new sessions |
| `Expert ▸` effort | default → low → medium → high | new sessions |

The expert settings change Claude Code for every session, so they are folded away until you open them.

## Configuration

Optional settings go in `~/.claude/combos/config.json`:

```json
{
  "alert_percent": 80,
  "mode_command": ["my-proxy", "status"]
}
```

| Key | Default | Meaning |
|---|---|---|
| `alert_percent` | `80` | Warn in the status line when a plan window passes this percentage |
| `mode_command` | none | A command whose output has a `Mode: <name>` line, shown on the Routing line (for a proxy or gateway switch) |

`~/.claude/combos/routing-since` holds the time your routing started (written the first time the
menu runs). Weeks before it are shown as baseline. Edit it if you set up routing earlier.

## How the numbers are counted

- **Tokens** come from Claude Code's own session logs in `~/.claude/projects`, read incrementally:
  only new lines are parsed after the first run. Nothing is sent anywhere.
- **Cache reads are shown apart.** They are most of the input and would drown everything else.
- **Saved** means tokens that ran on Haiku, Sonnet or a non-Claude model instead of Opus or Fable.
  On a subscription this is plan quota, not money.
- **Projects** are taken from the working directory of each request, cut to the project folder
  (`~/workspace/<project>`), so a session started in `~` is still counted to the project it worked in.
- **Plan limits** come with Claude's replies, so they appear after the first reply in any session.
  The last reading is kept, so other sessions show it too.
- **Pace** for the session is the last hour once there are 10 minutes of readings (until then the
  window average, marked `avg`). For the week it is always the week's own average, pauses and nights
  included, so one busy day is not stretched over the whole week. A day without use moves the forecast later.

## FAQ

**Does the menu cost tokens?**
No. It is a mod: Claude Code runs it directly, no model is called.

**Does it work with an API key instead of a subscription?**
The routing, token and project sections do. Plan limits only exist on a subscription, so that
section stays empty with an API key.

**Why are the weeks before I installed it not "saved"?**
They are your baseline: what share ran on cheaper models before routing. Compare the weeks after
with them.

**Why do Explore and general-purpose show as "On Opus"?**
Built-in agents run on the main session's model. With `opusplan` that is Opus while planning.
Your own agents can name a cheaper model; built-in ones cannot.

**Is a Sonnet token as expensive as an Opus token?**
No. Opus uses more of your plan per token. The token counts show where work went; the plan-limit
pace shows what it cost you.

**Does Fable work through a proxy or gateway?**
The `oracle` agent names the full model ID `claude-fable-5-2`. A proxy that maps model names may
not know it.

**Is my data shared?**
No. Everything is read and kept on your machine, in `~/.claude/combos/`.

## Troubleshooting

| Problem | Fix |
|---|---|
| `/combos` is not found | Restart Claude Code after installing, or run `/reload-plugins` |
| The pane is empty | Update the mod; run `claude --debug` and look for lines starting with `combos:` |
| `could not run scripts/combos.py` | Install `python3`, or make sure it is on the `PATH` |
| Plan limits say "No reading yet" | Send one message to Claude in any session, then press Refresh |
| The menu needs scrolling | Widen the terminal; the pane is about 50 lines tall |

## Uninstall

```
/plugin uninstall combos
```

Your data stays in `~/.claude/combos/` until you remove it yourself. Agents turned off with
`/combos fable off` are in `~/.claude/agents-archive/`.

---

Made by **Sentinel AI Systems**.
