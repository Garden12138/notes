# Qwen Image Studio Agent 对接指南

**文档版本：** v1.1（源代码一致性核对）  
**适用服务：** Qwen Image Studio v3.2 + OpenAI Images API Compatible Adapter v3.3（文件来自服务器导出包）  
**适用对象：** OpenClaw、自研 Agent、支持 OpenAI Images API 的 Agent 平台、Python/Node.js 应用  
**更新时间：** 2026-11-23（核对服务器当前源码）

---

## 1. 文档目的

本文档说明如何让其他 Agent 或应用，通过 **OpenAI Images API 兼容接口**调用内网部署的 Qwen Image Studio。

对接方不需要了解 `stable-diffusion.cpp`、GGUF、CUDA 或模型加载细节，只需要配置：

- Base URL
- API Key
- Model ID

即可调用图片生成和图片编辑能力。

> **重要：本服务兼容的是 OpenAI Images API 子集，不是一个聊天大模型服务。**  
> 它不实现 `/v1/chat/completions` 和 `/v1/responses`。如果 Agent 的“OpenAI Compatible”配置只用于配置聊天模型，不能把本服务直接填成它的主 LLM；需要 Agent 本身支持 Images API，或通过 Agent Tool / Function 调用图片接口。

## 2. 服务架构

```text
Agent / OpenAI SDK / 自研业务系统
        |
        |  Base URL: http://<服务器IP>:8001/v1
        |  Authorization: Bearer <IMAGE_API_KEY>
        v
OpenAI Images API Compatible Adapter :8001
        |
        |  内部转发，不需要再次提供 API Key
        v
Qwen Image Studio FastAPI :8000
        |
        |  单任务串行队列
        v
stable-diffusion.cpp sd-server :1234
        |
        v
Qwen-Image-2.1-Turbo / RTX 2080 Ti
```

### 2.1 服务地址

| 服务 | 地址 | 用途 |
|---|---|---|
| OpenAI Compatible API | `http://<服务器IP>:8001/v1` | Agent 调用，要求 API Key |
| API 健康检查 | `http://<服务器IP>:8001/health` | 检查适配器和下游 Studio |
| 原 Web GUI | `http://<服务器IP>:8000` | 人工使用网页 |
| 原 Studio API | `http://127.0.0.1:8000` | 适配器内部调用 |
| sd-server | `http://127.0.0.1:1234` | 模型推理，仅本机访问 |

`8001` 是给 Agent 的 OpenAI Images API 入口。Agent 不应直接访问 `8000` 或 `1234`。

### 2.2 模型标识

```text
qwen-image-2.1-turbo
```

请求中建议始终显式传入该 `model` 值。服务端可通过 `IMAGE_MODEL_ID` 环境变量修改模型标识，但 Agent 配置必须与服务端保持一致。

## 3. Agent 连接配置

在 Agent 的图像生成服务或 OpenAI Images Provider 配置中填写：

| 配置项 | 值 |
|---|---|
| Provider / API 类型 | OpenAI Images API / OpenAI-compatible Images |
| Base URL | `http://<服务器IP>:8001/v1` |
| API Key | 服务器端生成的 `IMAGE_API_KEY` |
| Model | `qwen-image-2.1-turbo` |
| Timeout | 建议至少 `660` 秒 |
| Max retries | 建议先设为 `0`，由 Agent 按错误类型自行重试 |

将 `<服务器IP>` 替换为 Ubuntu 服务器的局域网 IP。

### 3.1 获取 API Key

在 Ubuntu 服务器执行：

```bash
sudo cat /mnt/data/ai-inference/.env.openai-image
```

或只查看 Key：

```bash
grep '^IMAGE_API_KEY=' /mnt/data/ai-inference/.env.openai-image
```

将 `IMAGE_API_KEY` 的值安全地配置到 Agent 的服务端环境变量或密钥管理功能中。

**不要：**

- 把真实 Key 写进前端网页、浏览器代码或公开仓库。
- 把真实 Key 提交到 Git。
- 把 Key 发给不需要调用图片服务的 Agent 或用户。
- 将 API Key 放入用户可见的 Prompt。

建议在 Agent 运行环境中使用环境变量：

```bash
export OPENAI_BASE_URL="http://<服务器IP>:8001/v1"
export OPENAI_API_KEY="<IMAGE_API_KEY>"
```

### 3.2 先检查服务

健康检查不要求 API Key：

```bash
curl -i http://<服务器IP>:8001/health
```

模型列表需要 API Key：

```bash
curl -sS http://<服务器IP>:8001/v1/models \
  -H "Authorization: Bearer <IMAGE_API_KEY>" \
  | python -m json.tool
```

模型列表应包含：

```json
{
  "object": "list",
  "data": [
    {
      "id": "qwen-image-2.1-turbo",
      "object": "model",
      "created": 0,
      "owned_by": "local"
    }
  ]
}
```

健康检查会返回 `allowed_sizes`。只有当其中包含 `1024x1024` 时，Agent 才应使用 1024 分辨率；否则使用 `768x768`。

## 4. 支持的 API

| 方法 | 路径 | 用途 | 认证 |
|---|---|---|---|
| GET | `/health` | 端到端健康检查 | 不需要 |
| GET | `/v1/models` | 获取模型列表 | Bearer Key |
| GET | `/v1/models/{model_id}` | 获取模型信息 | Bearer Key |
| POST | `/v1/images/generations` | 文生图 | Bearer Key |
| POST | `/v1/images/edits` | 整图编辑 / 遮罩编辑 | Bearer Key |
| POST | `/v1/chat/completions` | 明确返回 501，不支持 | Bearer Key |
| POST | `/v1/responses` | 明确返回 501，不支持 | Bearer Key |

### 4.1 文生图：`POST /v1/images/generations`

请求格式：`application/json`

```json
{
  "model": "qwen-image-2.1-turbo",
  "prompt": "一只橘猫坐在阳光下的窗台上，真实摄影风格",
  "size": "768x768",
  "n": 1,
  "output_format": "png"
}
```

支持字段：

| 字段 | 支持值 / 说明 |
|---|---|
| `model` | `qwen-image-2.1-turbo` |
| `prompt` | 必填，1–4000 字符 |
| `size` | `768x768` 或 `1024x1024`；`auto` 映射到 768 |
| `n` | 仅支持 `1` |
| `output_format` | 仅支持 `png` |
| `response_format` | 仅支持 `b64_json` |
| `quality` | 可省略或使用 `auto`；不会改变 Turbo 画质参数 |
| `background` | 可省略或使用 `auto`；不提供透明背景控制 |
| `user` | 接受但不用于用户追踪 |
| `safety_identifier` | 接受但不用于用户追踪 |

不支持的字段值会返回错误，不会静默忽略。`style`、`stream=true`、透明背景控制和其他未声明字段不支持。

#### cURL 示例

```bash
curl -sS --max-time 660 \
  http://<服务器IP>:8001/v1/images/generations \
  -H "Authorization: Bearer <IMAGE_API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "qwen-image-2.1-turbo",
    "prompt": "一只橘猫坐在阳光下的窗台上，真实摄影风格",
    "size": "768x768",
    "n": 1,
    "output_format": "png"
  }' \
  -o response.json
```

将返回 JSON 中的 `data[0].b64_json` 解码为 PNG：

```bash
python - <<'PY'
import base64
import json

with open("response.json", "r", encoding="utf-8") as f:
    result = json.load(f)

image_bytes = base64.b64decode(result["data"][0]["b64_json"])
with open("generated.png", "wb") as f:
    f.write(image_bytes)

print("saved: generated.png")
PY
```

### 4.2 整图编辑：`POST /v1/images/edits`

请求格式：`multipart/form-data`

必需字段：

- `model`
- `prompt`
- `image`：一张原图文件

可选字段：

- `size`
- `n`
- `output_format`
- `response_format`
- `mask`

只支持一张输入图，不支持多参考图。

#### Python SDK 示例

```python
import base64
from pathlib import Path
from openai import OpenAI

client = OpenAI(
    base_url="http://<服务器IP>:8001/v1",
    api_key="<IMAGE_API_KEY>",
    timeout=660.0,
    max_retries=0,
)

with open("reference.png", "rb") as image_file:
    result = client.images.edit(
        model="qwen-image-2.1-turbo",
        image=image_file,
        prompt="将照片中的白色上衣换成黑色短袖 T 恤，保持人物面容和背景不变",
        size="768x768",
    )

Path("edited.png").write_bytes(
    base64.b64decode(result.data[0].b64_json)
)
```

#### cURL 示例

```bash
curl -sS --max-time 660 \
  http://<服务器IP>:8001/v1/images/edits \
  -H "Authorization: Bearer <IMAGE_API_KEY>" \
  -F 'model=qwen-image-2.1-turbo' \
  -F 'prompt=将照片中的白色上衣换成黑色短袖 T 恤，保持人物面容和背景不变' \
  -F 'size=768x768' \
  -F 'image=@reference.png' \
  -o edit-response.json
```

### 4.3 局部遮罩编辑：`POST /v1/images/edits` + `mask`

局部编辑仍使用 OpenAI Images API 的 `/v1/images/edits`，在整图编辑参数上增加 `mask` 文件即可。

**遮罩语义：**

| 遮罩格式 | 需要修改的区域 | 保留的区域 |
|---|---|---|
| RGBA PNG | Alpha 为透明（0） | Alpha 为不透明（255） |
| 灰度 / RGB 图片 | 白色 | 黑色 |

适配器会把 OpenAI RGBA 约定（透明处编辑）转换成 Studio 内部约定（白色处编辑），Agent 不需要自己反转 Alpha。

遮罩要求：

- 必须是 PNG、JPEG 或 WebP。
- 必须与原图宽高完全一致。
- RGBA 遮罩优先使用透明/不透明两种清晰区域。
- 不要让 Agent 在上传前单独缩放原图或遮罩。
- 遮罩尺寸不匹配会返回 `400`，不会自动拉伸，以避免位置偏移。

#### Python SDK 示例

```python
import base64
from pathlib import Path
from openai import OpenAI

client = OpenAI(
    base_url="http://<服务器IP>:8001/v1",
    api_key="<IMAGE_API_KEY>",
    timeout=660.0,
    max_retries=0,
)

with open("reference.png", "rb") as image_file, \
     open("mask.png", "rb") as mask_file:
    result = client.images.edit(
        model="qwen-image-2.1-turbo",
        image=image_file,
        mask=mask_file,
        prompt="只修改遮罩区域：将长发改成自然的齐肩短发，保留人物脸部和背景",
        size="768x768",
    )

Path("masked-edited.png").write_bytes(
    base64.b64decode(result.data[0].b64_json)
)
```

> 生成遮罩时要遵循上表。若使用 RGBA PNG，完全透明的像素才是修改区域；不透明像素是保留区域。不要把 Studio 网页上“白色=修改”的遮罩文件未经转换就当作 RGBA OpenAI 遮罩使用。

## 5. OpenAI Python SDK 快速接入

在 Agent 所在机器安装 SDK：

```bash
python -m pip install openai
```

设置环境变量：

```bash
export OPENAI_BASE_URL="http://<服务器IP>:8001/v1"
export OPENAI_API_KEY="<IMAGE_API_KEY>"
```

最小文生图程序：

```python
import base64
import os
from pathlib import Path
from openai import OpenAI

client = OpenAI(
    base_url=os.environ["OPENAI_BASE_URL"],
    api_key=os.environ["OPENAI_API_KEY"],
    timeout=660.0,
    max_retries=0,
)

result = client.images.generate(
    model="qwen-image-2.1-turbo",
    prompt="一只橘猫坐在窗台上，真实摄影风格",
    size="768x768",
    n=1,
)

output = Path("agent-generated.png")
output.write_bytes(base64.b64decode(result.data[0].b64_json))
print(f"图片已保存：{output.resolve()}")
```

## 6. 给 Agent 的工具封装建议

对于没有原生 Images API Provider、但支持自定义 Tool / Function 的 Agent，建议封装两个工具，而不是把图片服务配置成 Agent 的聊天模型。

### Tool A：`generate_image`

用途：根据提示词生成图片。

建议输入：

```json
{
  "prompt": "一只橘猫坐在窗台上，真实摄影风格",
  "size": "768x768"
}
```

建议输出：

```json
{
  "success": true,
  "file_path": "/agent-workspace/generated.png",
  "model": "qwen-image-2.1-turbo",
  "size": "768x768"
}
```

### Tool B：`edit_image`

用途：根据原图和修改指令编辑图片；可选传入遮罩。

建议输入：

```json
{
  "prompt": "把白色上衣换成黑色短袖，保持人物面容和背景不变",
  "image_path": "/agent-workspace/reference.png",
  "mask_path": null,
  "size": "768x768"
}
```

建议输出：

```json
{
  "success": true,
  "file_path": "/agent-workspace/edited.png",
  "model": "qwen-image-2.1-turbo",
  "size": "768x768"
}
```

工具实现内部使用 `client.images.generate()` 或 `client.images.edit()`。生成结果是 Base64 图片，不是 URL；Tool 应负责解码、保存文件，并将文件路径或图片附件返回给 Agent 的运行环境。

**注意：** 上述 JSON 是推荐给 Agent 使用的 Tool 输入/输出协议，不是本服务额外提供的 HTTP 路由。

## 7. 分辨率与资源限制

| 项目 | 限制 |
|---|---|
| 默认尺寸 | `768x768` |
| 可选尺寸 | `768x768`、`1024x1024` |
| 1024 启用条件 | Studio `/health` 的 `allowed_sizes` 必须包含 `1024x1024` |
| 单次生成数量 | `n=1` |
| 输出格式 | PNG |
| 返回形式 | Base64 JSON |
| 输入图片格式 | PNG、JPEG、WebP |
| 单张上传大小 | 最大 20 MiB |
| 输入图片像素 | 最大 40 MP |
| 编辑输入图片数量 | 仅 1 张 |
| 推理并发 | 由原 Studio 串行队列控制 |

1024×1024 是实验性尺寸。目标服务器此前曾在该尺寸下出现整机卡死；即使停止 Embedding 服务，也不能据此保证稳定。Agent 初次接入必须从 768×768 开始。只有服务器健康检查明确开放 1024 后，再进行单张 1024 测试。

## 8. 超时、队列和重试策略

适配器到 Studio 的转发超时约为 650 秒。Agent 侧建议：

- HTTP Timeout：`660` 秒或更长。
- SDK 自动重试：初次设为 `0`，避免长任务在超时后被 SDK 自动重复提交。
- 同一时刻尽量只提交一个图片任务。
- 收到 `429` 时等待后重试，不要立即连续提交。
- 收到 `400`、`401`、`404`、`413`、`415` 时，先修正请求，不要重试。
- 收到 `502`、`503`、`504` 时，先检查 `/health` 和服务器日志，再决定是否重试。

原 Studio 的队列限制为一个执行任务、最多两个等待任务。适配器不会绕过该队列，也不提供异步任务 ID、任务状态轮询或 Webhook。

建议的 Agent 重试策略（参考）：

```text
429: 等待 5–15 秒，最多重试 2 次
502/503: 检查健康状态，短暂等待后最多重试 1 次
504: 不立即自动重放；先确认原请求是否仍在执行
其他 4xx: 不重试，修正参数或凭证
```

## 9. 错误码

响应采用 OpenAI 风格错误结构：

```json
{
  "error": {
    "message": "Invalid or missing API key.",
    "type": "authentication_error",
    "param": null,
    "code": "invalid_api_key"
  }
}
```

| HTTP 状态码 | 常见原因 | 处理方式 |
|---|---|---|
| `400` | 参数不支持、尺寸不支持、遮罩尺寸不匹配、`n` 不为 1 | 修正请求 |
| `401` | API Key 缺失或错误 | 检查 `Authorization: Bearer ...` |
| `404` | 模型 ID 不匹配 | 使用 `qwen-image-2.1-turbo` |
| `413` | 图片超过 20 MiB 或超过像素限制 | 压缩或缩小输入图 |
| `415` | 输入不是 PNG/JPEG/WebP | 转换图片格式 |
| `429` | Studio 等待队列已满 | 等待后重试 |
| `501` | 调用了 Chat Completions 或 Responses API | 改用 Images API |
| `502` | 无法连接原 Studio，或下游响应异常 | 检查 8000 服务 |
| `503` | API Key 未配置，或 Studio 未就绪 | 检查服务配置和健康状态 |
| `504` | 下游推理超时 | 检查推理进程，不要立即重复提交 |

## 10. 安全与网络要求

1. Agent 机器必须能访问 Ubuntu 服务器的 TCP `8001` 端口。
2. 仅向可信 Agent 主机开放 `8001`，建议通过防火墙限制来源 IP。
3. `8001` 使用 Bearer API Key；不要在浏览器前端或公开仓库中保存 Key。
4. `8000` 原 Web GUI / Studio API 不受这次 API Key 保护，不要把它直接暴露到公网。
5. `1234` 是模型后端端口，只应由服务器本机访问，不要开放给 Agent。
6. 当前示例使用 HTTP，只适合可信局域网；跨网段或不可信网络应使用 HTTPS 或私有 VPN。
7. 不要把 API Key 写入 Agent 的系统 Prompt；应放在服务端 Secret / 环境变量中。

## 11. Agent 对接验收清单

- [ ] Agent 所在机器能访问 `http://<服务器IP>:8001/health`。
- [ ] 使用 Bearer Key 能获取 `/v1/models`。
- [ ] 模型 ID 为 `qwen-image-2.1-turbo`。
- [ ] 通过 `images.generate()` 成功生成 768×768 PNG。
- [ ] 通过 `images.edit()` 成功编辑一张输入图片。
- [ ] 通过 `images.edit(mask=...)` 成功执行局部编辑（如业务需要）。
- [ ] Agent 能把 `b64_json` 解码成图片文件或附件并展示给用户。
- [ ] Agent 超时设置不低于 660 秒。
- [ ] Agent 对 429 有等待和有限重试策略。
- [ ] 1024×1024 仅在健康检查确认启用后进行单张测试。
- [ ] API Key 未写入前端、Prompt 或 Git 仓库。

## 12. 最重要的兼容性结论

本服务可以作为 **OpenAI Images API 图片生成/编辑 Provider** 使用，但不能作为普通 OpenAI Chat Model 使用。

- Agent 支持 `images.generate` / `images.edit`：可按本文直接接入。
- Agent 只支持配置 OpenAI Chat Completions：不能直接接入。
- Agent 支持自定义 Tool / Function：用 OpenAI SDK 或 HTTP 封装 `generate_image`、`edit_image` 两个工具。
- Agent 需要图片 URL：当前服务返回 Base64，Agent 应解码并保存到自己的文件存储，再把可访问 URL 或附件交还给调用方。

**推荐默认配置：** `Base URL=http://<服务器IP>:8001/v1`、`Model=qwen-image-2.1-turbo`、`Size=768x768`、`Timeout=660s`、`n=1`。
