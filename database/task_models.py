"""Domain model for personal tasks."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Task:
    id: int
    user_id: int
    title: str
    description: str | None
    due_date: str | None
    due_time: str | None
    priority: int
    status: str
    source: str
    created_at: str
    updated_at: str
    completed_at: str | None
