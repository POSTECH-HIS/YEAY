"""YouTube-based User Model: the normalized interest profile each person brings to a session.

Modules: schemas (the contract the recommender reads), taxonomy (categories, normalization, sensitive filter,
bridges, ids), confidence (ranking values), sources (YouTube Data API responses -> Evidence, for the account
connection), store (SQLite per profile slot, versioned), service (inputs, background build by app/profiler,
the person's answers, deletion), routes (/api/usermodel). The model never learns from conversation turns.
"""
