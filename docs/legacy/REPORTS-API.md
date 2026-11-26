# Phase 5 reports, approval and delivery contracts

All routes are inside `/api/v1/tasks`, require an active bearer session, and use the existing ADMIN/EMPLOYEE roles. Admin list visibility does not grant decision rights on another administrator's call. All mutations use UUID Idempotency-Key headers and the existing encrypted per-employee/API receipt workflow on Android.

| Endpoint | Permission and behavior |
|---|---|
| GET `/pending-approvals?offset=0&limit=50` | Active admin; only their originally assigned pending calls. Limit 1–100. |
| POST `/{call_id}/reports` | Current accepted active LEAD employee only; creates next immutable report version and PENDING_APPROVAL state; 201. |
| GET `/{call_id}/reports` | Admin or any engineer historically assigned to this call; snapshots, decisions, PDF metadata and delivery events; no storage paths. |
| POST `/{call_id}/reports/{report_id}/review` | Original assigner, still active ADMIN; latest pending version only. |
| GET `/{call_id}/reports/{report_id}/pdf` | Same protected history readers; approved and generated PDF only; no-store, attachment filename. |

Final report body:

```json
{
  "work_performed": "Consolidated work performed",
  "findings": "Current findings",
  "resolution_status": "COMPLETED",
  "resolution": "Resolution and verification",
  "remarks": "Optional remarks"
}
```

All fields except remarks are nonblank. COMPLETED identifies a final report; unfinished work uses the retained On Hold workflow. Customer/site/original issue, submitting lead, every participating engineer/assignment, complete previous work and every attached service photo are server-snapshotted. Clients cannot supply another engineer, customer, timestamp or approval identity. Required-photo calls need at least one photo already attached to call work; optional-photo calls permit none. Add required photos through existing work updates before submitting. All participants' history remains in the immutable report even after reassignment. Supporters and ended leads cannot submit final reports.

Review body:

```json
{"decision": "REJECTED", "remarks": "Required explanation for rework"}
```

Decision is APPROVED or REJECTED; rejection remarks must be nonblank. The decision identity/time comes from session/PostgreSQL. The immutable original assigner must still be an active admin. Another admin cannot review, even after reassigning engineers. A deactivated/demoted original assigner is an operational ownership blocker; no bypass is introduced.

State transitions:

- OPEN / ON_HOLD / REWORK → lead submission → PENDING_APPROVAL. Work/upload/reassignment are blocked while pending.
- PENDING_APPROVAL → original assigner rejects → REWORK. Version and rejection remain unchanged; no outbox, PDF or customer email is created.
- REWORK → current accepted lead submits NEW version → PENDING_APPROVAL.
- PENDING_APPROVAL → original assigner approves → CLOSED. Work/reassignment/report submission are blocked; report/review are immutable. One delivery job is inserted in the approval transaction.

The existing task mutation lock and call row lock serialize competing submissions/reviews/reassignment. A repeated matching receipt returns the original result; another key cannot add another decision. Database triggers additionally enforce current accepted lead, latest pending review, original-assigner ownership, state changes and approved-only outbox/PDF metadata.

Migration 006 extends existing service_reports/report_reviews/delivery_jobs, adds report_pdfs and immutable delivery_attempt_events. Prior migrations are unchanged. Retained reports use workflow_version=0; retained delivery jobs use managed_version=0 and are never automatically re-sent by the new worker. Legacy snapshots remain readable; no invented approvals, names or PDFs are backfilled.

## Delivery state meanings

QUEUED waits for worker. PROCESSING is a durable attempt. FAILED schedules a retry after a confirmed safe failure; exponential delays are 30/60/120/240 seconds, maximum five processing attempts. BLOCKED means permanent failure or exhausted attempts. TEST_STORED means a local RFC822 test message with PDF exists; it is **not customer delivery**, and sent_at stays null. SENT means the SMTP server accepted the message after DATA; it does **not** prove inbox delivery. UNCERTAIN means the provider may have accepted it; automatic resend is blocked.

One PostgreSQL session advisory lock (4312045) spans worker processing and SMTP handoff. A SENDING event commits before handoff; stale attempts with that event become UNCERTAIN. Interrupted processing before handoff is safe to retry. Stable Message-ID and unique approval job identify an attempt series, but SMTP does not guarantee exactly-once delivery or deduplicate Message-ID. Therefore unknown outcomes are never retried automatically. Terminal jobs are immutable through normal updates; no resend endpoint exists.

Reconcile UNCERTAIN using the provider's logs and stored Message-ID before any separately authorized operational repair. Preserve attempt events and do not reset a job to QUEUED blindly. Test jobs are terminal and never turn into real email merely by changing EMAIL_ADAPTER. Legacy jobs are excluded. These conservative restrictions favor avoiding duplicate customer email over automatic recovery from an unknown result.

PDFs contain approved snapshot data, full service history, relevant photos, service dates and reviewer details. Template uses navy/teal/white, optional configured company name/logo and no invented company identity. PDFs and test messages live privately below ATTENDANCE_MEDIA_ROOT; hashes/sizes and generation dates are recorded. Missing photos or failed PDF generation prevent email submission and produce retry/block status.
