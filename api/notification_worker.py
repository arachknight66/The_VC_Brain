"""Leased, bounded delivery for organization-configured Slack notifications."""
from __future__ import annotations

import json
import logging

import requests

from api.database import tenant_connection
from api.notifications import NotificationConfigurationError, decrypt_webhook

logger = logging.getLogger("vc_brain.notifications")
MAX_ATTEMPTS = 5


def _finish_delivery(
    organization_id: str,
    notification_id: str,
    worker_id: str,
    *,
    failure_code: str | None,
    retry_delay_seconds: int | None = None,
) -> bool:
    with tenant_connection(organization_id) as connection:
        with connection.cursor() as cursor:
            if failure_code is None:
                cursor.execute(
                    """UPDATE vc_notification_outbox
                       SET status = 'delivered', delivered_at = now(), last_error = NULL,
                           lease_owner = NULL, lease_expires_at = NULL
                       WHERE organization_id = %s AND id = %s AND status = 'delivering'
                         AND lease_owner = %s AND lease_expires_at > now()
                       RETURNING id""",
                    (organization_id, notification_id, worker_id),
                )
                updated = cursor.fetchone()
                if updated:
                    cursor.execute(
                        """UPDATE vc_slack_integrations SET last_delivery_at = now(), last_error = NULL
                           WHERE organization_id = %s""",
                        (organization_id,),
                    )
                return updated is not None

            final = retry_delay_seconds is None
            cursor.execute(
                """UPDATE vc_notification_outbox
                   SET status = %s,
                       available_at = CASE WHEN %s::integer IS NULL THEN available_at
                                           ELSE now() + (%s::integer * interval '1 second') END,
                       last_error = %s, lease_owner = NULL, lease_expires_at = NULL
                   WHERE organization_id = %s AND id = %s AND status = 'delivering'
                     AND lease_owner = %s AND lease_expires_at > now()
                   RETURNING id""",
                (
                    "failed" if final else "queued", retry_delay_seconds,
                    retry_delay_seconds, failure_code, organization_id, notification_id, worker_id,
                ),
            )
            updated = cursor.fetchone()
            if updated:
                cursor.execute(
                    """UPDATE vc_slack_integrations SET last_error = %s
                       WHERE organization_id = %s""",
                    (failure_code, organization_id),
                )
            return updated is not None


def _post_if_organization_active(
    organization_id: str,
    notification_id: str,
    worker_id: str,
    webhook: str,
    payload: dict,
    *,
    attempt: int,
) -> tuple[bool, str | None, int | None]:
    """Serialize the external send with organization deletion using a row lock.

    The bounded Slack request runs while holding a shared lock on the organization
    row. Deletion takes an exclusive row lock before tombstoning, so it either
    commits first (and this request is suppressed) or waits for the already-started
    delivery to finish before deletion becomes effective.
    """
    with tenant_connection(organization_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT deleted_at FROM vc_organizations WHERE id=%s FOR SHARE",
                (organization_id,),
            )
            organization = cursor.fetchone()
            if not organization or organization[0] is not None:
                cursor.execute(
                    """UPDATE vc_notification_outbox
                       SET status='failed',last_error='organization_deletion_requested',
                           lease_owner=NULL,lease_expires_at=NULL
                       WHERE organization_id=%s AND id=%s AND status='delivering' AND lease_owner=%s""",
                    (organization_id, notification_id, worker_id),
                )
                return False, None, None
            cursor.execute(
                """SELECT id FROM vc_notification_outbox
                   WHERE organization_id=%s AND id=%s AND status='delivering'
                     AND lease_owner=%s AND lease_expires_at>now()
                   FOR UPDATE""",
                (organization_id, notification_id, worker_id),
            )
            if not cursor.fetchone():
                return False, None, None
            try:
                response = requests.post(webhook, json=payload, timeout=8, allow_redirects=False)
                if 200 <= response.status_code < 300:
                    return True, None, None
                failure_code = f"slack_http_{response.status_code}"
                retry_delay = None
                if response.status_code == 429 or response.status_code >= 500:
                    retry_delay = min(3600, 15 * (2 ** max(0, attempt - 1))) if attempt < MAX_ATTEMPTS else None
                return True, failure_code, retry_delay
            except requests.RequestException as exc:
                failure_code = "slack_network_error"
                retry_delay = min(3600, 15 * (2 ** max(0, attempt - 1))) if attempt < MAX_ATTEMPTS else None
                logger.warning("Slack notification request failed org=%s reason=%s", organization_id, exc.__class__.__name__)
                return True, failure_code, retry_delay


def deliver_one_slack_notification(organization_id: str, worker_id: str) -> bool:
    """Claim and deliver at most one outbox item; all failures remain inspectable."""
    with tenant_connection(organization_id) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE vc_notification_outbox
                   SET status = 'failed', last_error = 'delivery_attempts_exhausted',
                       lease_owner = NULL, lease_expires_at = NULL
                   WHERE organization_id = %s AND provider = 'slack' AND attempts >= %s
                     AND status = 'delivering' AND lease_expires_at <= now()""",
                (organization_id, MAX_ATTEMPTS),
            )
            cursor.execute(
                """WITH candidate AS (
                     SELECT id FROM vc_notification_outbox
                     WHERE organization_id = %s AND provider = 'slack'
                       AND available_at <= now() AND attempts < %s
                       AND (status = 'queued' OR
                            (status = 'delivering' AND lease_expires_at <= now()))
                     ORDER BY available_at, created_at, id
                     FOR UPDATE SKIP LOCKED LIMIT 1
                   )
                   UPDATE vc_notification_outbox AS event
                   SET status = 'delivering', attempts = attempts + 1,
                       lease_owner = %s, lease_expires_at = now() + interval '45 seconds'
                   FROM candidate
                   WHERE event.organization_id = %s AND event.id = candidate.id
                   RETURNING event.id, event.payload, event.attempts""",
                (organization_id, MAX_ATTEMPTS, worker_id, organization_id),
            )
            row = cursor.fetchone()
            if not row:
                return False
            cursor.execute(
                "SELECT encrypted_webhook FROM vc_slack_integrations WHERE organization_id = %s",
                (organization_id,),
            )
            integration = cursor.fetchone()
    notification_id, payload, attempt = row
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not integration:
        _finish_delivery(
            organization_id, notification_id, worker_id, failure_code="integration_removed",
        )
        return True
    try:
        webhook = decrypt_webhook(integration[0])
    except NotificationConfigurationError:
        _finish_delivery(
            organization_id, notification_id, worker_id, failure_code="webhook_decryption_failed",
        )
        logger.error("Slack notification cannot decrypt configured integration org=%s", organization_id)
        return True

    eligible, failure_code, retry_delay = _post_if_organization_active(
        organization_id, notification_id, worker_id, webhook, payload, attempt=attempt,
    )
    if not eligible:
        return True

    delivered = _finish_delivery(
        organization_id, notification_id, worker_id,
        failure_code=failure_code, retry_delay_seconds=retry_delay,
    )
    if failure_code and delivered:
        logger.warning("Slack notification delivery failed org=%s code=%s", organization_id, failure_code)
    return True
