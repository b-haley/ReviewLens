"""Serve batches of review text over private local pipes for ReviewLens."""

import json
import sys
from pathlib import Path

from ml.inference import classify_batch, load_bundle


def main(directory: Path) -> None:
    tokenizer, model, config = load_bundle(directory)
    print(json.dumps({"ready": directory.name}), flush=True)
    for line in sys.stdin.buffer:
        texts = json.loads(line)
        if (not isinstance(texts, list) or not 1 <= len(texts) <= 16
                or any(not isinstance(text, str) or not text.strip() for text in texts)):
            raise ValueError("invalid review batch")
        result = classify_batch(texts, tokenizer, model, config["max_length"])
        print(json.dumps([
            {key: row[key] for key in ("labels", "uncertain", "truncated")} for row in result
        ]), flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
