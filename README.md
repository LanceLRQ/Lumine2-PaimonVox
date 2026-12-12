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

## 旁路观察

在已安装 Lumine 2 客户端的环境中运行。该模式会启动原版客户端并执行其模型动作，PaimonVox 只记录元数据。请先准备可随时退出的测试窗口，按 Ctrl+F12 停止。

```sh
paimonvox observe --trace session.jsonl -- --game genshin_impact_cn --model-api-url http://127.0.0.1:8000
```

`--` 后面的参数直接交给客户端。使用新的文件名保存每次记录。每行关联观察序号、批次和已完成的动作切片。缺少可靠关联时 `slices` 为 `null`。切片完成时间不代表按钮按下时刻。仅在明确指定 `--execution-data-path` 时另存客户端原生记录，可能包含截图与模型回复。请勿公开这些记录。

## 本地选项保护

使用带有可取消输入与鼠标接管的 Windows 桌面客户端，参考[画面校准](docs/calibration.md)准备本地配置。启动前请确认进程、窗口位置和截图尺寸。倒计时内将游戏切到前台，保持整个客户区在选定显示器中。

```sh
paimonvox assist --profile local/layout.json --trace dialogue.jsonl -- --game genshin_impact_cn --process-name YuanShen.exe --model-api-url http://127.0.0.1:8000
```

默认手动选择。识别到校准的选项后，模型不能自行确认或移动指针，操控图标恢复后解除限制。按 Ctrl+F9 暂停或继续，移动实体鼠标可暂时接管。更换布局或无法可靠识别时请停止。该模式使用固定分辨率或 auto，关闭跨批动作延续，支持在客户端参数中加 `--stream-actions`。

## 可选的视觉规划模型

在 `assist` 的 `--` 前同时提供 `--endpoint`、`--model` 和 `--goal` 即可启用。端点使用兼容 Chat Completions 的完整地址。可选密钥从 `PAIMONVOX_API_KEY` 读取，默认期限为 10 秒。向远端发送图片前请核对目标地址与裁剪区域，公网使用 HTTPS。

```sh
paimonvox assist --profile local/layout.json --trace planned.jsonl --endpoint http://127.0.0.1:8080/v1/chat/completions --model your-vision-model --goal "选择前往港口的对话" -- --game genshin_impact_cn --process-name YuanShen.exe
```

规划器只接收任务、从上到下的候选编号和拼接的选项行。回复内容应为 `{"target":"2"}` 这样的 JSON 或弃答 `{"target":null}`。超时、弃答、证据不明或光标无法对准时请玩家接管。辅助模式下，模型本身不会直接控制点击位置。操作回执与画面核验分别记录，未配置结果模板时效果标记为未知。
