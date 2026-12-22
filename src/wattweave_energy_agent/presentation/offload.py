"""Keep reference metadata after the existing filesystem offload, once."""

from __future__ import annotations

import json
from typing import Any

from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain_core.messages import ToolMessage


class PresentationFilesystemMiddleware(FilesystemMiddleware):
    # Replace the built-in middleware in place; keep its eviction algorithm,
    # permissions and backend. There is no second offload pipeline.
    name = "FilesystemMiddleware"

    @staticmethod
    def preserve(message: ToolMessage, evicted: bool) -> ToolMessage:
        if evicted:
            message = message.model_copy(
                update={
                    "additional_kwargs": {
                        **message.additional_kwargs,
                        "observation_source": "other",
                    }
                }
            )
        if evicted and "presentation" in message.additional_kwargs:
            return message.model_copy(
                update={
                    "content": str(message.content)
                    + "\n"
                    + json.dumps(
                        {"presentation": message.additional_kwargs["presentation"]},
                        ensure_ascii=False,
                    )
                }
            )
        return message

    def _process_large_message(self, message: ToolMessage, resolved_backend: Any) -> Any:
        processed, evicted = super()._process_large_message(message, resolved_backend)
        return self.preserve(processed, evicted), evicted

    async def _aprocess_large_message(self, message: ToolMessage, resolved_backend: Any) -> Any:
        processed, evicted = await super()._aprocess_large_message(message, resolved_backend)
        return self.preserve(processed, evicted), evicted
