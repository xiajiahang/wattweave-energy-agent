"""Read-only JSON view over the original snapshot, never a second facts store."""

from __future__ import annotations

import json
import re
from typing import Any

from deepagents.backends import StoreBackend
from deepagents.backends.protocol import DeleteResult, EditResult, FileData, WriteResult
from langgraph.store.base import Item

from wattweave_energy_agent.presentation.storage import KINDS, namespace


class ResultBackend(StoreBackend):
    """Reuse framework read/pagination/search formatting with a snapshot adapter."""

    def __init__(self) -> None:
        super().__init__(namespace=lambda runtime: namespace(runtime.context, KINDS[0]))

    def _convert_store_item_to_file_data(self, store_item: Item) -> FileData:
        return {
            "content": json.dumps(store_item.value["data"], ensure_ascii=False, indent=2),
            "encoding": "utf-8",
        }

    def _get_store(self) -> Any:
        # CompositeBackend strips the route prefix. The view maps a virtual
        # filename to the original result key without copying its data.
        return _ViewStore(super()._get_store())

    def write(self, file_path: str, content: str) -> WriteResult:
        return WriteResult(error="Saved evidence is read-only.")

    async def awrite(self, file_path: str, content: str) -> WriteResult:
        return self.write(file_path, content)

    def edit(
        self, file_path: str, old_string: str, new_string: str, replace_all: bool = False
    ) -> EditResult:
        return EditResult(error="Saved evidence is read-only.")

    async def aedit(
        self, file_path: str, old_string: str, new_string: str, replace_all: bool = False
    ) -> EditResult:
        return self.edit(file_path, old_string, new_string, replace_all)

    def delete(self, file_path: str) -> DeleteResult:
        return DeleteResult(error="Saved evidence is read-only.")

    async def adelete(self, file_path: str) -> DeleteResult:
        return self.delete(file_path)

    def upload_files(self, files: Any) -> Any:
        from deepagents.backends.protocol import FileUploadResponse

        return [FileUploadResponse(path=p, error="permission_denied") for p, _ in files]


class _ViewStore:
    def __init__(self, store: Any) -> None:
        self.store = store

    @staticmethod
    def key(path: str) -> str:
        if not re.fullmatch(r"/result_[a-f0-9]{32}\.json", path):
            return "__invalid__"
        return path[1:-5]

    def get(self, ns: Any, path: str) -> Any:
        return self.store.get(ns, self.key(path))

    async def aget(self, ns: Any, path: str) -> Any:
        return await self.store.aget(ns, self.key(path))

    @staticmethod
    def items(items: list[Item]) -> list[Item]:
        # StoreBackend listing expects file-shaped values. This is a transient
        # view; no write or trusted metadata is exposed to the filesystem.
        return [
            Item(
                namespace=i.namespace,
                key=f"/{i.key}.json",
                value=i.value,
                created_at=i.created_at,
                updated_at=i.updated_at,
            )
            for i in items
        ]

    def search(self, ns: Any, **kwargs: Any) -> Any:
        return self.items(self.store.search(ns, **kwargs))

    async def asearch(self, ns: Any, **kwargs: Any) -> Any:
        return self.items(await self.store.asearch(ns, **kwargs))
