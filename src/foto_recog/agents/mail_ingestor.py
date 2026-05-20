"""Agent 1: mail-ingestor.

Each loop iteration spins up a Claude Agent SDK session whose tools wrap deterministic
IMAP / filesystem operations. Claude orchestrates the iteration: list new messages,
extract capture info from each subject, save attachments, persist state.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKClient,
    create_sdk_mcp_server,
    tool,
)

from ..config import Config
from ..state import read_state, write_state
from ..tools import imap_tools as imap
from ..tools.photo_io import save_photo
from ..tools.subject_parser import fallback_from_date, parse_subject

log = logging.getLogger("mail_ingestor")

_SYSTEM_PROMPT = """You are the mail-ingestor agent.

Your job each iteration:
1. Call list_unprocessed_messages to get new messages (already sorted by UID ascending).
2. For each message, in order:
   a. Call extract_capture_info with its subject and date.
   b. Call save_attachments with the returned (uid, date_bucket, camera_slug, time_prefix).
3. After processing all messages, call commit_state with the highest UID and its capture datetime.
4. If list_unprocessed_messages returns an empty list, do nothing and stop.

Rules:
- Process messages strictly in UID order.
- Never skip a message; never reprocess.
- Always commit_state at the end if you processed at least one message.
- Reply with one short sentence summarising what you did, then stop.
"""


class MailIngestor:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.state_path = cfg.state_dir / "mail-ingestor.state.json"
        # Per-iteration scratch: maps uid -> (FetchedMessage, ParsedSubject)
        self._batch: dict[int, tuple[imap.FetchedMessage, Any]] = {}

    # ------------------------------------------------------------------ state
    def _load_state(self) -> tuple[int, str | None]:
        s = read_state(self.state_path)
        return int(s.get("last_processed_uid", 0)), s.get("last_processed_datetime")

    def _save_state(self, uid: int, captured_iso: str) -> None:
        write_state(
            self.state_path,
            {"last_processed_uid": uid, "last_processed_datetime": captured_iso},
        )

    # ------------------------------------------------------------------ tools
    def _build_tools(self):
        agent = self

        @tool(
            "list_unprocessed_messages",
            "List new IMAP messages above the last processed UID. "
            "Returns [{uid, subject, date_iso, attachment_count}].",
            {},
        )
        async def list_unprocessed_messages(args: dict) -> dict:
            last_uid, _ = agent._load_state()
            agent._batch.clear()
            try:
                fetched = list(
                    imap.fetch_new(
                        host=agent.cfg.imap_host,
                        port=agent.cfg.imap_port,
                        user=agent.cfg.imap_user,
                        password=agent.cfg.imap_password,
                        folder=agent.cfg.imap_folder,
                        since_uid=last_uid,
                    )
                )
            except Exception as e:
                log.exception("IMAP fetch failed")
                return {
                    "content": [{"type": "text", "text": json.dumps({"error": str(e)})}],
                    "is_error": True,
                }
            summary = []
            for m in fetched:
                agent._batch[m.uid] = (m, None)
                summary.append(
                    {
                        "uid": m.uid,
                        "subject": m.subject,
                        "date_iso": m.date.isoformat() if m.date else None,
                        "attachment_count": len(m.attachments),
                    }
                )
            return {"content": [{"type": "text", "text": json.dumps(summary)}]}

        @tool(
            "extract_capture_info",
            "Parse capture datetime + camera id from a subject. "
            "Falls back to the e-mail Date header on regex miss. "
            "Returns {date_bucket, camera_slug, time_prefix, captured_at_iso}.",
            {"uid": int, "subject": str, "date_iso": str},
        )
        async def extract_capture_info(args: dict) -> dict:
            uid = int(args["uid"])
            subject = args.get("subject", "")
            date_iso = args.get("date_iso") or ""

            parsed = parse_subject(subject)
            if parsed is None and date_iso:
                try:
                    parsed = fallback_from_date(datetime.fromisoformat(date_iso))
                    log.warning("uid=%s subject did not match regex; using Date header", uid)
                except ValueError:
                    pass
            if parsed is None:
                return {
                    "content": [
                        {"type": "text", "text": json.dumps({"error": "unparseable"})}
                    ],
                    "is_error": True,
                }

            # remember the parse for save_attachments
            if uid in agent._batch:
                msg, _ = agent._batch[uid]
                agent._batch[uid] = (msg, parsed)

            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "date_bucket": parsed.date_bucket,
                                "camera_slug": parsed.camera_slug,
                                "time_prefix": parsed.time_prefix,
                                "captured_at_iso": parsed.captured_at.isoformat(),
                            }
                        ),
                    }
                ]
            }

        @tool(
            "save_attachments",
            "Save all image attachments of the given UID under the configured fotopasca dir.",
            {"uid": int},
        )
        async def save_attachments(args: dict) -> dict:
            uid = int(args["uid"])
            entry = agent._batch.get(uid)
            if entry is None:
                return {
                    "content": [{"type": "text", "text": json.dumps({"error": "uid not in batch"})}],
                    "is_error": True,
                }
            msg, parsed = entry
            if parsed is None:
                return {
                    "content": [{"type": "text", "text": json.dumps({"error": "extract_capture_info not called first"})}],
                    "is_error": True,
                }
            saved = []
            for att in msg.attachments:
                path = save_photo(agent.cfg.fotopasca_dir, parsed, att.filename, att.payload)
                saved.append(path.as_posix())
            log.info("uid=%s saved %d attachment(s)", uid, len(saved))
            return {"content": [{"type": "text", "text": json.dumps({"saved": saved})}]}

        @tool(
            "commit_state",
            "Persist the highest processed UID and its capture datetime to disk.",
            {"uid": int, "captured_at_iso": str},
        )
        async def commit_state(args: dict) -> dict:
            uid = int(args["uid"])
            iso = args["captured_at_iso"]
            agent._save_state(uid, iso)
            log.info("state committed: uid=%s captured_at=%s", uid, iso)
            return {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}

        return [
            list_unprocessed_messages,
            extract_capture_info,
            save_attachments,
            commit_state,
        ]

    # ------------------------------------------------------------------ run
    async def run_once(self) -> None:
        tools = self._build_tools()
        server = create_sdk_mcp_server(name="ingestor", version="1.0.0", tools=tools)
        options = ClaudeAgentOptions(
            system_prompt=_SYSTEM_PROMPT,
            mcp_servers={"ingestor": server},
            allowed_tools=[
                "mcp__ingestor__list_unprocessed_messages",
                "mcp__ingestor__extract_capture_info",
                "mcp__ingestor__save_attachments",
                "mcp__ingestor__commit_state",
            ],
            model=self.cfg.detect_model,
        )
        async with ClaudeSDKClient(options=options) as client:
            await client.query(
                "Process all new mail now. Use the tools as instructed in the system prompt."
            )
            async for _ in client.receive_response():
                # we just drain the response stream; tool calls happen inside the SDK
                pass

    async def run_forever(self, stop: asyncio.Event) -> None:
        log.info(
            "starting; poll every %ss, folder=%s",
            self.cfg.mail_poll_interval_seconds,
            self.cfg.imap_folder,
        )
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                log.exception("iteration failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.cfg.mail_poll_interval_seconds)
            except asyncio.TimeoutError:
                pass
        log.info("stopped")
