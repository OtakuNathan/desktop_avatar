# 妹妹的桌面小家（desktop_avatar）

## Portal 运行方式

`install.py` 同步两个独立组件。`desktop_avatar` 通道负责用户输入、审批、回复和浏览器连接。
`desktop_avatar_emotion` 通过 `avatar.display.v1` 提交展示请求，接收实际回执。
在宿主 `config/native_tool_providers.json` 的 `providers` 中合并
`"desktop_avatar_emotion": {"on_request": {"avatar.display.v1": "channel.desktop_avatar"}}`，
并在 `links` 中加入
`{"consumer":"emotion","provider":"desktop_avatar_emotion","service":"emotion.renderers.v1"}`。
保留已有授权，启用 `emotion` 和桌宠端点。新授权随宿主配置加载。已有授权的实现更新用
`manage_plugin` 的 `reload` 分别重载两个组件，核对退役与挂载回执。

## 执行审批

桌宠与 TTY、Telegram 共用 Pal 的执行审批逻辑：在哪个 channel endpoint 发起，就在哪个 endpoint 审批，不跨端代批。聊天框里的审批卡展示请求内容，提供单次批准和拒绝；过期后不能再提交。批准表示授权已通过，执行结果另行返回。

桌宠沿用可信网络中的 endpoint 身份，同一 endpoint 的浏览器共享该身份，没有额外的逐用户配对。Tailscale/网络 ACL 应由部署限制访问；应用不会因为连接来自某个 IP 就验证它的 Tailscale 身份。浏览器必须从提供 WebSocket 的同一主机和端口打开桌宠页面，跨站或 `file://` 页面的 WebSocket 会被拒绝。无 Origin 的原生客户端仍依赖部署的网络访问边界。

桌面上住着一个会动、会睡、会聊天的 Pal 机器人，默认使用原稿风格的位图 + SVG 分层动画，也保留 WebGL 全身模型和旧 SVG 形象。双击角色弹出聊天框，消息通过 WebSocket 进 Pal，回复流式显示，状态会驱动表情和动作。

```
妈妈的电脑                              Pal 主机
┌──────────────────────────┐   WS   ┌──────────────────────────────┐
│ 客户端（ChromeOS 浏览器）    │ :8765  │ desktop_avatar channel provider │
│ ├─ WebGL / SVG Pal │◄─────►│ ├─ runtime.py  端点+sidecar管理 │
│ ├─ 双击弹聊天框（微信式）    │        │ ├─ sidecar.py  WS服务端+状态机  │
│ ├─ 页面+模型均由 Pal 提供    │        │ │   ↕ provider-private socket   │
│ └─ WS 收发消息/状态         │        │ └─ Pal channel → 妹妹(petra)   │
└──────────────────────────┘        └──────────────────────────────┘
```

背景为深色电脑房间，屏幕与桌面反光通过轻量 CSS 透明度动画缓慢变化。
页面隐藏时暂停，系统开启“减少动态效果”时保持静态；不需要视频或额外 WebGL 场景。

## 工具工作区

由桌宠发起的 Pal 本体 turn 会在 checklist 下显示工具调用工作区：工具名、
默认折叠的参数、成功／失败／取消状态，以及 `edit_file` / `write_file` 的结构化 diff。
原生 shell 尚在运行时显示 Background 和 session ID；不会把返回 session 当成进程完成。
`call_tool` 显示实际目标工具一次。shell 文件变更不做快照推断。

工作区只保存在 sidecar 内存，网页重连可恢复当前 turn，turn 结束即清空；不写入聊天历史。
最多保留最近 100 次调用，参数预览 8 KiB。原生回显的 diff 上限为 16 KiB，旧版为 64 KiB，超出会标记省略。
明确的密码、token、cookie、验证码等参数字段在显示副本中脱敏；普通文本和 diff 不做秘密扫描。
向上滚动查看时不会被新调用强制拉回底部。该功能适用于 Pal 3D 和 SVG 皮肤。

原生版本由 `server/native_physical.py` 声明 `supports_tool_activity`，用同一个
`render_tool_echo` 接收开始和完成帧。桌宠将两帧合并到同一行，沿用 sidecar
的临时工作区。后台命令只更新工作区，不另发聊天消息。只在可信的桌宠端点启用。
首次使用需配套安装支持该接口的 Pal。后续只修改展示时，更新 channel 并用
`manage_plugin` 的 `reload` 操作重载。前端改动还需要刷新网页。

## 目录结构

```
desktop_avatar/
├── package.py                 # 可复现打包 + 内容校验 + SHA-256
├── install.py                 # 可分别安装 channel / emotion / 两者
├── server/                    # 服务端：Pal channel provider
│   ├── provider.toml          # provider 清单
│   ├── runtime.py             # provider 声明 + endpoint + sidecar 管理
│   └── sidecar.py             # WS 服务端 + 消息桥 + 自治状态机
├── plugin/                    # 情绪渲染端（由 Pal emotion 协调广播）
│   ├── plugin.toml
│   ├── runtime.py
│   └── desktop_avatar_emotion_introspection.py
└── client/                    # 客户端（妈妈电脑）
    ├── index.html             # 桌面小家页面
    ├── css/style.css
    ├── js/config.js           # ★ WS 地址配置
    ├── js/main.js             # WS + 聊天 + 状态渲染
    ├── js/pal-webgl-avatar.js # Pal GLB 全身模型、骨骼动作与状态映射
    └── assets/model/
        └── pal/               # Pal GLB 模型与美术参考
```

浏览器默认加载原稿风格的 Pal（`/?skin=pal`）：位图保留白壳质感，SVG 驱动表情、粒子和肩肘腕动作。
默认显示上半身，原始素材仍保留全身；四张运行时纹理约 3.77 MB，无需加载 GLB / Three.js。
小样与正式桌宠共用动画代码，状态仍由 sidecar 驱动，临时表情完成后回报原始状态名称。
系统开启减少动态效果时显示静态表情，完成回报仍正常发出；隐藏页面暂停动画。

`/?skin=petra` 显示 Petra 的猫耳绒帽、短手短腿站姿和暖色房间，使用概念图风格的青白色圆眼、睫毛和粉色腮红，共享 Pal 的表情状态机与 WebSocket 协议；手臂与独立手势素材使用 Petra 自己的关节坐标。聊天面板采用蓝色用户气泡、绿色 Petra 气泡和半透明背景。
角色舞台右上角的按钮可在 Pal 和 Petra 间切换，并保留 URL 中的其他参数。
皮肤选择只影响当前浏览器的外观和文案；连接到哪个助手、聊天历史和状态由打开页面的 channel endpoint 决定。
Petra 的素材说明见 [Petra 位图](client/assets/model/petra-raster/README.md)。

`/?skin=pal3d` 保留原来的离线 Three.js/WebGL 模型，`/?skin=pal2d` 保留旧的轻量 SVG 机器人。
可选 ST7789 镜像仍需使用上述旧 renderer；新分层 renderer 尚不支持该镜像的单 canvas 捕获。
所有形象沿用聊天、工具工作区及消息 beep；首次用户交互前遵守浏览器自动播放限制。

动作映射、thinking/sleeping 定格和表情说明见 [形象文档](client/assets/model/pal/README.md)。

Pal 的 GLB 不进入 provider 仓库或发布包。安装器校验动作后把模型写入 runtime-local、内容寻址的
`<runtime-root>/sidecars/channel.desktop_avatar/data/desktop_avatar/skins/pal/<sha256>.glb`（旧版在 `<runtime-root>/data/desktop_avatar/skins/pal/`），sidecar 通过动态 manifest 暴露带哈希的
URL，浏览器以 `immutable` 缓存一年。模型不变时只下载一次；更新模型会生成新 URL，并清理旧缓存。

## 服务端安装（Pal 主机）

先核验下载包，再解压并运行安装器：

```bash
sha256sum -c pal-desktop-avatar-0.1.13.tar.gz.sha256
tar -xzf pal-desktop-avatar-0.1.13.tar.gz
cd pal-desktop-avatar-0.1.13
python install.py --dry-run --runtime-root ~/.pal --pal-model /path/to/pal.glb
python install.py --runtime-root ~/.pal --pal-model /path/to/pal.glb
```

两个模块也可以独立安装：

```bash
python install.py --runtime-root /path/to/runtime --component all
python install.py --runtime-root /path/to/runtime --component channel --pal-model /path/to/pal.glb
python install.py --runtime-root /path/to/runtime --component emotion
```

更新已有安装时显式加 `--force`。安装器只复制文件，不会操作正在运行的 Pal；随后通过 Pal 的
生命周期能力热加载：新 provider 使用 `rescan_plugins` 发现后，以 `manage_plugin` 的
attach 或 enable 加载；已有 provider 代码更新使用
`manage_plugin(name="desktop_avatar", operation="reload")`。情绪插件更新使用
`manage_plugin(name="desktop_avatar_emotion", operation="reload")`。
attach 保留已加载实例；仅用 `manage_channel_endpoint(operation="restart")` 重启 endpoint 不会重载 provider 代码。
安装采用逐文件原子替换，保留安装目录中不属于发布包的文件；成功后会生成
`.desktop-avatar-install.json`，记录版本、安装文件和 SHA-256，并立即核验安装结果。
已知由旧版本安装、但已经退役的入口文件会在 `--force` 更新时一并清理。

## 构建发布包

在项目根目录运行：

```bash
python package.py
```

脚本读取 `VERSION` 并检查 channel/plugin manifest 版本一致性，然后在 `dist/` 生成：

```text
pal-desktop-avatar-<version>.tar.gz
pal-desktop-avatar-<version>.tar.gz.sha256
```

归档只接受明确的运行源码、客户端资源和许可证目录，会排除 `dist/`、`__pycache__`、字节码、
运行时数据、外置 Pal GLB 以及仅供开发参考的 Pal 美术图。文件顺序、权限、所有者和时间戳会
规范化，因此相同源码可得到相同 SHA-256。

手动安装等价于：

```bash
# 1. 把 provider 装进 Pal 运行时（将 <runtime-root> 替换为实际 runtime root）
mkdir -p <runtime-root>/channel/providers/desktop_avatar
cp server/{provider.toml,runtime.py,sidecar.py} <runtime-root>/channel/providers/desktop_avatar/
cp -a client <runtime-root>/channel/providers/desktop_avatar/client

# 安装配套的情绪渲染插件（依赖新版 Pal 的 emotion 插件）
mkdir -p <runtime-root>/plugins/community/desktop_avatar_emotion
cp plugin/{plugin.toml,runtime.py,desktop_avatar_emotion_introspection.py} \
  <runtime-root>/plugins/community/desktop_avatar_emotion/

# 2. 分别用 manage_plugin 的 reload 更新已有 channel provider 与 emotion plugin
# 3. 注册 endpoint（Pal 内执行）：
#    desktop_avatar / channel_kind=desktop_avatar / binding_key=<任意唯一键>
#    binding_metadata: bind_host=0.0.0.0, bind_port=8765

# 4. attach 后验证：
#    provider 健康检查应显示 healthy=true, listener_bound=true
```

> 端口默认 8765，可通过 binding_metadata 的 `bind_port` 覆盖。

## 客户端运行（ChromeOS）

无需在 ChromeOS 安装或运行任何程序，也不依赖外网 CDN。用 Chrome 打开：

```text
http://<家里Pal的IP>:8765/
```

页面、渲染库、模型和 WebSocket 都通过同一个局域网端口提供。交互方式：

- **双击小埋** → 弹聊天框
- **单击小埋** → 小互动（随机动作）
- 输入文字回车/点发送 → 妹妹回复流式显示
- 双方消息气泡直接渲染 Markdown（流式回复会持续重绘并做 HTML 清理），支持 LaTeX 数学公式
  （`\(...\)`、`$...$`、`$$...$$`、`\[...\]`，KaTeX 本地提供）
- 一个回复的每段可见文本（工具调用之间）单独一个气泡；用户插话时，旧 turn 正在流式的气泡先
  封口，后续文本开新气泡落在插话下方，刷新后历史保持同样顺序
- Pal 在 turn 之外主动推送的消息（如工作过程中的演示/通知）也写入历史，刷新不丢
- 打开聊天框时只渲染最近 10 轮；向上滚到顶部会按时间继续加载更早的 10 轮
- **清屏**只清当前页面，刷新或重连后记录仍会回来；**清空记录**会永久清空桌宠自己的 SQLite 历史
- 状态徽标：思考中/工作中/睡觉中/开心…

页面采用自适应双区布局：聊天面板随窗口占满左侧可用空间，角色在右侧独立舞台中显示，
两者之间和窗口四周仅保留少量间距且不会重叠。温馨室内背景随页面一起本地提供。
> 打包 Tauri（可选）：`cargo tauri dev` 需要 Rust 工具链；透明窗口配置见
> Tauri 文档（`decorations: false` + `transparent: true`）。

## WS 帧协议（JSON 文本帧，type 字段复用通道）

| type | 方向 | 载荷 |
|---|---|---|
| `chat_message` | 双向 | 客户端只提交文字；sidecar 广播带 `sender/event/message_id` 的权威展示事件 |
| `chat_history` | 服务端→客户端 | 最近/更早的 10 轮记录、未完成气泡、时间游标与 `has_more` |
| `load_chat_history` | 客户端→服务端 | `{type, before:{created_at_us,id}}`，滚到顶部自动发送 |
| `clear_chat_history` | 客户端→服务端 | 永久清空本桌宠端点的历史记录 |
| `chat_history_cleared` | 服务端→客户端 | 清空成功；所有已连接客户端同步清屏 |
| `chat_interaction` | 服务端→客户端 | slash command 的面板文字与按钮 |
| `tagged_message` | 服务端→客户端 | 带语义标签的普通消息；`checklist` 在角色上方原位展示 |
| `interaction_result` | 客户端→服务端 | `{type, interaction_id, button_token}` |
| `avatar_state` | 服务端→客户端 | `{type, state}` standby/sleeping/thinking/working/happy/… |
| `ping` / `pong` | 双向 | 保活 |

状态集合兼容 OLED 表情（standby/sleeping/thinking/working/happy/sad/angry/shock/wink/curious），
并额外提供桌宠专属的 `awkward`（尴尬）、`smirk`（坏笑）、`cheeky`（耍贱），
以及 `excited`、`shy`、`proud`、`confused`、`love`、`panic`、`bored`、
`greeting`、`celebrate` 等有辨识度的动作语义，
客户端将这些语义映射为呼吸、思考摇摆、工作点头、开心跳跃、震惊弹起等轻量动作；
保留 `sleepy` → `sleeping` 别名；`crying` 和 `error` 是独立表情，`err` 可映射为 `error`。这些状态不依赖 OLED sidecar。单击桌宠会随机触发
一次好奇、眨眼或开心互动，随后回到服务端给出的状态。

`standby` 时客户端会每隔一段随机时间轮播无聊、偷吃薯片、喝可乐、伸懒腰等本地 idle 动作。
默认分层形象随机轮播赛博零食、赛博可乐、无聊挠头、阴郁小乌云，每次间隔 14–32 秒，避免连续重复同一个动作。可乐使用手、罐和吸管一体绘制的手件，通过腕关节举到嘴边、啜饮并收回；阴郁 `gloomy` 是浏览器本地待机动作，不新增 Pal 工具状态。页面隐藏时停止轮播，回到页面后重新计时；本地待机动作不会向 Pal 回报表情完成。3D 形象调用模型自带 motion（默认静音）；turn 开始、流式回复、工具执行或显式 `show_emotion`
状态到达时会立即停止 idle motion，由新状态抢占。

待机达到空闲阈值后进入 `sleeping`，睡满一小时自动回到 `standby`，继续空闲时可再次入睡。
睡着时收到桌宠聊天消息，先播放一次 `shock`，结束后恢复期间更新的最新基础状态；
连续消息不会打断这次惊醒。客户端没有回报动作结束时，三秒后自动恢复，避免一直卡在惊醒状态。

Pal Dreaming 使用独立的 `runtime_state` 帧广播真实睡眠状态。入睡通知送达后，
所有已连接桌宠进入 `sleeping`；期间消息、单击互动、表情和空闲超时均不能唤醒它。
Pal 恢复服务后才解除睡眠；整理失败但原库恢复时也会解除，发布后无法挂载新版时继续睡眠。
provider/浏览器重连会收到最新快照，状态不写入聊天历史。普通空闲睡眠仍沿用上述惊醒行为。
此接线需要包含广播接口的 Pal Core 完整重启，以及更新后的 desktop_avatar channel 和浏览器资源；
只刷新浏览器或只重载 provider 不会更新 resident Core。

原稿风格的独立 SVG 表情小样位于 [`client/previews/pal-blink/`](client/previews/pal-blink/README.md)，
服务启动后访问 `/previews/pal-blink/index.html`。它不连接 Pal，使用与正式形象相同的美术和动画代码，可独立调试。

## 联调测试（开发机 localhost）

1. Pal 上启动 provider（endpoint attach 后 sidecar 自动起）
2. 浏览器打开 `http://localhost:8765/`
3. 双击小埋 → 发消息 → 观察妹妹回复 + 状态徽标变化

## 设计要点

- **信道**：channel provider（同 websocket_bridge 模式），provider-private socket，
  不碰 TTY `pal.sock`；回复经 channel 路由自动回到本端点
- **全双工信道**：浏览器 ingress 只提交消息，不等待回复；sidecar 用独立 reader pump 按 request_id
  投影交错输出，因此 active turn 中仍可发送普通插话、`/status` 或 `/interrupt`
- **展示投影**：浏览器只是 renderer；sidecar 的 SQLite 保存用户消息、流式未完成气泡和 tagged
  展示快照，浏览器或 provider 重连后可直接重建当前画面
- **状态机**：sidecar 自治（消息流推断：thinking → working → standby；空闲入睡、定时醒来；
  睡眠中收到消息先惊醒，再恢复最新基础状态）
- **通道复用**：WS 帧 type 字段区分消息/状态/保活（老爹钦定）
- **独立历史**：每个 endpoint 在自己的 data root 保存 `chat_history.sqlite3`；普通对话按可见气泡分段落库
  （首段用 turn id，后续段用 `<turn_id>#<n>`，行时间取各自气泡封口时刻），Pal 主动推送的消息以
  `push_*` turn id 单独落库；slash command 面板和按钮回执不写入聊天记录
- **妈妈友好**：零安装（浏览器）、双击即聊、大字体大按钮

## 分发说明

第三方浏览器依赖的许可证已经随包保留，详见 `THIRD_PARTY_NOTICES.md`。

默认分层形象新增：工具失败 `error` 的叉眼张嘴、`crying` 眼泪、`shy` 红晕、`awkward` 偷吃被发现的心虚眼、`bored` 无聊挠头、`celebrate` 烟花、`agree` OK 手势轻挥。开心、难过、心虚、无聊的眼形与嘴型按概念图调整；`smirk` 使用独立坏笑，`proud` 共用坏笑，`cheeky` 使用单眼笑与吐舌，`clap` 仍共用开心；`dance` 已从对外状态与工具选项移除，旧 GLB 内部动作名称保留以兼容模型。

### Core 系统状态通知

新版 Pal 通过 Core bus 发布系统观察，桌宠 provider 将其转为无聊天路由的
`core_event` 帧，并通过 `runtime_state` 保存/补发 sleeping 与当前 failure 状态。
工具失败短暂显示 `panic`；故障处理期间显示 `error` 和来源 `subsystem`，
普通 turn 结束或后续工具活动不会覆盖它。显示恢复后使用最新的普通活动状态。
这些通知不写聊天历史，也不发送 `avatar_action_finished` 给 Pal 的表情队列。
原有 `tool_activity` 继续负责工具详情，不重复触发失败动画。

本次涉及 Pal resident Core/Channel/Failure，需外部完整重启才能加载；桌宠仍需
安装对应 provider/client 文件并刷新浏览器。仅刷新桌宠无法启用 Core 新事件。
其他硬件插件可通过 Pal 的 `scope.subscribe_core_events(...)` 独立订阅，
无需依赖 desktop_avatar 或它的 socket。

### 记忆提案审核

Pal 的 compact 与 Bunshin 提案使用同一张审核卡。逐条接受、跳过或修正后，在整批概览中点击“提交已接受项”。修正界面使用预填文本框，保留换行和缩进；保存后需要重新确认该条。连接发送失败时保留编辑内容，可重试。服务端草稿可通过聊天输入 /memory_review 或 /memory_review <batch_id> 恢复。

浏览器只发送服务端提供的不透明按钮 token 和声明的 input_values，不自行构造记忆写入请求。sidecar 保留字段文本和请求 ID，通过 Socket channel 控制路径转发，字段修改不进入聊天历史。

此功能依赖支持 revision/items/inputs 的 Pal。更新桌宠需安装 channel 文件并重载 provider、刷新页面；配套 Pal resident Memory/Core 更改需要外部完整重启。

情绪插件现在向独立的 Pal `emotion` 协调插件注册渲染端，不再单独发布工具。
`show_emotion(emotion)` 广播到全部已挂载且启用的 desktop endpoint，和 face 共用词表并集；
不支持的情绪跳过，`sleeping` 在本端映射到 `sleepy`。调用不带 duration，动画时长与活动恢复由 runtime 管理。
源码和安装文件需分别更新；未更新 Pal 协调插件时不能单独激活此新版渲染插件。

### Android companion transport

The shared client accepts an optional `window.PAL_NATIVE_TRANSPORT.open()`
transport adapter with the WebSocket callbacks and `send`/`readyState` surface.
The Android service owns the connection; its WebView renders the same resources.
The browser default remains a direct WebSocket.

Native clients may send `client_message_id` on `chat_message`; `chat_accepted`
returns its server request id. Live `turn.start`/`turn.input_admitted` observations
associate requests with actual reply owners. `reply_complete` is emitted only
for a terminal reply (never for tool/compaction segment boundaries), with
`request_id`, `turn_id`, `source_request_ids`, `status`, and final segment `text`.
History pages do not replay this event. Missing association disables automatic
speech; observation loss never causes another Pal turn. Existing clients ignore
the additional frames. Provider changes require normal installation and reload;
the new Core observation requires external host activation separately.


### Native control cards

The provider forwards the resident's command menu and typed cards to the
existing sidecar. Each browser button holds a session-local handle. Menu
navigation consumes the presented revision once. Memory edits retain the
full input text. The sidecar keeps native cards in memory for connected
clients and does not restore them from disk after a provider replacement.
Reopen the command to obtain a fresh card.

Execution approval is tied to the originating session and request. A
replacement connection cannot approve a previous request. Retiring the
provider cancels its pending approvals. Run `tests/test_native_cards.py`
and the browser suites with the matching Pal Python package on the path.
