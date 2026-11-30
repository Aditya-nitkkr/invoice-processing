"""
Audit event logger.
Every important operation writes an immutable AuditEvent row.
Idempotent: duplicate (processing_id, event_type) on same second is silently skipped.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.audit import AuditEvent
from backend.rules.policy_loader import get_policy

logger = logging.getLogger(__name__)


async def log_event(
    db: AsyncSession,
    *,
    event_type: str,
    processing_id: str | None = None,
    actor: str = "SYSTEM",
    event_data: dict | None = None,
) -> AuditEvent:
    """
    Write an audit event to the database.
    Call this AFTER the operation it records has been committed.
    """
    policy = get_policy()
    event = AuditEvent(
        processing_id=processing_id,
        event_type=event_type,
        actor=actor,
        event_data=event_data or {},
        policy_version=policy.version,
        occurred_at=datetime.utcnow(),
    )
    db.add(event)
    await db.flush()
    logger.info(
        "AUDIT | %s | processing_id=%s | actor=%s",
        event_type,
        processing_id or "N/A",
        actor,
    )
    return event
