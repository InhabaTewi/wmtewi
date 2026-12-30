# 实验组配置 (§8.1)

- 模型: Qwen3.5-9B-Q8_0.gguf (9786060640 bytes)
- 推理后端: llama.cpp b11146 (build 11146)
- 上下文长度: 8192
- thinking: False

| 组 | 人格版本 | 字符数 | token数 | 采样 | few-shot | SHA256(前12) |
|---|---|---|---|---|---|---|
| G0 | inaba-core-4 + inaba-web-4 | 893 | 541 | temp=0.0 | False | 1c54ce0d0928 |
| G1 | inaba-core-4 + inaba-web-5 | 1094 | 651 | temp=0.0 | False | 434d9ef6761c |
| G2 | inaba-core-5 + inaba-web-4 | 775 | 428 | temp=0.0 | False | 6f2f08d542bb |
| G3 | inaba-core-5 + inaba-web-5 | 976 | 538 | temp=0.0 | False | 15c003b81beb |
| G4 | inaba-core-5 + inaba-web-5 + style-lite-5 | 1083 | 596 | temp=0.0 | False | 295f5a7fdfa0 |
| G5 | inaba-core-5 + inaba-web-5 + style-context-5 | 1149 | 636 | temp=0.0 | False | cdeee9a51c8a |
| G6 | inaba-core-5 + inaba-web-5 + few-shot-12 | 1368 | 804 | temp=0.0 | True | 449d97f5ed75 |
| G7 | inaba-core-5 + inaba-web-5 | 976 | 538 | temp=0.65 | False | 15c003b81beb |
| G8 | inaba-core-5 + inaba-web-5 + style-lite-5 | 1083 | 596 | temp=0.65 | False | 295f5a7fdfa0 |
| G9 | inaba-core-5 + inaba-web-5 + style-context-5 | 1149 | 636 | temp=0.65 | False | cdeee9a51c8a |
| G10 | inaba-core-5 + inaba-web-5 + few-shot-12 | 1368 | 804 | temp=0.65 | True | 449d97f5ed75 |
