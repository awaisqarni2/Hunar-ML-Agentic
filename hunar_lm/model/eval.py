"""Small evaluation helpers for Hunar-LM checkpoints."""


def perplexity_from_loss(loss):
    import math
    return math.exp(loss)


def roadmap_draft_score(valid_json, placeholders_used, invented_urls):
    score = 0.0
    score += 0.5 if valid_json else 0.0
    score += 0.3 if placeholders_used else 0.0
    score += 0.2 if invented_urls == 0 else 0.0
    return score
