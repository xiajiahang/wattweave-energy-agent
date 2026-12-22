"""Per-call adapter observations, separate from cost accounting and model context."""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult

_LOG = logging.getLogger(__name__)


@lru_cache(maxsize=8)
def _local_encoding(name: str, cache_dir: str) -> Any:
    """Require a preinstalled tokenizer resource; never download in a request."""
    import tiktoken

    if name not in {"cl100k_base", "o200k_base"}:
        raise ValueError("Tokenizer resource is not prepared")
    url = f"https://openaipublic.blob.core.windows.net/encodings/{name}.tiktoken"
    key = hashlib.sha1(url.encode(), usedforsecurity=False).hexdigest()
    resource = Path(cache_dir) / key
    if not resource.is_file():
        raise FileNotFoundError("Prepare tiktoken resources before enabling observation")
    # Load the local file directly: even a corrupt cache cannot cause a network
    # fallback inside tiktoken's URL cache loader.
    from tiktoken.load import load_tiktoken_bpe

    hashes = {
        "cl100k_base": "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",
        "o200k_base": "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",
    }
    ranks = load_tiktoken_bpe(str(resource), expected_hash=hashes[name])
    # Encoding descriptors mirror tiktoken_ext.openai_public (tiktoken 0.x).
    if name == "cl100k_base":
        pattern = r"'(?i:[sdmt]|ll|ve|re)|[^\r\n\p{L}\p{N}]?+\p{L}++|\p{N}{1,3}+| ?[^\s\p{L}\p{N}]++[\r\n]*+|\s++$|\s*[\r\n]|\s+(?!\S)|\s"  # noqa: E501 — tokenizer pattern
        specials = {
            "<|endoftext|>": 100257,
            "<|fim_prefix|>": 100258,
            "<|fim_middle|>": 100259,
            "<|fim_suffix|>": 100260,
            "<|endofprompt|>": 100276,
        }
    else:
        pattern = "|".join(
            [
                r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
                r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
                r"\p{N}{1,3}",
                r" ?[^\s\p{L}\p{N}]+[\r\n/]*",
                r"\s*[\r\n]+",
                r"\s+(?!\S)",
                r"\s+",
            ]
        )
        specials = {"<|endoftext|>": 199999, "<|endofprompt|>": 200018}
    return tiktoken.Encoding(
        name=name, pat_str=pattern, mergeable_ranks=ranks, special_tokens=specials
    )


def _text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def _snapshot_message(message: BaseMessage) -> dict[str, Any]:
    # Explicit allowlist: artifact and runtime metadata are not model input.
    def redact(value: Any) -> Any:
        if isinstance(value, list):
            return [redact(item) for item in value]
        if isinstance(value, dict):
            return {key: redact(item) for key, item in value.items() if key != "encrypted_content"}
        return value

    result = {"role": message.type, "content": redact(message.content)}
    if message.name:
        result["name"] = message.name
    for field in ("tool_calls", "tool_call_id"):
        value = getattr(message, field, None)
        if value:
            result[field] = value
    if "function_call" in message.additional_kwargs:
        result["function_call"] = message.additional_kwargs["function_call"]
    return result


class ModelObservationCollector(BaseCallbackHandler):
    """One collector per turn; callbacks observe chunks rather than provider tokens.

    The callback boundary is adapter input, not the exact serialized wire payload.
    Known immutable system fragments are supplied by their runtime owners. Tool
    provenance comes from tool-call IDs; transformed/untraceable results stay other.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.perf_counter,
        summary_requested: bool = False,
        input_snapshot: bool = False,
        system_fragments: dict[str, str] | None = None,
        reference_mounts: tuple[str, ...] = (),
        save: Callable[[dict[str, Any]], None] | None = None,
        turn_start: float | None = None,
        tokenizer_cache_dir: str | None = None,
    ) -> None:
        self.clock = clock
        self.summary_requested = summary_requested
        self.input_snapshot = input_snapshot
        self.system_fragments = system_fragments or {}
        self.reference_mounts = reference_mounts
        self.save = save
        self._lock = threading.RLock()
        self._calls: dict[str, dict[str, Any]] = {}
        self._starts: dict[str, float] = {}
        self._summaries: dict[str, dict[tuple[Any, Any], str]] = {}
        self._turn_start = clock() if turn_start is None else turn_start
        self.tokenizer_cache_dir = tokenizer_cache_dir or str(
            Path(tempfile.gettempdir()) / "data-gym-cache"
        )
        self.turn_first_answer_ms: float | None = None
        self.turn_duration_ms: float | None = None
        self.incomplete = False

    def _composition(
        self, messages: list[list[BaseMessage]], params: dict[str, Any], purpose: str
    ) -> dict[str, Any]:
        try:
            import tiktoken

            model = str(params.get("model") or params.get("model_name") or "unknown")
            fallback = False
            try:
                encoding_name = tiktoken.encoding_name_for_model(model)
            except KeyError:
                encoding_name = "o200k_base"
                fallback = True
            encoding = _local_encoding(encoding_name, self.tokenizer_cache_dir)
            groups: dict[str, int] = {}
            user_details = {"current": 0, "history": 0}

            def add(group: str, text: str) -> None:
                if text:
                    groups[group] = groups.get(group, 0) + len(
                        encoding.encode(text, disallowed_special=())
                    )

            from wattweave_energy_agent.tools.plant import PLANT_TOOL_NAMES

            for batch in messages:
                sources: dict[str, str] = {}
                for msg in batch:
                    for call in getattr(msg, "tool_calls", []):
                        group = "other"
                        if call["name"] in PLANT_TOOL_NAMES:
                            group = "plant_tool_results"
                        elif call["name"] == "read_file":
                            path = call["args"].get("file_path", "")
                            if (
                                isinstance(path, str)
                                and ".." not in Path(path).parts
                                and path.startswith(self.reference_mounts)
                            ):
                                group = "skill_references"
                        sources[call["id"]] = group
                humans = [
                    m
                    for m in batch
                    if m.type == "human" and m.additional_kwargs.get("lc_source") != "summarization"
                ]
                for msg in batch:
                    content = _text(msg.content)
                    if msg.additional_kwargs.get("lc_source") == "summarization":
                        add("conversation_summary", content)
                    elif msg.type == "system":
                        remaining = content
                        for group, fragment in (
                            self.system_fragments.items() if purpose == "agent" else []
                        ):
                            if fragment and fragment in remaining:
                                add(group, fragment)
                                remaining = remaining.replace(fragment, "", 1)
                        add("framework_instructions" if purpose == "agent" else "other", remaining)
                    elif msg.type == "human":
                        add("user_messages", content)
                        label = "current" if humans and msg is humans[-1] else "history"
                        user_details[label] += len(encoding.encode(content, disallowed_special=()))
                    elif msg.type == "ai":
                        if isinstance(msg.content, list) and getattr(msg, "tool_calls", []):
                            blocks = [
                                block
                                for block in msg.content
                                if not isinstance(block, dict)
                                or block.get("type") != "function_call"
                            ]
                            content = _text(blocks) if blocks else ""
                        add("assistant_history", content)
                        if getattr(msg, "tool_calls", []):
                            add("assistant_history", _text(getattr(msg, "tool_calls", [])))
                    elif msg.type == "tool":
                        add(
                            msg.additional_kwargs.get("observation_source")
                            or sources.get(getattr(msg, "tool_call_id", ""), "other"),
                            content,
                        )
                    else:
                        add("other", content)
                    # Approximate only present role/name/call-ID envelope fields.
                    envelope = {"role": msg.type}
                    if msg.name:
                        envelope["name"] = msg.name
                    call_id = getattr(msg, "tool_call_id", None)
                    if call_id:
                        envelope["tool_call_id"] = call_id
                    add("other", _text(envelope))
                del humans
            if params.get("tools"):
                add("tool_definitions", _text(params["tools"]))
            if params.get("functions"):
                add("tool_definitions", _text(params["functions"]))
            total = sum(groups.values())
            return {
                "status": "available",
                "encoding": encoding.name,
                "fallback": fallback,
                "estimated_input_tokens": total,
                "user_message_details": user_details,
                "groups": [
                    {
                        "name": name,
                        "estimated_tokens": count,
                        "share": count / total if total else 0,
                    }
                    for name, count in groups.items()
                ],
            }
        except Exception:  # noqa: BLE001
            _LOG.warning("Model input composition unavailable")
            return {"status": "unavailable", "groups": [], "estimated_input_tokens": None}

    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[list[BaseMessage]], **kwargs: Any
    ) -> None:
        with self._lock:
            run = str(kwargs["run_id"])
            start = self.clock()
            params = kwargs.get("invocation_params") or {}
            meta = kwargs.get("metadata") or {}
            purpose = (
                "conversation_summary"
                if meta.get("lc_source") == "summarization"
                else meta.get("model_call_purpose", "agent")
            )
            requested = purpose == "agent" and self.summary_requested
            self._starts[run] = start
            self._summaries[run] = {}
            record: dict[str, Any] = {
                "model_call_id": run,
                "parent_run_id": str(kwargs["parent_run_id"])
                if kwargs.get("parent_run_id")
                else None,
                "call_purpose": purpose,
                "model": params.get("model") or params.get("model_name"),
                "model_parameters": {
                    key: params[key]
                    for key in (
                        "temperature",
                        "reasoning",
                        "reasoning_effort",
                        "max_tokens",
                        "max_completion_tokens",
                        "max_output_tokens",
                    )
                    if key in params
                },
                "started_at": datetime.now(UTC).isoformat(),
                "status": "running",
                "scope": "callback_visible_call",
                "input_boundary": "adapter_input",
                "model_ttft_ms": None,
                "first_token_time": None,
                "first_output_kind": None,
                "first_reasoning_ms": None,
                "first_answer_ms": None,
                "model_duration_ms": None,
                "summary_requested": requested,
                "summary_status": "empty" if requested else "not_requested",
                "reasoning_summary": [],
                "usage": {
                    "input_tokens": None,
                    "output_tokens": None,
                    "total_tokens": None,
                    "cached_input_tokens": None,
                    "reasoning_tokens": None,
                },
                "composition": self._composition(messages, params, purpose),
            }
            if self.input_snapshot:
                record["input_snapshot"] = {
                    "redacted_fields": ["encrypted_content"],
                    "messages": [[_snapshot_message(m) for m in batch] for batch in messages],
                    "tools": params.get("tools", []),
                    "functions": params.get("functions", []),
                }
            self._calls[run] = record

    def on_llm_new_token(self, token: Any, **kwargs: Any) -> None:
        with self._lock:
            run = str(kwargs["run_id"])
            record = self._calls.get(run)
            if record is None or record["status"] != "running":
                return
            msg = getattr(kwargs.get("chunk"), "message", None)
            content = getattr(msg, "content", token)
            kinds = []
            if isinstance(content, str):
                if content:
                    kinds.append("answer_text")
            elif isinstance(content, list):
                for index, block in enumerate(content):
                    if isinstance(block, str) and block:
                        kinds.append("answer_text")
                    elif isinstance(block, dict):
                        if block.get("type") in {"text", "output_text"} and block.get("text"):
                            kinds.append("answer_text")
                        elif block.get("type") == "reasoning":
                            for si, summary in enumerate(block.get("summary", [])):
                                if summary.get("type") == "summary_text" and summary.get("text"):
                                    kinds.append("reasoning_summary")
                                    key = (block.get("index", index), summary.get("index", si))
                                    parts = self._summaries[run]
                                    parts[key] = parts.get(key, "") + summary["text"]
                                    record["reasoning_summary"] = list(parts.values())
                                    record["summary_status"] = "partial"
                        elif block.get("type") == "function_call" and block.get("arguments"):
                            kinds.append("tool_call_arguments")
            if any(c.get("args") for c in getattr(msg, "tool_call_chunks", [])):
                kinds.append("tool_call_arguments")
            elapsed = (self.clock() - self._starts[run]) * 1000
            if kinds and record["model_ttft_ms"] is None:
                record.update(
                    model_ttft_ms=elapsed,
                    first_token_time=datetime.now(UTC).isoformat(),
                    first_output_kind=kinds[0],
                )
            for kind, field in [
                ("answer_text", "first_answer_ms"),
                ("reasoning_summary", "first_reasoning_ms"),
            ]:
                if kind in kinds and record[field] is None:
                    record[field] = elapsed
            if (
                "answer_text" in kinds
                and record["call_purpose"] == "agent"
                and self.turn_first_answer_ms is None
            ):
                self.turn_first_answer_ms = (self.clock() - self._turn_start) * 1000

    def _close(self, run: str, status: str) -> None:
        record = self._calls[run]
        record["status"] = status
        record["model_duration_ms"] = (self.clock() - self._starts[run]) * 1000
        record["reasoning_summary"] = list(self._summaries[run].values())
        if record["reasoning_summary"]:
            record["summary_status"] = "returned" if status == "completed" else "partial"
        if self.save:
            try:
                self.save(record)
            except Exception:  # noqa: BLE001
                self.incomplete = True
                _LOG.warning("Model observation persistence incomplete")

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        with self._lock:
            run = str(kwargs["run_id"])
            if run not in self._calls:
                return
            generation = (
                response.generations[0][0]
                if response.generations and response.generations[0]
                else None
            )
            msg = getattr(generation, "message", None)
            usage = getattr(msg, "usage_metadata", None) or {}
            record = self._calls[run]
            record["usage"] = {
                "input_tokens": usage.get("input_tokens"),
                "output_tokens": usage.get("output_tokens"),
                "total_tokens": usage.get("total_tokens"),
                "cached_input_tokens": (usage.get("input_token_details") or {}).get("cache_read"),
                "reasoning_tokens": (usage.get("output_token_details") or {}).get("reasoning"),
            }
            content = getattr(msg, "content", [])
            final_parts: dict[tuple[Any, Any], str] = {}
            if isinstance(content, list):
                for index, block in enumerate(content):
                    if isinstance(block, dict) and block.get("type") == "reasoning":
                        for si, part in enumerate(block.get("summary", [])):
                            if part.get("type") == "summary_text" and part.get("text"):
                                final_parts[(block.get("index", index), part.get("index", si))] = (
                                    part["text"]
                                )
            if final_parts:
                self._summaries[run] = final_parts
            estimate = record["composition"]["estimated_input_tokens"]
            record["composition"]["actual_delta_tokens"] = (
                usage["input_tokens"] - estimate
                if usage.get("input_tokens") is not None and estimate is not None
                else None
            )
            self._close(run, "completed")

    def on_llm_error(self, error: BaseException, **kwargs: Any) -> None:
        with self._lock:
            run = str(kwargs["run_id"])
            if run in self._calls:
                self._close(run, "failed")

    def finish(self, status: str) -> None:
        with self._lock:
            if self.turn_duration_ms is None:
                self.turn_duration_ms = (self.clock() - self._turn_start) * 1000
            for run, record in self._calls.items():
                if record["status"] == "running":
                    self._close(run, status)

    def aggregates(self) -> dict[str, Any]:
        """Cumulative provider usage by purpose; missing fields remain partial."""
        with self._lock:
            result: dict[str, Any] = {}
            for call in self._calls.values():
                group = result.setdefault(call["call_purpose"], {"calls": 0, "usage": {}})
                group["calls"] += 1
                for field, value in call["usage"].items():
                    metric = group["usage"].setdefault(field, {"observed": 0, "complete": True})
                    if value is None:
                        metric["complete"] = False
                    else:
                        metric["observed"] += value
            return result

    def records(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._calls.values())
