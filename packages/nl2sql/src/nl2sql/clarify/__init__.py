"""Clarify instead of guess.

``models`` holds the request, its options and the caller's choice; the
clarifier node and the re-ask use them.
"""
from nl2sql.clarify.models import ClarificationChoice, ClarificationRequest

__all__ = ["ClarificationChoice", "ClarificationRequest"]
