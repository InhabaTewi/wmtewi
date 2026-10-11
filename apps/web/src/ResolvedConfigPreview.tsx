import { useEffect, useState } from "react";
import type { ApiClient, CharacterCard } from "./api";
import { SourceBadge } from "./SourceBadge";

const sensitiveKeys = /api[_-]?key|token|authorization|password|secret|prompt/i;
export function safeResolvedEntries(
  result: Record<string, unknown>,
): [string, unknown][] {
  return Object.entries(result).filter(([key]) => !sensitiveKeys.test(key));
}
export function resolvedSource(value: object): string {
  const source = (value as Record<string, unknown>).source;
  return typeof source === "string" ? source : "unknown";
}
export function resolveConfig(
  api: ApiClient,
  cardId: string,
  scope: string,
  sessionId: string,
): Promise<Record<string, unknown>> {
  return api.resolveRuntimeConfig(cardId || undefined, {
    scope: scope || undefined,
    sessionId: sessionId || undefined,
  });
}
export function ResolvedConfigResult({
  result,
  error,
}: {
  result: Record<string, unknown> | null;
  error: string;
}) {
  return (
    <>
      {error && <p role="alert">{error}</p>}
      {result && (
        <dl>
          {safeResolvedEntries(result).map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>
                {typeof value === "object" &&
                value !== null &&
                "value" in value ? (
                  <>
                    {String((value as { value: unknown }).value)}{" "}
                    <SourceBadge source={resolvedSource(value)} />
                  </>
                ) : (
                  JSON.stringify(value)
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </>
  );
}

export function ResolvedConfigPreview({ api }: { api: ApiClient }) {
  const [cards, setCards] = useState<CharacterCard[]>([]);
  const [cardId, setCardId] = useState("");
  const [scope, setScope] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    void api
      .listCards()
      .then(setCards)
      .catch(() => setError("Character cards are unavailable."));
  }, [api]);
  const resolve = async () => {
    setLoading(true);
    try {
      setResult(await resolveConfig(api, cardId, scope, sessionId));
      setError("");
    } catch {
      setError("Resolved configuration is unavailable.");
    } finally {
      setLoading(false);
    }
  };
  return (
    <section>
      <h4>生效配置预览</h4>
      <label>
        Character card
        <select
          aria-label="生效角色卡"
          value={cardId}
          onChange={(event) => setCardId(event.target.value)}
        >
          <option value="">共享配置</option>
          {cards.map((card) => (
            <option key={card.card_id} value={card.card_id}>
              {card.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Scope
        <input
          aria-label="生效范围"
          value={scope}
          onChange={(event) => setScope(event.target.value)}
        />
      </label>
      <label>
        Session ID
        <input
          aria-label="生效会话 ID"
          value={sessionId}
          onChange={(event) => setSessionId(event.target.value)}
        />
      </label>
      <button onClick={() => void resolve()} disabled={loading}>
        {loading ? "正在解析..." : "解析生效配置"}
      </button>
      <ResolvedConfigResult result={result} error={error} />
    </section>
  );
}
