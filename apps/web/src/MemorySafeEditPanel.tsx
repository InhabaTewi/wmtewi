import { useState } from 'react'
import { ApiError, type ApiClient, type MemoryAuditEvent, type MemoryClearPreview, type MemoryDeleteSchema, type MemoryEditSchema, type MemoryEditView, type MemoryRevision } from './api'

const editConfirmPhrase = 'EDIT_MEMORY_RECORD'
const deleteConfirmPhrase = 'DELETE_MEMORY_RECORD'
const unsupportedEditReason = 'Safe edit is not enabled for this view in T09-11D-4A because there is no stable safe write contract yet.'
const unsupportedDeleteReason = 'Delete is not enabled for this view in T09-11D-5A because there is no stable safe delete contract yet.'

function safeError(error: unknown, action: 'edit' | 'delete'): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return `Record changed since loaded. Reload ${action === 'delete' ? 'delete ' : ''}schema before ${action === 'delete' ? 'deleting' : 'editing'}.`
    if (error.status === 403) return 'Admin permission required.'
    if (error.status === 400 || error.status === 422) return `${action === 'delete' ? 'Delete' : 'Edit'} validation failed. Review the confirmation and safe values.`
  }
  return `Safe ${action} request failed.`
}

function initialJson(schema: MemoryEditSchema): string {
  const payload = Object.fromEntries(schema.editable_fields.filter(field => schema.safe_current_payload[field] !== undefined).map(field => [field, schema.safe_current_payload[field]]))
  return JSON.stringify(payload, null, 2)
}

export function MemorySafeEditPanel({ api, view, recordId, onRefresh }: { api: ApiClient; view: MemoryEditView; recordId: string; onRefresh: (record?: Record<string, unknown>) => void }) {
  const [schema, setSchema] = useState<MemoryEditSchema | null>(null)
  const [deleteSchema, setDeleteSchema] = useState<MemoryDeleteSchema | null>(null)
  const [clearPreview, setClearPreview] = useState<MemoryClearPreview | null>(null)
  const [editor, setEditor] = useState('')
  const [confirm, setConfirm] = useState('')
  const [reason, setReason] = useState('')
  const [deleteConfirm, setDeleteConfirm] = useState('')
  const [deleteReason, setDeleteReason] = useState('')
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [revisions, setRevisions] = useState<MemoryRevision[] | null>(null)
  const [audit, setAudit] = useState<MemoryAuditEvent[] | null>(null)
  const supported = view === 'atom'

  const loadSchema = async () => { try { const next = await api.getMemoryEditSchema(view, recordId); setSchema(next); setEditor(initialJson(next)); setError(''); setSuccess('') } catch (nextError) { setError(safeError(nextError, 'edit')) } }
  const loadDeleteSchema = async () => { try { setDeleteSchema(await api.getMemoryDeleteSchema(view, recordId)); setError(''); setSuccess('') } catch (nextError) { setError(safeError(nextError, 'delete')) } }
  const loadRevisions = async () => { try { setRevisions(await api.listMemoryRecordRevisions(view, recordId)); setError('') } catch (nextError) { setError(safeError(nextError, 'edit')) } }
  const loadAudit = async () => { try { setAudit(await api.listMemoryAuditEvents({ view_type: view, record_id: recordId })); setError('') } catch (nextError) { setError(safeError(nextError, 'edit')) } }
  const loadClearPreview = async () => { try { setClearPreview(await api.getMemoryClearPreview({ view_type: 'atom', scope: typeof deleteSchema?.safe_record_preview.scope === 'string' ? deleteSchema.safe_record_preview.scope : undefined, session_id: typeof deleteSchema?.safe_record_preview.session_id === 'string' ? deleteSchema.safe_record_preview.session_id : undefined, include_turns: false, include_training_examples: false })); setError('') } catch { setError('Clear preview is unavailable.') } }

  let payload: Record<string, unknown> | null = null
  try { const parsed = JSON.parse(editor || '{}'); if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) payload = parsed as Record<string, unknown> } catch { /* Parse state is rendered below. */ }
  const allowed = schema?.editable_fields ?? []
  const fieldsAllowed = payload !== null && Object.keys(payload).length > 0 && Object.keys(payload).every(field => allowed.includes(field))
  const canSubmit = supported && schema?.edit_supported && confirm === editConfirmPhrase && fieldsAllowed
  const canDelete = supported && deleteSchema?.delete_supported && Boolean(deleteSchema.current_record_hash) && deleteConfirm === deleteConfirmPhrase

  const submitEdit = async () => {
    if (!canSubmit || !schema?.current_record_hash || !payload) return
    try {
      const result = await api.patchMemoryRecord('atom', recordId, { expected_record_hash: schema.current_record_hash, confirm, reason: reason || undefined, payload })
      setConfirm(''); setReason(''); onRefresh(result.record)
      await loadSchema(); await loadRevisions(); await loadAudit(); setSuccess('Memory record saved safely.')
    } catch (nextError) { setSuccess(''); setError(safeError(nextError, 'edit')) }
  }

  const submitDelete = async () => {
    if (!canDelete || !deleteSchema?.current_record_hash) return
    try {
      const result = await api.deleteMemoryRecord('atom', recordId, { expected_record_hash: deleteSchema.current_record_hash, confirm: deleteConfirm, reason: deleteReason || undefined })
      setDeleteConfirm(''); setDeleteReason(''); onRefresh(result.record)
      await loadRevisions(); await loadAudit(); setSuccess('Memory record soft-deleted safely.')
    } catch (nextError) { setSuccess(''); setError(safeError(nextError, 'delete')) }
  }

  return <section className="memory-safe-edit" aria-label="Memory safe edit">
    <h4>Safe edit capability</h4>
    {supported ? <><p>Atom edit is enabled with confirmation, record hash, revision, and audit.</p><div className="memory-safe-edit-actions"><button onClick={() => void loadSchema()}>Edit JSON</button><button onClick={() => void loadRevisions()}>View revisions</button><button onClick={() => void loadAudit()}>View audit events</button></div></> : <><p>{unsupportedEditReason}</p><button disabled title="No stable safe write contract in T09-11D-4A.">Edit JSON</button></>}
    {error && <p role="alert" className="error-banner">{error}</p>}
    {success && <p className="memory-edit-success">{success}</p>}
    {schema && <div className="memory-editor"><p>Allowed fields: {schema.editable_fields.join(', ')}</p><p>Record hash: <code>{schema.current_record_hash}</code></p>{schema.edit_supported ? <><textarea aria-label="Memory edit JSON" value={editor} onChange={event => setEditor(event.target.value)} />{(!payload || !fieldsAllowed) && <p role="alert">Provide a non-empty JSON object containing only allowed fields.</p>}<label>Confirmation phrase<input aria-label="Memory edit confirmation" value={confirm} onChange={event => setConfirm(event.target.value)} /></label><label>Reason<input aria-label="Memory edit reason" value={reason} onChange={event => setReason(event.target.value)} /></label><button disabled={!canSubmit} onClick={() => void submitEdit()}>Save atom edit</button></> : <p>{schema.reason}</p>}</div>}
    <section className="memory-delete" aria-label="Memory delete capability"><h4>Delete capability</h4>{supported ? <><p>Atom delete is a reversible soft delete and requires confirmation.</p><button onClick={() => void loadDeleteSchema()}>Load delete schema</button></> : <><p>{unsupportedDeleteReason}</p><button disabled title="No stable safe delete contract in T09-11D-5A.">Delete unsupported</button></>}{deleteSchema && <div className="memory-editor"><p>Soft delete: {String(deleteSchema.soft_delete)}</p><p>Delete hash: <code>{deleteSchema.current_record_hash}</code></p>{deleteSchema.delete_supported ? <><p>High-risk action. The record leaves the default active workspace.</p><label>Delete confirmation phrase<input aria-label="Memory delete confirmation" value={deleteConfirm} onChange={event => setDeleteConfirm(event.target.value)} /></label><label>Delete reason<input aria-label="Memory delete reason" value={deleteReason} onChange={event => setDeleteReason(event.target.value)} /></label><button disabled={!canDelete} onClick={() => void submitDelete()}>Delete Memory Record</button></> : <><p>{deleteSchema.reason}</p><button disabled>Delete Memory Record</button></>}</div>}</section>
    <section className="memory-clear-preview" aria-label="Memory clear preview"><h4>Clear range preview</h4><p>Preview uses this atom's safe scope/session context and does not modify records.</p><button disabled={!supported} onClick={() => void loadClearPreview()}>Preview clear range</button><button disabled title="Range clear execution is not enabled in T09-11D-5B.">Clear range execution — planned</button>{clearPreview && <div className="memory-history"><p>{clearPreview.reason}</p><p>Matched atoms: {clearPreview.matched_counts.atoms ?? 0}</p><p>Confirmation phrase: {clearPreview.confirm_phrase}</p>{clearPreview.sample_records.map((record, index) => <span key={`${String(record.id)}-${index}`}>{String(record.preview ?? 'safe record')}</span>)}</div>}</section>
    {revisions && <section className="memory-history"><h4>Revisions</h4>{revisions.length ? revisions.map(item => <div key={item.revision_number}><strong>Revision {item.revision_number}</strong><span>{item.edited_at} · {item.changed_fields.join(', ')}</span><span>{item.record_hash_before.slice(0, 12)} → {item.record_hash_after.slice(0, 12)}</span>{item.reason && <span>{item.reason}</span>}</div>) : <p>No revisions yet.</p>}</section>}
    {audit && <section className="memory-history"><h4>Audit events</h4>{audit.length ? audit.map((item, index) => <div key={`${item.created_at}-${index}`}><strong>{item.action} · {item.result}</strong><span>{item.created_at} · {item.changed_fields.join(', ') || 'no changed fields'}</span>{item.reason && <span>{item.reason}</span>}</div>) : <p>No audit events yet.</p>}</section>}
  </section>
}