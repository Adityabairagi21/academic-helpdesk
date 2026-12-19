# 4. Permission matrix and query workflow

Deny by default. Out-of-scope objects return **404**, not 403, so identifiers cannot be probed.

## 4.1 Permission matrix

"Own" = records belonging to the user. "Assigned" = queries currently assigned to that staff member.

| Resource | Student | Staff | Admin |
|---|---|---|---|
| Departments, categories | View active | View active | Manage |
| Student accounts | Own profile, limited fields | Name, roll no., course, contact on assigned queries only | View, approve, update, deactivate |
| Staff accounts | Name on own queries | Own profile | Create, update, move, deactivate |
| FAQs | Active | Active | Manage |
| Documents: metadata and download | If policy allows students or their department | If policy allows staff or their department | All |
| Documents: upload, version, reprocess | No | No | Yes |
| Processing jobs and logs | No | No | Yes |
| Chat sessions | Own | No | View (audited) |
| Answer feedback | Own | No | View |
| Helpdesk queries | Own | Assigned | All |
| Submit query | Yes | No | No |
| Reply | Own, while open | Assigned | No, view only |
| Attachments | Own queries | Assigned queries | All |
| AI analysis, sentiment, drafts | **No** | Assigned; correct analysis | All; correct analysis |
| Similar queries | No | Own department only | All |
| Change status | Confirm closure, reopen | Assigned, per 4.2 | Assign; close Pending with reason |
| Forward | No | Assigned, reason required | Reassign any |
| Service feedback | Own, after resolution | Ratings on own queries | All |
| Announcements | Targeted to them | Targeted to them | Manage |
| Notifications | Own | Own | Own |
| Reports and export | No | Own workload | Institution |
| Settings, AI configuration | No | No | View, edit |
| Audit log | No | No | View only; no one can edit it |

Notes

- Forwarding removes the previous officer's access to the query. The count stays in their reports.
- Deactivation takes effect on the next request: `is_active` and role are checked every time.
- An Admin reading a student chat is a sensitive action and is written to the audit log.
- Roll number, department and email are editable by Admin only, since they decide access.

## 4.2 Status transitions

```mermaid
stateDiagram-v2
  [*] --> Pending: student submits
  Pending --> Assigned: auto rule or Admin
  Pending --> Closed: Admin, reason required
  Assigned --> In_Progress: staff starts or replies
  Assigned --> Pending: forward
  In_Progress --> Awaiting_Student: staff asks for information
  In_Progress --> Resolved: staff, resolution required
  In_Progress --> Pending: forward
  In_Progress --> Assigned: Admin reassigns
  Awaiting_Student --> In_Progress: student replies or staff resumes
  Awaiting_Student --> Resolved: staff, resolution required
  Awaiting_Student --> Pending: forward
  Awaiting_Student --> Assigned: Admin reassigns
  Resolved --> Closed: student confirms or 7 days pass
  Resolved --> Reopened: student, reason required
  Closed --> Reopened: student, within 14 days
  Reopened --> In_Progress: staff resumes
  Reopened --> Assigned: Admin reassigns
  Reopened --> Pending: forward or officer inactive
```

Any pair not shown is rejected. Reassigning an already Assigned query changes the officer, not the status, and is
recorded in assignment history only. Every change goes through one function which, in a single transaction: locks the
row, checks `lock_version`, checks the actor, checks the transition, updates, writes history and audit, and queues
notifications to send after commit.

Deactivating or moving a staff member who holds open queries is blocked until Admin reassigns them or returns them to
Pending. "Returned to Pending" by Admin follows the same path as a forward and needs a reason.

## 4.3 Notifications

| Event | Recipient |
|---|---|
| Registration submitted | Admins |
| Registration approved or rejected | Student (by email; they cannot sign in yet, or at all if rejected) |
| Query submitted | Student; Admins if it needs manual assignment |
| Assigned, reassigned | New officer, student |
| Forwarded | Student; officer once assigned |
| Staff reply, information request, resolved | Student |
| Student reply, closed, reopened | Assigned officer |
| Announcement | Targeted users, written in batches |
| Document processing failed | Uploading Admin |

`dedupe_key` prevents duplicates when a task is retried.
