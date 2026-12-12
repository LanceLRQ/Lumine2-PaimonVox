# Lumine2-PaimonVox · 派蒙之声

Lumine plays. Paimon talks.

PaimonVox 为 Lumine 2 提供本地对话选择辅助与输入追踪。预览版需要 Python 3.10 或以上版本。

## 打开控制台

在本仓库根目录运行以下两条命令。Windows 优先使用 Edge 应用窗口，其他平台用默认浏览器。控制台只监听本机回环地址。未安装游戏客户端时，仍可使用示例回放、导入 JSONL 和本地截图校准。

```sh
python -m pip install .
paimonvox ui
```

1. 首次使用可以在「事件回放」对比正常和异常交接。导入的记录限制为 4 MiB，只在本机检查。
2. 「连接设置」中填写执行服务与进程名。只有成功应用后才在当前窗口生效。切换到「旁路观察」会运行原版模型，仍会控制键鼠。
3. 「画面校准」中打开两张原始尺寸的本地 PNG，按顺序标记两行选项、图标、文字和操控图标。坐标也可用键盘填写。导出的 JSON 放在截图旁边，在「选项辅助」填写完整路径。
4. 启动后在倒计时结束前切回游戏。按 Ctrl+F12 或点「停止会话」退出。关闭页面会请求停止，桌面服务在失去页面心跳约 15 秒后也会请求停止。终端按 Ctrl+C 关闭本地服务。实时事件保存在临时目录，按需长期留存时使用下面的命令行模式。

### 连接 Lumine 2 客户端

旁路观察可通过命令行接入[上游客户端](https://github.com/LumineResearch/Lumine2/tree/5c02a7786ae020e8b7accbd8303d0adf32a446bd/client)。图形界面启动游戏和选项辅助使用[桌面客户端](https://github.com/LanceLRQ/Lumine2/tree/38b111b970ca1774d3e693b9ec570bb871ca0322/client)。以下命令适用于 Windows PowerShell，在 PaimonVox 根目录使用同一 Python 环境执行。已有对应版本源码时可直接指定其 client 路径。

```powershell
git clone --branch feat/rtx3090-bf16-streaming-desktop https://github.com/LanceLRQ/Lumine2.git ../Lumine2-desktop
git -C ../Lumine2-desktop checkout --detach 38b111b970ca1774d3e693b9ec570bb871ca0322
python -m pip install -e ../Lumine2-desktop/client
python -m pip install ".[vision]"
python -m paimonvox ui
```

建议可编辑安装客户端，以便读取源码中的 config.json。如果使用客户端 wheel，请把对应的 config.json 放在启动目录。执行器服务需单独部署，默认连接本机 8000 端口。控制台不保存密钥。使用密钥时，在启动前将 PAIMONVOX_API_KEY 与 PAIMONVOX_PLANNER_ENDPOINT 一起设置，执行端对应 MODEL_API_KEY 和 MODEL_API_URL。地址需与界面输入完全一致。

### 预览版范围

桌面辅助面向 Windows、固定游戏窗口和已校准的最后一组选项。请先在可重复的任务中验证。自动确认或人工接管后，同段剧情在操控图标恢复前保持手动，不能连续代选多页。遮挡、特效、额外选项和缩放可能导致识别失败。离开选项后旧建议不再生效，已在服务端执行的模型请求仍可能占用推理时间。尚未验证 Windows 真实游戏中的成功率和恢复延迟。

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

`--` 后面的参数直接交给客户端。使用新的文件名保存每次记录。每行关联观察序号、批次和已完成的动作切片。缺少可靠关联时 `slices` 为 `null`。切片完成时间不代表按钮按下时刻。桌面客户端默认关闭原生日志。上游版可能创建空记录与服务配置文件。显式指定 `--execution-data-path` 会保存可能含截图与模型回复的原生日志。请勿公开这些记录。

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

## 故障与退出

| 现象 | 处理 |
|---|---|
| 控制台提示未安装，或启动后立即退出 | 确认客户端和 PaimonVox 位于同一个 Python 环境，检查游戏进程、服务地址和 `config.json`。用上面的命令行模式查看具体报错。 |
| 选项出现后一直等待 | 默认由玩家选择。开启模型建议后，先检查模型是否支持图片，再检查截图尺寸和选项范围。按 Ctrl+F9 暂停后手动选择。 |
| 转场后鼠标仍受限 | 按 Ctrl+F12 停止，检查操控图标是否一直清晰可见。更改分辨率、缩放或窗口位置后重新校准。 |
| 出现误点、重复按键或接管异常 | 立即停止会话，确认按键已释放。保留本地记录，关闭辅助。需要恢复原有操作时，退出控制台后直接启动原版 Lumine 2 客户端。 |

PaimonVox 不修改客户端源文件。可用 `python -m pip uninstall paimonvox` 单独卸载，截图、校准配置和命令行记录仍由你管理。

## 本地测试

在独立的 Python 环境中，从项目根目录执行。测试使用合成画面、模拟输入和本机回环服务，无需游戏账号、GPU 或模型密钥。

```sh
python -m pip install ".[vision]" pytest
python -m pytest -q
paimonvox replay examples/handoff.jsonl
```
