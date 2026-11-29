"""Roman Urdu spelling normaliser.

One canonical spelling is used by retrieval, routing, and freshness
checks, so kia/kya and hay/hai do not split the search space.
"""
VARIANTS = {"kia": "kya", "hay": "hai", "he": "hai", "sikhna": "seekhna",
            "acha": "achha", "mujhy": "mujhe", "chahye": "chahiye"}


def normalise(text):
    words = []
    for word in str(text or "").lower().split():
        clean = word.strip(".,!?")
        words.append(VARIANTS.get(clean, clean))
    return " ".join(words)
