"""Асинхронный адаптер FSM-состояний aiogram 3.x поверх Supabase Postgres (`bot_sessions`).

Использует неблокирующий `httpx.AsyncClient` (не замораживает event loop на Vercel Serverless
и при polling) и минимизирует число сетевых round-trip'ов.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

try:
    from aiogram.fsm.state import State
    from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey
except ImportError:  # минимальная среда тестирования без aiogram
    State = Any  # type: ignore[misc,assignment]
    BaseStorage = object  # type: ignore[misc,assignment]
    StateType = Any  # type: ignore[misc,assignment]
    StorageKey = Any  # type: ignore[misc,assignment]

from core.supabase_storage import SupabaseStorage


def _fmt_key(key: StorageKey) -> str:
    return f"{key.bot_id}:{key.chat_id}:{key.user_id}:{key.thread_id or 0}:{key.destiny}"


class SupabaseFSMStorage(BaseStorage):
    def __init__(
        self,
        store: SupabaseStorage,
        *,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._store = store
        self._async_transport = async_transport

    def _async_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._store.timeout_sec, transport=self._async_transport)

    async def _load_async(self, sk: str) -> tuple[str | None, dict[str, Any]]:
        async with self._async_client() as cli:
            r = await cli.get(
                f"{self._store.rest_url}/bot_sessions",
                headers=self._store._headers(),
                params={"select": "state_name,data_json", "session_key": f"eq.{sk}", "limit": "1"},
            )
            r.raise_for_status()
            rows = r.json()
            if isinstance(rows, list) and rows:
                return rows[0].get("state_name"), dict(rows[0].get("data_json") or {})
            return None, {}

    async def _upsert_async(self, sk: str, payload: dict[str, Any]) -> None:
        body = {"session_key": sk, **payload}
        async with self._async_client() as cli:
            r = await cli.post(
                f"{self._store.rest_url}/bot_sessions",
                headers=self._store._headers(prefer="resolution=merge-duplicates,return=minimal"),
                params={"on_conflict": "session_key"},
                json=body,
            )
            r.raise_for_status()

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        sk = _fmt_key(key)
        state_str = state.state if isinstance(state, State) else state
        # Обновляем только state_name (1 HTTP-запрос вместо read+write!)
        await self._upsert_async(sk, {"state_name": state_str})

    async def get_state(self, key: StorageKey) -> str | None:
        state_name, _ = await self._load_async(_fmt_key(key))
        return state_name

    async def set_data(self, key: StorageKey, data: dict[str, Any]) -> None:
        sk = _fmt_key(key)
        safe_data = json.loads(json.dumps(dict(data), ensure_ascii=False, default=str))
        # Обновляем только data_json (1 HTTP-запрос вместо read+write!)
        await self._upsert_async(sk, {"data_json": safe_data})

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        _, data = await self._load_async(_fmt_key(key))
        return data

    async def close(self) -> None:
        return None
