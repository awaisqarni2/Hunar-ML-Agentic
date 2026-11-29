"""SFT stage for Hunar-LM: loss on assistant tokens only.

The full training loop runs on Kaggle. This module keeps the masking
rule in one tested place: system/user/context tokens are labels -100,
assistant tokens carry the loss.
"""


def assistant_only_labels(input_ids, assistant_start):
    return [-100] * assistant_start + list(input_ids[assistant_start:])
