"""Compatibility shim: proposal queue also available under workflows."""
from src.security.proposal_queue import *  # noqa: F401,F403
try:
    from src.security.proposal_queue import ProposalQueue, Proposal, DEFAULT_QUEUE, get_default_queue  # noqa: F401
except Exception:
    pass
