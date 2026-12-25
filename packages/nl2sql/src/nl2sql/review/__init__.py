"""The review queue: proposals, and accept, the only writer of a person's file.

* :mod:`facade` -- ``engine.proposals``.
* :mod:`store` -- the proposals in the state store.
* :mod:`models` -- ``AcceptReport``, ``ReviewError`` and its codes.
* :mod:`queue` -- filing a proposal (identity, supersede), who sees one, who decides.
* :mod:`accept` -- accept and reject; the only caller of the two writers below.
* :mod:`curated_file` -- the curated section's own file and its canonical writer.
* :mod:`review_file` -- the review file, the queue's export and import format.

Nothing here is imported by ``import nl2sql``.
"""
import importlib

_EXPORTS = {
    "nl2sql.review.curated_file": ("curated_path", "write_curated"),
    "nl2sql.review.models": ("ReviewError", "ReviewErrorCode"),
    "nl2sql.review.queue": ("propose", "proposal_visible", "require_proposal_caller", "table_names"),
    "nl2sql.review.store": ("ProposalStore",),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)
