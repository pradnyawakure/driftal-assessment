"""
Section 6 - AI Usage Reflection
==================================
"""

# 1. Which AI tools did you use?
#
# Used Claude (claude.ai) as a pair-programmer throughout.
# I use it regularly in day-to-day work so it was a natural
# choice. The way I'd describe it: I was driving, Claude was
# helping me type faster and flagging things I'd have caught in
# code review anyway.


# 2. What did AI generate?
#
# - Boilerplate: imports, dataclass skeletons, logging setup
# - First drafts of the longer docstrings
# - The JsonFormatter class in section 3 - I've written one
#   before but couldn't remember exactly which LogRecord fields
#   to exclude from the payload, so I let Claude draft it and
#   reviewed it myself
# - Unit test stubs for section 3
# - The initial structure of the section 4 architecture doc


# 3. What did I change manually?
#
# Quite a bit actually.
#
# Section 1 - Claude's first attempt used round(salary * pct / 100, 2).
# I replaced that with decimal.Decimal. Float arithmetic is not
# acceptable in financial code - that's a judgment call from having
# dealt with reconciliation bugs in the past, not something I'd expect
# a language model to default to.
#
# Section 2 - Claude missed the bool-as-int edge case entirely.
# isinstance(True, (int, float)) returns True in Python, so salary=True
# would have silently passed validation and come through as salary=1.
# Caught that and added the bool guard before the int check.
#
# Section 3 - Claude suggested asyncio + aiohttp for concurrent fetch.
# I switched it to ThreadPoolExecutor instead. Async is technically
# better for I/O-heavy work but it would be inconsistent with a
# synchronous codebase and harder for most teams to debug. Added a
# NOTE comment in the code explaining the tradeoff.
#
# Section 4 - first draft said nothing about delta extraction.
# For 500k records a day that's the difference between a manageable
# API bill and an expensive one. Added the changed-since filter detail
# and the "95% reduction after day 1" note.
#
# Section 5 - severity rankings needed adjustment. Claude initially
# had "no type hints" as MEDIUM. That's a LOW - it's a style/tooling
# issue, not something that causes runtime failures. Also rewrote
# several findings that read too formally to feel like real code
# review comments.


# 4. What mistakes did AI make?
#
# The bool/int one was the most subtle - that's a real Python gotcha
# that I wouldn't have been surprised to slip past a code review.
# The rest were more "first draft that needs tuning":
#
# - The section 3 retry logic had slightly off back-off timing initially
# - Too-uniform structure across sections - every bug entry had
#   identical formatting, which looks like AI output. A human code
#   review would vary the length and tone based on severity
# - Architecture section read like a blog post rather than a design
#   document - it had opinions but was light on the operational details
#   that actually matter (checkpoint table, delta extraction, API cost)
# - Docstrings were over-engineered on small helpers that don't need
#   full Args/Returns/Raises blocks


# 5. What would I improve with another day of work?
#
# Mainly testing coverage:
#
# - Section 1: pytest parametrize across more edge cases - the 3
#   original employees are obvious, but I'd want things like
#   salary=0.001, pct=99.99, salary=float("inf"), etc.
#
# - Section 2: property-based testing with Hypothesis to surface
#   validation edge cases I haven't thought of
#
# - Section 3: integration tests using pytest-httpserver instead of
#   patching requests directly - it's more realistic about how the
#   HTTP layer actually behaves
#
# On the architecture side I'd draw an actual diagram (draw.io or
# Mermaid) and add a dbt data contract layer between Python and
# Snowflake so schema drift gets caught before it reaches the target
# table. I'd also flesh out the rate-limiter implementation for
# section 5 - I described it as a finding but only showed the Retry
# adapter, not a proper token bucket or similar.
