"""Validate the ReviewLens taxonomy v1 JSONL interchange format."""

import argparse
import json
import re
import sys
from pathlib import Path

SCHEMA_VERSION = "1.0"
_POLARITY = ("positive", "negative", "mixed", "neutral")
_ASPECT_POLARITY = (*_POLARITY, "not_mentioned")
LABEL_VALUES = {
    "sentiment": _POLARITY,
    "contains_negative": (True, False),
    "quality": _ASPECT_POLARITY,
    "size": ("fits", "runs_small", "runs_large", "mixed", "neutral", "not_mentioned"),
    "completeness": ("complete", "incomplete", "wrong", "mixed", "neutral", "not_mentioned"),
    "delivery": _ASPECT_POLARITY,
    "packaging": _ASPECT_POLARITY,
}
_METHODS = {"unannotated", "weak_rating", "weak_rules", "synthetic_llm", "llm", "human"}
_RECORD_FIELDS = {"id", "source", "product_id", "category", "text", "rating", "labels", "evidence", "metadata"}
_GROUP_FIELDS = ("duplicate_group_id", "template_id")
_METADATA_FIELDS = {"schema_version", "annotation_method", "human_verified", "review_notes", *_GROUP_FIELDS}
_IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")


def _is_identifier(value: object) -> bool:
    return isinstance(value, str) and _IDENTIFIER.fullmatch(value) is not None


def _metadata_errors(metadata: object, has_labels: bool) -> list[str]:
    if not isinstance(metadata, dict):
        return ["metadata must be an object"]
    errors = []
    if metadata.keys() - _METADATA_FIELDS:
        errors.append("metadata contains unknown fields")
    for field in _GROUP_FIELDS:
        if metadata.get(field) is not None and not _is_identifier(metadata[field]):
            errors.append(f"metadata.{field} must be an identifier or null")
    if metadata.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"metadata.schema_version must be {SCHEMA_VERSION}")
    method = metadata.get("annotation_method")
    if not isinstance(method, str) or method not in _METHODS:
        errors.append("metadata.annotation_method is missing or unknown")
    elif method == "unannotated" and has_labels:
        errors.append("unannotated records cannot have concrete labels")
    verified = metadata.get("human_verified")
    if not isinstance(verified, bool):
        errors.append("metadata.human_verified must be a boolean")
    elif verified and (method != "human" or not has_labels):
        errors.append("human verification requires method human and a concrete label")
    notes = metadata.get("review_notes", {})
    if not isinstance(notes, dict) or any(
        key not in LABEL_VALUES or not isinstance(reason, str) or not reason.strip()
        for key, reason in notes.items()
    ):
        errors.append("metadata.review_notes must map label names to nonempty reasons")
    return errors


def _evidence_errors(evidence: object, labels: dict, text: str) -> list[str]:
    if not isinstance(evidence, dict):
        return ["evidence must be an object"]
    errors = []
    for head, spans in evidence.items():
        if head not in LABEL_VALUES:
            errors.append("evidence contains an unknown label name")
            continue
        if not isinstance(spans, list) or not spans:
            errors.append(f"evidence.{head} must be a nonempty array")
            continue
        if labels.get(head) in (None, "not_mentioned"):
            errors.append(f"evidence.{head} requires an annotated mention")
        for index, span in enumerate(spans):
            field = f"evidence.{head}[{index}]"
            if not isinstance(span, dict) or span.keys() != {"start", "end", "text"}:
                errors.append(f"{field} must have start, end and text")
                continue
            start, end, quote = span["start"], span["end"], span["text"]
            if type(start) is not int or type(end) is not int or not (0 <= start < end <= len(text)):
                errors.append(f"{field} has invalid Unicode offsets")
            elif not isinstance(quote, str) or not quote.strip() or text[start:end] != quote:
                errors.append(f"{field} must match the exact text slice")
    return errors


def validate_record(record: object) -> list[str]:
    """Return structural errors without exposing input texts or IDs."""
    if not isinstance(record, dict):
        return ["record must be an object"]
    errors = []
    if record.keys() - _RECORD_FIELDS:
        errors.append("record contains unknown fields")
    for name in ("id", "source"):
        if not _is_identifier(record.get(name)):
            errors.append(f"{name} must be a nonempty identifier")
    product = record.get("product_id")
    if product is not None and not _is_identifier(product):
        errors.append("product_id must be an identifier or null")
    category = record.get("category")
    if category is not None and (not isinstance(category, str) or not category.strip()):
        errors.append("category must be a nonempty string or null")
    rating = record.get("rating")
    if rating is not None and (type(rating) is not int or not 1 <= rating <= 5):
        errors.append("rating must be an integer from 1 to 5 or null")

    text = record.get("text")
    if not isinstance(text, str):
        errors.append("text must be a string")
    labels = record.get("labels", {})
    if not isinstance(labels, dict):
        errors.append("labels must be an object")
        labels = {}
    for head, value in labels.items():
        if head not in LABEL_VALUES:
            errors.append("labels contains an unknown label name")
        elif value is not None and (
            (type(value) is not bool if head == "contains_negative" else not isinstance(value, str))
            or value not in LABEL_VALUES[head]
        ):
            errors.append(f"labels.{head} has an invalid value")

    has_labels = any(value is not None for value in labels.values())
    if isinstance(text, str):
        if not text.strip() and has_labels:
            errors.append("blank text cannot have concrete labels")
        errors.extend(_evidence_errors(record.get("evidence", {}), labels, text))
    errors.extend(_metadata_errors(record.get("metadata"), has_labels))
    return errors


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise ValueError("nonfinite JSON constant")


def validated_lines(path: Path):
    seen = set()
    with path.open("rb") as stream:
        for number, line in enumerate(stream, start=1):
            try:
                record = json.loads(
                    line.decode("utf-8-sig" if number == 1 else "utf-8"),
                    object_pairs_hook=_unique_object,
                    parse_constant=_reject_constant,
                )
            except (ValueError, RecursionError):
                yield number, None, ["invalid UTF-8 or JSON object syntax"]
                continue
            errors = validate_record(record)
            if isinstance(record, dict) and _is_identifier(record.get("id")):
                record_id = record["id"]
                if record_id in seen:
                    errors.append("duplicate record id")
                seen.add(record_id)
            yield number, record, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", type=Path)
    args = parser.parse_args(argv)
    total = invalid = 0
    try:
        for total, _, errors in validated_lines(args.jsonl):
            if errors:
                invalid += 1
                for error in errors:
                    print(f"line {total}: {error}", file=sys.stderr)
    except OSError as exc:
        print(f"Cannot read JSONL (OS error {exc.errno}).", file=sys.stderr)
        return 2
    print(f"Records: {total}; valid: {total - invalid}; invalid: {invalid}")
    if not total:
        print("JSONL file has no records.", file=sys.stderr)
    return int(not total or bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
