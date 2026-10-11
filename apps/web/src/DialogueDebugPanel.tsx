import { useEffect, useState } from "react";
import type {
  ApiClient,
  CharacterCard,
  DebugSendResult,
  DebugSession,
  DebugSessionDetail,
} from "./api";

const CLEAR_CONFIRMATION = "CLEAR_DEBUG_SESSION";
const SAFE_CONTEXT_KEYS = new Set([
  "persona_version",
  "recent_message_count",
  "memory_count",
  "knowledge_chunk_count",
  "behavior_example_count",
  "runtime_mode",
]);

function safeError(error: unknown): string {
  return error instanceof Error && "status" in error
    ? "调试请求被拒绝。请检查所选会话和允许的覆盖设置。"
    : "调试请求未完成。";
}

function shortId(value: string | null): string {
  return value ? `${value.slice(0, 8)}...` : "无";
}

export function safeContextEntries(
  value: Record<string, unknown> | undefined,
): [string, string][] {
  return Object.entries(value ?? {})
    .filter(([key]) => SAFE_CONTEXT_KEYS.has(key))
    .map(([key, item]) => [key, String(item)]);
}

export function DialogueDebugPanel({ api }: { api: ApiClient }) {
  const [sessions, setSessions] = useState<DebugSession[]>([]);
  const [cards, setCards] = useState<CharacterCard[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<DebugSessionDetail | null>(null);
  const [scope, setScope] = useState("dialogue-debug");
  const [createCardId, setCreateCardId] = useState("");
  const [cardId, setCardId] = useState("");
  const [clearPhrase, setClearPhrase] = useState("");
  const [draft, setDraft] = useState("");
  const [providerOverride, setProviderOverride] = useState("");
  const [modelOverride, setModelOverride] = useState("");
  const [includeContext, setIncludeContext] = useState(true);
  const [includeRawDebug, setIncludeRawDebug] = useState(false);
  const [result, setResult] = useState<DebugSendResult | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async (chooseId = selectedId) => {
    const [nextSessions, nextCards] = await Promise.all([
      api.listDebugSessions(),
      api.listCards(),
    ]);
    setSessions(nextSessions);
    setCards(nextCards);
    if (chooseId) {
      const nextDetail = await api.getDebugSession(chooseId);
      setDetail(nextDetail);
      setCardId(nextDetail.card_id ?? "");
    }
  };

  useEffect(() => {
    void load().catch(() => setError("对话调试数据加载失败。"));
  }, [api]);

  const selectSession = async (debugId: string) => {
    setError("");
    setStatus("");
    setResult(null);
    setSelectedId(debugId);
    try {
      const nextDetail = await api.getDebugSession(debugId);
      setDetail(nextDetail);
      setCardId(nextDetail.card_id ?? "");
    } catch (requestError) {
      setError(safeError(requestError));
    }
  };

  const createSession = async () => {
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const created = await api.createDebugSession({
        scope: scope.trim() || "dialogue-debug",
        card_id: createCardId || null,
      });
      setSelectedId(created.id);
      setCardId(created.card_id ?? "");
      setStatus("调试会话已创建。");
      await load(created.id);
    } catch (requestError) {
      setError(safeError(requestError));
    } finally {
      setBusy(false);
    }
  };

  const switchCard = async () => {
    if (!selectedId) return;
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await api.switchDebugSessionCard(selectedId, { card_id: cardId || null });
      setStatus("已更新所选调试会话的角色卡。");
      await load(selectedId);
    } catch (requestError) {
      setError(safeError(requestError));
    } finally {
      setBusy(false);
    }
  };

  const clearSession = async () => {
    if (!selectedId || clearPhrase !== CLEAR_CONFIRMATION) return;
    setBusy(true);
    setError("");
    setStatus("");
    try {
      await api.clearDebugSession(selectedId, { confirm: CLEAR_CONFIRMATION });
      setClearPhrase("");
      setResult(null);
      setStatus("调试会话历史已清空。");
      await load(selectedId);
    } catch (requestError) {
      setError(safeError(requestError));
    } finally {
      setBusy(false);
    }
  };

  const send = async () => {
    const content = draft.trim();
    if (!selectedId || !content) return;
    setBusy(true);
    setError("");
    setStatus("");
    try {
      const nextResult = await api.sendDebugMessage(selectedId, {
        content,
        provider_override: providerOverride.trim() || undefined,
        model_override: modelOverride.trim() || undefined,
        raw_debug: includeRawDebug,
      });
      setResult(nextResult);
      setDraft("");
      setStatus("调试消息已发送。");
      await load(selectedId);
    } catch (requestError) {
      setError(safeError(requestError));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="dialogue-debug-panel" aria-label="对话调试">
      <div>
        <p className="eyebrow">仅管理员 · 已脱敏</p>
        <h3>对话调试</h3>
        <p>
          按会话查看 ChatService
          诊断信息。原始提示词、记忆、知识、凭证和请求头不会显示。
        </p>
      </div>
      {error && (
        <p role="alert" className="error-banner">
          {error}
        </p>
      )}
      {status && (
        <p role="status" className="debug-status">
          {status}
        </p>
      )}
      <div className="debug-grid">
        <section aria-label="调试会话列表" className="debug-pane">
          <div className="debug-section-heading">
            <h4>调试会话</h4>
            <button type="button" onClick={() => void load()} disabled={busy}>
              刷新
            </button>
          </div>
          <label>
            范围
            <input
              aria-label="调试会话范围"
              value={scope}
              onChange={(event) => setScope(event.target.value)}
              maxLength={128}
            />
          </label>
          <label>
            创建时使用角色卡
            <select
              aria-label="创建调试会话的角色卡"
              value={createCardId}
              onChange={(event) => setCreateCardId(event.target.value)}
            >
              <option value="">不使用角色卡</option>
              {cards.map((card) => (
                <option key={card.card_id} value={card.card_id}>
                  {card.name} ({card.card_id})
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            onClick={() => void createSession()}
            disabled={busy}
          >
            创建调试会话
          </button>
          <div className="debug-session-list">
            {sessions.length === 0 ? (
              <p className="status-copy">还没有调试会话。</p>
            ) : (
              sessions.map((session) => (
                <button
                  type="button"
                  key={session.id}
                  className={`debug-session-row ${session.id === selectedId ? "active" : ""}`}
                  onClick={() => void selectSession(session.id)}
                >
                  <strong>{session.scope}</strong>
                  <span>角色卡：{session.card_id ?? "无"}</span>
                  <span>会话：{shortId(session.session_id)}</span>
                  <time>{new Date(session.updated_at).toLocaleString()}</time>
                </button>
              ))
            )}
          </div>
        </section>
        <section aria-label="Debug session detail" className="debug-pane">
          <h4>会话详情</h4>
          {detail ? (
            <>
              <dl className="debug-details">
                <dt>会话 ID</dt>
                <dd>{detail.session_id}</dd>
                <dt>范围</dt>
                <dd>{detail.scope}</dd>
                <dt>角色卡</dt>
                <dd>{detail.card_id ?? "未设置"}</dd>
                <dt>消息数</dt>
                <dd>{detail.message_count}</dd>
              </dl>
              <label>
                Switch card
                <select
                  aria-label="Switch debug session card"
                  value={cardId}
                  onChange={(event) => setCardId(event.target.value)}
                >
                  <option value="">No card</option>
                  {cards.map((card) => (
                    <option key={card.card_id} value={card.card_id}>
                      {card.name} ({card.card_id})
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                onClick={() => void switchCard()}
                disabled={busy}
              >
                Switch card
              </button>
              <h5>消息历史</h5>
              <div className="debug-history">
                {detail.message_summary.length === 0 ? (
                  <p className="status-copy">
                    No messages in this debug session.
                  </p>
                ) : (
                  detail.message_summary.map((message, index) => (
                    <div
                      className="debug-history-row"
                      key={`${message.content_hash}-${index}`}
                    >
                      <strong>{message.role}</strong>
                      <span>length: {message.content_length}</span>
                      <span>hash: {message.content_hash}</span>
                    </div>
                  ))
                )}
              </div>
              <h5>清理会话</h5>
              <label>
                Clear confirmation
                <input
                  aria-label="Debug clear confirmation"
                  value={clearPhrase}
                  onChange={(event) => setClearPhrase(event.target.value)}
                  placeholder={CLEAR_CONFIRMATION}
                />
              </label>
              <button
                type="button"
                onClick={() => void clearSession()}
                disabled={busy || clearPhrase !== CLEAR_CONFIRMATION}
              >
                Clear debug session
              </button>
              <h5>审计记录</h5>
              <div className="debug-history">
                {detail.audits.map((audit, index) => (
                  <div
                    className="debug-history-row"
                    key={`${audit.action}-${audit.created_at}-${index}`}
                  >
                    <strong>
                      {audit.action} · {audit.result}
                    </strong>
                    <span>{new Date(audit.created_at).toLocaleString()}</span>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <p className="status-copy">
              Select a debug session to inspect its safe summary.
            </p>
          )}
        </section>
      </div>
      <section aria-label="调试消息编辑器" className="debug-composer">
        <h4>消息编辑器</h4>
        <textarea
          aria-label="调试消息"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          maxLength={8000}
          placeholder="发送限定范围的调试消息"
          disabled={busy || !selectedId}
        />
        <div className="debug-override-grid">
          <label>
            提供方覆盖
            <input
              aria-label="提供方覆盖"
              value={providerOverride}
              onChange={(event) => setProviderOverride(event.target.value)}
              placeholder="external-openai"
              disabled={busy || !selectedId}
            />
          </label>
          <label>
            模型覆盖
            <input
              aria-label="模型覆盖"
              value={modelOverride}
              onChange={(event) => setModelOverride(event.target.value)}
              placeholder="one-send model"
              disabled={busy || !selectedId}
            />
          </label>
        </div>
        <label className="debug-checkbox">
          <input
            aria-label="包含上下文摘要"
            type="checkbox"
            checked={includeContext}
            onChange={(event) => setIncludeContext(event.target.checked)}
          />
          包含上下文摘要
        </label>
        <label className="debug-checkbox">
          <input
            aria-label="包含原始调试摘要"
            type="checkbox"
            checked={includeRawDebug}
            onChange={(event) => setIncludeRawDebug(event.target.checked)}
          />
          包含原始调试摘要
        </label>
        <button
          type="button"
          onClick={() => void send()}
          disabled={busy || !selectedId || !draft.trim()}
        >
          {busy ? "正在发送..." : "发送调试消息"}
        </button>
      </section>
      {result && (
        <DebugResult result={result} includeContext={includeContext} />
      )}
    </section>
  );
}

export function DebugResult({
  result,
  includeContext,
}: {
  result: DebugSendResult;
  includeContext: boolean;
}) {
  const context = result.debug_payload?.context;
  const modelMessages = result.debug_payload?.model_messages;
  return (
    <section className="debug-result" aria-live="polite">
      <h4>调试结果</h4>
      <strong>{result.assistant_message}</strong>
      <dl className="debug-details">
        <dt>追踪 ID</dt>
        <dd>{result.trace_id}</dd>
        <dt>最终提供商</dt>
        <dd>{result.provider}</dd>
        <dt>最终模型</dt>
        <dd>{result.model_id ?? "unavailable"}</dd>
        <dt>运行时</dt>
        <dd>{result.runtime_mode}</dd>
        <dt>覆盖来源</dt>
        <dd>
          {result.model_id ? "send_override or runtime default" : "unavailable"}
        </dd>
      </dl>
      <h5>耗时</h5>
      <dl className="debug-details">
        {Object.entries(result.timing).map(([key, value]) => (
          <div key={key}>
            <dt>{key}</dt>
            <dd>{value ?? "unavailable"}</dd>
          </div>
        ))}
      </dl>
      {includeContext && (
        <section aria-label="Context summary">
          <h5>上下文摘要</h5>
          {context ? (
            <dl className="debug-details">
              {safeContextEntries(context).map(([key, value]) => (
                <div key={key}>
                  <dt>{key}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="status-copy">
              Context summary unavailable unless raw debug summary is requested.
            </p>
          )}
        </section>
      )}
      <details aria-label="Raw Debug Summary">
        <summary>原始调试摘要</summary>
        {result.debug_payload_available && modelMessages ? (
          <div>
            <p>此处仅显示已脱敏的调试摘要。</p>
            <dl className="debug-details">
              <dt>消息数</dt>
              <dd>{modelMessages.message_count ?? "unavailable"}</dd>
              <dt>角色</dt>
              <dd>{modelMessages.roles?.join(", ") || "unavailable"}</dd>
              <dt>内容长度</dt>
              <dd>
                {modelMessages.content_lengths?.join(", ") || "unavailable"}
              </dd>
              <dt>内容哈希</dt>
              <dd>
                {modelMessages.content_hashes?.join(", ") || "unavailable"}
              </dd>
            </dl>
          </div>
        ) : (
          <p className="status-copy">
            Raw debug summary was not requested or is unavailable.
          </p>
        )}
      </details>
    </section>
  );
}
