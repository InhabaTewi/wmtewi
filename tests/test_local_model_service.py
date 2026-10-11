from packages.local_model.service import LocalModelService
from packages.persistence.models import User
from packages.schemas.local_model import DatasetCreate, EvalRunCreate, ModelVersionCreate, PlaygroundChatCreate, TrainingJobCreate


def test_mock_local_model_orchestration_flow(session) -> None:
    actor = User(display_name="Admin", username="admin", email=None, is_admin=True)
    session.add(actor)
    session.flush()
    service = LocalModelService(session)
    dataset = service.create_dataset(DatasetCreate(name="样例", dataset_type="chat_sft", jsonl_content='{"task":"chat_sft","messages":[{"role":"system","content":"角色"},{"role":"user","content":"你好"},{"role":"assistant","content":"你好呀"}]}'), actor)
    assert dataset.validation.valid
    assert service.dataset(dataset.dataset_id).preview[0]["task"] == "chat_sft"
    model = service.create_model_version(ModelVersionCreate(name="未梦测试", base_model="Qwen/Test", version="v1"), actor)
    assert service.mark_candidate(model.model_version_id, actor).candidate
    job = service.create_training_job(TrainingJobCreate(job_name="LoRA", base_model="Qwen/Test", dataset_id=dataset.dataset_id, output_model_name="未梦-LoRA"), actor)
    assert service.advance_mock_training(job.job_id, actor).status == "running"
    assert service.advance_mock_training(job.job_id, actor).status == "succeeded"
    evaluation = service.create_eval_run(EvalRunCreate(eval_name="角色一致性", model_version_id=str(model.model_version_id), dataset_id=dataset.dataset_id, eval_type="role_consistency"), actor)
    assert evaluation.score == 0.86
    reply = service.playground(PlaygroundChatCreate(prompt="你好", model_a_id=str(model.model_version_id)))
    assert reply.replies[0].provider == "mock-local-worker"
