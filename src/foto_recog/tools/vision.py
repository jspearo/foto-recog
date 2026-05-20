"""Claude vision call: 'is there human activity in this photo?'"""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
from dataclasses import dataclass
from pathlib import Path

from anthropic import Anthropic

log = logging.getLogger(__name__)

_SYSTEM = (
    "You are a wildlife-camera reviewer. You receive one image. "
    "Decide whether a HUMAN (or human-attributable activity such as a vehicle, "
    "hand, clothing, tool, or person silhouette) is visible. Animals alone are "
    "NOT human activity. Reply ONLY with strict JSON, no prose, no markdown: "
    '{"human": <bool>, "confidence": <number 0..1>, "reason": "<short>"}.'
)


@dataclass
class Verdict:
    human: bool | None  # None == unknown / parse failure
    confidence: float
    reason: str
    raw: str


def classify_photo(api_key: str, model: str, photo: Path) -> Verdict:
    mime, _ = mimetypes.guess_type(photo.name)
    if not mime or not mime.startswith("image/"):
        mime = "image/jpeg"
    b64 = base64.standard_b64encode(photo.read_bytes()).decode("ascii")

    client = Anthropic(api_key=api_key)
    resp = client.messages.create(
        model=model,
        max_tokens=200,
        temperature=0,
        system=_SYSTEM,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": mime, "data": b64},
                    },
                    {"type": "text", "text": "Classify this image."},
                ],
            }
        ],
    )
    raw = "".join(block.text for block in resp.content if getattr(block, "type", "") == "text").strip()

    try:
        # Strip code fences if the model wraps the JSON despite instructions.
        cleaned = raw
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
            cleaned = cleaned.strip()
        data = json.loads(cleaned)
        return Verdict(
            human=bool(data["human"]),
            confidence=float(data.get("confidence", 0.0)),
            reason=str(data.get("reason", "")),
            raw=raw,
        )
    except (ValueError, KeyError, TypeError) as e:
        log.warning("classify_photo: JSON parse failed for %s: %s | raw=%r", photo, e, raw)
        return Verdict(human=None, confidence=0.0, reason=f"parse_error: {e}", raw=raw)
