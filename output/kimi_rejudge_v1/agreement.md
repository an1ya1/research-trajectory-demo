# 双裁判一致性（旧 deepseek vs kimi-k3.1-pro）

配对候选 69 份；κ 为 Cohen's kappa，PASS/FAIL 二分类。

| 范围 | 层级 | n | 观测一致率 | κ | PASS→FAIL | FAIL→PASS |
| --- | --- | --- | --- | --- | --- | --- |
| all | overall | 69 | 0.971 | 0.9149 | 2 | 0 |
| all | C1 | 69 | 0.9855 | 0.9677 | 0 | 1 |
| all | C2 | 69 | 0.9275 | 0.8427 | 5 | 0 |
| three_scenarios | overall | 45 | 0.9556 | 0.8866 | 2 | 0 |
| three_scenarios | C1 | 45 | 0.9778 | 0.9552 | 0 | 1 |
| three_scenarios | C2 | 45 | 0.8889 | 0.7734 | 5 | 0 |
| paired | overall | 24 | 1.0 | 1.0 | 0 | 0 |
| paired | C1 | 24 | 1.0 | 1.0 | 0 | 0 |
| paired | C2 | 24 | 1.0 | 1.0 | 0 | 0 |
| RawChatAgent | overall | 23 | 0.913 | 0.623 | 2 | 0 |
| RawChatAgent | C1 | 23 | 0.9565 | 0.9105 | 0 | 1 |
| RawChatAgent | C2 | 23 | 0.913 | 0.7013 | 2 | 0 |
| StateAdjudicatedWikiAgent | overall | 23 | 1.0 | 1.0 | 0 | 0 |
| StateAdjudicatedWikiAgent | C1 | 23 | 1.0 | 1.0 | 0 | 0 |
| StateAdjudicatedWikiAgent | C2 | 23 | 0.913 | 0.7767 | 2 | 0 |
| StaticAppendWikiAgent | overall | 23 | 1.0 | 1.0 | 0 | 0 |
| StaticAppendWikiAgent | C1 | 23 | 1.0 | 1.0 | 0 | 0 |
| StaticAppendWikiAgent | C2 | 23 | 0.9565 | 0.8321 | 1 | 0 |
