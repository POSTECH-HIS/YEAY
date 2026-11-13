"""Scenario Replay (docs/YEAY_DESIGN.md §6, D33): prepared scripts → the real recommendation pipeline, turn by turn.

Every lane is an ordinary chat session (same ConversationService, trigger policy, LLM call, filters and ranking as the
live chat); only the User Model source differs (a synthetic sample persona, or the user's own active profile). Nothing
here writes a recommendation by hand: expected behaviour in the scripts is labelled and only compared with checks.
"""
