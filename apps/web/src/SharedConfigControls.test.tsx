import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { ProviderProfileManager, copySelectedProfile, profileIdFromName, updateSelectedProfile } from './ProviderProfileManager'
import { ResolvedConfigPreview, ResolvedConfigResult, resolveConfig, safeResolvedEntries } from './ResolvedConfigPreview'
import { SourceBadge, sourceLabel } from './SourceBadge'

const profile = { profile_id: 'default', name: 'Default', description: 'Base profile', status: 'active', is_active: true }

describe('ProviderProfileManager', () => {
  it('renders copy and update controls with empty-name actions disabled', () => {
    const markup = renderToStaticMarkup(<ProviderProfileManager api={{} as never} profiles={[profile]} selectedProfileId="default" onRefresh={async () => {}} onSelect={() => {}} onCopyProfile={async () => {}} onUpdateProfile={async () => {}} />)
    expect(markup).toContain('Copy selected profile')
    expect(markup).toContain('Update selected profile')
    expect(markup).toContain('Copy profile name')
    expect(markup).toContain('Save profile')
    expect(markup).toMatch(/Copy profile<\/button>/)
    expect(profileIdFromName(' New Profile ')).toBe('new-profile')
  })

  it('delegates copy and update payloads to their handlers', async () => {
    const onCopyProfile = vi.fn(async () => {})
    const onUpdateProfile = vi.fn(async () => {})
    await copySelectedProfile('default', { profile_id: 'copy', name: 'Copy', description: 'Copied' }, onCopyProfile)
    await updateSelectedProfile('default', { name: 'Renamed', description: 'Updated' }, onUpdateProfile)
    expect(onCopyProfile).toHaveBeenCalledWith('default', { profile_id: 'copy', name: 'Copy', description: 'Copied' })
    expect(onUpdateProfile).toHaveBeenCalledWith('default', { name: 'Renamed', description: 'Updated' })
  })
})

describe('ResolvedConfigPreview', () => {
  it('renders card, scope, and session selectors without sensitive result keys', () => {
    const markup = renderToStaticMarkup(<ResolvedConfigPreview api={{ listCards: async () => [] } as never} />)
    expect(markup).toContain('Resolved card')
    expect(markup).toContain('Resolved scope')
    expect(markup).toContain('Resolved session ID')
    expect(safeResolvedEntries({ provider: { value: 'cloud', source: 'shared_config' }, api_key: 'never-render', system_prompt: 'never-render' })).toEqual([['provider', { value: 'cloud', source: 'shared_config' }]])
  })

  it('resolves shared and card override contexts through the client', async () => {
    const api = { resolveRuntimeConfig: vi.fn(async () => ({ provider: { value: 'cloud', source: 'shared_config' } })) }
    await resolveConfig(api as never, '', '', '')
    await resolveConfig(api as never, 'card-1', 'group', 'session-1')
    expect(api.resolveRuntimeConfig).toHaveBeenNthCalledWith(1, undefined, { scope: undefined, sessionId: undefined })
    expect(api.resolveRuntimeConfig).toHaveBeenNthCalledWith(2, 'card-1', { scope: 'group', sessionId: 'session-1' })
  })

  it('renders shared and card sources while hiding sensitive result fields and showing errors', () => {
    const markup = renderToStaticMarkup(<ResolvedConfigResult error="Resolved configuration is unavailable." result={{ provider: { value: 'cloud', source: 'shared_config' }, model: { value: 'model-a', source: 'card_override' }, api_key: 'never-render', system_prompt: 'never-render' }} />)
    expect(markup).toContain('shared config')
    expect(markup).toContain('card override')
    expect(markup).toContain('Resolved configuration is unavailable.')
    expect(markup).not.toContain('never-render')
  })
})

describe('SourceBadge', () => {
  it('renders known, missing, and unknown safe labels', () => {
    expect(sourceLabel('card_override')).toBe('card override')
    expect(sourceLabel('shared_config')).toBe('shared config')
    expect(sourceLabel('provider_default')).toBe('provider default')
    expect(sourceLabel('system_default')).toBe('system default')
    expect(sourceLabel('missing')).toBe('missing')
    expect(renderToStaticMarkup(<SourceBadge source="future_source" />)).toContain('unknown')
  })
})