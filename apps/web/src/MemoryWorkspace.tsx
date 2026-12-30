import { useEffect, useState } from "react";
import type {
  ApiClient,
  MemoryWorkspace as MemoryWorkspaceData,
  MemoryWorkspaceFilters,
  MemoryWorkspaceView,
} from "./api";
import {
  buildMemoryWorkspaceExport,
  isMemoryWorkspaceSort,
  maskFilterValue,
  memoryWorkspaceSorts,
  truncatePreview,
} from "./memoryWorkspaceUtils";
import { MemorySafeEditPanel } from "./MemorySafeEditPanel";

type Tab = MemoryWorkspaceView;
type Detail = { title: string; fields: [string, string][] } | null;
const semanticTypes = [
  "",
  "preference",
  "stable_fact",
  "relationship",
  "promise",
  "state_change",
  "plot_point",
  "episodic_summary",
];
const tabs: { id: Tab; label: string }[] = [
  { id: "atoms", label: "记忆原子" },
  { id: "timeline", label: "时间线" },
  { id: "relationships", label: "关系图" },
  { id: "turns", label: "原始对话" },
  { id: "training_examples", label: "训练样本" },
];

function detail(
  title: string,
  fields: Record<string, string | null | boolean>,
): Detail {
  return {
    title,
    fields: Object.entries(fields).map(([key, value]) => [
      key,
      String(value ?? "暂无数据"),
    ]),
  };
}

export function LegacyMemoryWorkspace({ api }: { api: ApiClient }) {
  const [draft, setDraft] = useState<MemoryWorkspaceFilters>({
    limit: 20,
    page: 1,
  });
  const [applied, setApplied] = useState<MemoryWorkspaceFilters>({
    limit: 20,
    page: 1,
  });
  const [data, setData] = useState<MemoryWorkspaceData | null>(null);
  const [tab, setTab] = useState<Tab>("atoms");
  const [selected, setSelected] = useState<Detail>(null);
  const [error, setError] = useState("");
  const load = async (filters = applied) => {
    try {
      setData(await api.getMemoryWorkspace(filters));
      setError("");
    } catch {
      setError("记忆工作区暂不可用。");
    }
  };
  useEffect(() => {
    let active = true;
    void api
      .getMemoryWorkspace({ limit: 20, page: 1 })
      .then((next) => {
        if (active) {
          setData(next);
          setError("");
        }
      })
      .catch(() => {
        if (active) setError("记忆工作区暂不可用。");
      });
    return () => {
      active = false;
    };
  }, [api]);
  const apply = () => {
    setApplied(draft);
    void load(draft);
  };
  const reset = () => {
    const next = { limit: 20, page: 1 };
    setDraft(next);
    setApplied(next);
    void load(next);
  };
  const summary = data?.summary;
  return (
    <section className="memory-workspace" aria-label="记忆工作区">
      <div>
        <p className="eyebrow">仅管理员 · 只读</p>
        <h3>记忆工作区</h3>
        <p>
          当前为只读视图；编辑、删除和清理功能将在后续受控阶段开放。
        </p>
      </div>
      <div className="memory-filters">
        <label>
          范围
          <input
            aria-label="记忆范围"
            value={draft.scope ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, scope: event.target.value })
            }
          />
        </label>
        <label>
          角色卡 ID
          <input
            aria-label="记忆角色卡 ID"
            value={draft.card_id ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, card_id: event.target.value })
            }
          />
        </label>
        <label>
          会话 ID
          <input
            aria-label="记忆会话 ID"
            value={draft.session_id ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, session_id: event.target.value })
            }
          />
        </label>
        <label>
          用户 ID
          <input
            aria-label="记忆用户 ID"
            value={draft.user_id ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, user_id: event.target.value })
            }
          />
        </label>
        <label>
          语义类型
          <select
            aria-label="记忆语义类型"
            value={draft.semantic_type ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, semantic_type: event.target.value })
            }
          >
            {semanticTypes.map((value) => (
              <option key={value} value={value}>
                {value || "全部类型"}
              </option>
            ))}
          </select>
        </label>
        <label>
          角色
          <input
            aria-label="记忆角色"
            value={draft.role ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, role: event.target.value })
            }
          />
        </label>
        <label>
          来源
          <input
            aria-label="记忆来源"
            value={draft.source ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, source: event.target.value })
            }
          />
        </label>
        <label>
          关键词
          <input
            aria-label="记忆关键词"
            value={draft.keyword ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, keyword: event.target.value })
            }
          />
        </label>
        <label>
          数量上限
          <select
            aria-label="记忆数量上限"
            value={String(draft.limit ?? 20)}
            onChange={(event) =>
              setDraft({ ...draft, limit: Number(event.target.value) })
            }
          >
            {[10, 20, 50, 100].map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
        <button onClick={apply}>应用筛选</button>
        <button onClick={reset}>重置筛选</button>
        <button onClick={() => void load()}>刷新</button>
      </div>
      {error && (
        <p role="alert" className="error-banner">
          {error}
        </p>
      )}
      {summary && (
        <div className="metric-grid memory-summary">
          {Object.entries(summary).map(([key, value]) => (
            <div className="metric" key={key}>
              <span>{key.replaceAll("_", " ")}</span>
              <strong>{value}</strong>
            </div>
          ))}
        </div>
      )}
      <div
        className="memory-tabs"
        role="tablist"
        aria-label="记忆数据视图"
      >
        {tabs.map((item) => (
          <button
            key={item.id}
            role="tab"
            aria-selected={tab === item.id}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
      {data && <AssetView tab={tab} data={data} onSelect={setSelected} />}
      {data && <WorkspaceCapabilities capabilities={data.capabilities} />}
      {selected && (
        <MemoryDetail detail={selected} onClose={() => setSelected(null)} />
      )}
    </section>
  );
}

const defaultFilters: MemoryWorkspaceFilters = {
  page_size: 20,
  page: 1,
  view: "atoms",
  sort_by: "created_at",
  sort_order: "desc",
};
const chipKeys = [
  "scope",
  "card_id",
  "session_id",
  "user_id",
  "semantic_type",
  "role",
  "source",
  "keyword",
] as const;

function restoredFilters(): MemoryWorkspaceFilters {
  if (typeof window === "undefined") return defaultFilters;
  const query = new URLSearchParams(window.location.search);
  const view = query.get("memory_view") as Tab | null;
  const sortBy = query.get("memory_sort") ?? undefined;
  const sortOrder = query.get("memory_order") === "asc" ? "asc" : "desc";
  return view && isMemoryWorkspaceSort(view, sortBy)
    ? {
        ...defaultFilters,
        view,
        sort_by: sortBy ?? memoryWorkspaceSorts[view][0],
        sort_order: sortOrder,
        page_size: Number(query.get("memory_size")) || 20,
      }
    : defaultFilters;
}

function safeViewState(filters: MemoryWorkspaceFilters) {
  const query = new URLSearchParams(window.location.search);
  query.set("memory_view", String(filters.view));
  query.set("memory_sort", String(filters.sort_by));
  query.set("memory_order", String(filters.sort_order));
  query.set("memory_size", String(filters.page_size));
  window.history.replaceState(null, "", `${window.location.pathname}?${query}`);
}

function rowKey(view: Tab, row: Record<string, unknown>): string {
  return view === "relationships"
    ? `${row.source_id}-${row.target_id}-${row.relation}`
    : String(row.id);
}
function recordsForView(
  data: MemoryWorkspaceData,
  view: Tab,
): Record<string, unknown>[] {
  return data[view] as unknown as Record<string, unknown>[];
}
function rowLabel(view: Tab, row: Record<string, unknown>): string {
  if (view === "atoms")
    return `${row.semantic_type} · ${row.scope} · ${truncatePreview(String(row.preview))}`;
  if (view === "timeline")
    return `${row.event_type} · ${row.scope} · ${truncatePreview(String(row.preview))}`;
  if (view === "relationships")
    return `${row.source_id} · ${row.relation} · ${row.target_id}`;
  if (view === "turns")
    return `${row.role} · ${row.session_id} · ${truncatePreview(String(row.preview))}`;
  return `${row.kind} · ${row.status} · ${truncatePreview(String(row.preview))}`;
}
function emptyCopy(view: Tab) {
  return view === "atoms"
    ? "没有符合当前筛选条件的记忆原子。"
    : view === "timeline"
      ? "没有符合当前筛选条件的时间线事件。"
      : view === "relationships"
        ? "没有符合当前筛选条件的关系边。"
        : view === "turns"
          ? "没有符合当前筛选条件的原始对话。"
          : "没有符合当前筛选条件的训练样本。";
}
function detailFromRow(view: Tab, row: Record<string, unknown>): Detail {
  return {
    title:
      view === "atoms"
        ? "记忆原子"
        : view === "timeline"
          ? "时间线事件"
          : view === "relationships"
            ? "关系边"
            : view === "turns"
              ? "原始对话"
              : "训练样本",
    fields: Object.entries(row).map(([key, value]) => [
      key,
      String(value ?? "暂无数据"),
    ]),
  };
}

function downloadExport(payload: object, view: Tab) {
  const blob = new Blob([JSON.stringify(payload, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `memory-workspace-${view}.json`;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function MemoryWorkspace({ api }: { api: ApiClient }) {
  const [initialFilters] = useState<MemoryWorkspaceFilters>(() =>
    restoredFilters(),
  );
  const [draft, setDraft] = useState<MemoryWorkspaceFilters>(initialFilters);
  const [applied, setApplied] =
    useState<MemoryWorkspaceFilters>(initialFilters);
  const [data, setData] = useState<MemoryWorkspaceData | null>(null);
  const [tab, setTab] = useState<Tab>((initialFilters.view ?? "atoms") as Tab);
  const [selected, setSelected] = useState<Detail>(null);
  const [selectedRecord, setSelectedRecord] = useState<{
    view: Tab;
    row: Record<string, unknown>;
  } | null>(null);
  const [selections, setSelections] = useState<Record<Tab, string[]>>({
    atoms: [],
    timeline: [],
    relationships: [],
    turns: [],
    training_examples: [],
  });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const load = async (filters: MemoryWorkspaceFilters) => {
    setLoading(true);
    try {
      setData(await api.getMemoryWorkspace(filters));
      setError("");
    } catch {
      setError("记忆工作区暂不可用。");
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    let active = true;
    void api
      .getMemoryWorkspace(initialFilters)
      .then((next) => {
        if (active) {
          setData(next);
          setError("");
        }
      })
      .catch(() => {
        if (active) setError("记忆工作区暂不可用。");
      });
    return () => {
      active = false;
    };
  }, [api, initialFilters]);
  const request = (next: MemoryWorkspaceFilters) => {
    setApplied(next);
    safeViewState(next);
    void load(next);
  };
  const apply = () => {
    const next = { ...draft, view: tab, page: 1 };
    setSelections({
      atoms: [],
      timeline: [],
      relationships: [],
      turns: [],
      training_examples: [],
    });
    request(next);
  };
  const reset = () => {
    setDraft(defaultFilters);
    setTab("atoms");
    setSelections({
      atoms: [],
      timeline: [],
      relationships: [],
      turns: [],
      training_examples: [],
    });
    request(defaultFilters);
  };
  const switchTab = (nextTab: Tab) => {
    const next = {
      ...applied,
      view: nextTab,
      page: 1,
      sort_by: memoryWorkspaceSorts[nextTab][0],
      sort_order: "desc" as const,
    };
    setTab(nextTab);
    setDraft(next);
    setSelected(null);
    request(next);
  };
  const changeSort = (sortBy: string) => {
    if (!isMemoryWorkspaceSort(tab, sortBy)) return;
    const next = { ...applied, view: tab, page: 1, sort_by: sortBy };
    setDraft(next);
    request(next);
  };
  const toggleOrder = () => {
    const next = {
      ...applied,
      view: tab,
      sort_order:
        applied.sort_order === "asc" ? ("desc" as const) : ("asc" as const),
    };
    setDraft(next);
    request(next);
  };
  const clearChip = (key: (typeof chipKeys)[number]) => {
    const next = { ...applied, [key]: undefined, page: 1 };
    setDraft(next);
    request(next);
  };
  const clearAll = () => {
    const next = {
      ...defaultFilters,
      view: tab,
      sort_by: memoryWorkspaceSorts[tab][0],
    };
    setDraft(next);
    request(next);
  };
  const records = data ? recordsForView(data, tab) : [];
  const selectedKeys = selections[tab];
  const toggleSelection = (key: string) =>
    setSelections((current) => ({
      ...current,
      [tab]: current[tab].includes(key)
        ? current[tab].filter((item) => item !== key)
        : [...current[tab], key],
    }));
  const selectPage = () =>
    setSelections((current) => ({
      ...current,
      [tab]: records.map((row) => rowKey(tab, row)),
    }));
  const clearSelection = () =>
    setSelections((current) => ({ ...current, [tab]: [] }));
  const page = data?.pagination.page ?? applied.page ?? 1;
  const pageSize = data?.pagination.page_size ?? applied.page_size ?? 20;
  const total = data?.pagination.totals[tab] ?? 0;
  const changePage = (nextPage: number) =>
    request({ ...applied, view: tab, page: nextPage });
  const exportRecords = (
    type: "memory_workspace_current_view" | "memory_workspace_selected",
  ) => {
    const safeRecords =
      type === "memory_workspace_selected"
        ? records.filter((row) => selectedKeys.includes(rowKey(tab, row)))
        : records;
    downloadExport(
      buildMemoryWorkspaceExport(
        type,
        tab,
        data?.filters ?? {},
        {
          sort_by: String(applied.sort_by),
          sort_order: String(applied.sort_order),
        },
        { page, page_size: pageSize },
        safeRecords,
      ),
      tab,
    );
  };
  const activeChips = chipKeys.filter(
    (key) => applied[key] !== undefined && applied[key] !== "",
  );

  const refreshAfterEdit = (record?: Record<string, unknown>) => {
    if (record && selectedRecord) {
      setSelected(detailFromRow(selectedRecord.view, record));
      setSelectedRecord({ ...selectedRecord, row: record });
    }
    request(applied);
  };
  return (
    <section className="memory-workspace" aria-label="记忆工作区">
      <div>
        <p className="eyebrow">仅管理员 · 只读</p>
        <h3>记忆工作区</h3>
        <p>
          可安全筛选、分页、排序、选择和导出的只读工作区。
        </p>
      </div>
      <div className="memory-filters">
        <label>
          Scope
          <input
            aria-label="Memory scope"
            value={draft.scope ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, scope: event.target.value })
            }
          />
        </label>
        <label>
          Card ID
          <input
            aria-label="Memory card ID"
            value={draft.card_id ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, card_id: event.target.value })
            }
          />
        </label>
        <label>
          Session ID
          <input
            aria-label="Memory session ID"
            value={draft.session_id ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, session_id: event.target.value })
            }
          />
        </label>
        <label>
          User ID
          <input
            aria-label="Memory user ID"
            value={draft.user_id ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, user_id: event.target.value })
            }
          />
        </label>
        <label>
          Semantic type
          <select
            aria-label="Memory semantic type"
            value={draft.semantic_type ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, semantic_type: event.target.value })
            }
          >
            {semanticTypes.map((value) => (
              <option key={value} value={value}>
                {value || "All types"}
              </option>
            ))}
          </select>
        </label>
        <label>
          Role
          <input
            aria-label="Memory role"
            value={draft.role ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, role: event.target.value })
            }
          />
        </label>
        <label>
          Source
          <input
            aria-label="Memory source"
            value={draft.source ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, source: event.target.value })
            }
          />
        </label>
        <label>
          Keyword
          <input
            aria-label="Memory keyword"
            value={draft.keyword ?? ""}
            onChange={(event) =>
              setDraft({ ...draft, keyword: event.target.value })
            }
          />
        </label>
        <label>
          Page size
          <select
            aria-label="Memory page size"
            value={String(draft.page_size ?? 20)}
            onChange={(event) =>
              setDraft({ ...draft, page_size: Number(event.target.value) })
            }
          >
            {[10, 20, 50, 100].map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
        <button onClick={apply}>Apply filters</button>
        <button onClick={reset}>Reset filters</button>
        <button onClick={() => request(applied)}>Refresh</button>
      </div>
      {activeChips.length > 0 && (
        <div className="memory-filter-chips" aria-label="Active memory filters">
          {activeChips.map((key) => (
            <button key={key} onClick={() => clearChip(key)}>
              {key.replaceAll("_", " ")}:{" "}
              {maskFilterValue(key, applied[key] as string | number)} ×
            </button>
          ))}
          <button onClick={clearAll}>Clear all filters</button>
        </div>
      )}
      {error && (
        <p role="alert" className="error-banner">
          {error}
        </p>
      )}
      {loading && <p className="status-copy">Loading Memory Workspace…</p>}
      {data && (
        <>
          <div className="metric-grid memory-summary">
            {Object.entries(data.summary).map(([key, value]) => (
              <div className="metric" key={key}>
                <span>{key.replaceAll("_", " ")}</span>
                <strong>{value}</strong>
              </div>
            ))}
          </div>
          <div
            className="memory-tabs"
            role="tablist"
            aria-label="Memory asset views"
          >
            {tabs.map((item) => (
              <button
                key={item.id}
                role="tab"
                aria-selected={tab === item.id}
                onClick={() => switchTab(item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>
          <div className="memory-view-controls">
            <label>
              Sort by
              <select
                aria-label="Memory sort field"
                value={String(applied.sort_by)}
                onChange={(event) => changeSort(event.target.value)}
              >
                {memoryWorkspaceSorts[tab].map((field) => (
                  <option key={field}>{field}</option>
                ))}
              </select>
            </label>
            <button onClick={toggleOrder}>
              Sort {applied.sort_order === "asc" ? "ascending" : "descending"}
            </button>
            <span>
              {total
                ? `${(page - 1) * pageSize + 1}-${Math.min(page * pageSize, total)} of ${total}`
                : "0 records"}
            </span>
            <button disabled={page <= 1} onClick={() => changePage(page - 1)}>
              Previous page
            </button>
            <button
              disabled={page * pageSize >= total}
              onClick={() => changePage(page + 1)}
            >
              Next page
            </button>
          </div>
          <div className="memory-selection-controls">
            <span>{selectedKeys.length} selected</span>
            <button disabled={!records.length} onClick={selectPage}>
              Select current page
            </button>
            <button disabled={!selectedKeys.length} onClick={clearSelection}>
              Clear selection
            </button>
            <button
              disabled={!data.capabilities.export}
              onClick={() => exportRecords("memory_workspace_current_view")}
            >
              Export current view JSON
            </button>
            <button
              disabled={!data.capabilities.export || !selectedKeys.length}
              onClick={() => exportRecords("memory_workspace_selected")}
            >
              Export selected JSON
            </button>
          </div>
          <D3AssetView
            view={tab}
            records={records}
            selectedKeys={selectedKeys}
            onToggle={toggleSelection}
            onSelect={(row) => {
              setSelected(detailFromRow(tab, row));
              setSelectedRecord({ view: tab, row });
            }}
          />
          <WorkspaceCapabilities capabilities={data.capabilities} />
        </>
      )}
      {selected && (
        <aside className="memory-detail" aria-label="Memory detail">
          <MemoryDetail
            detail={selected}
            onClose={() => {
              setSelected(null);
              setSelectedRecord(null);
            }}
          />
          {selectedRecord && (
            <MemorySafeEditPanel
              api={api}
              view={
                selectedRecord.view === "atoms"
                  ? "atom"
                  : selectedRecord.view === "relationships"
                    ? "relationship"
                    : selectedRecord.view === "turns"
                      ? "turn"
                      : selectedRecord.view === "timeline"
                        ? "timeline"
                        : "training_example"
              }
              recordId={rowKey(selectedRecord.view, selectedRecord.row)}
              onRefresh={refreshAfterEdit}
            />
          )}
        </aside>
      )}
    </section>
  );
}

function D3AssetView({
  view,
  records,
  selectedKeys,
  onToggle,
  onSelect,
}: {
  view: Tab;
  records: Record<string, unknown>[];
  selectedKeys: string[];
  onToggle: (key: string) => void;
  onSelect: (row: Record<string, unknown>) => void;
}) {
  return (
    <section className="memory-assets">
      {records.length ? (
        <div>
          {records.map((row) => {
            const key = rowKey(view, row);
            return (
              <div className="memory-asset-row" key={key}>
                <label>
                  <input
                    type="checkbox"
                    aria-label={`Select memory record ${key}`}
                    checked={selectedKeys.includes(key)}
                    onChange={() => onToggle(key)}
                  />{" "}
                  Select
                </label>
                <button onClick={() => onSelect(row)}>
                  {rowLabel(view, row)}
                </button>
              </div>
            );
          })}
        </div>
      ) : (
        <p className="status-copy">{emptyCopy(view)}</p>
      )}
    </section>
  );
}

export function WorkspaceCapabilities({
  capabilities,
}: {
  capabilities: MemoryWorkspaceData["capabilities"];
}) {
  return (
    <section className="memory-capabilities">
      <h4>Workspace capabilities</h4>
      <p>
        Export current view: {capabilities.export ? "enabled" : "unavailable"} ·
        Export selected: {capabilities.export ? "enabled" : "unavailable"} ·
        Edit: {String(capabilities.edit)} · Delete:{" "}
        {String(capabilities.delete)} · Clear: {String(capabilities.clear)}
      </p>
      <button
        disabled
        title="Disabled in T09-11D-3. Requires admin confirm, audit log, and regression tests in later stage."
      >
        Edit JSON — T09-11D-4
      </button>
      <button
        disabled
        title="Disabled in T09-11D-3. Requires admin confirm, audit log, and regression tests in later stage."
      >
        Delete item — T09-11D-5
      </button>
      <button
        disabled
        title="Disabled in T09-11D-3. Requires admin confirm, audit log, and regression tests in later stage."
      >
        Clear range — T09-11D-5
      </button>
      <button
        disabled
        title="Disabled in T09-11D-3. Requires admin confirm, audit log, and regression tests in later stage."
      >
        Bulk delete — T09-11D-5
      </button>
    </section>
  );
}

export function MemoryDetail({
  detail,
  onClose,
}: {
  detail: Exclude<Detail, null>;
  onClose: () => void;
}) {
  return (
    <aside className="memory-detail" aria-label="Memory detail">
      <button aria-label="Close memory detail" onClick={onClose}>
        Close
      </button>
      <h4>{detail.title}</h4>
      <dl>
        {detail.fields.map(([key, value]) => (
          <div key={key}>
            <dt>{key}</dt>
            <dd>{truncatePreview(value, 240)}</dd>
          </div>
        ))}
      </dl>
    </aside>
  );
}

export function AssetView({
  tab,
  data,
  onSelect,
}: {
  tab: Tab;
  data: MemoryWorkspaceData;
  onSelect: (detail: Detail) => void;
}) {
  const choose = (next: Detail) => () => onSelect(next);
  if (tab === "atoms")
    return (
      <AssetList
        empty="No memory atoms match the current filters."
        rows={data.atoms.map((item) => (
          <button
            key={item.id}
            onClick={choose(
              detail("Memory atom", {
                id: item.id,
                semantic_type: item.semantic_type,
                scope: item.scope,
                session_id: item.session_id,
                source: item.source,
                preview: item.preview,
              }),
            )}
          >
            {item.semantic_type} · {item.scope} ·{" "}
            {truncatePreview(item.preview)}
          </button>
        ))}
      />
    );
  if (tab === "timeline")
    return (
      <AssetList
        empty="No timeline events match the current filters."
        rows={data.timeline.map((item) => (
          <button
            key={item.id}
            onClick={choose(
              detail("Timeline event", {
                id: item.id,
                event_type: item.event_type,
                scope: item.scope,
                preview: item.preview,
              }),
            )}
          >
            {item.event_type} · {item.scope} · {truncatePreview(item.preview)}
          </button>
        ))}
      />
    );
  if (tab === "relationships")
    return (
      <AssetList
        empty="No relationship edges match the current filters."
        rows={data.relationships.map((item) => (
          <button
            key={`${item.source_id}-${item.target_id}-${item.relation}`}
            onClick={choose(
              detail("Relationship edge", {
                source_id: item.source_id,
                target_id: item.target_id,
                relation: item.relation,
              }),
            )}
          >
            {item.source_id} · {item.relation} · {item.target_id}
          </button>
        ))}
      />
    );
  if (tab === "turns")
    return (
      <AssetList
        empty="No raw turns match the current filters."
        rows={data.turns.map((item) => (
          <button
            key={item.id}
            onClick={choose(
              detail("Raw dialogue turn", {
                id: item.id,
                session_id: item.session_id,
                role: item.role,
                preview: item.preview,
              }),
            )}
          >
            {item.role} · {item.session_id} · {truncatePreview(item.preview)}
          </button>
        ))}
      />
    );
  return (
    <AssetList
      empty="No training examples match the current filters."
      rows={data.training_examples.map((item) => (
        <button
          key={item.id}
          onClick={choose(
            detail("Training example", {
              id: item.id,
              kind: item.kind,
              status: item.status,
              preview: item.preview,
            }),
          )}
        >
          {item.kind} · {item.status} · {truncatePreview(item.preview)}
        </button>
      ))}
    />
  );
}

function AssetList({
  rows,
  empty,
}: {
  rows: React.ReactNode[];
  empty: string;
}) {
  return (
    <section className="memory-assets">
      {rows.length ? <div>{rows}</div> : <p className="status-copy">{empty}</p>}
    </section>
  );
}
