"""Supervisor entry point.

Spawns both agents inside an asyncio.TaskGroup. Each agent is wrapped in a
restart loop with exponential backoff so a transient failure does not kill the
other agent. Ctrl+C triggers a cooperative shutdown.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from typing import Awaitable, Callable

from .agents.human_detector import HumanDetector
from .agents.mail_ingestor import MailIngestor
from .config import Config, load_config


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


async def _supervise(
    name: str,
    runner: Callable[[asyncio.Event], Awaitable[None]],
    stop: asyncio.Event,
) -> None:
    """Run `runner` with exponential-backoff restart on unhandled exceptions."""
    log = logging.getLogger(f"supervisor.{name}")
    backoff = 5
    while not stop.is_set():
        try:
            await runner(stop)
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("agent crashed; restart in %ss", backoff)
            try:
                await asyncio.wait_for(stop.wait(), timeout=backoff)
            except asyncio.TimeoutError:
                pass
            backoff = min(backoff * 2, 60)


def _install_signal_handlers(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()

    def _handle(sig: signal.Signals) -> None:
        logging.getLogger("supervisor").info("received %s; shutting down", sig.name)
        stop.set()

    # SIGINT works on every platform; SIGTERM only on POSIX with asyncio.
    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is None:
            continue
        try:
            loop.add_signal_handler(sig, _handle, sig)
        except NotImplementedError:
            # Windows: add_signal_handler is not implemented; fall back to default
            # KeyboardInterrupt handling for SIGINT.
            pass


async def _amain(cfg: Config) -> None:
    log = logging.getLogger("supervisor")
    log.info(
        "starting foto-recog; fotopasca=%s humanactivity=%s state=%s",
        cfg.fotopasca_dir,
        cfg.humanactivity_dir,
        cfg.state_dir,
    )

    ingestor = MailIngestor(cfg)
    detector = HumanDetector(cfg)
    stop = asyncio.Event()
    _install_signal_handlers(stop)

    try:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(_supervise("mail-ingestor", ingestor.run_forever, stop), name="mail-ingestor")
            tg.create_task(_supervise("human-detector", detector.run_forever, stop), name="human-detector")
    except* KeyboardInterrupt:
        stop.set()
    log.info("shutdown complete")


def main() -> int:
    try:
        cfg = load_config()
    except Exception as e:
        print(f"config error: {e}", file=sys.stderr)
        return 2
    _configure_logging(cfg.log_level)
    try:
        asyncio.run(_amain(cfg))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
