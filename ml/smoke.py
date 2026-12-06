"""Check the local CPU encoder and a backward pass with synthetic inputs."""

import argparse
from pathlib import Path
from time import perf_counter

import torch
from transformers import AutoModel, AutoTokenizer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    args = parser.parse_args()

    torch.manual_seed(42)
    torch.set_num_threads(4)
    assert torch.version.cuda is None, "Expected a CPU-only PyTorch build"
    started = perf_counter()
    tokenizer = AutoTokenizer.from_pretrained(
        args.model_dir, local_files_only=True, trust_remote_code=False
    )
    encoder = AutoModel.from_pretrained(
        args.model_dir,
        local_files_only=True,
        trust_remote_code=False,
        use_safetensors=True,
        attn_implementation="sdpa",
        reference_compile=False,
    ).eval()
    print(f"Loaded {encoder.config.model_type} in {perf_counter() - started:.2f} s")
    assert encoder.config.model_type == "modernbert"
    assert tokenizer.is_fast and len(tokenizer) <= encoder.config.vocab_size

    samples = ["Хорошее качество ткани, но платье маломерит.", "Коробка порвана."]
    batch = tokenizer(samples, padding=True, truncation=True, max_length=128, return_tensors="pt")
    with torch.no_grad():
        states = encoder(**batch).last_hidden_state
        assert states.shape == (*batch.input_ids.shape, encoder.config.hidden_size)
        assert torch.isfinite(states).all()
        mask = batch.attention_mask.unsqueeze(-1)
        features = (states * mask).sum(dim=1) / mask.sum(dim=1)

    head = torch.nn.Linear(encoder.config.hidden_size, 1)
    optimizer = torch.optim.AdamW(head.parameters())
    loss = torch.nn.functional.binary_cross_entropy_with_logits(
        head(features).squeeze(-1), torch.ones(len(samples))
    )
    loss.backward()
    gradient = head.weight.grad
    assert gradient is not None and torch.isfinite(gradient).all() and gradient.abs().sum() > 0
    optimizer.step()
    print(f"CPU forward and frozen-encoder head update OK, shape={tuple(states.shape)}")

    with torch.inference_mode():
        for batch_size in (4, 8):
            batch = tokenizer(
                samples * (batch_size // 2), padding=True, max_length=128,
                truncation=True, return_tensors="pt",
            )
            encoder(**batch)
            for count in (100, 1000):
                started = perf_counter()
                for offset in range(0, count, batch_size):
                    remaining = count - offset
                    encoder(**{key: value[:remaining] for key, value in batch.items()})
                print(f"{count} pretokenized reviews, batch={batch_size}: {perf_counter() - started:.2f} s")


if __name__ == "__main__":
    main()
