# WMTEWI R12-AB-02 Real LLM E2E

## Environment

- Model: `r12c09-qwen35-9b` at loopback `127.0.0.1:25109`.
- Embeddings: `Alibaba-NLP/gte-Qwen2-1.5B-instruct`, 1536 dimensions, at loopback `127.0.0.1:25110`.
- The isolated FastAPI process used SQLite on loopback and `QQ_OUTBOUND_ENABLED=false`.
- This is a genuine Qwen/GTE invocation, but not a Core inference-job or Worker-queue invocation.
- Qwen3.5 candidate requests used `chat_template_kwargs.enable_thinking=false`. Earlier real metadata showed default thinking could exhaust the 2048-token context and return an empty structured response; disabling it restored valid output.

## Seven synthetic prompts

Evidence: `real-model-scenario-matrix-v3.json`. This is the final prompt strategy without the later-reverted prior-candidate-context experiment.

| Scenario | Four valid? | Result |
|---|---:|---|
| Casual response | Yes | 4/4 distinct-validator accepted. |
| Factual distance question | No | 2/4 accepted; repeated correct answers were rejected. |
| Memory question | Yes | 4/4 accepted; the synthetic `简洁` preference was recalled. |
| Explicit help request | Yes | 4/4 accepted. |
| No-unnecessary-follow-up | Yes | 4/4 accepted in this run; this is not a robust persona guarantee. |
| Non-reply acknowledgement | No | 2/4 accepted; the model repeated short acknowledgements. |
| Long-context marker recall | No | `AZ-7314` was recalled, but only 1/4 candidates was distinct. |

Thus 4/7 scenarios reached `review_pending`. Candidate count alone is not the pass criterion; invalid duplicates remain visible in the evidence.

`real-model-scenario-matrix-v4.json` records a bounded experiment that added previous candidate text to later model prompts. It reduced accepted scenario count to 0/7 and was reverted. It is retained as a failed experiment, not evidence for the final source.

## Successful HTTP/browser requests

Evidence: `browser-live-evidence-mobile.json` and the database Traces exported from the same synthetic run.

- Passive knowledge query: 4/4 valid candidates, model `external-openai:r12c09-qwen35-9b`.
- Proactive intent: 4/4 valid candidates, same model.
- Eight candidate calls had request and response hashes. Passive durations were 1060, 1327, 1538, and 1602 ms; proactive durations were 574, 1215, 1260, and 1336 ms. These eight measurements are not a general latency benchmark.
- The browser knowledge candidates all referenced the retrieved chunk and the message's session-scoped memory.

## Conclusion

Real Qwen output and per-call Trace are proven for successful isolated requests. Robust four-candidate generation and meaningful diversity are not proven across ordinary, non-reply, factual, and long-context cases. No model weights were changed and no training was started.
