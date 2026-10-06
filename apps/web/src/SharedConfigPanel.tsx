import { useEffect, useState } from 'react'
import type { ApiClient } from './api'
import { ProviderConfigCards } from './ProviderConfigCards'
import { ProviderProfileManager } from './ProviderProfileManager'
import { ResolvedConfigPreview } from './ResolvedConfigPreview'

type ProviderMode = 'cloud' | 'local_worker' | 'prefer_local_with_cloud_fallback'
type Profile = { profile_id: string; name: string; description: string | null; status: string; is_active: boolean }
const modes: { value: ProviderMode; label: string }[] = [{ value: 'cloud', label: 'Cloud' }, { value: 'local_worker', label: 'Local worker' }, { value: 'prefer_local_with_cloud_fallback', label: 'Prefer local with cloud fallback' }]

export function SharedConfigPanel({ api }: { api: ApiClient }) {
  const [config, setConfig] = useState<Record<string, unknown>>({})
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [runtime, setRuntime] = useState<Record<string, unknown>>({})
  const [selectedProfileId, setSelectedProfileId] = useState('')
  const [error, setError] = useState('')
  const load = async () => { try { const [nextConfig, nextProfiles, nextRuntime] = await Promise.all([api.getSharedConfig(), api.listProviderProfiles(), api.getModelRuntime()]); setConfig(nextConfig); setProfiles(nextProfiles); setRuntime(nextRuntime); setSelectedProfileId(current => current || nextProfiles.find(p => p.is_active)?.profile_id || nextProfiles.find(p => p.status !== 'archived')?.profile_id || nextProfiles[0]?.profile_id || '') } catch (e) { setError(e instanceof Error ? e.message : 'Configuration unavailable') } }
  useEffect(() => { void load() }, [api])
  const save = async () => { try { await api.updateSharedConfig(config); await load() } catch (e) { setError(e instanceof Error ? e.message : 'Save failed') } }
  const setJson = (key: string, value: string) => { try { setConfig(previous => ({ ...previous, [key]: JSON.parse(value) })); setError('') } catch { setError(`${key} must be valid JSON`) } }
  const copyProfile = async (sourceProfileId: string, payload: { profile_id: string; name: string; description?: string }) => { const copied = await api.copyProviderProfile(sourceProfileId, payload); await load(); setSelectedProfileId(copied.profile_id) }
  const updateProfile = async (profileId: string, payload: { name: string; description?: string }) => { await api.updateProviderProfile(profileId, payload); await load(); setSelectedProfileId(profileId) }
  return <section className="shared-config" aria-label="Shared Config"><h3>Shared Config / Model Runtime</h3>{error && <p role="alert" className="error-banner">{error}</p>}<ProviderProfileManager api={api} profiles={profiles} selectedProfileId={selectedProfileId} onRefresh={load} onSelect={setSelectedProfileId} onCopyProfile={copyProfile} onUpdateProfile={updateProfile} />{selectedProfileId ? <ProviderConfigCards api={api} profileId={selectedProfileId} /> : <p>Select a provider profile to edit provider configs.</p>}<h4>Shared Dialogue Config</h4><label>History limit<input aria-label="History limit" type="number" value={String(config.history_limit ?? 30)} onChange={e => setConfig({ ...config, history_limit: Number(e.target.value) })} /></label><label>Default provider<input aria-label="Default provider" value={String(config.default_provider ?? '')} onChange={e => setConfig({ ...config, default_provider: e.target.value })} /></label><label>Default model<input aria-label="Default model" value={String(config.default_model ?? '')} onChange={e => setConfig({ ...config, default_model: e.target.value })} /></label><label>Provider mode<select aria-label="Provider mode" value={String(config.provider_mode ?? 'cloud')} onChange={e => setConfig({ ...config, provider_mode: e.target.value as ProviderMode })}>{modes.map(mode => <option key={mode.value} value={mode.value}>{mode.label}</option>)}</select></label>{['fallback_policy', 'timeout_config', 'retry_config', 'memory_config', 'airi_modules'].map(key => <label key={key}>{key}<textarea aria-label={key} defaultValue={JSON.stringify(config[key] ?? {})} onBlur={e => setJson(key, e.currentTarget.value)} /></label>)}<button onClick={() => void save()}>Save shared config</button><h4>Model Runtime Summary</h4><pre>{JSON.stringify(runtime, null, 2)}</pre><ResolvedConfigPreview api={api} /><p>Secret value editing is disabled until Secret Manager is available.</p><p>Saved config only. Runtime integration planned later.</p></section>
}
