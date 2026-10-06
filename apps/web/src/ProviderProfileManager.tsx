import { useEffect, useState } from 'react'
import type { ApiClient, ProviderProfile } from './api'

type ProfilePayload = { name: string; description?: string }
type CopyPayload = ProfilePayload & { profile_id: string }

export function profileIdFromName(name: string): string { return name.trim().toLowerCase().replace(/[^a-z0-9_-]/g, '-') }
export async function copySelectedProfile(sourceProfileId: string, payload: CopyPayload, onCopyProfile: (sourceProfileId: string, payload: CopyPayload) => Promise<void>): Promise<void> { await onCopyProfile(sourceProfileId, payload) }
export async function updateSelectedProfile(profileId: string, payload: ProfilePayload, onUpdateProfile: (profileId: string, payload: ProfilePayload) => Promise<void>): Promise<void> { await onUpdateProfile(profileId, payload) }

export function ProviderProfileManager({ api, profiles, selectedProfileId, onRefresh, onSelect, onCopyProfile, onUpdateProfile }: { api: ApiClient; profiles: ProviderProfile[]; selectedProfileId: string; onRefresh: () => Promise<void>; onSelect: (id: string) => void; onCopyProfile: (sourceProfileId: string, payload: CopyPayload) => Promise<void>; onUpdateProfile: (profileId: string, payload: ProfilePayload) => Promise<void> }) {
	const [newName, setNewName] = useState('')
	const [copyName, setCopyName] = useState('')
	const [copyDescription, setCopyDescription] = useState('')
	const [editName, setEditName] = useState('')
	const [editDescription, setEditDescription] = useState('')
	const [message, setMessage] = useState('')
	const [error, setError] = useState('')
	const selectedProfile = profiles.find(profile => profile.profile_id === selectedProfileId)
	useEffect(() => { setEditName(selectedProfile?.name ?? ''); setEditDescription(selectedProfile?.description ?? '') }, [selectedProfile])
	const report = async (work: () => Promise<void>, success: string) => { try { await work(); setError(''); setMessage(success) } catch { setMessage(''); setError('Profile action could not be completed.') } }
	const create = () => report(async () => { const trimmedName = newName.trim(); if (!trimmedName) return; const created = await api.createProviderProfile({ profile_id: profileIdFromName(trimmedName), name: trimmedName }); setNewName(''); await onRefresh(); onSelect(created.profile_id) }, 'Profile created.')
	const copy = () => report(async () => { const trimmedName = copyName.trim(); if (!selectedProfileId || !trimmedName) return; await copySelectedProfile(selectedProfileId, { profile_id: profileIdFromName(trimmedName), name: trimmedName, description: copyDescription.trim() || undefined }, onCopyProfile); setCopyName(''); setCopyDescription('') }, 'Profile copied. Provider configs were copied.')
	const update = () => report(async () => { const trimmedName = editName.trim(); if (!selectedProfileId || !trimmedName) return; await updateSelectedProfile(selectedProfileId, { name: trimmedName, description: editDescription.trim() || undefined }, onUpdateProfile) }, 'Profile saved.')
	const action = (work: () => Promise<unknown>) => report(async () => { await work(); await onRefresh() }, 'Profile updated.')
	return <section><h4>Provider Profiles</h4>{error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}<label>New profile name<input aria-label="New profile name" value={newName} onChange={event => setNewName(event.target.value)} /></label><button disabled={!newName.trim()} onClick={() => void create()}>Create profile</button>{profiles.map(profile => <div key={profile.profile_id}><button aria-pressed={profile.profile_id === selectedProfileId} onClick={() => onSelect(profile.profile_id)}>{profile.name} ({profile.profile_id}) {profile.is_active ? 'active' : profile.status}</button><button disabled={profile.status === 'archived'} onClick={() => confirm('Activate profile?') && void action(() => api.activateProviderProfile(profile.profile_id))}>Activate</button><button disabled={profile.is_active} onClick={() => confirm('Archive profile?') && void action(() => api.archiveProviderProfile(profile.profile_id))}>Archive</button></div>)}<h5>Copy selected profile</h5><label>Copy profile name<input aria-label="Copy profile name" value={copyName} onChange={event => setCopyName(event.target.value)} /></label><label>Copy profile description<textarea aria-label="Copy profile description" value={copyDescription} onChange={event => setCopyDescription(event.target.value)} /></label><button disabled={!selectedProfileId || !copyName.trim()} onClick={() => void copy()}>Copy profile</button><h5>Update selected profile</h5><label>Profile name<input aria-label="Profile name" value={editName} onChange={event => setEditName(event.target.value)} /></label><label>Profile description<textarea aria-label="Profile description" value={editDescription} onChange={event => setEditDescription(event.target.value)} /></label><button disabled={!selectedProfileId || !editName.trim()} onClick={() => void update()}>Save profile</button></section>
}
