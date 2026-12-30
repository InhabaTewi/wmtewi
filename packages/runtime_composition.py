from dataclasses import dataclass

from packages.graph_memory.service import GraphContextProvider, GraphMemoryService
from packages.operations.service import OperationsRunner, SafeOperationsRunner
from packages.qq_login import QQLoginBroker, SafeQQLoginBroker


@dataclass(frozen=True)
class AppRuntimeComposition:
    """Explicit candidate/test dependency overrides; production uses safe defaults."""

    graph_context_provider: GraphContextProvider | None = None
    graph_memory_store: GraphMemoryService | object | None = None
    operations_runner: OperationsRunner | None = None
    qq_login_broker: QQLoginBroker | None = None
    candidate_mode: bool = False


_composition = AppRuntimeComposition()


def get_runtime_composition() -> AppRuntimeComposition:
    return _composition


def configure_runtime_composition(composition: AppRuntimeComposition | None = None) -> None:
    global _composition
    _composition = composition or AppRuntimeComposition()


def operations_runner() -> OperationsRunner:
    return _composition.operations_runner or SafeOperationsRunner()


def qq_login_broker() -> QQLoginBroker:
    return _composition.qq_login_broker or SafeQQLoginBroker()


def graph_memory_store() -> GraphMemoryService | object | None:
    return _composition.graph_memory_store