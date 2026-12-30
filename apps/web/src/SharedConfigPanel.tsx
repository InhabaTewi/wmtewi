import { useEffect, useState } from "react";
import type { ApiClient } from "./api";
import { ProviderConfigCards } from "./ProviderConfigCards";
import { ProviderProfileManager } from "./ProviderProfileManager";
import { ResolvedConfigPreview } from "./ResolvedConfigPreview";

type ProviderMode =
  "cloud" | "local_worker" | "prefer_local_with_cloud_fallback";
type Profile = {
  profile_id: string;
  name: string;
  description: string | null;
  status: string;
  is_active: boolean;
};
const modes: { value: ProviderMode; label: string }[] = [
  { value: "cloud", label: "云端" },
  { value: "local_worker", label: "本地工作进程" },
  {
    value: "prefer_local_with_cloud_fallback",
    label: "优先本地，失败时使用云端",
  },
];

export function SharedConfigPanel({ api }: { api: ApiClient }) {
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [runtime, setRuntime] = useState<Record<string, unknown>>({});
  const [selectedProfileId, setSelectedProfileId] = useState("");
  const [error, setError] = useState("");
  const load = async () => {
    try {
      const [nextConfig, nextProfiles, nextRuntime] = await Promise.all([
        api.getSharedConfig(),
        api.listProviderProfiles(),
        api.getModelRuntime(),
      ]);
      setConfig(nextConfig);
      setProfiles(nextProfiles);
      setRuntime(nextRuntime);
      setSelectedProfileId(
        (current) =>
          current ||
          nextProfiles.find((p) => p.is_active)?.profile_id ||
          nextProfiles.find((p) => p.status !== "archived")?.profile_id ||
          nextProfiles[0]?.profile_id ||
          "",
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "配置暂不可用");
    }
  };
  useEffect(() => {
    void load();
  }, [api]);
  const save = async () => {
    try {
      await api.updateSharedConfig(config);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败");
    }
  };
  const setJson = (key: string, value: string) => {
    try {
      setConfig((previous) => ({ ...previous, [key]: JSON.parse(value) }));
      setError("");
    } catch {
      setError(`${key} 必须是有效的 JSON`);
    }
  };
  const copyProfile = async (
    sourceProfileId: string,
    payload: { profile_id: string; name: string; description?: string },
  ) => {
    const copied = await api.copyProviderProfile(sourceProfileId, payload);
    await load();
    setSelectedProfileId(copied.profile_id);
  };
  const updateProfile = async (
    profileId: string,
    payload: { name: string; description?: string },
  ) => {
    await api.updateProviderProfile(profileId, payload);
    await load();
    setSelectedProfileId(profileId);
  };
  return (
    <section className="shared-config" aria-label="共享配置">
      <h3>共享配置 / 模型运行时</h3>
      {error && (
        <p role="alert" className="error-banner">
          {error}
        </p>
      )}
      <ProviderProfileManager
        api={api}
        profiles={profiles}
        selectedProfileId={selectedProfileId}
        onRefresh={load}
        onSelect={setSelectedProfileId}
        onCopyProfile={copyProfile}
        onUpdateProfile={updateProfile}
      />
      {selectedProfileId ? (
        <ProviderConfigCards api={api} profileId={selectedProfileId} />
      ) : (
        <p>请选择提供方配置档后编辑配置。</p>
      )}
      <h4>共享对话配置</h4>
      <label>
        历史条数
        <input
          aria-label="历史条数"
          type="number"
          value={String(config.history_limit ?? 30)}
          onChange={(e) =>
            setConfig({ ...config, history_limit: Number(e.target.value) })
          }
        />
      </label>
      <label>
        默认提供方
        <input
          aria-label="默认提供方"
          value={String(config.default_provider ?? "")}
          onChange={(e) =>
            setConfig({ ...config, default_provider: e.target.value })
          }
        />
      </label>
      <label>
        默认模型
        <input
          aria-label="默认模型"
          value={String(config.default_model ?? "")}
          onChange={(e) =>
            setConfig({ ...config, default_model: e.target.value })
          }
        />
      </label>
      <label>
        提供方模式
        <select
          aria-label="提供方模式"
          value={String(config.provider_mode ?? "cloud")}
          onChange={(e) =>
            setConfig({
              ...config,
              provider_mode: e.target.value as ProviderMode,
            })
          }
        >
          {modes.map((mode) => (
            <option key={mode.value} value={mode.value}>
              {mode.label}
            </option>
          ))}
        </select>
      </label>
      {[
        "fallback_policy",
        "timeout_config",
        "retry_config",
        "memory_config",
        "airi_modules",
      ].map((key) => (
        <label key={key}>
          {key}
          <textarea
            aria-label={key}
            defaultValue={JSON.stringify(config[key] ?? {})}
            onBlur={(e) => setJson(key, e.currentTarget.value)}
          />
        </label>
      ))}
      <button onClick={() => void save()}>保存共享配置</button>
      <h4>模型运行时摘要</h4>
      <pre>{JSON.stringify(runtime, null, 2)}</pre>
      <ResolvedConfigPreview api={api} />
      <p>密钥管理可用前，不能编辑密钥值。</p>
      <p>仅保存配置，运行时集成将在后续阶段完成。</p>
    </section>
  );
}
