export function truncatePreview(value: string | null | undefined, maxLength = 160): string {
  const normalized = (value ?? '').replace(/\s+/g, ' ').trim()
  return normalized.length <= maxLength ? normalized : `${normalized.slice(0, maxLength - 1)}...`
}

export const memoryWorkspaceSorts = {
  atoms: ['created_at', 'semantic_type'],
  timeline: ['occurred_at', 'event_type'],
  relationships: ['relation', 'source_id', 'target_id'],
  turns: ['created_at', 'role'],
  training_examples: ['created_at', 'kind', 'status'],
} as const

export function isMemoryWorkspaceSort(view: keyof typeof memoryWorkspaceSorts, sortBy: string | undefined): boolean {
  return !sortBy || (memoryWorkspaceSorts[view] as readonly string[]).includes(sortBy)
}

export function maskFilterValue(key: string, value: string | number): string {
  const text = String(value)
  return key === 'user_id' || key === 'session_id' || key === 'card_id' ? `${text.slice(0, 4)}...${text.slice(-3)}` : text
}

export function buildMemoryWorkspaceExport(exportType: 'memory_workspace_current_view' | 'memory_workspace_selected', view: string, filters: Record<string, string | number | null | undefined>, sort: { sort_by: string; sort_order: string }, page: { page: number; page_size: number }, records: unknown[]) {
  return { export_type: exportType, view, generated_at: new Date().toISOString(), redacted: true, safe_projection: true, filters, sort, page, count: records.length, records }
}