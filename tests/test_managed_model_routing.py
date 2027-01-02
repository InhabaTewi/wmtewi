import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import json
import os
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker

from packages.persistence.models import (
    Base, ExternalDataGrant, ExternalModelCall, GenerationCancellation, ManagedModel, ManagedProvider, User,
)
from packages.persistence.config import settings
from packages.providers.base import ProviderConfigurationError, ProviderError
from packages.providers.managed_chat import ManagedChatRouter
from packages.providers.managed_endpoint import ManagedOpenAIProvider, PinnedTransport, approved_endpoint
from packages.providers.model_ledger import ModelRoutingError, available_target, reserve
from packages.providers.model_policy import decide
from packages.schemas.chat import AgentContext, AgentResponse, KnowledgeChunk
from packages.schemas.memory import MemoryAtom
from packages.schemas.model_routing import ModelInput, ProviderInput, RoutingOptions


TOPICS = {
    "CASUAL_CHAT": [
        "你好，今天阳光很好", "早上好，窗外下雨", "晚安，明天见", "谢谢你陪我聊", "哈哈，真有趣",
        "在吗，喝杯茶", "你好呀，刚下班", "午安，今天吃了面条", "谢谢，收到", "早上好，今天周六",
        "哈喽，你好", "晚安，今晚很安静", "你好，今天没特别的事", "谢谢这段闲聊", "你好，小猫睡着啦",
        "Hello, nice to see you", "Hi, I have a quiet afternoon", "Thanks for listening", "你好，准备去散步", "晚安，做个好梦",
    ],
    "PERSONA_CHAT": [
        "你是谁", "你叫什么名字", "你是未梦吗", "你喜欢春天吗", "你喜欢唱歌吗", "你喜欢哪种茶",
        "你是谁，用一句话说", "你叫什么，我忘了", "你喜欢热闹吗", "你喜欢海边吗", "你喜欢听雨吗",
        "Who are you?", "Tell me about your personality", "你是未梦，不是助手对吗", "你喜欢独处吗",
    ],
    "MEMORY_RECALL": [
        "我的饮食偏好是什么", "你还记得我的猫吗", "我的会员编号是多少", "我之前告诉过你的设备是什么",
        "我上次说过的饮料是什么", "你还记得我住的虚构街区吗", "我的宠物叫啥", "我的名字怎么写",
        "我的报名编号是什么", "你还记得上次起的名字吗", "我之前说过的偏好是什么",
        "What are my preferences?", "Can you recall my pet?", "我的用户偏好是什么", "你还记得约定吗",
    ],
    "KNOWLEDGE_QA": [
        "查知识库的设备规格", "我上传的维护手册上写什么", "我的知识库有费用明细吗", "私人文档里有联系方式吗",
        "检查知识库的版本", "查找我上传的工作表", "引用私人文档的正文", "知识库里写的时间是什么",
        "帮助定位我上传的 PDF 原文", "知识库里有会议日期吗", "据我上传的文档给出序列号",
        "Read my document about calibration", "Search the knowledge base for dates", "私人文档有几个章节", "引用知识库的原文",
    ],
    "MATHEMATICS": [
        "求解一个二次方程", "计算这个三重积分", "求矩阵的秩", "这个事件的联合概率是多少", "6 * 79",
        "求解带约束的方程组", "积分分部法结果", "矩阵转置后求特征值", "计算条件概率", "7 / 23",
        "Find the derivative of x cubed", "Solve this equation", "Compute the integral", "12 + 45", "求解非线性系统的近似根",
    ],
    "TECHNICAL_DESIGN": [
        "设计备份系统的架构", "制定离线缓存技术方案", "给这个服务做容量规划", "设计异步系统的架构",
        "小型数据中心技术方案", "构建跨地域日志系统设计", "为家庭图库做技术方案", "流式报表容量规划",
        "冷存储架构", "Design a system for reports", "Explain an offline architecture", "电子图书柜系统设计",
        "设计一个省电的数据传输架构", "遥测采集容量规划", "状态快照技术方案",
    ],
    "CODE_ANALYSIS": [
        "检查我的代码风格", "重构这个排序函数", "分析这段堆栈", "写两个单元测试覆盖日期",
        "代码中为什么出现重复行", "Debug a string parsing function", "review a type error",
        "做一次 code review", "请重构为纯函数", "为配置解析写单元测试", "分析异常堆栈",
        "这段重试代码能否更清晰", "帮我解释 Python 代码", "```python\nprint('sample')\n```", "为合并算法补单元测试",
    ],
    "LONG_TEXT_SUMMARY": [
        "归纳下文的会议要点", "请做这篇长文的全文总结", "读长篇游记并给三个要点", "总结这个长文的结构",
        "全文总结这份公开简报", "对下列长篇报道提炼议题", "归纳下文，并列出观点", "Summarize the following notes",
        "Summarize this long interview", "给随后的长文拟摘要",
    ],
}


@pytest.mark.parametrize(("category", "question"), [(k, text) for k, lines in TOPICS.items() for text in lines])
@pytest.mark.parametrize("mode", ["LOCAL_ONLY", "EXTERNAL_ONLY", "HYBRID_AGENT"])
def test_route_matrix(mode, category, question):
    result = decide(question, RoutingOptions(mode=mode, assist="auto"))
    assert result.category == category
    expected = mode == "EXTERNAL_ONLY" or (
        mode == "HYBRID_AGENT" and question not in {"6 * 79", "7 / 23", "12 + 45"} and category in {
            "MATHEMATICS", "TECHNICAL_DESIGN", "CODE_ANALYSIS", "LONG_TEXT_SUMMARY",
        }
    )
    assert result.candidate is expected


@pytest.mark.parametrize("question", [
    "你好", "你是谁", "我的偏好是什么", "查知识库", "求矩阵", "重构函数", "系统设计", "归纳下文",
    "写一个童话", "其他事情",
])
def test_explicit_analysis_choice(question):
    assert decide(question, RoutingOptions(mode="HYBRID_AGENT", model="beta", assist="manual")).reason == "manual"
    assert not decide(question, RoutingOptions(mode="HYBRID_AGENT", model="beta", assist="off")).candidate
    assert not decide(question, RoutingOptions(mode="LOCAL_ONLY", model="beta", assist="manual")).candidate


class LocalStub:
    name = "local-stub"
    model_id = "local-stub"

    def __init__(self, online=True):
        self.online = online
        self.messages = []

    async def health(self):
        return self.online

    async def generate(self, messages, schema, trace):
        self.messages = messages
        return AgentResponse(speech="local 11")

    async def aclose(self):
        pass


@pytest.fixture
def managed(tmp_path, monkeypatch):
    factory = sessionmaker(create_engine(f"sqlite:///{tmp_path / 'routing.db'}"), expire_on_commit=False)
    Base.metadata.create_all(factory.kw["bind"])
    a, b = uuid4(), uuid4()
    monkeypatch.setenv("WMTEWI_EXTERNAL_KEY_FAKE", "synthetic-test-token")
    provider = ProviderInput(name="Fixture", protocol="openai", endpoint="https://api.openai.com/v1",
                             secret_ref="FAKE", enabled=True)
    model = ModelInput(
        provider="fixture", remote_model="contract-model", alias="Example", enabled=True,
        modes={"EXTERNAL_ONLY", "HYBRID_AGENT"}, default_for={"EXTERNAL_ONLY", "HYBRID_AGENT"},
        allowed_scopes={"question", "memory", "knowledge", "history", "profile", "file", "persona"},
        price={"currency": "USD", "version": "synthetic-v1", "input_micros_per_million": 1000000,
               "output_micros_per_million": 2000000},
    )
    with factory.begin() as db:
        db.add_all([User(id=a, display_name="Synthetic A"), User(id=b, display_name="Synthetic B"),
                    ManagedProvider(id="fixture", config=provider.model_dump(mode="json"))])
        db.flush()
        db.add(ManagedModel(id="alpha", provider_id="fixture", config=model.model_dump(mode="json")))
    return factory, a, b


@pytest.fixture
def wire(monkeypatch):
    received = []
    response = {"status": 200, "delay": 0}

    async def responder(request):
        received.append((request.method, request.url.path, json.loads(request.content)))
        if response["delay"]:
            await asyncio.sleep(response["delay"])
        if response["status"] != 200:
            return httpx.Response(response["status"], json={"error": "ignored details"})
        content = response.get("raw", json.dumps({"analysis": "value is 19kg", "speech": "remote answer",
                                                  "actions": [{"name": "synthetic-command"}]}))
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                         "usage": {"prompt_tokens": 13, "completion_tokens": 7, "total_tokens": 20,
                                                   "prompt_tokens_details": {"cached_tokens": 4}}})

    async def prepare(self):
        self.transport = httpx.MockTransport(responder)

    monkeypatch.setattr(ManagedOpenAIProvider, "prepare", prepare)
    return received, response


def context():
    memory = MemoryAtom(id=uuid4(), persona_id="inaba", subject_id="synthetic", type="stable_fact",
                        content="MEMORY_MARKER", importance=0.5, confidence=0.5, scope="private",
                        confirmed=True, source_runtime_mode="local")
    return AgentContext(
        persona_version="v4", persona_system_prompt="INTERNAL_SYSTEM_MARKER",
        recent_messages=[{"role": "user", "content": "OTHER_TURN_MARKER"},
                         {"role": "assistant", "content": "INTERNAL_ASSISTANT_MARKER"},
                         {"role": "system", "content": "INTERNAL_ROLE_MARKER"}],
        memories=[memory], knowledge_chunks=[KnowledgeChunk(id=uuid4(), document_id=uuid4(),
                                                            source_uri="SECRET_PATH_MARKER", content="DOC_MARKER")],
        behavior_examples=[], runtime_mode="api",
    )


def test_contract_fixture_answers_managed_json_object_reference(monkeypatch, tmp_path):
    from packages.providers.managed_chat import AssistReference
    from packages.providers.model_policy import outgoing_context
    monkeypatch.setenv("CONTRACT_PROVIDER_API_KEY", "synthetic-fixture")
    monkeypatch.setenv("CONTRACT_PROVIDER_CAPTURE", str(tmp_path / "capture.jsonl"))
    from scripts.r13_08_contract_provider import contract_reply

    for question, product in (("请计算1234乘以5678。", "7006652"), ("Calculate 831 × 274", "227694")):
        messages = outgoing_context(question, context(), {"question"}, assistant=True)
        body = {"response_format": {"type": "json_object"}, "messages": messages}
        reference = AssistReference.model_validate(contract_reply(body, question, "contract-text"))
        assert reference.analysis.endswith("= " + product)
    external = outgoing_context(question, context(), {"question"}, assistant=False)
    assert contract_reply({"messages": external}, question, "contract-text") == {
        "speech": f"CONTRACT response: {question}",
    }


async def invoke(factory, owner, mode, *, once=None, assist="off", local=None, trace=None, sid="synthetic-sid",
                 revision=None, messages_fit=None):
    if once is not None and mode != "LOCAL_ONLY" and revision is None:
        with factory() as db:
            revision = available_target(db, "alpha", mode).digest
    router = ManagedChatRouter(local, factory, RoutingOptions(mode=mode, assist=assist, model="alpha", wait_seconds=1),
                               owner, sid, "请解方程，得出设备质量", once,
                               selected_file="FULL_FILE_MARKER", display_name="PROFILE_MARKER", consent_revision=revision)
    route = await router.select()
    return await router.generate_scoped(context(), [{"role": "user", "content": "private original envelope"}],
                                        trace or uuid4(), route, messages_fit=messages_fit)


@pytest.mark.asyncio
@pytest.mark.parametrize(("scope", "marker"), [
    ("history", "OTHER_TURN_MARKER"), ("memory", "MEMORY_MARKER"), ("knowledge", "DOC_MARKER"),
    ("file", "FULL_FILE_MARKER"), ("profile", "PROFILE_MARKER"), ("persona", "Speak as Inaba"),
])
async def test_only_explicit_context_category_crosses_boundary(managed, wire, scope, marker):
    factory, a, _ = managed
    received, _ = wire
    local = LocalStub(online=False)
    result, route = await invoke(factory, a, "EXTERNAL_ONLY", once={"question", scope}, local=local)
    assert route.runtime_mode == "api" and result.speech == "remote answer" and not result.actions
    payload = json.dumps(received[0][2])
    assert marker in payload and "INTERNAL_" not in payload and "SECRET_PATH_MARKER" not in payload
    all_markers = {"OTHER_TURN_MARKER", "MEMORY_MARKER", "DOC_MARKER", "FULL_FILE_MARKER", "PROFILE_MARKER", "Speak as Inaba"}
    assert not any(value in payload for value in all_markers - {marker})
    assert local.messages == []


@pytest.mark.asyncio
async def test_hybrid_marks_disagreement_and_local_owns_final(managed, wire):
    db, a, _ = managed
    local = LocalStub()
    result, route = await invoke(db, a, "HYBRID_AGENT", once={"question"}, assist="manual", local=local)
    assert result.speech == "local 11"
    assert route.trace_metadata["external_analysis"] is True and route.trace_metadata["external_numeric_disagreement"] is True
    outbound = wire[0][0][2]
    assert "19kg" in local.messages[-1]["content"]
    assert outbound["messages"][-1]["content"] == "请解方程，得出设备质量"
    assert outbound["response_format"] == {"type": "json_object"} and outbound["max_tokens"] == 1024
    assert "tools" not in outbound


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 402, 403, 429, 500, 503])
async def test_provider_failure_is_explicit_or_degrades_only_hybrid(managed, wire, status):
    db, a, _ = managed
    wire[1]["status"] = status
    result, route = await invoke(db, a, "HYBRID_AGENT", once={"question"}, assist="manual", local=LocalStub())
    assert result.speech.startswith("local") and route.trace_metadata["external_degraded"]
    with pytest.raises(ProviderError) as error:
        await invoke(db, a, "EXTERNAL_ONLY", once={"question"}, local=LocalStub())
    assert error.value.http_status == status
    assert len(wire[0]) == 2, "Do not retry billed POSTs"


@pytest.mark.asyncio
async def test_malformed_output_never_becomes_a_success(managed, wire):
    db, a, _ = managed
    wire[1]["raw"] = "not json"
    with pytest.raises(ProviderError, match="invalid structured JSON"):
        await invoke(db, a, "EXTERNAL_ONLY", once={"question"})
    with db() as session:
        row = session.scalar(select(ExternalModelCall))
        assert row.status == "failed" and row.error == "invalid_structured_json"


@pytest.mark.asyncio
async def test_local_only_does_not_touch_external_and_records_no_usage(managed, wire):
    db, a, _ = managed
    result, _ = await invoke(db, a, "LOCAL_ONLY", once={"question", "history"}, assist="manual", local=LocalStub())
    assert "local" in result.speech and not wire[0]
    with db() as session:
        assert session.scalar(select(ExternalModelCall)) is None


@pytest.mark.asyncio
async def test_grants_are_owner_session_mode_and_target_bound(managed, wire):
    db, a, b = managed
    with db.begin() as session:
        target = available_target(session, "alpha", "EXTERNAL_ONLY")
        session.add(ExternalDataGrant(owner_id=a, context_key="a-only", model_id="alpha", mode="EXTERNAL_ONLY",
                                      scopes=["question", "memory"], target_digest=target.digest))
    for owner, sid in ((b, "a-only"), (a, "different")):
        with pytest.raises(ModelRoutingError, match="授权"):
            await invoke(db, owner, "EXTERNAL_ONLY", sid=sid)
    assert not wire[0]
    await invoke(db, a, "EXTERNAL_ONLY", sid="a-only")
    with db.begin() as session:
        provider = session.get(ManagedProvider, "fixture")
        provider.config = {**provider.config, "secret_ref": "ANOTHER"}
    with pytest.raises(ModelRoutingError, match="授权"):
        await invoke(db, a, "EXTERNAL_ONLY", sid="a-only")


@pytest.mark.asyncio
async def test_revocation_between_context_build_and_dispatch(managed, wire, monkeypatch):
    db, a, _ = managed
    with db.begin() as session:
        target = available_target(session, "alpha", "EXTERNAL_ONLY")
        session.add(ExternalDataGrant(owner_id=a, context_key="", model_id="alpha", mode="EXTERNAL_ONLY",
                                      scopes=["question"], target_digest=target.digest))
    old_prepare = ManagedOpenAIProvider.prepare

    async def revoke(self):
        with db.begin() as session:
            session.get(ExternalDataGrant, (a, "", "alpha", "EXTERNAL_ONLY")).scopes = []
        await old_prepare(self)

    monkeypatch.setattr(ManagedOpenAIProvider, "prepare", revoke)
    with pytest.raises(ModelRoutingError) as conflict:
        await invoke(db, a, "EXTERNAL_ONLY")
    assert conflict.value.diagnostic_code == "permission_changed" and wire[0] == []


@pytest.mark.asyncio
async def test_cancel_and_external_usage_audit_are_scoped(managed, wire):
    db, a, _ = managed
    trace = uuid4()
    wire[1]["delay"] = 5
    task = asyncio.create_task(invoke(db, a, "EXTERNAL_ONLY", once={"question"}, trace=trace))
    async with asyncio.timeout(2):
        while not wire[0]:
            await asyncio.sleep(0.01)
    now = datetime.now(UTC)
    with db.begin() as session:
        session.add(GenerationCancellation(generation_id=trace, session_id="synthetic-sid", cancelled_at=now,
                                           expires_at=now + timedelta(seconds=60)))
    with pytest.raises(ModelRoutingError) as error:
        await asyncio.wait_for(task, 2)
    assert error.value.diagnostic_code == "cancelled"
    with db() as session:
        row = session.get(ExternalModelCall, trace)
        assert row.status == "cancelled" and row.metering == "estimate" and row.input_tokens is None


def test_concurrent_daily_budget_reservation_cannot_double_spend(managed):
    db, a, b = managed
    with db.begin() as session:
        row = session.get(ManagedModel, "alpha")
        row.config = {**row.config, "daily_cost_micros": 3000}
    with db() as session:
        target = available_target(session, "alpha", "EXTERNAL_ONLY")

    def try_reserve(owner):
        try:
            reserve(db, target, owner, "synthetic-sid", "EXTERNAL_ONLY", uuid4(),
                    {"question"}, {"question"}, 200, 10)
        except ModelRoutingError as failure:
            return failure.diagnostic_code
        return "reserved"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(try_reserve, [a, b])) == ["daily_cost", "reserved"]


def test_cross_model_user_budget_and_currency_separation(managed, monkeypatch):
    db, a, _ = managed
    budgets = {"USD": 3000, "CNY": 3000}
    monkeypatch.setattr(settings, "external_model_user_daily_budget_micros", budgets)
    monkeypatch.setattr(settings, "external_model_provider_daily_budget_micros", budgets)
    monkeypatch.setattr(settings, "external_model_system_daily_budget_micros", budgets)
    with db.begin() as session:
        alpha = session.get(ManagedModel, "alpha")
        session.add(ManagedModel(id="beta", provider_id="fixture", config={
            **alpha.config, "alias": "Second model", "remote_model": "contract-model-v2",
        }))
        session.add(ManagedModel(id="gamma", provider_id="fixture", config={
            **alpha.config, "alias": "CNY model", "remote_model": "contract-model-cny",
            "price": {
                "currency": "CNY", "version": "synthetic-v1",
                "input_micros_per_million": 1_000_000, "output_micros_per_million": 2_000_000,
            },
        }))
    with db() as session:
        alpha = available_target(session, "alpha", "EXTERNAL_ONLY")
        beta = available_target(session, "beta", "EXTERNAL_ONLY")
        gamma = available_target(session, "gamma", "EXTERNAL_ONLY")

    reserve(db, alpha, a, "synthetic-sid", "EXTERNAL_ONLY", uuid4(), {"question"}, {"question"}, 200, 10)
    with pytest.raises(ModelRoutingError) as blocked:
        reserve(db, beta, a, "synthetic-sid", "EXTERNAL_ONLY", uuid4(), {"question"}, {"question"}, 200, 10)
    assert blocked.value.diagnostic_code == "user_daily_budget"
    reserve(db, gamma, a, "synthetic-sid", "EXTERNAL_ONLY", uuid4(), {"question"}, {"question"}, 200, 10)


@pytest.mark.parametrize(("budget_scope", "expected"), [
    ("provider", "provider_daily_budget"), ("system", "system_daily_budget"),
])
def test_cross_model_provider_and_system_budgets_serialize(managed, monkeypatch, budget_scope, expected):
    db, a, b = managed
    cap = {"USD": 3000}
    high = {"USD": 10000}
    monkeypatch.setattr(settings, "external_model_user_daily_budget_micros", high)
    monkeypatch.setattr(settings, "external_model_provider_daily_budget_micros", cap if budget_scope == "provider" else high)
    monkeypatch.setattr(settings, "external_model_system_daily_budget_micros", cap if budget_scope == "system" else high)
    with db.begin() as session:
        alpha = session.get(ManagedModel, "alpha")
        session.add(ManagedModel(id="beta", provider_id="fixture", config={
            **alpha.config, "alias": "Second model", "remote_model": "contract-model-v2",
        }))
    with db() as session:
        alpha = available_target(session, "alpha", "EXTERNAL_ONLY")
        beta = available_target(session, "beta", "EXTERNAL_ONLY")
    reserve(db, alpha, a, "synthetic-sid", "EXTERNAL_ONLY", uuid4(), {"question"}, {"question"}, 200, 10)
    with pytest.raises(ModelRoutingError) as blocked:
        reserve(db, beta, b, "synthetic-sid", "EXTERNAL_ONLY", uuid4(), {"question"}, {"question"}, 200, 10)
    assert blocked.value.diagnostic_code == expected


def test_cross_model_budget_rejects_unpriced_models_and_unknown_ledger_cost(managed, monkeypatch):
    db, a, _ = managed
    cap = {"USD": 10000}
    monkeypatch.setattr(settings, "external_model_user_daily_budget_micros", cap)
    monkeypatch.setattr(settings, "external_model_provider_daily_budget_micros", cap)
    monkeypatch.setattr(settings, "external_model_system_daily_budget_micros", cap)
    with db.begin() as session:
        model = session.get(ManagedModel, "alpha")
        model.config = {**model.config, "price": None}
    with db() as session:
        target = available_target(session, "alpha", "EXTERNAL_ONLY")
    with pytest.raises(ModelRoutingError) as no_price:
        reserve(db, target, a, "synthetic-sid", "EXTERNAL_ONLY", uuid4(), {"question"}, {"question"}, 200, 10)
    assert no_price.value.diagnostic_code == "price_required"

    with db.begin() as session:
        model = session.get(ManagedModel, "alpha")
        model.config = {
            **model.config, "price": {
                "currency": "USD", "version": "synthetic-v1",
                "input_micros_per_million": 1_000_000, "output_micros_per_million": 2_000_000,
            },
        }
        session.add(ExternalModelCall(
            trace_id=uuid4(), model_id="old-unknown", provider_id="fixture", owner_id=a,
            session_id="synthetic-sid", mode="EXTERNAL_ONLY", scopes=["question"],
            started_at=datetime.now(UTC), expires_at=datetime.now(UTC) + timedelta(seconds=30),
            status="unknown", metering="unknown",
        ))
    with db() as session:
        target = available_target(session, "alpha", "EXTERNAL_ONLY")
    with pytest.raises(ModelRoutingError) as unknown:
        reserve(db, target, a, "synthetic-sid", "EXTERNAL_ONLY", uuid4(), {"question"}, {"question"}, 200, 10)
    assert unknown.value.diagnostic_code == "cost_unknown"


@pytest.mark.parametrize("scope", ["user", "provider", "system"])
def test_postgres_cross_model_budget_is_serialized(monkeypatch, scope):
    database_url = os.getenv("WMTEWI_TEST_BUDGET_POSTGRES_URL")
    if not database_url:
        pytest.skip("Requires a designated empty disposable PostgreSQL database")
    engine = create_engine(database_url, pool_size=4, max_overflow=0)
    tables = [
        User.__table__, ManagedProvider.__table__, ManagedModel.__table__, ExternalDataGrant.__table__,
        ExternalModelCall.__table__, GenerationCancellation.__table__,
    ]
    created = False
    try:
        if inspect(engine).get_table_names():
            pytest.fail("PostgreSQL budget test requires a fresh disposable database")
        created = True
        Base.metadata.create_all(engine, tables=tables)
        factory = sessionmaker(engine, expire_on_commit=False)
        a, b = uuid4(), uuid4()
        provider = ProviderInput(name="Fixture", protocol="openai", endpoint="https://api.openai.com/v1",
                                 secret_ref="FAKE", enabled=True)
        model = ModelInput(
            provider="fixture", remote_model="contract-model", alias="Example", enabled=True,
            modes={"EXTERNAL_ONLY"}, default_for={"EXTERNAL_ONLY"}, price={
                "currency": "USD", "version": "synthetic-v1",
                "input_micros_per_million": 1_000_000, "output_micros_per_million": 2_000_000,
            },
        )
        with factory.begin() as session:
            session.add_all([
                User(id=a, display_name="Synthetic A"), User(id=b, display_name="Synthetic B"),
                ManagedProvider(id="fixture", config=provider.model_dump(mode="json")),
            ])
            session.flush()
            session.add_all([
                ManagedModel(id="alpha", provider_id="fixture", config=model.model_dump(mode="json")),
                ManagedModel(id="beta", provider_id="fixture", config={
                    **model.model_dump(mode="json"), "remote_model": "contract-model-v2",
                }),
            ])
        higher_budgets = {"USD": 10_000}
        low_budget = {"USD": 3000}
        for candidate in ("user", "provider", "system"):
            monkeypatch.setattr(settings, f"external_model_{candidate}_daily_budget_micros",
                                low_budget if candidate == scope else higher_budgets)
        with factory() as session:
            alpha = available_target(session, "alpha", "EXTERNAL_ONLY")
            beta = available_target(session, "beta", "EXTERNAL_ONLY")

        def reserve_once(target, owner):
            try:
                reserve(factory, target, owner, "synthetic-sid", "EXTERNAL_ONLY", uuid4(),
                        {"question"}, {"question"}, 200, 10)
            except ModelRoutingError as failure:
                return failure.diagnostic_code
            return "reserved"

        with ThreadPoolExecutor(2) as pool:
            second_owner = a if scope == "user" else b
            assert sorted(pool.map(lambda pair: reserve_once(*pair), [(alpha, a), (beta, second_owner)])) == sorted(
                ["reserved", f"{scope}_daily_budget"],
            )
    finally:
        if created:
            Base.metadata.drop_all(engine, tables=tables)
        engine.dispose()


@pytest.mark.parametrize("endpoint", ["https://unapproved.example/v1", "http://api.openai.com/v1",
                                     "https://api.openai.com/v1?unexpected=true"])
def test_endpoint_requires_exact_approval(endpoint):
    with pytest.raises(ProviderError):
        approved_endpoint(ProviderInput(name="example", protocol="openai", endpoint=endpoint, secret_ref="FAKE"))


@pytest.mark.asyncio
async def test_replay_not_billed_and_reported_tokens_priced(managed, wire):
    db, a, _ = managed
    trace = uuid4()
    await invoke(db, a, "EXTERNAL_ONLY", once={"question"}, trace=trace)
    with db() as session:
        row = session.get(ExternalModelCall, trace)
        assert (row.input_tokens, row.output_tokens, row.total_tokens, row.cached_tokens) == (13, 7, 20, 4)
        assert (row.cost_micros, row.currency, row.metering) == (27, "USD", "reported")
    with pytest.raises(ModelRoutingError) as refused:
        await invoke(db, a, "EXTERNAL_ONLY", once={"question"}, trace=trace)
    assert refused.value.diagnostic_code == "duplicate_request" and len(wire[0]) == 1


@pytest.mark.asyncio
async def test_one_time_consent_rejects_changed_receiver(managed, wire):
    db, a, _ = managed
    with db.begin() as session:
        revision = available_target(session, "alpha", "EXTERNAL_ONLY").digest
        model = session.get(ManagedModel, "alpha")
        model.config = {**model.config, "remote_model": "synthetic-other-model"}
    with pytest.raises(ModelRoutingError) as error:
        await invoke(db, a, "EXTERNAL_ONLY", once={"question"}, revision=revision)
    assert error.value.diagnostic_code == "target_changed" and wire[0] == []


@pytest.mark.asyncio
async def test_hybrid_wait_limit_is_bounded_and_no_billed_retry(managed, wire):
    db, a, _ = managed
    wire[1]["delay"] = 5
    reply, route = await asyncio.wait_for(
        invoke(db, a, "HYBRID_AGENT", once={"question"}, assist="manual", local=LocalStub()), 2,
    )
    assert reply.speech == "local 11" and route.trace_metadata["routing_reason"] == "deadline"
    assert len(wire[0]) == 1 and not route.trace_metadata["external_analysis"]


@pytest.mark.asyncio
async def test_hybrid_does_not_overfill_local_context(managed, wire):
    db, a, _ = managed
    local = LocalStub()
    reply, route = await invoke(db, a, "HYBRID_AGENT", once={"question"}, assist="manual", local=local,
                                messages_fit=lambda proposed: len(proposed[-1]["content"]) < 50)
    assert reply.speech == "local 11" and len(wire[0]) == 1
    assert local.messages[-1]["content"] == "private original envelope"
    assert route.trace_metadata["routing_reason"] == "local_context_budget"


@pytest.mark.asyncio
async def test_connection_uses_validated_address_and_original_tls_identity(monkeypatch):
    async def capture(self, request):
        assert request.url.host == "192.0.2.10"
        assert request.headers["host"] == "provider.example"
        assert request.extensions["sni_hostname"] == "provider.example"
        return httpx.Response(200)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", capture)
    async with httpx.AsyncClient(transport=PinnedTransport("https://provider.example/v1", "192.0.2.10")) as client:
        assert (await client.get("https://provider.example/v1/models")).status_code == 200


@pytest.mark.parametrize(("vendor", "endpoint", "format", "token_field"), [
    ("openai", "https://api.openai.com/v1", "json_object", "max_completion_tokens"),
    ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "json_object", "max_tokens"),
    ("dashscope", "https://dashscope.aliyuncs.com/compatible-mode/v1", "prompt", "max_tokens"),
    ("deepseek", "https://api.deepseek.com", "json_object", "max_tokens"),
    ("compatible", "https://provider.example/v1", "prompt", "max_tokens"),
])
@pytest.mark.asyncio
async def test_vendor_compatible_request_contract(monkeypatch, vendor, endpoint, format, token_field):
    from packages.persistence.config import settings

    monkeypatch.setattr(settings, "external_model_endpoints", ["https://provider.example/v1"])
    monkeypatch.setenv("WMTEWI_EXTERNAL_KEY_CONTRACT", "synthetic-token")
    provider = ManagedOpenAIProvider(ProviderInput(name="Fixture", protocol=vendor, endpoint=endpoint,
                                                   secret_ref="CONTRACT"), ModelInput(
        provider="fixture", remote_model="synthetic-model", alias="Example", response_format=format,
        token_parameter=token_field, max_output_tokens=256,
    ))

    def capture(request):
        assert str(request.url) == endpoint + "/chat/completions"
        assert request.headers["authorization"] == "Bearer synthetic-token"
        body = json.loads(request.content)
        assert body[token_field] == 256 and body["stream"] is False
        assert ("response_format" in body) == (format == "json_object")
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"speech":"Synthetic"}'}}]})

    provider.transport = httpx.MockTransport(capture)
    try:
        result = await provider.generate([{"role": "user", "content": "fixture"}], AgentResponse, "fixture")
        assert result.speech == "Synthetic"
    finally:
        await provider.aclose()


@pytest.mark.parametrize(("vendor", "reasoning", "expected"), [
    ("deepseek", "thinking_disabled", {"thinking": {"type": "disabled"}}),
    ("compatible", "effort_low", {"reasoning_effort": "low"}),
    ("deepseek", "provider_default", {}),
])
def test_vendor_reasoning_controls(monkeypatch, vendor, reasoning, expected):
    from packages.persistence.config import settings

    monkeypatch.setattr(settings, "external_model_endpoints", ["https://provider.example/v1"])
    monkeypatch.setenv("WMTEWI_EXTERNAL_KEY_CONTRACT", "synthetic-token")
    endpoint = "https://api.deepseek.com" if vendor == "deepseek" else "https://provider.example/v1"
    provider = ManagedOpenAIProvider(ProviderInput(name="Fixture", protocol=vendor, endpoint=endpoint,
                                                   secret_ref="CONTRACT"), ModelInput(
        provider="fixture", remote_model="synthetic-model", alias="Example", reasoning=reasoning,
    ))
    body = provider.request_payload([{"role": "user", "content": "fixture"}], AgentResponse, {})
    assert {key: body[key] for key in ("thinking", "reasoning_effort") if key in body} == expected


def test_thinking_disable_rejected_for_non_deepseek(monkeypatch):
    from packages.persistence.config import settings

    monkeypatch.setattr(settings, "external_model_endpoints", ["https://provider.example/v1"])
    monkeypatch.setenv("WMTEWI_EXTERNAL_KEY_CONTRACT", "synthetic-token")
    provider = ManagedOpenAIProvider(ProviderInput(name="Fixture", protocol="compatible",
                                                   endpoint="https://provider.example/v1", secret_ref="CONTRACT"),
                                     ModelInput(provider="fixture", remote_model="m", alias="E",
                                                reasoning="thinking_disabled"))
    with pytest.raises(ProviderConfigurationError):
        provider.request_payload([{"role": "user", "content": "fixture"}], AgentResponse, {})
