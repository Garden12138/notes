# Qwen-Image-2.1-Turbo 本地生图服务配套材料

本目录为《[Deploying Qwen-Image-2.1-Turbo on a single RTX 2080 Ti](../../Deploying%20Qwen-Image-2.1-Turbo%20on%20a%20single%20RTX%202080%20Ti.md)》的配套材料，部署步骤以文章为准。

## 目录

- `source/scripts/run-qwen-image21-server.sh`：sd-server 启动脚本（监听 `127.0.0.1:1234`）
- `source/scripts/qwen_image_gateway.py`：Web 工作台 FastAPI（监听 `0.0.0.0:8000`，不鉴权）
- `source/scripts/openai_compat_gateway.py`：OpenAI Images API 适配层（监听 `0.0.0.0:8001`，Bearer Token 鉴权）
- `source/web/index.html`：工作台网页
- `source/run-openai-compat.sh`：适配层启动脚本，读取 `/mnt/data/ai-inference/.env.openai-image`
- `source/requirements.txt`：Python 依赖
- `source/install.sh`：安装脚本，把上述 5 个文件复制到 `/mnt/data/ai-inference` 并生成 API Key
- `source/examples/openai_sdk_example.py`：OpenAI SDK 调用示例
- `source/tests/test_adapter.py`：适配层离线测试
- `docs/AGENT_INTEGRATION.md`：Agent 对接说明
- `images/`：文章截图

## 说明

- 不包含模型权重、stable-diffusion.cpp 源码和编译产物，需按文章自行下载和编译。
- 脚本中写死了部署目录 `/mnt/data/ai-inference`，更换目录需同步修改。
- `scripts/`、`web/index.html`、`run-openai-compat.sh` 为服务器实际运行版本；`install.sh` 为整理时新增，仅做过模拟安装测试。
- 所有 IP、用户名、API Key 均使用占位符，不要把 `.env.openai-image` 提交到仓库。

## 源码 SHA-256

| 文件 | SHA-256 |
|---|---|
| `source/scripts/run-qwen-image21-server.sh` | `939fb40b24b14720aa8aa8bd403d900cf3a4f31fe7f448d6adcd79130a00988b` |
| `source/scripts/qwen_image_gateway.py` | `b3cac482b068b2dc94705031822e019a58954e94f860ea031b725c3327bd9752` |
| `source/scripts/openai_compat_gateway.py` | `95e55abd8fbcd749027205f734750549bc6844d9059446938752f267b2d25dce` |
| `source/web/index.html` | `09f7278e7daa5b2c04657b4f3b54e12a8332e0eaac62510cdecc93f799c7f181` |
| `source/run-openai-compat.sh` | `431f2397a8b409b3009244c92a6ae918a7edb44334c27e4d21d49882478040e4` |
