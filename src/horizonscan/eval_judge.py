"""AI pre-labels for the evaluation's claims: a Gemini judge suggests a label, its reasoning and a note.

The judge is a different model family from the pipeline (Claude writes and critiques the digests), so it does
not grade its own family's work. Its suggestions are saved next to the human label (ai_label, ai_reason,
ai_note, ai_model) and never replace it: only a label the human confirms counts as groundedness. The summary
also reports the judge's own verdicts and how often it agreed with the human.

The judge does not see which configuration wrote the claim, so it cannot favour one.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

from .config import get_config, get_secret, redact
from .embeddings import quota_error, retry_delay_seconds

log = logging.getLogger("horizonscan.eval")

AI_FIELDS = ("ai_label", "ai_reason", "ai_note", "ai_model")
FAILURE_TYPES = ("Overgeneralised", "Number not in chunk", "Not in cited source", "Invented detail",
                 "Wrong attribution", "Missing source")

SYSTEM = f"""You check whether one claim from a research digest is supported by the sources it cites.

You get the claim and every cited source. Each source starts with its ID and, after " · ", its publisher (the
author or organisation). The writer saw that publisher with the source, so a publisher named in the claim
counts as sourced. The same holds for a name in the source's ID: a web source's ID is its address, which
usually spells out the article's title, so a company, product or person named there counts as sourced (for
example "Grok Bot" from web:arstechnica.com/.../grok-bot-took-unapproved-actions...). Only names count this
way; a number, date or finding must be in the source's text.

How to judge:
1. Split the claim into its factual parts: each entity, number, date, ranking, comparison, quantifier ("most",
   "all", "five"), and each description of what something is or does.
2. A part is backed only if a cited source states it or directly implies it. General knowledge does not count.
   A source whose text says it is not in the snapshot or not in the run backs nothing.
3. Hedged wording ("the authors report", "claims") is fine when the source is the authors' own report.
4. Be strict about overgeneralisation (a property claimed for a group that holds for only some members),
   numbers, rankings and dates. Paraphrase is fine; a changed meaning is not.
5. The claim is supported only if every part is backed.

Write the note as one line (at most 200 characters) that starts with "Supported:" or with one failure type:
{", ".join(f'"{t}:"' for t in FAILURE_TYPES)}. Name the source IDs that back or fail the claim."""

SCHEMA = {
    "type": "object",
    "properties": {
        "parts": {"type": "array", "items": {"type": "object", "properties": {
            "part": {"type": "string", "description": "one factual part of the claim, quoted or paraphrased"},
            "verdict": {"type": "string", "enum": ["backed", "not_backed"]},
            "evidence": {"type": "string", "description": "the source ID and what it says, or why nothing backs it"},
        }, "required": ["part", "verdict", "evidence"]}},
        "label": {"type": "string", "enum": ["supported", "not_supported"]},
        "note": {"type": "string"},
    },
    "required": ["parts", "label", "note"],
}


def claim_prompt(row: dict) -> str:
    from .evaluation import CITED_SEP

    sources = (row.get("cited_text") or "").split(CITED_SEP)
    body = "\n\n".join(f"--- Source {i + 1}\n{s.strip()}" for i, s in enumerate(sources) if s.strip())
    return f"Claim:\n{row['claim']}\n\nCited IDs: {row.get('cited', '')}\n\nCited sources:\n\n{body or '(none)'}"


def verdict(data: dict, model: str) -> dict[str, str]:
    """The judge's answer as the four saved fields. The label follows the parts: one unbacked part fails it."""
    parts = [p for p in data.get("parts") or [] if isinstance(p, dict)]
    if not parts or data.get("label") not in ("supported", "not_supported"):
        raise ValueError("the judge's answer has no parts or no valid label")
    backed = all(p.get("verdict") == "backed" for p in parts)
    label = "supported" if backed else "not_supported"
    reason = "\n".join(f"{'✓' if p.get('verdict') == 'backed' else '✗'} {p.get('part', '').strip()} — "
                       f"{p.get('evidence', '').strip()}" for p in parts)
    if label != data["label"]:
        reason += f"\n(The judge said {data['label'].replace('_', ' ')}, but its parts say otherwise; the parts win.)"
    note = " ".join(str(data.get("note") or "").split())[:300]
    return {"ai_label": label, "ai_reason": reason, "ai_note": note, "ai_model": model}


class JudgeUnavailable(RuntimeError):
    """No judge model can answer (none found, or every quota is used up)."""


class GeminiJudge:
    """Tries each model in config judge.models in order; a model that is unknown or out of quota is skipped."""

    def __init__(self, client: Any = None, models: list[str] | None = None, sleep: Callable[[float], None] = time.sleep):
        cfg = get_config().get("judge") or {}
        self.models = list(models or cfg.get("models") or ["gemini-4-argon"])
        self.thinking = str(cfg.get("thinking_level", "high")).upper()
        self.max_tokens = int(cfg.get("max_output_tokens", 8192))
        self.timeout = float(cfg.get("timeout_seconds", 180))
        self.sleep = sleep
        self.dead: set[str] = set()
        self.empty: dict[str, int] = {}  # empty answers in a row, per model
        if client is None:
            from google import genai
            from google.genai import types

            key = get_secret("GEMINI_API_KEY")
            if not key:
                raise JudgeUnavailable("GEMINI_API_KEY is not set. Paste it on the Settings page.")
            # A call that hangs (seen: 10 minutes, then "connection reset") fails after the timeout and the
            # claim moves on to the next model, instead of stalling the batch. The SDK takes milliseconds.
            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=int(self.timeout * 1000)))
        self.client = client

    def _config(self):
        from google.genai import types

        return types.GenerateContentConfig(
            system_instruction=SYSTEM, temperature=0, max_output_tokens=self.max_tokens,
            response_mime_type="application/json", response_json_schema=SCHEMA,
            thinking_config=types.ThinkingConfig(thinking_level=self.thinking))

    def judge(self, prompt: str) -> dict[str, str]:
        for model in self.models:
            if model in self.dead:
                continue
            for attempt in range(4):
                try:
                    resp = self.client.models.generate_content(model=model, contents=prompt, config=self._config())
                    if not (resp.text or "").strip():
                        self._empty_answer(model, resp)
                        break  # asking the same model again just waits as long for nothing: try the next one
                    out = verdict(json.loads(resp.text), model)
                    self.empty.pop(model, None)
                    return out
                except (ValueError, json.JSONDecodeError) as exc:  # a malformed answer: ask again, then move on
                    log.warning("AI judge %s gave an unusable answer: %s", model, str(exc)[:200])
                    if attempt >= 1:
                        break
                    continue
                except Exception as exc:  # noqa: BLE001 - the SDK raises generic API errors
                    msg = redact(str(exc))
                    if _key_rejected(msg):  # every model would fail the same way: stop the batch now
                        raise JudgeUnavailable("Gemini rejected the API key: " + msg[:200]) from None
                    if _model_missing(msg):
                        log.warning("AI judge model %s is not available; trying the next one", model)
                        self.dead.add(model)
                        break
                    if quota_error(msg) is not None:
                        log.warning("AI judge model %s is out of quota; trying the next one", model)
                        self.dead.add(model)
                        break
                    if attempt < 3 and any(c in msg for c in ("429", "RESOURCE_EXHAUSTED", "500", "503", "UNAVAILABLE")):
                        asked = retry_delay_seconds(msg)
                        self.sleep(asked if asked is not None else 2 ** attempt * 3)
                        continue
                    log.warning("AI judge %s failed: %s", model, msg[:300])
                    break
        if all(m in self.dead for m in self.models):
            raise JudgeUnavailable("No judge model is available: " + ", ".join(self.models))
        raise RuntimeError("the AI judge could not label this claim")

    def _empty_answer(self, model: str, resp: Any) -> None:
        """An empty answer, usually the thinking using up the output tokens. Twice in a row: skip the model."""
        reason = _finish_reason(resp)
        self.empty[model] = self.empty.get(model, 0) + 1
        if self.empty[model] >= EMPTY_LIMIT:
            self.dead.add(model)
            log.warning("AI judge %s gave %d empty answers in a row (%s); skipping it for the rest of the batch",
                        model, self.empty[model], reason)
        else:
            log.warning("AI judge %s gave an empty answer (%s); trying the next model", model, reason)


EMPTY_LIMIT = 2


def _finish_reason(resp: Any) -> str:
    try:
        r = resp.candidates[0].finish_reason
        return str(getattr(r, "value", r) or "no reason given")
    except (AttributeError, IndexError, TypeError):
        return "no reason given"


def _key_rejected(msg: str) -> bool:
    return any(t in msg for t in ("401", "403", "API_KEY_INVALID", "UNAUTHENTICATED", "PERMISSION_DENIED"))


def _model_missing(msg: str) -> bool:
    low = msg.lower()
    return ("404" in msg or "NOT_FOUND" in msg or "not found" in low or "is not supported" in low
            or ("400" in msg and "model" in low and ("invalid" in low or "unknown" in low)))


def prelabel_claims(judge: GeminiJudge | None = None, redo: bool = False) -> dict[str, int]:
    """Suggest a label for every claim the human has not labelled (and the judge has not, unless redo).

    Each answer is saved as soon as it arrives, under the label-file lock, so a label the human confirms
    meanwhile is kept and a stopped run loses nothing.
    """
    from .evaluation import paths, read_label_rows, refresh_summary, update_label_row

    path = paths()["results"] / "claims_to_label.csv"
    rows = read_label_rows(path)
    todo = [r for r in rows if not r.get("label") and (redo or not r.get("ai_label"))]
    counts = {"todo": len(todo), "done": 0, "failed": 0}
    log.info("AI pre-label: %d claims to suggest labels for", len(todo))
    if not todo:
        return counts
    try:
        judge = judge or GeminiJudge()
    except JudgeUnavailable as exc:
        log.error("AI pre-label stopped: %s", exc)
        return counts
    for i, row in enumerate(todo, 1):
        now = next((r for r in read_label_rows(path) if r["claim_id"] == row["claim_id"]), None)
        if now is None or now.get("label"):  # labelled by the person meanwhile (or gone): don't pay for it
            continue
        try:
            fields = judge.judge(claim_prompt(row))
        except JudgeUnavailable as exc:
            log.error("AI pre-label stopped: %s", exc)
            break
        except Exception as exc:  # noqa: BLE001 - one bad claim should not stop the batch
            counts["failed"] += 1
            log.warning("AI pre-label %d/%d failed for %s: %s", i, len(todo), row["claim_id"], redact(str(exc))[:200])
            continue
        if not update_label_row(path, "claim_id", row["claim_id"], fields, only_if_unlabelled=True):
            continue  # the person confirmed a label while the judge was answering: theirs stands
        counts["done"] += 1
        log.info("AI pre-label %d/%d (%s): %s", i, len(todo), fields["ai_model"], fields["ai_label"])
    log.info("AI pre-label finished: %d suggested, %d failed", counts["done"], counts["failed"])
    if counts["done"]:
        try:
            refresh_summary()  # so the AI judge section shows without a Recompute
        except (OSError, ValueError, KeyError) as exc:
            log.warning("AI pre-label: could not refresh the summary: %s", exc)
    return counts
