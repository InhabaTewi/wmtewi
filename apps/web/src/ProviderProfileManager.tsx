import { useEffect, useState } from "react";
import type { ApiClient, ProviderProfile } from "./api";

type ProfilePayload = { name: string; description?: string };
type CopyPayload = ProfilePayload & { profile_id: string };

export function profileIdFromName(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, "-");
}
export async function copySelectedProfile(
  sourceProfileId: string,
  payload: CopyPayload,
  onCopyProfile: (
    sourceProfileId: string,
    payload: CopyPayload,
  ) => Promise<void>,
): Promise<void> {
  await onCopyProfile(sourceProfileId, payload);
}
export async function updateSelectedProfile(
  profileId: string,
  payload: ProfilePayload,
  onUpdateProfile: (
    profileId: string,
    payload: ProfilePayload,
  ) => Promise<void>,
): Promise<void> {
  await onUpdateProfile(profileId, payload);
}

export function ProviderProfileManager({
  api,
  profiles,
  selectedProfileId,
  onRefresh,
  onSelect,
  onCopyProfile,
  onUpdateProfile,
}: {
  api: ApiClient;
  profiles: ProviderProfile[];
  selectedProfileId: string;
  onRefresh: () => Promise<void>;
  onSelect: (id: string) => void;
  onCopyProfile: (
    sourceProfileId: string,
    payload: CopyPayload,
  ) => Promise<void>;
  onUpdateProfile: (
    profileId: string,
    payload: ProfilePayload,
  ) => Promise<void>;
}) {
  const [newName, setNewName] = useState("");
  const [copyName, setCopyName] = useState("");
  const [copyDescription, setCopyDescription] = useState("");
  const [editName, setEditName] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const selectedProfile = profiles.find(
    (profile) => profile.profile_id === selectedProfileId,
  );
  useEffect(() => {
    setEditName(selectedProfile?.name ?? "");
    setEditDescription(selectedProfile?.description ?? "");
  }, [selectedProfile]);
  const report = async (work: () => Promise<void>, success: string) => {
    try {
      await work();
      setError("");
      setMessage(success);
    } catch {
      setMessage("");
      setError("配置档操作未能完成。");
    }
  };
  const create = () =>
    report(async () => {
      const trimmedName = newName.trim();
      if (!trimmedName) return;
      const created = await api.createProviderProfile({
        profile_id: profileIdFromName(trimmedName),
        name: trimmedName,
      });
      setNewName("");
      await onRefresh();
      onSelect(created.profile_id);
    }, "配置档已创建。");
  const copy = () =>
    report(async () => {
      const trimmedName = copyName.trim();
      if (!selectedProfileId || !trimmedName) return;
      await copySelectedProfile(
        selectedProfileId,
        {
          profile_id: profileIdFromName(trimmedName),
          name: trimmedName,
          description: copyDescription.trim() || undefined,
        },
        onCopyProfile,
      );
      setCopyName("");
      setCopyDescription("");
    }, "配置档已复制，提供商配置也已一并复制。");
  const update = () =>
    report(async () => {
      const trimmedName = editName.trim();
      if (!selectedProfileId || !trimmedName) return;
      await updateSelectedProfile(
        selectedProfileId,
        { name: trimmedName, description: editDescription.trim() || undefined },
        onUpdateProfile,
      );
    }, "配置档已保存。");
  const action = (work: () => Promise<unknown>) =>
    report(async () => {
      await work();
      await onRefresh();
    }, "配置档已更新。");
  return (
    <section>
      <h4>提供商配置档</h4>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      <label>
        新配置档名称
        <input
          aria-label="新配置档名称"
          value={newName}
          onChange={(event) => setNewName(event.target.value)}
        />
      </label>
      <button disabled={!newName.trim()} onClick={() => void create()}>
        创建配置档
      </button>
      {profiles.map((profile) => (
        <div key={profile.profile_id}>
          <button
            aria-pressed={profile.profile_id === selectedProfileId}
            onClick={() => onSelect(profile.profile_id)}
          >
            {profile.name} ({profile.profile_id}){" "}
            {profile.is_active ? "已启用" : profile.status}
          </button>
          <button
            disabled={profile.status === "archived"}
            onClick={() =>
              confirm("确定启用此配置档？") &&
              void action(() => api.activateProviderProfile(profile.profile_id))
            }
          >
            启用
          </button>
          <button
            disabled={profile.is_active}
            onClick={() =>
              confirm("确定归档此配置档？") &&
              void action(() => api.archiveProviderProfile(profile.profile_id))
            }
          >
            归档
          </button>
        </div>
      ))}
      <h5>复制已选配置档</h5>
      <label>
        新配置档名称
        <input
          aria-label="复制后的配置档名称"
          value={copyName}
          onChange={(event) => setCopyName(event.target.value)}
        />
      </label>
      <label>
        配置档说明
        <textarea
          aria-label="复制后的配置档说明"
          value={copyDescription}
          onChange={(event) => setCopyDescription(event.target.value)}
        />
      </label>
      <button
        disabled={!selectedProfileId || !copyName.trim()}
        onClick={() => void copy()}
      >
        复制配置档
      </button>
      <h5>编辑已选配置档</h5>
      <label>
        配置档名称
        <input
          aria-label="配置档名称"
          value={editName}
          onChange={(event) => setEditName(event.target.value)}
        />
      </label>
      <label>
        配置档说明
        <textarea
          aria-label="配置档说明"
          value={editDescription}
          onChange={(event) => setEditDescription(event.target.value)}
        />
      </label>
      <button
        disabled={!selectedProfileId || !editName.trim()}
        onClick={() => void update()}
      >
        保存配置档
      </button>
    </section>
  );
}
