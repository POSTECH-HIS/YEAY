"""YouTube-based User Model: evidence -> interests (five categories) with explainable confidence.

Modules: taxonomy (categories, normalization, sensitive filter, bridges), schemas, sources (Takeout extract,
YouTube Data API responses, fixtures -> Evidence), confidence, pipeline (extraction / grouping / aggregation),
store (SQLite per profile slot). The model never learns from conversation turns.
"""
