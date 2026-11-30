"""Hunar-LM model sizes.

These configs are plain data so the team can explain every number in
viva. The training script turns a config into a fresh HF Llama model;
no pretrained weights are loaded.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class HunarLMConfig:
    name: str
    vocab_size: int = 16384
    hidden_size: int = 512
    intermediate_size: int = 1408
    num_hidden_layers: int = 8
    num_attention_heads: int = 8
    num_key_value_heads: int = 4
    max_position_embeddings: int = 2048
    tie_word_embeddings: bool = True

    def estimate_params(self):
        """Rough parameter count for planning; training reports the real count."""
        embed = self.vocab_size * self.hidden_size
        head_dim = self.hidden_size // self.num_attention_heads
        attn = self.hidden_size * (self.num_attention_heads * head_dim)
        attn += 2 * self.hidden_size * (self.num_key_value_heads * head_dim)
        attn += self.hidden_size * self.hidden_size
        mlp = 3 * self.hidden_size * self.intermediate_size
        norms = 2 * self.hidden_size
        per_layer = attn + mlp + norms
        return embed + self.num_hidden_layers * per_layer + self.hidden_size


TOY = HunarLMConfig("hunar-toy", vocab_size=2048, hidden_size=128,
                    intermediate_size=256, num_hidden_layers=2,
                    num_attention_heads=4, num_key_value_heads=2,
                    max_position_embeddings=256)
MINI = HunarLMConfig("hunar-mini")
SMALL = HunarLMConfig("hunar-small", hidden_size=640, intermediate_size=1792,
                      num_hidden_layers=12, num_attention_heads=10,
                      num_key_value_heads=5)
# Main one-week build from the confirmed plan: about 113M parameters
# with grouped-query attention, inside the planned 110-135M band.
MAIN_125M = HunarLMConfig("hunar-125m", vocab_size=16384, hidden_size=768,
                          intermediate_size=2048, num_hidden_layers=16,
                          num_attention_heads=12, num_key_value_heads=4,
                          max_position_embeddings=1024)
CONFIGS = {"toy": TOY, "mini": MINI, "small": SMALL,
           "fallback_70m": SMALL, "main_125m": MAIN_125M}
