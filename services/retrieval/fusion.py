def fuse(*rankings, k=60):
    """Reciprocal Rank Fusion: ids from several ranked lists, best first."""
    scores = {}
    for ranking in rankings:
        for place, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0) + 1 / (k + place)
    return sorted(scores, key=scores.get, reverse=True)
