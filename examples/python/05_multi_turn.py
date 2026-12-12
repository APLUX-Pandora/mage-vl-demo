#!/usr/bin/env python3
"""Multi-turn DynamicCache conversation with context query, trim, reset, and re-seed."""
import os

from pandora_mage_vl import DynamicCache, LanguageModel

MODEL_DIR = os.environ.get("MAGE_VL_MODELS", "models")


def trim_oldest_turns(turns: list[tuple[str, str]], turn_tokens: list[int], drop_fraction: float = 0.5) -> list[tuple[str, str]]:
    """Drop the oldest turns until roughly `drop_fraction` of turn tokens are freed."""
    target = sum(turn_tokens) * drop_fraction
    freed = 0
    drop = 0
    while drop < len(turns) - 1 and freed < target:
        freed += turn_tokens[drop]
        drop += 1
    return turns[drop:]


with LanguageModel.from_pretrained(MODEL_DIR) as model, DynamicCache() as cache:
    print(f"cache_reset={model.capabilities['cache_reset']}")
    system_prompt = "You are a concise assistant. Follow instructions strictly."
    prompts = [
        "My name is Alice and my favorite city is KYOTO. Reply only ACK.",
        "Remember that my secret word is ORCHID. Reply only ACK.",
        "Remember that my lucky number is 7391. Reply only ACK.",
    ]
    history: list[tuple[str, str]] = []

    print("--- Phase 1: cached multi-turn conversation ---")
    for idx, prompt in enumerate(prompts, 1):
        msgs = [{"role": "user", "content": prompt}]
        if idx == 1:
            msgs = [{"role": "system", "content": system_prompt}] + msgs
        result = model.generate(msgs, past_key_values=cache, max_new_tokens=32, do_sample=False)
        history.append((prompt, result.text))
        info = cache.query()
        assert info["system_tokens"] + sum(info["turn_tokens"]) == info["logical_history_tokens"]
        print(
            f"turn {idx}: reply={result.text!r} "
            f"system_tokens={info['system_tokens']} turn_tokens={info['turn_tokens']} "
            f"remaining_tokens={info['remaining_tokens']}"
        )

    recall = model.generate(
        [{"role": "user", "content": "What is my secret word? Reply only the word."}],
        past_key_values=cache,
        max_new_tokens=16,
        do_sample=False,
    )
    print(f"cached recall (secret word): {recall.text!r}")

    print("--- Phase 2: trim oldest turns, reset KV, and re-seed kept history ---")
    before_trim = cache.query()
    kept_turns = trim_oldest_turns(history, before_trim["turn_tokens"], drop_fraction=0.5)
    print(f"kept {len(kept_turns)}/{len(history)} recent turns")

    cache.reset()
    after_reset = cache.query()
    print(
        f"after reset: turns={after_reset['turns']} "
        f"system_tokens={after_reset['system_tokens']} "
        f"remaining_tokens={after_reset['remaining_tokens']}"
    )

    seeded_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for user_text, assistant_text in kept_turns:
        seeded_messages.append({"role": "user", "content": user_text})
        seeded_messages.append({"role": "assistant", "content": assistant_text})
    seeded_messages.append(
        {
            "role": "user",
            "content": "What is my favorite city? If I have not told you in this conversation, reply only UNKNOWN.",
        }
    )
    r_dropped = model.generate(seeded_messages, past_key_values=cache, max_new_tokens=32, do_sample=False)
    print(f"ask trimmed fact (city): {r_dropped.text!r}")

    r_kept = model.generate(
        [{"role": "user", "content": "What is my lucky number? Reply only the number."}],
        past_key_values=cache,
        max_new_tokens=16,
        do_sample=False,
    )
    print(f"ask kept fact (lucky number): {r_kept.text!r}")
