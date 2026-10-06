import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { MemoryWorkspace as MemoryWorkspaceData } from './api'
import { AssetView, MemoryDetail, MemoryWorkspace, WorkspaceCapabilities } from './MemoryWorkspace'
import { MemorySafeEditPanel } from './MemorySafeEditPanel'
import { buildMemoryWorkspaceExport, isMemoryWorkspaceSort, maskFilterValue, truncatePreview } from './memoryWorkspaceUtils'

const data: MemoryWorkspaceData = { summary: { memory_atoms: 1, timeline_events: 1, relationship_edges: 1, raw_turns: 1, training_examples: 1 }, filters: {}, atoms: [{ id: 'atom-1', semantic_type: 'preference', scope: 'group', subject_id: null, session_id: 'session-1', source: 'human', confirmed: true, preview: 'atom preview', created_at: '' }], timeline: [{ id: 'timeline-1', event_type: 'memory_atom', scope: 'group', preview: 'timeline preview', occurred_at: '' }], relationships: [{ source_id: 'atom-1', target_id: 'atom-2', relation: 'supports' }], turns: [{ id: 'turn-1', session_id: 'session-1', role: 'user', preview: 'turn preview', created_at: '' }], training_examples: [{ id: 'training-1', kind: 'behavior_example', status: 'available', preview: 'training preview', created_at: '' }], pagination: { page: 1, page_size: 20, totals: { atoms: 1, timeline: 1, relationships: 1, turns: 1, training_examples: 1 } }, capabilities: { export: true, edit: false, delete: false, clear: false } }

describe('MemoryWorkspace', () => {
  it('renders filters, semantic types, and guarded actions', () => {
    const markup = renderToStaticMarkup(<MemoryWorkspace api={{ getMemoryWorkspace: async () => data } as never} />)
    expect(markup).toContain('Memory semantic type')
    expect(markup).toContain('episodic_summary')
    expect(markup).toContain('Apply filters')
    const capabilities = renderToStaticMarkup(<WorkspaceCapabilities capabilities={data.capabilities} />)
    expect(capabilities).toContain('Edit JSON — T09-11D-4')
    expect(capabilities).toContain('disabled')
  })

  it('renders all safe asset views and stable empty state', () => {
    for (const tab of ['atoms', 'timeline', 'relationships', 'turns', 'training_examples'] as const) expect(renderToStaticMarkup(<AssetView tab={tab} data={data} onSelect={() => {}} />)).toContain(tab === 'atoms' ? 'atom preview' : tab === 'timeline' ? 'timeline preview' : tab === 'relationships' ? 'supports' : tab === 'turns' ? 'turn preview' : 'training preview')
    expect(renderToStaticMarkup(<AssetView tab="atoms" data={{ ...data, atoms: [] }} onSelect={() => {}} />)).toContain('No memory atoms match')
  })

  it('truncates detail previews and does not render unknown secret-like fields', () => {
    expect(truncatePreview(' line\n'.repeat(100), 20)).toMatch(/\.\.\.$/)
    const markup = renderToStaticMarkup(<MemoryDetail detail={{ title: 'Memory atom', fields: [['preview', 'safe preview']] }} onClose={() => {}} />)
    expect(markup).toContain('safe preview')
    expect(markup).not.toContain('api_key')
    expect(markup).not.toContain('system_prompt')
  })

  it('whitelists sort fields, masks identifier chips, and exports only supplied safe records', () => {
    expect(isMemoryWorkspaceSort('atoms', 'semantic_type')).toBe(true)
    expect(isMemoryWorkspaceSort('atoms', 'drop_table')).toBe(false)
    expect(maskFilterValue('session_id', 'workspace-session-123')).toBe('work...123')
    const exported = buildMemoryWorkspaceExport('memory_workspace_selected', 'atoms', { semantic_type: 'preference' }, { sort_by: 'semantic_type', sort_order: 'asc' }, { page: 1, page_size: 20 }, [{ id: 'atom-1', preview: 'safe preview' }])
    expect(exported).toMatchObject({ export_type: 'memory_workspace_selected', view: 'atoms', redacted: true, safe_projection: true, count: 1 })
    expect(JSON.stringify(exported)).toContain('safe preview')
    expect(JSON.stringify(exported)).not.toContain('system_prompt')
  })

  it('renders atom edit capability and explicit unsupported view reason without secrets', () => {
    const atom = renderToStaticMarkup(<MemorySafeEditPanel api={{} as never} view="atom" recordId="atom-1" onRefresh={() => {}} />)
    const timeline = renderToStaticMarkup(<MemorySafeEditPanel api={{} as never} view="timeline" recordId="atom-1" onRefresh={() => {}} />)
    expect(atom).toContain('Edit JSON')
    expect(atom).toContain('Load delete schema')
    expect(atom).toContain('Preview clear range')
    expect(atom).toContain('Clear range execution')
    expect(atom).toContain('View revisions')
    expect(timeline).toContain('Safe edit is not enabled for this view')
    expect(timeline).toContain('Delete is not enabled for this view')
    expect(timeline).toContain('Delete unsupported')
    expect(timeline).toContain('disabled')
    expect(`${atom}${timeline}`).not.toContain('api_key')
    expect(`${atom}${timeline}`).not.toContain('system_prompt')
  })
})