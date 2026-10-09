from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    id: str
    title: str
    domain: str
    legacy_baseline: str
    new_enhancement: str
    status: str
    target_stage: str
    risk_level: str
    enabled: bool
    requires_admin: bool = True
    destructive: bool = False
    redaction_required: bool = True


CAPABILITIES: tuple[Capability, ...] = (
    Capability("character_card_library", "Character card library", "Character / Persona", "Card library and search", "Typed card library with safe projection", "implemented", "T09-11B", "medium", True),
    Capability("ccv3_import", "CCv3 import", "Character / Persona", "CCv3 import", "Schema validation and extension passthrough", "implemented", "T09-11B", "high", True),
    Capability("ccv3_export", "CCv3 export", "Character / Persona", "CCv3 export", "Explicit admin-only typed export", "implemented", "T09-11B", "medium", True),
    Capability("persona_crud", "Persona draft and publish", "Character / Persona", "Create and edit cards", "Draft, publish, rollback, audit", "implemented", "T09-11B", "high", True, destructive=True),
    Capability("prompt_safe_preview", "Prompt safe preview", "Prompt / Context", "Prompt field visibility", "Bounded redacted card summaries", "implemented", "T09-11B", "medium", True),
    Capability("prompt_full_debug", "Full prompt debug", "Prompt / Context", "Raw prompt inspection", "Admin audit and explicit redaction policy", "unsafe-to-enable-yet", "T09-11E", "critical", False),
    Capability("group_role_binding", "Group role binding", "Character / Persona", "Apply card to group", "QQ scope isolation and auditable binding", "implemented", "T09-11B", "high", True),
    Capability("card_revisions", "Card revisions", "Character / Persona", "No equivalent", "Immutable snapshots and confirmed rollback", "implemented", "T09-11B", "medium", True, destructive=True),
    Capability("provider_profiles", "Provider profiles", "Model Runtime", "Profile selection", "Create, copy, activate, archive, and audit profiles", "implemented", "T09-11C", "high", True),
    Capability("provider_config_edit", "Provider configuration edit", "Model Runtime", "Provider config edit", "Secret-safe audited configuration references", "implemented", "T09-11C", "critical", True, destructive=True),
    Capability("model_runtime_view", "Model runtime view", "Model Runtime", "Current model configuration", "Mode, profile, and safe readiness projection", "implemented", "T09-11C", "low", True),
    Capability("local_worker_status", "Local worker status", "Model Runtime", "Runtime process state", "Safe worker and queue status projection", "implemented", "T09-11C", "low", True),
    Capability("fallback_policy_view", "Fallback policy view", "Model Runtime", "Single provider config", "Saved fallback-aware provider path", "implemented", "T09-11C", "medium", True),
    Capability("memory_runtime_config", "Memory runtime configuration", "Memory", "No equivalent", "Saved memory runtime configuration", "implemented", "T09-11C", "medium", True),
    Capability("speech_config_defaults", "Speech configuration defaults", "Character / Persona", "Speech defaults", "Saved-config-only speech settings", "implemented", "T09-11C", "medium", True),
    Capability("vrm_config_defaults", "VRM configuration defaults", "Character / Persona", "VRM defaults", "Saved-config-only VRM settings", "implemented", "T09-11C", "medium", True),
    Capability("live2d_config_defaults", "Live2D configuration defaults", "Character / Persona", "Live2D defaults", "Saved-config-only Live2D settings", "implemented", "T09-11C", "medium", True),
    Capability("secret_value_edit", "Secret value editing", "Secrets / Safety", "Local secret file", "Future Secret Manager write path", "planned", "Future Secret Manager", "critical", False, destructive=True),
    Capability("memory_atoms_view", "Memory atoms", "Memory", "Atom browse and filter", "Admin-only safe workspace list and detail panel", "implemented", "T09-11D-2", "medium", True),
    Capability("memory_timeline_view", "Memory timeline", "Memory", "Timeline assets", "Derived timeline read-only UI", "implemented", "T09-11D-2", "medium", True),
    Capability("memory_relationships_view", "Memory relationships", "Memory", "Relationship assets", "Read-only relationship list UI", "implemented", "T09-11D-2", "medium", True),
    Capability("raw_turns_view", "Raw turns", "Memory", "Raw turn assets", "Truncated turn read-only UI", "implemented", "T09-11D-2", "high", True),
    Capability("training_examples_view", "Training examples", "Memory", "Training assets", "Safe training read-only UI", "implemented", "T09-11D-2", "high", True),
    Capability("memory_filters", "Memory workspace filters", "Memory", "Asset filters", "Read-only filters with masked active chips and URL state", "implemented", "T09-11D-3", "medium", True),
    Capability("memory_pagination", "Memory workspace pagination", "Memory", "Asset pagination", "Per-view page size, totals, and range controls", "implemented", "T09-11D-3", "medium", True),
    Capability("memory_sorting", "Memory workspace sorting", "Memory", "Asset sorting", "Server-validated per-view sort whitelist", "implemented", "T09-11D-3", "medium", True),
    Capability("memory_export_current_view", "Memory current-view export", "Memory", "Current/selected export", "Browser JSON export from safe current-view projection", "implemented", "T09-11D-3", "high", True),
    Capability("memory_export_selected", "Memory selected export", "Memory", "Current/selected export", "Browser JSON export from selected safe projections", "implemented", "T09-11D-3", "high", True),
    Capability("memory_json_edit_backend", "Memory safe edit backend", "Memory", "JSON edit", "Admin-only atom edit with hash, confirmation, revision, and audit", "implemented", "T09-11D-4A", "critical", True),
    Capability("memory_revision", "Memory edit revisions", "Memory", "Revision history", "Redacted atom edit snapshots and field diffs", "implemented", "T09-11D-4A", "high", True),
    Capability("memory_audit", "Memory edit audit", "Memory", "Edit audit", "Safe edit and rejection audit events", "implemented", "T09-11D-4A", "high", True),
    Capability("memory_json_edit_ui", "Memory JSON edit UI", "Memory", "JSON edit", "Atom-only confirmed admin UI for supported edit schemas", "implemented", "T09-11D-4B", "critical", True),
    Capability("memory_json_edit", "Memory JSON edit", "Memory", "JSON edit", "Atom-only typed mutation with revision and audit", "implemented", "T09-11D-4B", "critical", True),
    Capability("memory_delete_backend", "Memory delete backend", "Memory", "Delete atom", "Atom-only confirmed soft delete with hash, revision, and audit", "implemented", "T09-11D-5A", "critical", True, destructive=True),
    Capability("memory_clear_preview", "Memory clear preview", "Memory", "Preview atom range", "Atom-only safe preview with no mutation", "implemented", "T09-11D-5A", "high", True),
    Capability("memory_clear_execute", "Memory clear execute", "Memory", "Clear atom range", "Range clear execution remains disabled pending confirmation and browser E2E", "planned", "T09-11D-5B", "critical", False, destructive=True),
    Capability("memory_delete_ui", "Memory delete UI", "Memory", "Delete atom", "Atom-only confirmed soft-delete interface with revision and audit refresh", "implemented", "T09-11D-5B", "critical", True, destructive=True),
    Capability("memory_clear_ui", "Memory clear UI", "Memory", "Preview atom range", "Preview-only clear interface; range execution remains disabled", "partial", "T09-11D-5B", "high", True),
    Capability("debug_chat", "Debug chat", "Dialogue Debug", "Send debug message", "Legacy owner-scoped ChatService entry", "partial", "T09-11A", "medium", True),
    Capability("dialogue_debug_backend", "Dialogue debug backend", "Dialogue Debug", "Debug session contract", "Admin-owned scoped sessions with audit and safe summaries", "implemented", "T09-11E-1", "high", True),
    Capability("debug_sessions", "Debug sessions", "Dialogue Debug", "Create/switch/clear", "Owner-isolated admin sessions with explicit clear confirmation", "implemented", "T09-11E-1", "high", True, destructive=True),
    Capability("debug_send", "Debug send", "Dialogue Debug", "Send debug message", "ChatService path with trace and timing projection", "implemented", "T09-11E-1", "high", True),
    Capability("provider_model_send_override", "Provider/model send override", "Dialogue Debug", "Temporary model override", "One-send cloud ExternalOpenAIProvider clone limited to active catalog", "implemented", "T09-11E-1", "critical", True),
    Capability("raw_request_debug_backend", "Raw request debug backend", "Dialogue Debug", "Redacted request projection", "In-memory count/hash-only context and model-message summary with audit", "implemented", "T09-11E-1", "critical", True),
    Capability("dialogue_debug_ui", "Dialogue debug UI", "Dialogue Debug", "Admin debug workspace", "Owner-scoped session, send, switch, clear, audit, and safe result interface", "implemented", "T09-11E-2", "high", True),
    Capability("raw_request_debug_ui", "Raw request debug UI", "Dialogue Debug", "Redacted request projection", "Admin-only count/hash-only context and model-message summary", "implemented", "T09-11E-2", "critical", True),
    Capability("dialogue_debug_browser_e2e", "Dialogue debug browser E2E", "Dialogue Debug", "Browser validation", "Admin workflow, denial boundary, and 390px layout validated in Playwright", "implemented", "T09-11E-2", "high", True),
    Capability("knowledge_pgvector_view", "Knowledge pgvector view", "Knowledge", "No equivalent", "Documents, chunks, active state, retrieval summary", "already-better-in-new", "T09-11A", "medium", True),
    Capability("qq_channel_status", "QQ channel status", "QQ Channel", "OneBot runtime concepts", "Token-safe channel and delivery state", "partial", "T09-11A", "high", True),
    Capability("qq_runtime_control", "QQ runtime control", "QQ Channel", "Runtime process control", "Audited host broker with default-deny configuration", "implemented", "T09-21B", "critical", True, destructive=True),
    Capability("napcat_outbound_status", "NapCat outbound status", "QQ Channel", "Bot send state", "Persisted safe outbound status and dedup", "already-better-in-new", "T09-11A", "medium", True),
    Capability("real_integration_acceptance", "Real integration acceptance", "Real Integration", "Mock and local E2E acceptance", "Controlled real-data and QQ canary acceptance plan only", "planned", "T09-12A", "critical", False, requires_admin=True, destructive=False, redaction_required=True),
    Capability("real_qq_login_canary", "Real QQ login canary", "QQ Channel", "Mock QQ fixtures", "Test-account-only cloud NapCat login canary", "planned", "T09-12C", "critical", False, requires_admin=True, destructive=False, redaction_required=True),
    Capability("real_qq_private_message_canary", "Real QQ private message canary", "QQ Channel", "Mock private inbound", "Test-account-only private inbound canary", "planned", "T09-12D", "critical", False, requires_admin=True, destructive=False, redaction_required=True),
    Capability("real_qq_group_message_canary", "Real QQ group message canary", "QQ Channel", "Mock group inbound", "Test-group-only group inbound canary", "planned", "T09-12E", "critical", False, requires_admin=True, destructive=False, redaction_required=True),
    Capability("real_qq_outbound_canary", "Real QQ outbound canary", "QQ Channel", "Mock outbound sender", "Test-account-only private and group outbound canary", "planned", "T09-12F", "critical", False, requires_admin=True, destructive=False, redaction_required=True),
    Capability("real_data_cleanup", "Real data cleanup", "Real Integration", "Local fixture reset", "Canary session, message, event, and audit cleanup verification", "planned", "T09-12G", "critical", False, requires_admin=True, destructive=True, redaction_required=True),
    Capability("real_trace_audit_validation", "Real trace and audit validation", "Real Integration", "Mock trace assertions", "Canary trace, deduplication, timing, and audit validation", "planned", "T09-12G", "high", False, requires_admin=True, destructive=False, redaction_required=True),
    Capability("production_login_backend", "Production password login backend", "Authentication", "Development login", "Password credential table, PBKDF2 verification, opaque user session issuance", "implemented", "T09-12E-2B", "critical", True, requires_admin=False),
    Capability("production_login_ui", "Production login UI", "Authentication", "Development login form", "Username/email and password form without password persistence", "implemented", "T09-12E-2B", "high", True, requires_admin=False),
    Capability("admin_bootstrap_cli", "Administrator bootstrap CLI", "Authentication", "Manual database change", "Interactive or password-file protected explicit administrator bootstrap", "implemented", "T09-12E-2B", "critical", True, requires_admin=True),
    Capability("dev_login_hidden_in_production", "Development login production guard", "Authentication", "Always-visible development form", "Development form omitted from production builds", "implemented", "T09-12E-2B", "high", True, requires_admin=False),
    Capability("production_auth_browser_e2e", "Production authentication browser E2E", "Authentication", "Development-login browser coverage", "Password login, role boundary, logout, safe failure, and mobile layout validated locally", "implemented", "T09-12E-2B", "high", True, requires_admin=False),
    Capability("production_test_admin_provisioning", "Production test administrator provisioning", "Authentication", "Local test fixtures", "Approved cloud test identity provisioning", "planned", "T09-12E-2D", "critical", False, requires_admin=True, destructive=True),
    Capability("search_gateway_backend", "Search gateway backend", "Evidence Cache", "SearchGateway", "Admin-only deterministic mock query with cache and safe evidence", "implemented", "T09-11F-1", "high", True),
    Capability("evidence_cache", "Evidence cache", "Evidence Cache", "search_cache", "Hash/preview-only cached deterministic responses", "implemented", "T09-11F-1", "high", True),
    Capability("search_documents", "Search documents", "Evidence Cache", "search_documents", "Safe metadata and bounded content-preview persistence only", "partial", "T09-11F-1", "high", True),
    Capability("evidence_detail", "Evidence detail", "Evidence Cache", "Evidence detail", "Admin safe evidence detail with masked URL and scores", "implemented", "T09-11F-2", "high", True),
    Capability("search_sources_view", "Search sources", "Evidence Cache", "search_sources", "Admin-only read-only masked source projection", "implemented", "T09-11F-1", "high", True),
    Capability("search_sources_edit", "Search source editing", "Evidence Cache", "Source management", "Explicitly disabled until F-3", "planned", "T09-11F-3", "critical", False, destructive=True),
    Capability("crawl_tasks_view", "Crawl tasks", "Evidence Cache", "search_crawl_tasks", "Admin-only read-only task projection", "implemented", "T09-11F-1", "high", True),
    Capability("crawl_tasks_edit", "Crawl task editing", "Evidence Cache", "Task management", "Explicitly disabled until F-3", "planned", "T09-11F-3", "critical", False, destructive=True),
    Capability("crawl_run_due_dry_run", "Crawl run-due dry run", "Evidence Cache", "run-due", "Non-mutating local would-run summary with no network", "implemented", "T09-11F-1", "critical", True),
    Capability("external_search_adapters", "External search adapters", "Evidence Cache", "Tavily/SearXNG/crawlers", "Secret-reference adapters deferred; no external clients", "planned", "T09-11F-4", "critical", False),
    Capability("search_console_ui", "Search console UI", "Evidence Cache", "Search administration", "Admin query, evidence/detail, cache, sources, tasks, and dry-run safe projections", "implemented", "T09-11F-2", "high", True),
    Capability("search_browser_e2e", "Search browser E2E", "Evidence Cache", "Browser validation", "Admin flow, denial boundary, and 390px layout validated in Playwright", "implemented", "T09-11F-2", "high", True),
    Capability("trace_timing_view", "Trace timing", "Trace / Observability", "Recent traces and eval stats", "Fallback, provider, timing projection", "already-better-in-new", "T09-11A", "medium", True),
)