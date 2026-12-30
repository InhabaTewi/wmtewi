import { useEffect, useState } from "react";
import type { ApiClient } from "./api";
type Config = {
  provider_id: string;
  label?: string;
  default_model?: string;
  model_catalog?: string[];
  base_url?: string;
  api_key_env?: string;
  api_key_secret_ref?: string;
};
export function ProviderConfigCards({
  api,
  profileId,
}: {
  api: ApiClient;
  profileId: string;
}) {
  const [items, setItems] = useState<Config[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    void api
      .listProviderConfigs(profileId)
      .then((value) => setItems(value as Config[]))
      .catch((e) =>
        setError(
          e instanceof Error ? e.message : "提供商配置暂不可用",
        ),
      );
  }, [api, profileId]);
  const save = async (item: Config) => {
    try {
      await api.updateProviderConfig(profileId, item.provider_id, item);
      setError("已保存");
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败");
    }
  };
  return (
    <section>
      <h4>提供商配置卡</h4>
      <p>在密钥管理功能可用前，密钥值不可编辑。</p>
      {error && <p role="alert">{error}</p>}
      {items.map((item) => (
        <article key={item.provider_id}>
          <strong>{item.provider_id}</strong>
          <label>
            Default model
            <input
              value={item.default_model ?? ""}
              onChange={(e) =>
                setItems((all) =>
                  all.map((x) =>
                    x === item ? { ...x, default_model: e.target.value } : x,
                  ),
                )
              }
            />
          </label>
          <label>
            API key environment
            <input
              aria-label="api_key_env"
              value={item.api_key_env ?? ""}
              onChange={(e) =>
                setItems((all) =>
                  all.map((x) =>
                    x === item ? { ...x, api_key_env: e.target.value } : x,
                  ),
                )
              }
            />
          </label>
          <label>
            API key secret reference
            <input
              aria-label="api_key_secret_ref"
              value={item.api_key_secret_ref ?? ""}
              onChange={(e) =>
                setItems((all) =>
                  all.map((x) =>
                    x === item
                      ? { ...x, api_key_secret_ref: e.target.value }
                      : x,
                  ),
                )
              }
            />
          </label>
          <button onClick={() => void save(item)}>保存提供商配置</button>
        </article>
      ))}
    </section>
  );
}
