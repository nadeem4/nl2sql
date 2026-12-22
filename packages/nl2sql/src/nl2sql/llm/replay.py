"""Recorded LLM responses for key-free demo mode.

A :class:`ReplayStore` is a JSON file of model outputs captured once from a real
provider by :class:`Recorder`. Its :meth:`ReplayStore.rules` feeds
:class:`nl2sql.testing.fake_llm.FakeLLMServer`, which then answers the pipeline
without an API key.

Recordings are keyed by the structured-output name plus the question text found
in the prompt, so the same store can hold a different plan for every guided
question. :func:`extract_question` finds that question, using the markers the
real prompt templates put in front of it. A plan is also keyed by what the
planner was asked to plan (:func:`planner_context`): two questions can share an
intent and differ only in their limit or ordering.
"""
from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict

from nl2sql.common.errors import ReplayMiss
from nl2sql.testing.fake_llm import Rule

# The markers each real prompt template puts in front of the user question (or,
# for the planner, the sub-query intent). Each captures the first non-empty line
# after its marker. Order matters: the planner's `[USER_QUERY]` is tried first
# because its `[EXAMPLES]` block contains `User Query: "..."` lines of its own,
# which the later markers would otherwise match.
QUESTION_MARKERS = (
    # ast_planner/prompts.py: "[USER_QUERY]\n{user_query}"
    re.compile(r"\[USER_QUERY\][ \t]*\r?\n(?:[ \t]*\r?\n)*[ \t]*(\S[^\r\n]*)"),
    # decomposer/prompts.py: "User Query:\n{user_query}"
    re.compile(r"^User Query:[ \t]*\r?\n(?:[ \t]*\r?\n)*[ \t]*(\S[^\r\n]*)", re.MULTILINE),
    # answer_synthesizer/prompts.py: "User Query: {user_query}"
    re.compile(r"^User Query:[ \t]+(\S[^\r\n]*)", re.MULTILINE),
)


def extract_question(prompt_text: str) -> Optional[str]:
    """Returns the question a rendered prompt was built around, if any."""
    for marker in QUESTION_MARKERS:
        match = marker.search(prompt_text)
        if match:
            return match.group(1).strip()
    return None


def planner_context(prompt_text: str) -> Optional[str]:
    """The expected schema and semantic context of a planner prompt; not the date or the retry feedback."""
    start = prompt_text.rfind("[EXPECTED_SCHEMA]")
    end = prompt_text.find("[BUSINESS_CONTEXT]", start)
    return prompt_text[start:end].strip() if start >= 0 and end >= 0 else None


@dataclass
class Recording:
    name: str                 # "DecomposerResponse" | "PlannerAnswer" | "AggregatedResponse" | "plain"
    when: Optional[str]       # question text that must appear in the prompt, or None
    payload: Any              # dict for structured outputs, str for plain
    context: Optional[str] = None  # a plan's planner_context; None matches any

    @property
    def key(self) -> Tuple[str, Optional[str], Optional[str]]:
        return (self.name, self.when, self.context)


def _turn_prefix(message: str) -> str:
    """How the key of every conversation step recorded for ``message`` starts."""
    return json.dumps(message, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + " (turn "


class ReplayStore:
    """An ordered collection of :class:`Recording`, unique by ``(name, when, context)``.

    ``provider`` and ``model`` name what answered when the recordings were
    made, so a replayed run can say which model produced it rather than the
    model the replaying config happens to name. On disk the store is
    ``{"provider", "model", "recordings": [...]}``; a bare list, the format
    before the model was recorded, still loads, naming no model.
    """

    def __init__(self, recordings: Iterable[Recording] = (), provider: Optional[str] = None,
                 model: Optional[str] = None):
        self._recordings: List[Recording] = []
        self._index: Dict[Tuple[str, Optional[str], Optional[str]], int] = {}
        self.provider = provider
        self.model = model
        for recording in recordings:
            self.add(recording)

    @property
    def recorded_with(self) -> Optional[Dict[str, Optional[str]]]:
        """``{"provider", "model"}`` the recordings came from, or None when unknown."""
        if not self.model:
            return None
        return {"provider": self.provider, "model": self.model}

    @classmethod
    def load(cls, path: pathlib.Path) -> "ReplayStore":
        return cls.from_json(pathlib.Path(path).read_text(encoding="utf-8"))

    @classmethod
    def from_json(cls, text: str) -> "ReplayStore":
        raw = json.loads(text)
        meta: Dict[str, Any] = {}
        if isinstance(raw, dict):
            meta, raw = raw, raw.get("recordings") or []
        return cls((Recording(r["name"], r.get("when"), r["payload"], r.get("context")) for r in raw),
                   provider=meta.get("provider"), model=meta.get("model"))

    def save(self, path: pathlib.Path) -> None:
        path = pathlib.Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"provider": self.provider, "model": self.model,
                   "recordings": [{"name": r.name, "when": r.when, "payload": r.payload,
                                   **({"context": r.context} if r.context else {})}
                                  for r in self._recordings]}
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def add(self, recording: Recording) -> None:
        """Adds a recording, replacing any existing one with the same ``(name, when, context)``."""
        existing = self._index.get(recording.key)
        if existing is None:
            self._index[recording.key] = len(self._recordings)
            self._recordings.append(recording)
        else:
            self._recordings[existing] = recording

    def fill(self, other: "ReplayStore") -> None:
        """Appends the recordings of ``other`` this store has none for, so its own are found first."""
        self.provider, self.model = self.provider or other.provider, self.model or other.model
        for recording in other._recordings:
            if recording.key not in self._index:
                self.add(recording)

    def snapshot(self) -> List[Recording]:
        return list(self._recordings)

    def restore(self, snapshot: List[Recording]) -> None:
        """Puts back the recordings a :meth:`snapshot` held."""
        self._recordings = list(snapshot)
        self._index = {r.key: i for i, r in enumerate(self._recordings)}

    def discard(self, question: str) -> None:
        """Drops every recording made for ``question``, a conversation step for it included; catch-alls (``when=None``) stay."""
        turn = _turn_prefix(question)
        self.restore([r for r in self._recordings
                      if r.when != question and not (r.when or "").startswith(turn)])

    def opening(self, messages: Iterable[str]) -> List[str]:
        """The ``messages`` a conversation can start with: this store holds the first step of their first turn."""
        steps = {r.when for r in self._recordings if r.name == "ModelStep"}
        return [m for m in messages if f"{_turn_prefix(m)}1, step 1)" in steps]

    def stepped(self, messages: Iterable[str]) -> List[str]:
        """The ``messages`` this store holds a conversation step for, in any turn."""
        steps = [r.when or "" for r in self._recordings if r.name == "ModelStep"]
        return [m for m in messages if any(when.startswith(_turn_prefix(m)) for when in steps)]

    def covered(self, questions: Iterable[str]) -> List[str]:
        """The ``questions`` this store can start answering.

        A generated answer begins with the decomposer, so a question without a
        decomposer recording keyed on it misses however much else is recorded.
        A verified answer never reaches the decomposer: its run records only
        the ``VerifiedQueryChoice`` that picked a query, so that counts too.
        """
        recorded = {r.when for r in self._recordings if r.name == "DecomposerResponse"}
        recorded |= {r.when for r in self._recordings if r.name == "VerifiedQueryChoice"
                     and (r.payload or {}).get("query_id") not in (None, "none_of_these")}
        return [q for q in questions if q in recorded]

    def find(self, name: str, prompt_text: str) -> Optional[Recording]:
        """The recording a call named ``name`` with this prompt replays, or None.

        A plan recorded for exactly this intent and context; else the first
        recording made for a question the prompt contains and no other context,
        else the catch-all (``when=None``).
        """
        context = planner_context(prompt_text)
        if context is not None:
            exact = self._index.get((name, extract_question(prompt_text), context))
            if exact is not None:
                return self._recordings[exact]
        usable = [r for r in self._recordings if r.name == name and r.context in (None, context)]
        for recording in usable:
            if recording.when is not None and recording.when in prompt_text:
                return recording
        return next((r for r in usable if r.when is None), None)

    def rules(self) -> List[Rule]:
        """Rules for ``FakeLLMServer``, question-specific ones first.

        The fake server takes the first matching rule, so a recording made for
        one question has to be offered before the catch-all made with
        ``when=None``.
        """
        specific = [r for r in self._recordings if r.when is not None]
        catch_all = [r for r in self._recordings if r.when is None]
        return [Rule(name=r.name, payload=r.payload, when=r.when) for r in specific + catch_all]


def _text_of(messages: List[BaseMessage]) -> str:
    """The prompt as one string, the way the fake server reads a request."""
    parts = []
    for message in messages:
        content = message.content
        if isinstance(content, list):
            content = "".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)
        parts.append(str(content))
    return "\n".join(parts)


class ReplayChatModel(BaseChatModel):
    """A chat model that answers from a :class:`ReplayStore`: no key, no network.

    An answer is found by the structured-output name (the schema's class name,
    ``plain`` for text) and the question the prompt carries. A call with no
    recording raises :class:`~nl2sql.common.errors.ReplayMiss`. The answer
    lands whole: nothing is streamed, and no token usage is reported.
    ``model`` is only the fallback label; the store's own model names the call.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    store: Any
    model: str = "replay"

    @property
    def _llm_type(self) -> str:
        return "replay"

    def with_structured_output(self, schema: Any, **_kwargs: Any) -> Any:
        from langchain_core.output_parsers.openai_tools import JsonOutputKeyToolsParser, PydanticToolsParser

        name = schema.get("title", "the schema") if isinstance(schema, dict) else schema.__name__
        parser = (JsonOutputKeyToolsParser(key_name=name, first_tool_only=True) if isinstance(schema, dict)
                  else PydanticToolsParser(tools=[schema], first_tool_only=True))
        return self.bind(schema_name=name) | parser

    def _generate(self, messages: List[BaseMessage], stop: Optional[List[str]] = None, run_manager: Any = None,
                  schema_name: Optional[str] = None, **_kwargs: Any) -> ChatResult:
        text = _text_of(messages)
        recording = self.store.find(schema_name or "plain", text)
        if recording is None:
            raise ReplayMiss(schema_name or "plain", extract_question(text))
        meta = {"model_name": (self.store.model or self.model), "model_provider": "replay"}
        if schema_name:
            call = {"name": schema_name, "args": recording.payload, "id": "replay_call", "type": "tool_call"}
            message = AIMessage(content="", tool_calls=[call], response_metadata=meta)
        else:
            payload = recording.payload
            message = AIMessage(content=payload if isinstance(payload, str) else json.dumps(payload),
                                response_metadata=meta)
        return ChatResult(generations=[ChatGeneration(message=message)])


class ReplayProvider:
    """The ``replay`` LLM provider: the recordings that ship with the engine, or ``store``.

    Registered under the ``nl2sql.llms`` entry point group as :data:`REPLAY`.
    It needs no key and no client library.
    """

    interface_version = 2
    label = "Recorded answers"
    api_key_env = None
    requires: Tuple[str, ...] = ()
    install_hint = ""
    structured_output = "tool_calling"

    def __init__(self, store: Optional[ReplayStore] = None) -> None:
        self._store = store

    @property
    def store(self) -> ReplayStore:
        """The recordings in use, the packaged ones unless a store was given."""
        if self._store is None:
            self._store = packaged_store()
        return self._store

    def create(self, agent: Any) -> ReplayChatModel:
        return ReplayChatModel(store=self.store, model=agent.model)


def packaged_store() -> ReplayStore:
    """Every recording file in ``nl2sql/datasets/recordings``, as one store."""
    from importlib.resources import files

    merged = ReplayStore()
    for entry in sorted(files("nl2sql.datasets").joinpath("recordings").iterdir(), key=lambda e: e.name):
        if not entry.name.endswith(".json"):
            continue
        part = ReplayStore.from_json(entry.read_text(encoding="utf-8"))
        merged.provider, merged.model = merged.provider or part.provider, merged.model or part.model
        for recording in part._recordings:
            merged.add(recording)
    return merged


class _Tap(BaseCallbackHandler):
    """Writes each model call's answer into a store, keyed by what the replay provider looks it up by."""

    def __init__(self, store: ReplayStore) -> None:
        self._store = store
        self._prompts: Dict[Any, str] = {}

    def on_chat_model_start(self, serialized: Any, messages: Any, *, run_id: Any, **_kwargs: Any) -> None:
        self._prompts[run_id] = _text_of(messages[0])

    def on_llm_end(self, response: Any, *, run_id: Any, **_kwargs: Any) -> None:
        prompt = self._prompts.pop(run_id, "")
        message = response.generations[0][0].message
        question = extract_question(prompt)
        if message.tool_calls:
            call = message.tool_calls[0]
            context = planner_context(prompt) if call["name"] == "PlannerAnswer" else None
            self._store.add(Recording(call["name"], question, call["args"], context))
        else:
            self._store.add(Recording("plain", question, message.content))


class Recorder:
    """An LLM provider that calls ``upstream`` and keeps what it answered, for the replay provider to replay.

    Internal, for ``scripts/record_demo_answers.py``. Register it under any
    name; it takes the upstream's key variable and install hints, so the
    config resolves a key as it would for the upstream. ``store`` collects a
    recording per call, keyed by the structured-output name and the question
    the prompt carries; ``store.provider`` and ``store.model`` name what answered.
    ``callbacks`` are added to every client, for a spend cap.
    """

    def __init__(self, upstream: Any, store: Optional[ReplayStore] = None, *, provider: Optional[str] = None,
                 callbacks: Sequence[BaseCallbackHandler] = ()) -> None:
        self.callbacks = list(callbacks)
        self.upstream = upstream
        self.store = store if store is not None else ReplayStore()
        self.provider = provider
        self.interface_version = upstream.interface_version
        self.label = upstream.label
        self.api_key_env = upstream.api_key_env
        self.requires = upstream.requires
        self.install_hint = upstream.install_hint
        self.structured_output = getattr(upstream, "structured_output", "tool_calling")

    def create(self, agent: Any) -> Any:
        client = self.upstream.create(agent)
        self.store.provider = self.provider or self.store.provider
        self.store.model = agent.model
        client.callbacks = [*(client.callbacks or []), *self.callbacks, _Tap(self.store)]
        return client


REPLAY = ReplayProvider()
