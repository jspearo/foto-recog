"""IMAP source wrapper. Yields new messages strictly above a known UID."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterator

from imap_tools import MailBox, MailMessage, AND


@dataclass
class Attachment:
    filename: str
    content_type: str
    payload: bytes


@dataclass
class FetchedMessage:
    uid: int
    subject: str
    date: datetime
    attachments: list[Attachment]


def _is_image(att) -> bool:
    ct = (att.content_type or "").lower()
    if ct.startswith("image/"):
        return True
    name = (att.filename or "").lower()
    return name.endswith((".jpg", ".jpeg", ".png"))


def fetch_new(
    host: str,
    port: int,
    user: str,
    password: str,
    folder: str,
    since_uid: int,
) -> Iterator[FetchedMessage]:
    """Yield messages with UID strictly greater than `since_uid`, ascending."""
    with MailBox(host, port=port).login(user, password, initial_folder=folder) as mb:
        # Server-side UID filter: >since_uid
        uid_query = AND(uid=f"{since_uid + 1}:*") if since_uid > 0 else AND(all=True)
        msgs: list[MailMessage] = list(mb.fetch(uid_query, mark_seen=False))
        # Defensive client-side filter: some servers include since_uid itself.
        msgs = [m for m in msgs if int(m.uid) > since_uid]
        msgs.sort(key=lambda m: int(m.uid))
        for m in msgs:
            atts = [
                Attachment(
                    filename=a.filename or "photo.jpg",
                    content_type=a.content_type or "application/octet-stream",
                    payload=a.payload,
                )
                for a in m.attachments
                if _is_image(a)
            ]
            yield FetchedMessage(
                uid=int(m.uid),
                subject=m.subject or "",
                date=m.date,
                attachments=atts,
            )
