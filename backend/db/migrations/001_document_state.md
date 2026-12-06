# Document ownership rollout

For existing PostgreSQL installations, stop all old backend instances and take a database backup before applying `001_document_state.sql` through the normal migration account. The migration expects the existing `documents` table and its `user_id` column. Apply it once. For a fresh database, the SQLAlchemy model already includes the new state column.

Existing rows become `legacy` even when they contain a user ID. Existing vectors are left in place. The supported path for making a document available again is a new authenticated upload of the original PDF. Preserve any old Chroma storage separately during rollout. Compose mounts a named volume at `/app/chroma_db`; other deployments must provide persistent storage at `CHROMA_PATH` or the default `chroma_db` directory.

Deploy the updated backend after migration. Rolling back to an older backend would restore retrieval by file ID alone. Keep old versions offline when investigating a failed rollout.

## Interrupted operations

A pending or deleting row makes the document inaccessible. PostgreSQL row locks serialize publication, retrieval, and deletion for a document. On upload failure, the service checks whether publication actually committed before attempting cleanup. If cleanup fails, the row remains available for a retry.

An operator can identify interrupted operations using the following read-only query while uploads and deletions are stopped.

```sql
SELECT id, user_id, state, created_at
FROM documents
WHERE state IN ('pending', 'deleting')
ORDER BY created_at;
```

After confirming the operation has stopped and the owner and document ID match, retry the authenticated owner endpoint `DELETE /workflow/documents/{file_id}`. For an upload interrupted before the client received its ID, give that ID only to its verified owner. A successful deletion returns 204. A later call after completed deletion returns 404. Rows without a verified owner and legacy vectors are excluded from cleanup.
