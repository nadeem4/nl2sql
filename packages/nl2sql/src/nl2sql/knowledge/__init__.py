"""Knowledge: the glossary as the engine uses it.

The glossary's models and the ``KnowledgeSource`` interface are in the SDK
(``nl2sql_sdk.knowledge``). Here:

- ``facade``: ``engine.knowledge``;
- ``models``: the shapes the engine's tracks share (``KnowledgeUsed``,
  ``KnowledgeSourceInfo``, ``DatasourceKnowledgeView``);
- ``yaml_source``: the built-in ``yaml`` source and the engine-internal
  glossary writer (``write_glossary``, ``canonical_yaml``);
- ``merge``: loading the sources and merging them in config order
  (``Knowledge``, its digests and provenance);
- ``resolve``: names against the live snapshot, derived roles and problems;
- ``scope``: the caller's view, by the names an item lists and the denied
  tables its text mentions;
- ``apply``: a proposal's change merged into a glossary, for the review
  queue's accept.

Rendering for the prompts is in the schema retriever. Nothing here is imported by
``import nl2sql``.
"""
import importlib

_EXPORTS = {
    "nl2sql.knowledge.apply": ("GLOSSARY_KINDS", "apply_proposal"),
    "nl2sql.knowledge.facade": ("KnowledgeAPI",),
    "nl2sql.knowledge.merge": ("Knowledge", "KnowledgeLoadError", "knowledge_digest", "load_knowledge", "loaded_event"),
    "nl2sql.knowledge.match": ("match_terms", "rules_for"),
    "nl2sql.knowledge.models": ("KnowledgeUsed", "TermMatch"),
    "nl2sql.knowledge.render": ("business_context_of", "fit_business_context", "one_line", "render_business_context"),
    "nl2sql.knowledge.resolve": ("derived_roles", "resolve_column", "resolve_join", "resolve_table", "table_label"),
    "nl2sql.knowledge.scope": ("caller_knowledge", "denied_pattern", "deny_names", "mentions", "require_caller",
                               "visible_knowledge"),
    "nl2sql.knowledge.yaml_source": ("canonical_yaml", "write_glossary"),
}
_LAZY = {name: module for module, names in _EXPORTS.items() for name in names}


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = list(_LAZY)
