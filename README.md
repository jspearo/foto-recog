# foto-recog

Practical demo of **parallel multi-agent orchestration** using the
[Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python).

Two long-running agents run in their own loops:

| Agent              | Role                                           |
|--------------------|------------------------------------------------|
| `mail-ingestor`    | Fetches photos from an IMAP folder and files them under `data/fotopasca/<YYYYMMDD>/` |
| `human-detector`   | Vision-classifies each new photo and copies positives to `data/humanactivity/<YYYYMMDD>/` |

See [`spec.md`](./spec.md) for the full design.

## Setup

```powershell
# 1. Create + activate a venv (Python >= 3.11)
python -m venv .venv
.venv\Scripts\Activate.ps1

# 2. Install
pip install -e .[dev]

# 3. Configure
Copy-Item .env.example .env
# then edit .env with your IMAP credentials and ANTHROPIC_API_KEY
```

## Run

```powershell
foto-recog
```

Both agents start in parallel. Output goes to `./data/`, state to `./state/`.
Press `Ctrl+C` for graceful shutdown.

## Testing

```powershell
pytest
```

## Manual end-to-end checklist

1. Send a test e-mail to `IMAP_FOLDER` with subject like `May 11 2026 12:48:13, F3 S378`
   and a JPEG attachment.
2. Within `MAIL_POLL_INTERVAL_SECONDS`, confirm the photo appears under
   `data/fotopasca/20260511/`.
3. Within `DETECT_POLL_INTERVAL_SECONDS`, confirm a verdict sidecar JSON is
   written and — if the photo shows a human — a copy lands in
   `data/humanactivity/20260511/`.
4. Re-start the process; verify no photo is reprocessed (state-based resume).

## Project layout

```
foto-recog/
├── spec.md
├── pyproject.toml
├── .env.example
├── src/foto_recog/
│   ├── __main__.py          # supervisor
│   ├── config.py
│   ├── state.py
│   ├── agents/
│   │   ├── mail_ingestor.py
│   │   └── human_detector.py
│   └── tools/
│       ├── subject_parser.py
│       ├── photo_io.py
│       ├── imap_tools.py
│       └── vision.py
└── tests/
```
