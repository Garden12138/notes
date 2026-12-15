## MiniMax 多模态创作平台部署（H3 Video、H3 Image、Music3、Studio）

### 概览

* 两台服务器（104、35）、四张 RTX 2080 Ti，三套 ComfyUI 分别跑视频、图片、音乐模型，再由 Inference API 和 Creative Studio 组成一个可登录的网页平台。完整教程见博客版本。

* `<IP_104>`、`<IP_35>` 为两台服务器的局域网地址，`<CLIENT_IP>` 为允许访问 API 的客户端地址。

  ```text
  浏览器 → Studio :8088 → Inference API :8090 → 104 ComfyUI :8189  H3 Video（GPU0）
                                              → 104 ComfyUI :8190  H3 Image（GPU2）
                                              → 35  ComfyUI :8191  Music3
  ```

  | 端口 | 服务 | 机器 | 目录 |
  | --- | --- | --- | --- |
  | 8088 | Creative Studio | 104 | `~/ai-services/multimodal-creative-studio` |
  | 8090 | Inference API | 104 | `~/ai-services/multimodal-inference-api` |
  | 8189 | H3 Video | 104 | `~/ai-services/minimax-h3/ComfyUI` |
  | 8190 | H3 Image | 104 | `~/ai-services/minimax-h3-image/ComfyUI` |
  | 8191 | Music3 | 35 | `~/ai-services/minimax-music3/ComfyUI` |
  | 8089 | 旧 Native API | 104 | 已下线，保持关闭 |

* 104 上的 `h3-video-studio/`、`h3-minimax-native-v2/` 是历史目录，`minimax-music3/` 是迁移到 35 之前的残留，`backups/` 是备份。

### 环境

* 机器：

  | 项目 | 104 | 35 |
  | --- | --- | --- |
  | 地址 | `<IP_104>` | `<IP_35>` |
  | 系统 | Ubuntu 22.04.5，内核 6.8.0-87 | Ubuntu 24.04.2，内核 6.11.0-19 |
  | CPU / 内存 | 2 × E5-2680 v4 / 62 GiB | i7-10700 / 31 GiB |
  | GPU | 3 × RTX 2080 Ti 22GB | 1 × RTX 2080 Ti 22GB |
  | 驱动 | 575.64.03（CUDA 12.9） | 550.120（CUDA 12.4） |
  | Conda | 25.11.1，`~/miniconda3` | 25.1.1，`/mnt/data/miniconda3` |

* 104 GPU 分配：GPU0 → Video（约 19.7 GB），GPU1 → 空闲，GPU2 → Image（约 18.4 GB）。GPU0 与另外两张卡之间是 `SYS`，没有高速互联。

* 软件版本：

  | 项目 | H3 Video | H3 Image | Music3 |
  | --- | --- | --- | --- |
  | Conda 环境 | `minimax-h3` | `minimax-h3-image` | `minimax-music3` |
  | Python | 3.12.15 | 3.11.18 | 3.11.18 |
  | PyTorch | 2.10.0+cu128 | 2.9.1+cu128 | 2.7.1+cu118 |
  | ComfyUI | v0.38.0 | v0.45.0 | v0.33.0 |
  | 启动参数 | `--lowvram --reserve-vram 2 --disable-pinned-memory` | `--lowvram --reserve-vram 2` | `--disable-dynamic-vram --disable-async-offload` |

* 其他 Conda 环境（104）：`multimodal-inference-api`（Python 3.11.18，API）、`h3-video-studio`（Python 3.12.16，Studio）、`model-download`（下载模型）。

* `nvidia-smi` 的 CUDA Version 是驱动支持的上限，PyTorch 的 `cu128`/`cu118` 是编译版本，按上表装 PyTorch 即可，不用升级驱动。

### 准备

* 检查机器：

  ```bash
  nvidia-smi
  free -h
  df -h /        # 35 根分区已用约 93%，下载前确认空间
  conda --version
  ```

* 下载环境：

  ```bash
  conda create -n model-download python=3.11 -y
  conda activate model-download
  pip install -U modelscope huggingface_hub -i https://pypi.tuna.tsinghua.edu.cn/simple
  ```

* 下载后核对字节数：

  ```bash
  find "$DEST" -name '*.safetensors' -printf '%P %s\n'
  ```

### H3 Video（104 / GPU0 / 8189）

* 安装：

  ```bash
  conda create -n minimax-h3 python=3.12 -y
  conda activate minimax-h3
  mkdir -p ~/ai-services/minimax-h3 && cd ~/ai-services/minimax-h3
  git clone https://github.com/comfyanonymous/ComfyUI.git && cd ComfyUI
  git checkout v0.38.0
  pip install torch==2.10.0 torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
  python -c 'import torch; print(torch.__version__, torch.cuda.is_available())'
  pip install -r requirements.txt
  ```

* 自定义节点 `custom_nodes/minimax-h3-fp16-exact-star7` 来源未记录，新机器需要另外补齐，否则工作流中的 MiniMax 节点会报找不到类型。

* 权重（[Comfy-Org/MiniMax-H3](https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3)，约 41 GiB）：

  | 文件 | 字节数 |
  | --- | --- |
  | `diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors` | 20958205608 |
  | `text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 15687142551 |
  | `vae/minimax_h3_video_vae_fp16.safetensors` | 5207808496 |
  | `vae/minimax_h3_audio_vae_fp32.safetensors` | 605254808 |
  | `loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors` | 1956192992 |

  ```bash
  conda activate model-download
  MS_MODEL=Comfy-Org/MiniMax-H3
  DEST=$HOME/ai-services/minimax-h3/ComfyUI/models
  for f in \
    diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors \
    text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors \
    vae/minimax_h3_video_vae_fp16.safetensors \
    vae/minimax_h3_audio_vae_fp32.safetensors \
    loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors
  do
    modelscope download --model "$MS_MODEL" "$f" --local_dir "$DEST"
  done
  ```

* 启动（前台运行；现网使用 [start-h3.sh](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/scripts/start-h3.sh)，额外设置了 HF 离线模式、缓存目录和 `nice`/`ionice`）：

  ```bash
  source "$(conda info --base)/etc/profile.d/conda.sh"
  conda activate minimax-h3
  export CUDA_DEVICE_ORDER=PCI_BUS_ID
  export CUDA_VISIBLE_DEVICES=0
  cd ~/ai-services/minimax-h3/ComfyUI
  python -u main.py --listen 0.0.0.0 --port 8189 \
    --lowvram --reserve-vram 2 --disable-pinned-memory
  ```

* 验证：`curl -sS http://127.0.0.1:8189/system_stats`，版本为 `0.38.0`。

* 工作流（UI 格式）：[T2V](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/workflows/h3-video/MiniMax-H3-RTX2080Ti-GPU0-T2V.json)、[I2V](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/workflows/h3-video/MiniMax-H3-RTX2080Ti-GPU0-I2V.json)、[FLF](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/workflows/h3-video/MiniMax-H3-RTX2080Ti-GPU0-FLF.json)。`t2v_api.json`、`i2v_api.json`、`flf_api.json` 是给 API 用的格式。

* 输出：608×352、约 5.17 秒、H.264 + AAC。

### H3 Image（104 / GPU2 / 8190）

* 安装：

  ```bash
  conda create -n minimax-h3-image python=3.11 -y
  conda activate minimax-h3-image
  mkdir -p ~/ai-services/minimax-h3-image && cd ~/ai-services/minimax-h3-image
  git clone https://github.com/comfyanonymous/ComfyUI.git && cd ComfyUI
  git checkout v0.45.0
  pip install torch==2.9.1 torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
  pip install -r requirements.txt
  ```

* 权重（[Comfy-Org/MiniMax-H3-Image](https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3-Image)，约 34 GiB，`DEST=$HOME/ai-services/minimax-h3-image/ComfyUI/models`，下载方式同上）：

  | 文件 | 字节数 |
  | --- | --- |
  | `diffusion_models/minimax_h3_image_pruned_w4a8.safetensors` | 12549794530 |
  | `text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 15687142551 |
  | `text_encoders/qwen3.5_9b_w4a8_gptq.safetensors` | 7343591088 |
  | `vae/minimax_h3_image_vae_fp16.safetensors` | 1168505312 |

* 启动（`CUDA_VISIBLE_DEVICES` 必须是 2）：

  ```bash
  source "$(conda info --base)/etc/profile.d/conda.sh"
  conda activate minimax-h3-image
  export CUDA_DEVICE_ORDER=PCI_BUS_ID
  export CUDA_VISIBLE_DEVICES=2
  cd ~/ai-services/minimax-h3-image/ComfyUI
  python -u main.py --listen 0.0.0.0 --port 8190 --lowvram --reserve-vram 2
  ```

  后台运行参考 [ref-h3-image-start.sh](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/scripts/ref-h3-image-start.sh) / [ref-h3-image-stop.sh](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/scripts/ref-h3-image-stop.sh)（按现网参数整理，只做过 `bash -n`）。

* 验证：`curl -sS http://127.0.0.1:8190/system_stats`，版本为 `0.45.0`。

* 工作流中的提示词扩写分支（Qwen3.5 9B，`qwen3.5_9b_w4a8_gptq`）前面的 `ComfySwitchNode` 为 `false`，当前未启用，用户提示词直接进入 `MiniMaxH3ImageConditioning`。

* 工作流：1024 用 [1mp_clean_v2](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/workflows/h3-image/minimax_h3_image_t2i_pytorch_attention_1mp_clean_v2.json)，2048 用 [4mp_clean_v2_fixed](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/workflows/h3-image/minimax_h3_image_t2i_pytorch_attention_4mp_clean_v2_fixed.json)，注意力后端保持 pytorch attention。API 格式为 `t2i_1mp_api.json`、`t2i_4mp_api.json`。

* 启动日志中 `comfy_kitchen` 标记 cuda、triton 为 disabled 是正常的 INFO。

### Music3（35 / 单卡 / 8191）

* 安装（Conda 在数据盘）：

  ```bash
  source /mnt/data/miniconda3/etc/profile.d/conda.sh
  conda create -n minimax-music3 python=3.11 -y
  conda activate minimax-music3
  mkdir -p ~/ai-services/minimax-music3 && cd ~/ai-services/minimax-music3
  git clone https://github.com/comfyanonymous/ComfyUI.git && cd ComfyUI
  git checkout v0.33.0
  pip install torch==2.7.1 torchvision==0.22.1 torchaudio==2.7.1 \
    --index-url https://download.pytorch.org/whl/cu118
  pip install -r requirements.txt
  ```

* 权重（[Comfy-Org/MiniMax-Music-3](https://www.modelscope.cn/models/Comfy-Org/MiniMax-Music-3)，只要 INT8 ConvRot 这组，约 11 GiB，`DEST=$HOME/ai-services/minimax-music3/ComfyUI/models`）：

  | 文件 | 字节数 |
  | --- | --- |
  | `diffusion_models/minimax_music3_dit_int8_convrot.safetensors` | 2502161682 |
  | `text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors` | 9196611886 |
  | `vae/minimax_music3_dav.safetensors` | 216696128 |

* 启动（不加 `--lowvram`，日志显示 `NORMAL_VRAM`）：

  ```bash
  source /mnt/data/miniconda3/etc/profile.d/conda.sh
  conda activate minimax-music3
  cd ~/ai-services/minimax-music3/ComfyUI
  python -u main.py --listen 0.0.0.0 --port 8191 \
    --disable-dynamic-vram --disable-async-offload
  ```

  后台运行参考 [ref-music3-start.sh](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/scripts/ref-music3-start.sh) / [ref-music3-stop.sh](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/scripts/ref-music3-stop.sh)（只做过 `bash -n`）。

* 验证：

  ```bash
  curl -sS http://127.0.0.1:8191/system_stats      # 35 上，版本 0.33.0
  curl -sS -o /dev/null -w "%{http_code}\n" --connect-timeout 3 \
    http://<IP_35>:8191/system_stats         # 104 上，应为 200
  ```

* 工作流：[UI 格式](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/workflows/music3/minimax-music-3-text-to-music-04479f67187d.json)、[API 格式](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/workflows/music3/minimax_music3_t2m_api.json)。采样 30 步、CFG 1.7、`euler/simple`，单次生成约 5～11 分钟。API 提交时只改描述、歌词、`max_duration`、种子、文件名前缀。

* 时长：15～60 秒可用（已有约 13.5、15、60 秒的成品）；180～300 秒未验证，一次 `max_duration=180` 只生成了约 28 秒，工作流没有续写节点。`max_duration` 上限 360 秒（`round(max_duration * 25)` 帧，最多 9000 帧）。

### Inference API（104 / 8090）

* 仓库：[multimodal-inference-api](https://github.com/Garden12138/multimodal-inference-api)。现网验收版本 `14f863761a38df3fd8a79902dea2791d0ef37712`，v1.1.0 尚未部署到 104，克隆后用 `git rev-parse HEAD` 核对。数据库为 `data/inference.db`（SQLite）。

* `.env`（104 现网值，权限 600）：

  ```dotenv
  INFERENCE_API_KEY=<INFERENCE_API_KEY>
  INFERENCE_ALLOWED_CIDRS=127.0.0.1/32,::1/128,<CLIENT_IP>/32
  INFERENCE_PUBLIC_BASE_URL=http://<IP_104>:8090
  INFERENCE_HOST=0.0.0.0
  INFERENCE_PORT=8090
  VIDEO_ALLOW_RESOLUTION_FALLBACK=1
  IMAGE_COMFYUI_BASE_URL=http://127.0.0.1:8190
  VIDEO_COMFYUI_BASE_URL=http://127.0.0.1:8189
  MUSIC_COMFYUI_BASE_URL=http://<IP_35>:8191
  IMAGE_WORKERS=1
  VIDEO_WORKERS=1
  MUSIC_WORKERS=1
  IMAGE_POLL_INTERVAL_SECONDS=3
  VIDEO_POLL_INTERVAL_SECONDS=5
  MUSIC_POLL_INTERVAL_SECONDS=5
  IMAGE_TASK_TIMEOUT_SECONDS=1800
  VIDEO_TASK_TIMEOUT_SECONDS=3600
  MUSIC_TASK_TIMEOUT_SECONDS=5400
  ```

  * 与 `.env.example` 的差异：音乐地址改为 35，音乐超时 5400 秒。
  * CIDR 为空会拒绝所有来源。
  * 旧变量 `H3_MINIMAX_API_KEY` 只在 `INFERENCE_API_KEY` 为空时生效。

* 启动（现网 Conda 方式）：

  ```bash
  conda activate multimodal-inference-api
  cd ~/ai-services/multimodal-inference-api
  mkdir -p data/logs
  nohup "$CONDA_PREFIX/bin/python" -m inference.runtime \
    >> data/logs/inference.log 2>&1 &
  echo $! > data/inference.pid
  ```

  新目录也可以用 `bash scripts/install.sh` + `bash scripts/start.sh`（`.venv` 方式，会检查 `.env` 权限、拒绝 8089 和已占用端口，不会停止已有进程）。脚本副本：[inference-start.sh](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/scripts/inference-start.sh)、[inference-status.sh](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/scripts/inference-status.sh)、[inference-stop.sh](https://github.com/Garden12138/myblog/blob/main/source/downloads/minimax-multimodal/scripts/inference-stop.sh)。

* 健康检查：

  | 路径 | 含义 | 不带 Key |
  | --- | --- | --- |
  | `/healthz` | 进程存活 | 200 |
  | `/v1/health` | 图片、视频、音乐三路状态 | 401 |
  | `/v2/health` | 视频到 ComfyUI 的连通性 | 401 |

  不存在的路径（`/readyz`、`/version`）也返回 401。

* 接口（需 `Authorization: Bearer <INFERENCE_API_KEY>`，来源 IP 在 CIDR 内）：

  | 方法 | 路径 | 说明 |
  | --- | --- | --- |
  | POST / GET | `/v1/images/generations`、`/v1/images/generations/{task_id}` | 图片，`size` 为 `1024x1024` 或 `2048x2048` |
  | POST / GET | `/v2/video_generation`、`/v2/query/video_generation/{task_id}` | 视频，`duration` 只能是 5 |
  | POST / GET | `/v1/music/generations`、`/v1/music/generations/{task_id}` | 音乐 |
  | GET | `/v1/files/{asset_id}` | 下载图片或 MP3（Bearer 或签名） |
  | GET | `/v2/files/{task_id}` | 下载视频（必须签名） |

  ```json
  {"model": "MiniMax-H3-Image", "prompt": "A cinematic mountain lake at sunrise", "size": "1024x1024"}
  ```

  ```json
  {"model": "MiniMax-H3", "content": [{"type": "text", "text": "A cinematic scene"}], "resolution": "768P", "duration": 5, "ratio": "16:9"}
  ```

  ```json
  {"model": "MiniMax-Music3", "caption": "warm Rhodes piano and dusty drums", "lyrics": "", "duration_mode": "clip", "target_duration_seconds": 15}
  ```

  * 未知字段返回 422。`prompt` 1～4000 字符。
  * 视频 `768P` 需要 `VIDEO_ALLOW_RESOLUTION_FALLBACK=1`，实际输出 608×352，响应头 `X-H3-Native-Resolution` 注明。
  * 图生/首尾帧的图片用 data URL（png/jpeg/webp），可以只有首帧，不能只有末帧。
  * 音乐 `clip` 取 15/30/60，`full_song` 取 180～300；两个字段要同时传。104 上旧版代码不认这两个字段（返回 422），改传 `"max_duration": 15`。
  * 实际时长在 `actual_duration_seconds`，读不到 MP3 帧信息时为 `null`，任务仍为成功。

* 任务状态：`queued` → `submitting` → `running` → `succeeded` / `failed` / `needs_review`。`needs_review` 不要自动重提；超时错误码 `PROVIDER_TIMEOUT`；有任务在跑时不要重启 API。

### Creative Studio（104 / 8088）

* 仓库：[multimodal-creative-studio](https://github.com/Garden12138/multimodal-creative-studio)，Conda 环境 `h3-video-studio`。

  ```bash
  export STUDIO_PYTHON="$HOME/miniconda3/envs/h3-video-studio/bin/python"
  "$STUDIO_PYTHON" -c 'import fastapi,uvicorn,requests,multipart,PIL,httpx; print("python-ok")'
  ```

* `.env`（权限 600）：

  ```dotenv
  STUDIO_HOST=0.0.0.0
  STUDIO_PORT=8088
  INFERENCE_API_BASE_URL=http://127.0.0.1:8090
  INFERENCE_API_KEY=<与 Inference API 相同的密钥>
  STUDIO_REGISTRATION_ENABLED=true
  STUDIO_SESSION_TTL_SECONDS=604800
  STUDIO_COOKIE_SECURE=false
  ```

  `STUDIO_COOKIE_SECURE=false` 对应局域网 HTTP，改 HTTPS 后设为 `true`。用户库默认 `data/studio-users.sqlite3`。

* 启动：

  ```bash
  cd ~/ai-services/multimodal-creative-studio
  STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh --dry-run
  STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh
  ```

  实际进程：`python -m uvicorn app:app --host 0.0.0.0 --port 8088 --workers 1`。脚本只管 8088，不会启停其他服务。

* 验证：`curl -sS http://127.0.0.1:8088/api/health`，web、inference、image、video、music 都应为 `ok`。Studio 没有 `/healthz`（404），`/docs` 为 Swagger。

* 删除历史只删 Studio 库里的记录，不删 ComfyUI `output/` 和 API `data/outputs/` 里的文件。

  ![Studio 图片工作台](https://raw.githubusercontent.com/Garden12138/picbed-cloud/main/ai/studio-image.png)

### 运维命令

* 端口：

  ```bash
  ss -lntp | grep -E '8088|8089|8090|8189|8190'   # 104，8089 应无输出
  ss -lntp | grep 8191                             # 35
  ```

* 健康检查：

  ```bash
  curl -sS http://127.0.0.1:8090/healthz;      echo
  curl -sS http://127.0.0.1:8088/api/health;   echo
  curl -sS http://127.0.0.1:8189/system_stats; echo
  curl -sS http://127.0.0.1:8190/system_stats; echo
  curl -sS http://<IP_35>:8191/system_stats; echo
  ```

* 停止前确认进程，只发 `SIGTERM`，不用 `kill -9`、`killall python`：

  ```bash
  ps -fp <PID>
  tr '\0' ' ' < /proc/<PID>/cmdline; echo
  readlink -f /proc/<PID>/cwd
  kill -TERM <PID>
  ```

  | 服务 | 识别方式 | 日志 |
  | --- | --- | --- |
  | Video | cwd 为 `minimax-h3/ComfyUI` | 启动终端输出 |
  | Image | cwd 为 `minimax-h3-image/ComfyUI` | `~/ai-services/minimax-h3-image/logs/comfyui-8190.log` |
  | Music3 | cwd 为 `minimax-music3/ComfyUI` | `~/ai-services/minimax-music3/logs/comfyui-8191.log` |
  | API | cmdline 含 `inference.runtime` | `data/logs/inference.log` |
  | Studio | cmdline 含 `uvicorn app:app` 和 `8088` | `logs/studio.log` |

* Music3 的 `comfyui.pid` 已过期，以 `ss` 查到的 PID 为准。

* 改哪个服务的 `.env` 就只重启哪个服务。备份 API 时只停 API，复制 `data/inference.db`、`data/outputs`、`data/inputs`、`data/recovery`。

### 故障定位

| 现象 | 先查 |
| --- | --- |
| 页面打不开 | 8088 监听、`logs/studio.log` |
| 三种生成都失败 | `8090/healthz`、API 日志 |
| 只有音乐失败 | 35 的 8191、104 到 35 的连通性 |
| 只有图片或视频失败 | 8190 / 8189、`nvidia-smi` 对应的卡 |
| `/v1/health` 返回 401 | 正常，需要带 Key 且来源 IP 在 CIDR 内 |

### 踩坑

* 三套 ComfyUI 混装一个环境，后装的 PyTorch 会覆盖先装的。启动前用 `which python` 和 `torch.__version__` 确认环境。
* 早期页面和旧 Native API（8089）会重复创建任务，现在只走 8090，8089 不要启用。
* Music3 历史日志出现过 `AttributeError: RVQDepthDecoder ... no attribute '_v_block'`（堆栈含 `comfy_aimdo`），之后恢复正常但修复过程未记录。再遇到时先核对 ComfyUI 版本、权重文件名和 `comfy_aimdo` 节点版本。
* H3 Video 说明文档提到 `int8_convrot`，现网工作流用的是 fp8 scaled，以工作流选中的文件为准；不要下载 bf16 替代。
* UI 格式 JSON 拖进 ComfyUI，带 `api` 的 JSON 给 API，混用会缺节点。
* 原因不明、日志未保留的报错（不要因此升级驱动）：H3 Image `detect_k_anchor kernel launch failed`；Music3 `CUDA driver initialization failed`；Music3 加 `--lowvram` / `--normalvram` 后运行失败。

### 待确认

* Music3 180～300 秒完整歌曲能否达到目标时长。
* 新机器从零安装未完整跑通，以上安装步骤按现网版本整理。
* H3 Video 自定义节点 `minimax-h3-fp16-exact-star7` 的来源。
* 104 的 GPU1、未挂载的 `/dev/sdb` 用途。
* 图片、视频单次生成耗时。

### 相关文件

* 配图和工作流存放在 myblog 仓库：[img/minimax-multimodal](https://github.com/Garden12138/myblog/tree/main/source/img/minimax-multimodal)、[downloads/minimax-multimodal](https://github.com/Garden12138/myblog/tree/main/source/downloads/minimax-multimodal)。
* 生成样例：[1024 图片](https://raw.githubusercontent.com/Garden12138/picbed-cloud/main/ai/rt01-1024.png)、[2048 图片](https://raw.githubusercontent.com/Garden12138/picbed-cloud/main/ai/rt02-2048.png)、[T2V](https://raw.githubusercontent.com/Garden12138/myblog/main/source/img/minimax-multimodal/rt03-t2v.mp4)、[I2V](https://raw.githubusercontent.com/Garden12138/myblog/main/source/img/minimax-multimodal/rt04-i2v.mp4)、[FLF](https://raw.githubusercontent.com/Garden12138/myblog/main/source/img/minimax-multimodal/rt05-flf.mp4)、[60 秒音乐](https://raw.githubusercontent.com/Garden12138/myblog/main/source/img/minimax-multimodal/music3-api-test-0.mp3)、[15 秒音乐](https://raw.githubusercontent.com/Garden12138/myblog/main/source/img/minimax-multimodal/audio-minimax-music3-00001.mp3)。

### 参考文献

* [ComfyUI](https://github.com/comfyanonymous/ComfyUI)
* [MiniMax H3 介绍](https://www.minimax.io/blog/minimax-h3)
* [MiniMax-H3（ModelScope）](https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3)
* [MiniMax-H3-Image（ModelScope）](https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3-Image)
* [MiniMax-Music-3（ModelScope）](https://www.modelscope.cn/models/Comfy-Org/MiniMax-Music-3)
* [multimodal-inference-api](https://github.com/Garden12138/multimodal-inference-api)
* [multimodal-creative-studio](https://github.com/Garden12138/multimodal-creative-studio)
