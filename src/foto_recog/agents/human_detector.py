"""Agent 2: human-detector.

Each loop iteration spins up a Claude Agent SDK session whose tools wrap the
filesystem scan, the vision classification, and the copy-to-humanactivity step.
Claude orchestrates: list unprocessed photos, classify each, act on the verdict,
and commit state.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKClient,
    create_sdk_mcp_server,
    tool,
)

from ..config import Config
from ..state import read_state, write_state
from ..tools.photo_io import (
    copy_to_humanactivity,
    list_photos,
    relpath,
    write_sidecar,
)
from ..tools.vision import classify_photo

log = logging.getLogger("human_detector")

_SYSTEM_PROMPT = """You are the human-detector agent.

Your job each iteration:
1. Call list_unprocessed_photos. It returns relative paths in ascending order.
2. For each relpath, in order:
   a. Call classify_photo(relpath).
   b. Call act_on_verdict(relpath, human, confidence, reason) with the result.
   c. Call commit_state(relpath) so progress survives a crash.
3. If list_unprocessed_photos returns an empty list, stop immediately.

Rules:
- Process photos strictly in the order returned.
- Never skip a photo; never revisit one already processed.
- Commit state after every photo, not just at the end.
- Reply with one short sentence summarising what you did, then stop.
"""


class HumanDetector:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.state_path = cfg.state_dir / "human-detector.state.json"

    # ------------------------------------------------------------------ state
    def _last_relpath(self) -> str | None:
        return read_state(self.state_path).get("last_processed_relpath")

    def _save_state(self, rel: str) -> None:
        write_state(self.state_path, {"last_processed_relpath": rel})

    # ------------------------------------------------------------------ tools
    def _build_tools(self):
        agent = self

        @tool(
            "list_unprocessed_photos",
            "List photos under the fotopasca dir that have not yet been classified, "
            "sorted ascending by (directory, filename). Returns a JSON list of relpaths.",
            {},
        )
        async def list_unprocessed_photos(args: dict) -> dict:
            base = agent.cfg.fotopasca_dir
            last = agent._last_relpath()
            paths = list_photos(base)
            rels = [relpath(base, p) for p in paths]
            if last is not None:
                rels = [r for r in rels if r > last]
            return {"content": [{"type": "text", "text": json.dumps(rels)}]}

        @tool(
            "classify_photo",
            "Run Claude vision on the photo and return {human, confidence, reason}. "
            "A null `human` means the model output failed to parse; treat as unknown.",
            {"relpath": str},
        )
        async def classify_photo_tool(args: dict) -> dict:
            rel = args["relpath"]
            photo = agent.cfg.fotopasca_dir / rel
            if not photo.exists():
                return {
                    "content": [{"type": "text", "text": json.dumps({"error": "not found"})}],
                    "is_error": True,
                }
            # Run the blocking SDK call in a thread so we don't stall the event loop.
            verdict = await asyncio.to_thread(
                classify_photo,
                agent.cfg.anthropic_api_key,
                agent.cfg.detect_model,
                photo,
            )
            payload = {
                "human": verdict.human,
                "confidence": verdict.confidence,
                "reason": verdict.reason,
            }
            log.info("classified relpath=%s -> %s", rel, payload)
            return {"content": [{"type": "text", "text": json.dumps(payload)}]}

        @tool(
            "act_on_verdict",
            "If human is true AND confidence >= threshold, copy the photo to "
            "humanactivity/<YYYYMMDD>/ and write a verdict sidecar. "
            "If human is null (unknown), write a sidecar only (no copy) and never re-scan. "
            "If human is false, do nothing.",
            {"relpath": str, "human": bool, "confidence": float, "reason": str},
        )
        async def act_on_verdict(args: dict) -> dict:
            rel = args["relpath"]
            human = args.get("human")
            confidence = float(args.get("confidence", 0.0))
            reason = str(args.get("reason", ""))
            src = agent.cfg.fotopasca_dir / rel
            verdict = {
                "relpath": rel,
                "human": human,
                "confidence": confidence,
                "reason": reason,
                "model": agent.cfg.detect_model,
                "threshold": agent.cfg.human_confidence_threshold,
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
            }

            if human is None:
                # Unknown -> terminal. Park sidecar next to the source photo so it's
                # auditable but never re-scanned.
                side = write_sidecar(src, {**verdict, "outcome": "unknown_no_copy"})
                log.warning("unknown verdict, sidecar=%s", side)
                return {"content": [{"type": "text", "text": json.dumps({"outcome": "unknown"})}]}

            if human and confidence >= agent.cfg.human_confidence_threshold:
                dest = copy_to_humanactivity(
                    src, agent.cfg.fotopasca_dir, agent.cfg.humanactivity_dir
                )
                write_sidecar(dest, {**verdict, "outcome": "copied", "copied_to": dest.as_posix()})
                log.info("copied %s -> %s", rel, dest)
                return {
                    "content": [
                        {"type": "text", "text": json.dumps({"outcome": "copied", "dest": dest.as_posix()})}
                    ]
                }

            log.info("not human (or below threshold): %s", rel)
            return {"content": [{"type": "text", "text": json.dumps({"outcome": "skipped"})}]}

        @tool(
            "commit_state",
            "Persist the relpath as the most recently processed photo.",
            {"relpath": str},
        )
        async def commit_state(args: dict) -> dict:
            agent._save_state(args["relpath"])
            return {"content": [{"type": "text", "text": json.dumps({"ok": True})}]}

        return [
            list_unprocessed_photos,
            classify_photo_tool,
            act_on_verdict,
            commit_state,
        ]

    # ------------------------------------------------------------------ run
    async def run_once(self) -> None:
        tools = self._build_tools()
        server = create_sdk_mcp_server(name="detector", version="1.0.0", tools=tools)
        options = ClaudeAgentOptions(
            system_prompt=_SYSTEM_PROMPT,
            mcp_servers={"detector": server},
            allowed_tools=[
                "mcp__detector__list_unprocessed_photos",
                "mcp__detector__classify_photo",
                "mcp__detector__act_on_verdict",
                "mcp__detector__commit_state",
            ],
            model=self.cfg.detect_model,
        )
        async with ClaudeSDKClient(options=options) as client:
            await client.query(
                "Classify all unprocessed photos now. Use the tools as instructed."
            )
            async for _ in client.receive_response():
                pass

    async def run_forever(self, stop: asyncio.Event) -> None:
        log.info(
            "starting; poll every %ss, threshold=%.2f, model=%s",
            self.cfg.detect_poll_interval_seconds,
            self.cfg.human_confidence_threshold,
            self.cfg.detect_model,
        )
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                log.exception("iteration failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=self.cfg.detect_poll_interval_seconds)
            except asyncio.TimeoutError:
                pass
        log.info("stopped")
