# foto-recog — Implementation Specification

## 1. Project overview

`foto-recog` is a practical demonstration of **parallel multi-agent orchestration** using the
**Claude Agent SDK** (the SDK behind Claude Code). Two long-running agents execute concurrently,
each in its own loop, cooperating through a shared filesystem area:

| Agent      | Role                                                    | Reads from                 | Writes to                              |
|------------|---------------------------------------------------------|----------------------------|----------------------------------------|
| `mail-ingestor`  | Fetches photos from an IMAP mailbox folder        | IMAP server / `Inbox/fotopasca` | `./data/fotopasca/<YYYYMMDD>/`        |
| `human-detector` | Analyses photos for human activity                | `./data/fotopasca/`        | `./data/humanactivity/<YYYYMMDD>/`     |

The workflow pattern demonstrated is **Parallel** (two independent agents) combined with **Loop**
(each agent runs on its own polling interval). A thin supervisor process owns lifecycle and
shutdown signalling but does not coordinate per-iteration work — the agents are loosely coupled
via the shared `./data/fotopasca/` directory (Agent 1 produces, Agent 2 consumes).

## 2. Scope & non-goals

**In scope**
- Two agents implemented with the Claude Agent SDK.
- IMAP polling, MIME attachment extraction, deterministic path layout.
- Vision-based human-activity classification using Claude (Sonnet 4.6 by default).
- Per-agent persistent state so each loop iteration resumes from the previous one.
- Local-only execution on the developer's machine (Windows 11, PowerShell shell).

**Out of scope**
- Web UI or REST API.
- Cloud deployment / containerisation (a Dockerfile is *optional*, not required).
- Database storage — state is a small JSON file per agent.
- Push-based mail delivery (IMAP IDLE) — polling on a fixed interval is sufficient.
- Real-time / sub-second latency.

## 3. Requirements traceability

Mapping from `prompt.md` to this spec:

| Prompt requirement                                              | Realised by                                    |
|-----------------------------------------------------------------|------------------------------------------------|
| Two parallel agents, both running in a loop                     | §4 architecture, §6 supervisor                 |
| Agent 1: read photos from IMAP (`Inbox/fotopasca`)              | §5.1 `mail-ingestor`                           |
| Subject parsing: `"May 11 2026 12:48:13, F3 S378"`              | §5.1.3 subject parser                          |
| Per-day subdir `fotopasca/YYYYMMDD/`                            | §5.1.4 path layout                             |
| Persist last processed mail (date/time) between runs            | §7 state model — `mail-ingestor.state.json`    |
| Agent 2: scan local dir, detect human activity                  | §5.2 `human-detector`                          |
| Copy positives to `humanactivity/<YYYYMMDD>/`                   | §5.2.4 path layout                             |
| Persist last processed photo between loops                      | §7 state model — `human-detector.state.json`   |
| Practical use-case + orchestration demonstration                | Parallel + Loop workflow pattern (§4)          |

Note — the prompt writes `/fotopaca1` for Agent 1's output and `/fotopasca` for Agent 2's input.
These are the **same directory** (`./data/fotopasca/`); the `1` in `fotopaca1` is a typo.

## 4. Architecture

```
                ┌───────────────────────────────────────┐
                │            supervisor (main)          │
                │   spawns + monitors two child tasks   │
                └───────────────────────────────────────┘
                       │                       │
              spawn    │                       │   spawn
                       ▼                       ▼
        ┌──────────────────────┐   ┌──────────────────────┐
        │   mail-ingestor      │   │    human-detector    │
        │   (loop, every N s)  │   │   (loop, every M s)  │
        │                      │   │                      │
        │   IMAP ─► attach ─►  │   │   scan fs ─► Claude  │
        │   parse subj ─► save │   │   vision ─► copy     │
        │                      │   │                      │
        │   state.json (UID)   │   │   state.json (path)  │
        └──────────┬───────────┘   └──────────┬───────────┘
                   │                          │
                   ▼                          ▼
        ./data/fotopasca/YYYYMMDD/   ./data/humanactivity/YYYYMMDD/
                   │                          ▲
                   └──────────────────────────┘
                       (loose coupling via FS)
```

- **Concurrency model**: `asyncio.TaskGroup` (Python 3.11+). Each agent is an `async def` coroutine
  that contains an infinite loop with `await asyncio.sleep(interval)` between iterations.
- **Isolation**: Each agent owns its own state file and its own Claude SDK session. They never
  share in-process state.
- **Failure handling**: If one agent raises, the supervisor logs the error and restarts that agent
  after a backoff (initial 5 s, capped at 60 s). A failure in one agent does not stop the other.
- **Shutdown**: `Ctrl+C` (SIGINT) triggers cooperative cancellation. Each agent finishes its
  current iteration, flushes state, and exits.

## 5. Agent specifications

### 5.1 Agent 1 — `mail-ingestor`

#### 5.1.1 Loop body

```
1. Load state -> last_processed_uid (int) and last_processed_datetime (ISO string).
2. Connect to IMAP server (TLS, port 993).
3. SELECT the configured folder (default: "Inbox/fotopasca").
4. Search: UID <new_uid> : * where new_uid = last_processed_uid + 1.
5. For each message in ascending UID order:
     a. Fetch full RFC822 body.
     b. Parse Subject -> (capture_datetime, camera_id) via regex (§5.1.3).
     c. For each attachment whose MIME type is image/*:
        i.   Compute target dir: ./data/fotopasca/<YYYYMMDD>/  (zero-padded).
        ii.  Compute target filename (§5.1.4).
        iii. Write atomically (tmp + rename).
     d. Update state: last_processed_uid = uid, last_processed_datetime = capture_datetime.
     e. Persist state to disk after each successful message (crash-safe).
6. LOGOUT.
7. Sleep `MAIL_POLL_INTERVAL_SECONDS` (default 60).
```

#### 5.1.2 Why the Claude Agent SDK (and not just a plain script)?

For this agent the SDK adds value as the **execution shell**: the agent prompt instructs Claude
to call deterministic tools (`imap_fetch_new`, `parse_subject`, `save_attachment`,
`update_state`) exposed via the SDK's MCP / custom-tool mechanism. Claude orchestrates the steps
and logs human-readable reasoning, which is valuable when subjects don't match the expected
pattern (it can fall back to natural-language date parsing).

Tools exposed to the agent (Python functions wrapped with `@tool`):
- `imap_list_new_uids(since_uid: int) -> list[int]`
- `imap_fetch_message(uid: int) -> dict` — returns subject, date header, attachment metadata
- `imap_fetch_attachment(uid: int, part_id: str) -> bytes`
- `parse_subject(subject: str) -> {datetime, camera_id}` — primary regex (§5.1.3); on miss
  the agent is allowed to infer from the Date header
- `save_photo(bytes, date: str, camera_id: str, original_filename: str) -> str` — returns
  saved path
- `update_state(last_uid: int, last_datetime: str)`

The agent system prompt constrains it to: process strictly in UID order, never reprocess, persist
state after each message, stop the loop iteration when the UID list is exhausted.

#### 5.1.3 Subject parsing

Primary regex (case-insensitive, anchored on the first match):

```regex
(?P<month>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+
(?P<day>\d{1,2})\s+
(?P<year>\d{4})\s+
(?P<time>\d{2}:\d{2}:\d{2})\s*,\s*
(?P<camera>[A-Z]\d+\s+[A-Z]\d+)
```

Examples that must parse:
- `May 11 2026 12:48:13, F3 S378` → `(2026-05-11 12:48:13, "F3 S378")`
- `Dec  3 2026 04:09:00, F12 S001` → handles double-space and leading zeros.

Fallback strategy (executed by the agent, not deterministic code): if regex misses, use the
message's `Date` header for the timestamp and `unknown` for camera_id, and log a warning. This is
where the Claude Agent SDK earns its keep — the agent reasons about malformed subjects rather
than hard-failing.

#### 5.1.4 Output path layout

```
./data/fotopasca/<YYYYMMDD>/<HHMMSS>_<camera-id-slug>_<original-name>.<ext>
```

- `YYYYMMDD` and `HHMMSS` come from the parsed capture timestamp (NOT email Date header,
  unless fallback was used).
- `camera-id-slug` is the camera id lowercased with spaces → `-` (e.g. `f3-s378`).
- `<original-name>.<ext>` preserves the attachment's filename to make duplicates detectable.
- Collision policy: if target file exists with identical SHA-256, skip; otherwise append
  `-<short-uid>` to the basename.

#### 5.1.5 Configuration

| Env var                       | Default          | Notes                                   |
|-------------------------------|------------------|------------------------------------------|
| `IMAP_HOST`                   | —                | required                                |
| `IMAP_PORT`                   | `993`            | TLS implicit                            |
| `IMAP_USER`                   | —                | required                                |
| `IMAP_PASSWORD`               | —                | app-password recommended                |
| `IMAP_FOLDER`                 | `Inbox/fotopasca`|                                          |
| `MAIL_POLL_INTERVAL_SECONDS`  | `60`             |                                          |
| `FOTOPASCA_DIR`               | `./data/fotopasca` | base output                           |

### 5.2 Agent 2 — `human-detector`

#### 5.2.1 Loop body

```
1. Load state -> last_processed_relpath (or null on first run).
2. Enumerate ./data/fotopasca/**/*.{jpg,jpeg,png}, sort by (dir, filename) ascending.
3. Take the slice strictly greater than last_processed_relpath.
4. For each photo:
     a. Read bytes, base64-encode.
     b. Ask Claude (vision) — "Is there any human activity in this photo? Reply with
        a strict JSON object: {human: true|false, confidence: 0..1, reason: str}".
     c. If human == true AND confidence >= HUMAN_CONFIDENCE_THRESHOLD:
        i.  Derive YYYYMMDD from the photo's parent directory name.
        ii. Copy to ./data/humanactivity/<YYYYMMDD>/<same-filename>.
        iii.Write a sidecar `<filename>.json` containing the model's verdict for audit.
     d. Update last_processed_relpath and persist state.
5. Sleep `DETECT_POLL_INTERVAL_SECONDS` (default 30).
```

#### 5.2.2 Why the Claude Agent SDK here?

The model call IS the agent's primary action — the SDK wraps the vision request and lets the
agent decide on uncertain cases (e.g. animal vs. human silhouettes) using tools:

- `list_unprocessed_photos(after: str | null) -> list[str]`
- `classify_photo(path: str) -> {human: bool, confidence: float, reason: str}`
  — internally calls Claude with the image attached
- `copy_to_humanactivity(path: str)`
- `update_state(last_relpath: str)`

The agent's system prompt enforces: classify in order, never skip, copy only when
`human == true AND confidence >= threshold`, always update state even when the verdict is
negative.

#### 5.2.3 Model & prompt

- **Model**: `claude-sonnet-4-6` (good vision quality / cost balance). `claude-opus-4-7` is
  the upgrade path if quality is insufficient.
- **Prompt sketch** (passed to `classify_photo`):

  > You are a wildlife-camera reviewer. You will receive one image. Decide whether a **human**
  > (or human-attributable activity such as a vehicle, hand, clothing) is visible. Animals alone
  > are NOT human activity. Reply ONLY with strict JSON:
  > `{"human": <bool>, "confidence": <0..1>, "reason": "<short>"}`.

- **Determinism**: `temperature = 0`, response parsed with strict JSON; on parse failure the
  photo's verdict is recorded as `unknown` in a sidecar JSON, state advances, and the photo is
  **not** re-scanned in later iterations (logged as a warning).

#### 5.2.4 Output path layout

```
./data/humanactivity/<YYYYMMDD>/<original-filename>
./data/humanactivity/<YYYYMMDD>/<original-filename>.json   # verdict sidecar
```

- `YYYYMMDD` is taken from the source photo's parent directory (i.e. Agent 1's day bucket),
  NOT from "today".
- If destination exists, overwrite is skipped; state still advances.

#### 5.2.5 Configuration

| Env var                          | Default                  | Notes                              |
|----------------------------------|--------------------------|-------------------------------------|
| `ANTHROPIC_API_KEY`              | —                        | required                            |
| `DETECT_MODEL`                   | `claude-sonnet-4-6`      |                                     |
| `HUMAN_CONFIDENCE_THRESHOLD`     | `0.6`                    | [0,1]                               |
| `DETECT_POLL_INTERVAL_SECONDS`   | `30`                     |                                     |
| `HUMANACTIVITY_DIR`              | `./data/humanactivity`   |                                     |

## 6. Supervisor

A single entry point: `python -m foto_recog` (or `foto-recog` console script).

Responsibilities:
- Load `.env`, validate required config, abort early with a friendly message if missing.
- Create `./data/`, `./data/fotopasca/`, `./data/humanactivity/`, `./state/` if absent.
- Start both agents inside an `asyncio.TaskGroup`.
- Per-agent supervised restart with exponential backoff (5 s → 60 s).
- Structured logging (one logger per agent, INFO by default, DEBUG via `LOG_LEVEL=DEBUG`).
- Graceful SIGINT/SIGTERM handling.

## 7. State model

Two files under `./state/`:

`./state/mail-ingestor.state.json`
```json
{
  "last_processed_uid": 1042,
  "last_processed_datetime": "2026-05-11T12:48:13",
  "updated_at": "2026-05-11T12:49:02Z"
}
```

`./state/human-detector.state.json`
```json
{
  "last_processed_relpath": "20260511/124813_f3-s378_IMG_0001.jpg",
  "updated_at": "2026-05-11T12:49:30Z"
}
```

Writes are atomic: write to `*.state.json.tmp`, then `os.replace` to the final name.

## 8. Project layout

```
foto-recog/
├── spec.md                       # this document
├── README.md                     # how to run
├── pyproject.toml                # deps + console script
├── .env.example
├── src/
│   └── foto_recog/
│       ├── __init__.py
│       ├── __main__.py           # supervisor entry point
│       ├── config.py             # env loading + validation
│       ├── state.py              # atomic JSON state I/O
│       ├── agents/
│       │   ├── __init__.py
│       │   ├── mail_ingestor.py
│       │   └── human_detector.py
│       └── tools/
│           ├── __init__.py
│           ├── imap_tools.py
│           ├── subject_parser.py
│           ├── photo_io.py
│           └── vision.py
├── tests/
│   ├── test_subject_parser.py
│   ├── test_photo_io.py
│   └── fixtures/
│       ├── sample_emails/        # .eml files
│       └── sample_photos/        # tiny jpgs (human / no-human)
└── data/                         # runtime output (gitignored)
    ├── fotopasca/
    └── humanactivity/
```

## 9. Dependencies (Python ≥ 3.11)

| Package                | Purpose                                |
|------------------------|----------------------------------------|
| `claude-agent-sdk`     | Both agents — official Anthropic SDK   |
| `anthropic`            | Direct vision call inside `vision.py`  |
| `imap-tools`           | Higher-level IMAP than stdlib `imaplib`|
| `python-dotenv`        | `.env` loading                         |
| `pydantic` (v2)        | Config + state schema validation       |
| `pytest`, `pytest-asyncio` | Tests                              |

Rationale for Python over TypeScript: IMAP + MIME handling and image I/O are first-class in
Python's stdlib + `imap-tools`; this is the lighter implementation path.

## 10. Testing strategy

- **Unit**: `subject_parser` — parametrised regex tests including the malformed-subject fallback.
- **Unit**: `photo_io` — path layout, collision handling, atomic write.
- **Integration (offline)**: feed `mail_ingestor` from a local Maildir-style fixture instead of a
  live IMAP server (use `imap-tools` against an in-memory `imapclient.testable_imapclient`, or
  abstract IMAP behind a `MailSource` protocol with a `FileMailSource` for tests).
- **Integration (offline)**: feed `human_detector` from `tests/fixtures/sample_photos/` with the
  vision call stubbed to a deterministic fake; assert correct copy + sidecar output.
- **End-to-end (manual)**: documented checklist in `README.md` against a real Gmail / dummy
  mailbox, with one or two human + non-human sample photos.

## 11. Operational concerns

- **Secrets**: only via `.env` (gitignored). The example file `.env.example` lists every variable.
- **Cost**: each Agent-2 iteration calls Claude vision once per new photo. At `confidence >= 0.6`
  the model is invoked once per photo total (no retry). Threshold and model are tunable.
- **Idempotency**: re-running after a crash never reprocesses a successfully completed message
  or photo because state is persisted after each unit of work.
- **Time zone**: subject timestamps are treated as **naive local time** (camera-local). Day
  bucketing uses the naive date. No timezone conversion is performed; this matches the prompt's
  example format.

## 12. Resolved decisions

1. **Path naming**: `/fotopaca1` in the prompt is a typo for `/fotopasca` — single directory
   (`./data/fotopasca/`) shared between both agents.
2. **`unknown` verdicts are terminal**: photos whose vision response fails JSON parsing are
   recorded with `verdict = unknown` in a sidecar, state advances, and they are **never
   re-scanned** in subsequent loop iterations. A warning is logged. No nightly sweep.
3. **No health endpoint / heartbeat files** — operator monitoring is out of scope; structured
   logs are sufficient.
4. **Camera-id normalisation**: raw form (`F3 S378`) is preserved in verdict sidecars; slug form
   (`f3-s378`) is used in paths.

## 13. Deliverables checklist

- [ ] `pyproject.toml` with console script `foto-recog`.
- [ ] `.env.example` covering every env var from §5.1.5 and §5.2.5.
- [ ] `src/foto_recog/` package per §8.
- [ ] Unit tests for subject parsing + photo I/O.
- [ ] `README.md` with: setup, env vars, run command, manual test checklist.
- [ ] `.gitignore` excluding `data/`, `state/`, `.env`, `__pycache__/`.
