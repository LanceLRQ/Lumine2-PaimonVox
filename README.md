# Lumine2-PaimonVox · 派蒙之声

Lumine plays. Paimon talks.

PaimonVox 为 Lumine 2 提供本地对话选择辅助与输入追踪。预览版需要 Python 3.10 或以上版本。

## 离线检查

在仓库根目录运行以下命令。回放只读取本地事件，不连接模型、不控制键鼠。

```sh
python -m pip install .
paimonvox replay examples/handoff.jsonl
paimonvox replay examples/stale.jsonl
```

第一份合成记录中，玩家先完成选择，操控恢复 250 ms 后出现移动。8 秒时返回的旧建议没有影响操作。第二份故意多出一次旧点击，命令会报告来源和批次。退出码 0 表示未发现违规，1 表示发现违规，2 表示记录格式或用法有误。

记录采用 UTF-8 JSONL，每行一个事件。用同一单调时钟记录非递减的 `at_ms`，每次选择用唯一整数 `choice` 编号。`answer` 表示已采纳的目标，`confirm` 表示输入方发出的确认。回放能检查记录中可见的错误，不能证明游戏接受了操作。
