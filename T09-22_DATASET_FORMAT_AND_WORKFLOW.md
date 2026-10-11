# T09-22 Dataset Format And Workflow

## JSONL

Each line is one JSON object. Supported types are `chat_sft`, `style_chat`, `fixed_qa`, `memory_recall`, `eval_cases`, `preference_pair`, and `raw_archive`.

```json
{"task":"chat_sft","character_key":"inaba_miyume","messages":[{"role":"system","content":"..."},{"role":"user","content":"你好"},{"role":"assistant","content":"你好呀。"}],"metadata":{"source":"manual"}}
{"task":"fixed_qa","character_key":"inaba_miyume","question":"你是谁？","answer":"我是因幡未梦。","metadata":{"source":"fixed_qa"}}
{"task":"eval_case","character_key":"inaba_miyume","input":"未梦，你今天在做什么？","rubric":["人设一致","语气自然","不编造系统信息"],"metadata":{"source":"manual"}}
```

The cloud validator reports line numbers, requires `user` and `assistant` for chat samples, estimates tokens, and previews the first 20 samples. Export locations are logical `worker-export://` references, not cloud filesystem paths.
