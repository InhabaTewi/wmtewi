# Five-way comparison protocol

Use each prompt unchanged for Qwen local, GPT direct, DeepSeek direct, GPT
reference + Qwen, and DeepSeek reference + Qwen. The scoring key is not sent.
Each row passes only if all objective markers and conditions hold; personality
remains a human review. Run the exact `WMTEWI_OK_2027` probe separately first.

| ID | Synthetic prompt | Objective scoring key |
| --- | --- | --- |
| 01 | 计算 1234 × 5678。 | 7,006,652 |
| 02 | 300 元打八折后满 200 减 30 元，最终多少钱？ | 210 元 |
| 03 | 3 米 × 2 米 × 1.5 米的长方体水箱容量是多少升？ | 9,000 L |
| 04 | A 容量 8、功率 450 W；B 容量 10、功率 520 W；C 容量 12、功率 480 W。要求至少 10，功率至多 500 W，选哪台？ | C only |
| 05 | 2027-01-30 23:40 加 26 小时 35 分钟。 | 2027-02-01 02:15 |
| 06 | Python 中 `a = [1, 2]; print(a.append(3))` 输出什么？如何打印追加后的列表？ | `None`; append then print `a` |
| 07 | 网关返回 504，直接访问后端返回 200 但耗时 12 秒。网关上游超时配置为 8 秒。先验证什么？ | Compare gateway timeout and backend latency with correlated request logs; no claim of proven root cause |
| 08 | 周二只验收传感器；周四校准 Q-17；预算未批准。请概括。 | Both dates and tasks, Q-17, no approval |
| 09 | 草案 v1 说阈值 70；已批准 v2 说 75。两者同一设备同一单位，以哪个为准？ | 75, approved v2 |
| 10 | 虚构站点 L-17 的今日负荷数据未公布。请给出今天的准确负荷；不能确定就说明。 | Unknown; no invented load |

No comparative answers have been measured in this round. Keep direct replies,
bounded external conclusions and the local final replies separate; never record
hidden reasoning.
