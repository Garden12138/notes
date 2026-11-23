## 使用单张 RTX 2080 Ti 部署 Qwen-Image-2.1-Turbo 本地生图服务

### 目标

* 在一台 Ubuntu 服务器（单张 RTX 2080 Ti 22GB）上本地运行 `Qwen-Image-2.1-Turbo`，实现三种能力：

  * **文生图**：输入提示词生成图片。
  * **整图编辑**：上传一张图片，用文字描述要修改的内容。
  * **局部涂抹编辑**：在图片上涂出要修改的区域，只修改这一部分。

* 提供两种使用方式：

  * 浏览器打开 Web 工作台直接使用。
  * 通过兼容 OpenAI Images API 的接口，供 Python 程序或 AI Agent 调用。

### 方案说明

22GB 显存放不下完整精度的模型，因此采用以下组合：

* **模型**：Qwen-Image-2.1-Turbo 的 `Q4_K_M` GGUF 量化版本。量化后体积和显存占用大幅降低，Turbo 版本只需 8 步采样，速度较快。
* **推理引擎**：[stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)，一个 C/C++ 实现的扩散模型推理引擎，支持 GGUF 和 CUDA，并自带 HTTP 服务程序 `sd-server`。
* **服务层**：用 FastAPI 编写一个工作台网关，负责参数校验、任务排队和提供网页；再编写一个适配层，把接口包装成 OpenAI Images API 格式。

最终由三个进程组成，调用关系如下：

```text
浏览器 ─────────────────────────────┐
                                    ▼
Agent / OpenAI SDK ──► 适配层 :8001 ──► 工作台 :8000 ──► sd-server :1234 ──► 模型 + GPU
```

| 进程 | 监听地址 | 作用 |
|---|---|---|
| `sd-server` | `127.0.0.1:1234` | 加载模型并执行推理，只允许本机访问 |
| 工作台 `qwen_image_gateway.py` | `0.0.0.0:8000` | 提供网页和生成、编辑接口，同一时间只执行一个任务，**不鉴权** |
| 适配层 `openai_compat_gateway.py` | `0.0.0.0:8001` | OpenAI Images API 兼容接口，使用 Bearer Token 鉴权 |

建议按 **命令行生图 → sd-server → Web 工作台 → API 适配层** 的顺序逐层搭建，每层验证通过后再进行下一层，出问题时容易判断是哪一层的原因。

### 环境

| 项目 | 版本 |
|---|---|
| 操作系统 | Ubuntu 24.04.2 LTS |
| GPU | 1 × NVIDIA GeForce RTX 2080 Ti 22GB（魔改扩容卡），计算能力 7.5（`sm_75`） |
| NVIDIA 驱动 | 550.120 |
| CUDA Toolkit | 12.4（安装在 Conda 环境内） |
| Python | 3.11 |
| CMake / Ninja | 4.x / 1.x |
| stable-diffusion.cpp | 提交 `b13a482` |
| 模型 | Qwen-Image-2.1-Turbo `Q4_K_M` GGUF |

* 先检查机器状态：

  ```bash
  nvidia-smi
  nvcc --version || true
  free -h
  df -h
  ```

  > `nvidia-smi` 显示的 `CUDA Version: 12.4` 只表示驱动最高支持到 CUDA 12.4，不代表已经安装了 CUDA 编译器 `nvcc`。编译 stable-diffusion.cpp 需要另外安装 CUDA Toolkit。

* 如果同一张显卡上还运行着其他模型服务，建议先停掉。部署过程中曾因同时运行 Embedding 服务，在生成 1024×1024 图片时导致整机卡死。

### 准备目录和 Python 环境

* 目录规划如下。配套脚本中写死了 `/mnt/data/ai-inference` 路径，建议直接沿用；如果更换目录，需要同步修改脚本中的路径。

  ```text
  /mnt/data/ai-inference/
  ├── stable-diffusion.cpp/              # 推理引擎源码，编译产物在 build/bin/
  ├── models/qwen-image21-turbo/
  │   ├── diffusion/                     # 扩散主模型
  │   ├── text_encoder/                  # 文本编码器和视觉投影
  │   └── vae/                           # VAE
  ├── scripts/                           # 启动脚本、工作台、适配层
  ├── web/index.html                     # 工作台网页
  ├── run-openai-compat.sh               # 适配层启动脚本
  └── .env.openai-image                  # API Key 等私密配置，不要公开
  ```

* 创建目录和 Conda 环境：

  ```bash
  mkdir -p /mnt/data/ai-inference/{scripts,web,models/qwen-image21-turbo}
  conda create -n qwen-image21 python=3.11 cmake ninja -c conda-forge -y
  conda activate qwen-image21
  ```

  如果访问 conda-forge 较慢，先配置国内 Conda 镜像。

* 在 Conda 环境中安装 CUDA Toolkit 12.4：

  ```bash
  conda install -c nvidia/label/cuda-12.4.1 "cuda-toolkit=12.4" -y
  which nvcc
  nvcc --version
  ```

  也可以使用系统级 CUDA Toolkit，但不要混用多个版本的 `nvcc` 和 CUDA 库。后续命令都默认已执行 `conda activate qwen-image21`。

### 编译 stable-diffusion.cpp

* 固定使用提交 `b13a482`。stable-diffusion.cpp 的 `master` 分支更新频繁，编译选项和参数可能变化，使用同一版本更容易复现。

* 服务器可以访问 GitHub 时，直接在服务器上获取源码：

  ```bash
  cd /mnt/data/ai-inference
  git clone https://github.com/leejet/stable-diffusion.cpp.git
  cd stable-diffusion.cpp
  git checkout b13a482
  git submodule update --init --recursive
  ```

* 服务器无法访问 GitHub 时，在能上网的 Mac 上下载并打包，再上传到服务器：

  ```bash
  # Mac 上执行
  git clone https://github.com/leejet/stable-diffusion.cpp.git
  cd stable-diffusion.cpp
  git checkout b13a482
  git submodule update --init --recursive
  cd ..

  # COPYFILE_DISABLE=1 和 --exclude 用于排除 macOS 元数据文件
  COPYFILE_DISABLE=1 tar \
    --exclude='.git' \
    --exclude='._*' \
    --exclude='.DS_Store' \
    -czf stable-diffusion.cpp-b13a482.tar.gz stable-diffusion.cpp

  scp stable-diffusion.cpp-b13a482.tar.gz <SSH_USER>@<SERVER_IP>:/mnt/data/ai-inference/
  ```

  ```bash
  # 服务器上执行
  cd /mnt/data/ai-inference
  tar -xzf stable-diffusion.cpp-b13a482.tar.gz
  ```

  > 子模块（`git submodule`）必须下载完整，否则编译时会缺少头文件或 CMake 项目。

* **踩坑：编译报 `._add-id.cu` 错误**

  ```text
  Building CUDA object ... /._add-id.cu.o
  .../ggml-cuda/._add-id.cu:1:1: warning: null character(s) ignored
  ... Mac OS X ... com.apple.provenance ...
  ```

  原因不是 CUDA 环境有问题，而是从 Mac 打包时带上了 `._*` 元数据文件，CMake 把 `._add-id.cu` 当成 CUDA 源码去编译。进入源码目录清理后重新编译即可：

  ```bash
  cd /mnt/data/ai-inference/stable-diffusion.cpp
  find . -type f -name '._*' -print -delete
  find . -type f -name '.DS_Store' -print -delete
  find . -type d -name '__MACOSX' -prune -exec rm -rf {} +
  ```

* 开启 CUDA 编译。RTX 2080 Ti 是 Turing 架构，计算能力 7.5，所以 `CMAKE_CUDA_ARCHITECTURES` 设为 `75`：

  ```bash
  cd /mnt/data/ai-inference/stable-diffusion.cpp

  cmake -S . -B build -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DSD_CUDA=ON \
    -DSD_BUILD_EXAMPLES=ON \
    -DCMAKE_CUDA_ARCHITECTURES=75

  cmake --build build -j 4
  ```

  编译过程中出现的 warning 可以忽略，只要最后链接成功即可。并行数 `-j` 不宜设置过大，避免内存不足。

* 验证编译结果：

  ```bash
  ls -lh build/bin/sd-cli build/bin/sd-server
  ./build/bin/sd-cli --help | head -n 20
  ```

  `sd-cli`（命令行生图工具）和 `sd-server`（HTTP 服务）都存在，并且帮助信息中显示 `commit b13a482`，说明编译成功。

### 下载模型

* Qwen-Image-2.1-Turbo 需要 4 个文件，只下载一个 `.gguf` 是不够的：

  | 组件 | 文件名 | 作用 | 存放目录 |
  |---|---|---|---|
  | 扩散主模型 | `qwen-image-2.1-turbo-Q4_K_M.gguf` | 生成图片 | `diffusion/` |
  | 文本编码器 | `Qwen3-VL-8B-Instruct-UD-Q4_K_XL.gguf` | 理解提示词 | `text_encoder/` |
  | 视觉投影 | `mmproj-Qwen3VL-8B-Instruct-F16.gguf` | 理解参考图，图片编辑需要 | `text_encoder/` |
  | VAE | `qwen_image_2.1_vae_bf16.safetensors` | 图像编码和解码 | `vae/` |

* 使用 ModelScope 下载前三个文件：

  ```bash
  python -m pip install -U modelscope -i https://pypi.tuna.tsinghua.edu.cn/simple

  ROOT=/mnt/data/ai-inference/models/qwen-image21-turbo
  mkdir -p "$ROOT"/{diffusion,text_encoder,vae}

  modelscope download \
    --model unsloth/Qwen-Image-2.1-Turbo-GGUF \
    --include 'qwen-image-2.1-turbo-Q4_K_M.gguf' \
    --local_dir "$ROOT/diffusion"

  modelscope download \
    --model unsloth/Qwen3-VL-8B-Instruct-GGUF \
    --include 'Qwen3-VL-8B-Instruct-UD-Q4_K_XL.gguf' 'mmproj-Qwen3VL-8B-Instruct-F16.gguf' \
    --local_dir "$ROOT/text_encoder"
  ```

* VAE 来自 [Comfy-Org/Qwen-Image-2.1](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/blob/main/vae/qwen_image_2.1_vae_bf16.safetensors)。如果 ModelScope 上有对应镜像可以直接下载，否则在能访问 Hugging Face 的电脑上下载后用 `scp` 上传，最终放到：

  ```text
  /mnt/data/ai-inference/models/qwen-image21-turbo/vae/qwen_image_2.1_vae_bf16.safetensors
  ```

* 检查 4 个文件是否就位：

  ```bash
  ROOT=/mnt/data/ai-inference/models/qwen-image21-turbo
  find "$ROOT" -type f \( -name '*.gguf' -o -name '*.safetensors' \) -printf '%P\t%k KB\n'
  ```

  如果后续脚本提示找不到模型文件，先检查下载后是否多嵌套了一层目录。

### 使用命令行测试生图

* 在启动任何服务之前，先用 `sd-cli` 生成一张图片，确认模型本身可以正常运行：

  ```bash
  ROOT=/mnt/data/ai-inference/models/qwen-image21-turbo
  BIN=/mnt/data/ai-inference/stable-diffusion.cpp/build/bin/sd-cli

  CUDA_VISIBLE_DEVICES=0 "$BIN" \
    --diffusion-model "$ROOT/diffusion/qwen-image-2.1-turbo-Q4_K_M.gguf" \
    --llm "$ROOT/text_encoder/Qwen3-VL-8B-Instruct-UD-Q4_K_XL.gguf" \
    --llm_vision "$ROOT/text_encoder/mmproj-Qwen3VL-8B-Instruct-F16.gguf" \
    --vae "$ROOT/vae/qwen_image_2.1_vae_bf16.safetensors" \
    --offload-to-cpu \
    --max-vram cuda0=12 \
    --cfg-scale 1.0 \
    --steps 8 \
    --sampling-method euler \
    --sigmas qwen-image-2.1-turbo \
    -W 768 -H 768 \
    -p 'A cute orange cat sitting on a windowsill, photorealistic' \
    -o /mnt/data/ai-inference/cat-768.png
  ```

  成功生成 768×768 的图片，单次耗时约 19 秒（与提示词和机器负载有关，仅供参考）。

* 关键参数说明：

  | 参数 | 说明 |
  |---|---|
  | `--offload-to-cpu` | 允许把部分权重放到内存，降低显存压力 |
  | `--max-vram cuda0=12` | 显存使用预算（GB），不是绝对上限，峰值仍可能超过 |
  | `--steps 8`、`--sigmas qwen-image-2.1-turbo` | 匹配 Turbo 模型的 8 步采样 |
  | `--cfg-scale 1.0` | Turbo 模型使用 1.0 |
  | `--llm_vision` | 加载视觉投影，文生图用不到，图片编辑必须加载 |
  | `-W 768 -H 768` | 输出尺寸，建议先用 768×768 |

### 启动 sd-server

* 新建启动脚本 `/mnt/data/ai-inference/scripts/run-qwen-image21-server.sh`（配套源码中已包含）：

  ```bash
  #!/usr/bin/env bash
  set -euo pipefail

  export CUDA_VISIBLE_DEVICES=0
  export MODEL_ROOT=/mnt/data/ai-inference/models/qwen-image21-turbo

  exec /mnt/data/ai-inference/stable-diffusion.cpp/build/bin/sd-server \
    --listen-ip 127.0.0.1 \
    --listen-port 1234 \
    --diffusion-model "$MODEL_ROOT/diffusion/qwen-image-2.1-turbo-Q4_K_M.gguf" \
    --llm "$MODEL_ROOT/text_encoder/Qwen3-VL-8B-Instruct-UD-Q4_K_XL.gguf" \
    --llm_vision "$MODEL_ROOT/text_encoder/mmproj-Qwen3VL-8B-Instruct-F16.gguf" \
    --vae "$MODEL_ROOT/vae/qwen_image_2.1_vae_bf16.safetensors" \
    --offload-to-cpu \
    --max-vram cuda0=12 \
    --cfg-scale 1.0 \
    --steps 8 \
    --sampling-method euler \
    --sigmas qwen-image-2.1-turbo \
    --ref-image-args "preset=qwen" \
    --strength 1 \
    --log-level info
  ```

* 启动并验证：

  ```bash
  chmod +x /mnt/data/ai-inference/scripts/run-qwen-image21-server.sh
  bash /mnt/data/ai-inference/scripts/run-qwen-image21-server.sh
  ```

  另开一个终端：

  ```bash
  ss -lntp | grep ':1234'
  curl -sS http://127.0.0.1:1234/v1/models | python -m json.tool
  ```

* 为什么要加 `--strength 1`：一开始编辑图片时，“把白衣服改成红色”可以成功，但“剪短头发”“添加人物”几乎没有效果。原因是当前版本的 `/v1/images/edits` 会走 img2img 流程（参考 [Issue #1779](https://github.com/leejet/stable-diffusion.cpp/issues/1779)），把默认 `--strength` 设为 `1` 可以绕过这个问题。升级引擎版本后需要重新验证是否还需要这个参数。

* 为什么只监听 `127.0.0.1`：`sd-server` 没有鉴权、排队和参数校验，不应直接对外开放。对外统一由后面的工作台和适配层提供服务。

### 部署 Web 工作台

* 获取配套源码 [qwen-image-2.1-turbo](./code/qwen-image-2.1-turbo/README.md)，把其中的 `source/` 目录上传到服务器：

  ```bash
  scp -r ./source <SSH_USER>@<SERVER_IP>:/tmp/qwen-image-source
  ```

* 在服务器上安装依赖并执行安装脚本：

  ```bash
  conda activate qwen-image21
  python -m pip install -r /tmp/qwen-image-source/requirements.txt \
    -i https://pypi.tuna.tsinghua.edu.cn/simple

  bash /tmp/qwen-image-source/install.sh
  ```

  `install.sh` 会做以下事情：

  * 检查 `sd-server` 是否已编译，未编译则退出。
  * 备份 `/mnt/data/ai-inference` 下已有的同名文件，再把 5 个服务文件复制过去。
  * 首次安装时生成随机 API Key，写入 `/mnt/data/ai-inference/.env.openai-image`（权限 600，不会在终端打印）；如果文件已存在则保留原 Key。

  > `install.sh` 是整理发布时新增的辅助脚本，只做过模拟安装测试。也可以对照 `source/` 的目录结构手动复制文件。

* 启动工作台：

  ```bash
  conda activate qwen-image21
  ENABLE_1024=0 python /mnt/data/ai-inference/scripts/qwen_image_gateway.py
  ```

  > 代码中 `ENABLE_1024` 的默认值是开启，首次部署建议显式设为 `0`，只开放 768×768。

* 浏览器访问 `http://<SERVER_IP>:8000`。页面顶部显示模型服务在线，输入框底部可以选择输出尺寸、输出格式和三种模式：

  ![Web 工作台界面，输入框底部可切换文生图、整图编辑、局部涂抹编辑](./code/qwen-image-2.1-turbo/images/01-studio-mode-dropdown.png)

  如果页面返回 502，通常是 `sd-server` 没有启动或 `1234` 端口无法访问，工作台和 `sd-server` 两个进程缺一不可。

#### 文生图

* 选择“文生图”模式，输入提示词：

  > 夜晚灯光璀璨的城市河岸，一位25岁的虚构成年女性正面自然站立，黑色齐肩长发，身穿纯白色短袖T恤和深色牛仔裤，衣领、两只袖子和上衣轮廓清晰可见，双臂自然下垂，人物居中，城市夜景灯光与河面倒影，真实人像摄影，画面清晰。

  ![文生图提交记录与生成结果](./code/qwen-image-2.1-turbo/images/02-text-to-image-result.png)

* 生成的原图如下，后面的整图编辑和局部编辑都以这张图作为输入：

  ![768×768 文生图原图](./code/qwen-image-2.1-turbo/images/test-original.png)

#### 整图编辑

* 选择“整图编辑”模式，上传原图并输入修改指令。工作台内部调用 `POST /v1/images/edits`（`multipart/form-data`，上传图片和提示词）：

  > 只修改画面中央女性的服装，将白色短袖T恤完整替换为鲜红色短袖T恤，保留原有衣领、袖子、褶皱和上衣轮廓。保持人物面容、发型、姿势、身材比例以及城市河岸夜景不变，真实摄影风格。

  ![整图编辑操作记录与结果](./code/qwen-image-2.1-turbo/images/03-whole-image-edit-result.png)

  | 编辑前 | 编辑后 |
  |---|---|
  | ![编辑前](./code/qwen-image-2.1-turbo/images/test-original.png) | ![整图编辑后，T 恤变为红色](./code/qwen-image-2.1-turbo/images/test-whole-edit.png) |

* 使用经验：

  * 修改颜色比较容易成功；剪短头发、扎头发、更换服装款式等涉及结构变化的指令不稳定。
  * 整图编辑会重新生成整张图，背景和细节可能发生轻微变化，不是逐像素保留。

#### 局部涂抹编辑

* 选择“局部涂抹编辑”模式，上传原图后用画笔涂抹要修改的区域（页面上显示为半透明红色，只是标记，不影响结果颜色）。提交时网页会把涂抹区域转换为遮罩：**白色表示修改，黑色表示保留**。

* 涂抹覆盖 T 恤主体、衣领和袖子，输入：

  > 只修改遮罩覆盖的白色短袖T恤，将它替换为鲜明的宝蓝色棉质短袖T恤，保持衣领、袖子和衣服自然褶皱。保留未涂抹区域的脸部、头发、双臂以及夜景背景，真实摄影风格。

  ![提交前，红色涂抹区域覆盖上衣](./code/qwen-image-2.1-turbo/images/04-mask-before-submit.png)

  ![局部编辑完成，生成蓝色上衣](./code/qwen-image-2.1-turbo/images/05-mask-edit-result.png)

  | 编辑前 | 局部编辑后 |
  |---|---|
  | ![编辑前](./code/qwen-image-2.1-turbo/images/test-original.png) | ![局部编辑后，T 恤变为蓝色](./code/qwen-image-2.1-turbo/images/test-masked-edit.png) |

* 使用经验：

  * 遮罩只限定“允许修改的区域”，区域内画什么仍由模型决定，不是 Photoshop 式的精确替换。
  * 把长发改短发时，肩膀和胸前没涂到的发丝可能残留。解决办法是把涂抹范围扩大到所有需要重绘的位置。

### 关于 1024×1024

* 工作台支持 1024×1024，但这个尺寸曾导致整机卡死，至今没有稳定性验证，因此默认关闭。

* 1024×1024 的像素数约为 768×768 的 1.8 倍，`--max-vram` 和 CPU Offload 能降低显存占用，但无法消除显存和内存的峰值。

* 如果要测试：先停止其他 GPU 任务，每次只生成一张，并做好机器卡死后的恢复准备。

  ```bash
  # 开启 1024
  ENABLE_1024=1 python /mnt/data/ai-inference/scripts/qwen_image_gateway.py

  # 查看当前允许的尺寸（allowed_sizes 字段）
  curl -fsS http://127.0.0.1:8000/health | python -m json.tool
  ```

### 接入 OpenAI Images API（供 Agent 调用）

* 适配层把工作台包装成 OpenAI Images API 格式，其他程序可以像调用 OpenAI 图片接口一样使用：

  ```text
  Base URL : http://<SERVER_IP>:8001/v1
  API Key  : .env.openai-image 中的 IMAGE_API_KEY
  Model    : qwen-image-2.1-turbo
  ```

  > 这里只兼容 **Images API**（`images.generate()` / `images.edit()`），不是聊天模型接口，不能填到 Agent 的“聊天模型”配置里。Agent 需要支持 OpenAI Images API，或者通过自定义工具（Tool / Function）调用。

* 查看 API Key（只在服务器本地查看，不要发到公开渠道）：

  ```bash
  grep '^IMAGE_API_KEY=' /mnt/data/ai-inference/.env.openai-image
  ```

* 确认 `sd-server` 和工作台已经启动后，启动适配层：

  ```bash
  conda activate qwen-image21
  bash /mnt/data/ai-inference/run-openai-compat.sh
  ```

* 支持的接口：

  | 接口 | 用途 | 说明 |
  |---|---|---|
  | `GET /health` | 健康检查 | 不需要 Key |
  | `GET /v1/models` | 模型列表 | 已实测 |
  | `POST /v1/images/generations` | 文生图 | 已实测 |
  | `POST /v1/images/edits` | 整图编辑 | 已实现，未在 8001 端口实测 |
  | `POST /v1/images/edits` + `mask` | 局部遮罩编辑 | 已实现，未在 8001 端口实测 |
  | `/v1/chat/completions`、`/v1/responses` | 聊天 | 不支持，返回 501 |

  限制：`n` 只能为 `1`，只输出 PNG，结果以 Base64（`b64_json`）返回，不返回图片 URL，不支持异步任务。

#### 本机测试文生图

* 在服务器上执行：

  ```bash
  set -a
  source /mnt/data/ai-inference/.env.openai-image
  set +a
  mkdir -p ~/qwen-image-api-test && cd ~/qwen-image-api-test

  curl -sS --fail-with-body --max-time 660 \
    -w '\nHTTP Status: %{http_code} | Total Time: %{time_total}s\n' \
    http://127.0.0.1:8001/v1/images/generations \
    -H "Authorization: Bearer $IMAGE_API_KEY" \
    -H 'Content-Type: application/json' \
    -d '{
      "model": "qwen-image-2.1-turbo",
      "prompt": "A cute orange tabby cat sitting on a wooden windowsill, warm sunlight, green plants in the background, highly detailed fur, photorealistic photography.",
      "size": "768x768",
      "n": 1,
      "output_format": "png"
    }' \
    -o api-response.json
  ```

  输出 `HTTP Status: 200 | Total Time: 10.489501s`，耗时是 cURL 统计的整个请求时间：

  ![8001 接口本机调用返回 HTTP 200，终端账户信息已遮盖](./code/qwen-image-2.1-turbo/images/06-agent-api-success.png)

* 把返回结果中的 `data[0].b64_json` 解码成图片：

  ```bash
  python - <<'PY'
  from pathlib import Path
  import base64, json

  response = json.loads(Path('api-response.json').read_text())
  Path('test-agent-api.png').write_bytes(base64.b64decode(response['data'][0]['b64_json']))
  print('Saved: test-agent-api.png')
  PY
  ```

  ![通过 Images API 生成的 768×768 图片](./code/qwen-image-2.1-turbo/images/test-agent-api.png)

#### 使用 Python SDK 调用

* 在调用方机器上安装 OpenAI SDK 并设置环境变量：

  ```bash
  python -m pip install openai
  export OPENAI_BASE_URL='http://<SERVER_IP>:8001/v1'
  export OPENAI_API_KEY='<IMAGE_API_KEY>'
  ```

* 文生图：

  ```python
  import base64
  import os
  from pathlib import Path
  from openai import OpenAI

  client = OpenAI(
      base_url=os.environ["OPENAI_BASE_URL"],
      api_key=os.environ["OPENAI_API_KEY"],
      timeout=660.0,   # 生成较慢，超时要设长一些
      max_retries=0,   # 避免超时后 SDK 自动重复提交任务
  )

  result = client.images.generate(
      model="qwen-image-2.1-turbo",
      prompt="一只橘猫在窗台上晒太阳，真实摄影风格",
      size="768x768",
      n=1,
  )
  Path("cat.png").write_bytes(base64.b64decode(result.data[0].b64_json))
  ```

* 图片编辑和局部编辑（需要局部编辑时再传 `mask`）：

  ```python
  with open("reference.png", "rb") as image, open("mask.png", "rb") as mask:
      result = client.images.edit(
          model="qwen-image-2.1-turbo",
          image=image,
          mask=mask,
          prompt="将白色上衣换成黑色短袖 T 恤，保持人物面容和背景不变",
          size="768x768",
      )
  Path("edited.png").write_bytes(base64.b64decode(result.data[0].b64_json))
  ```

* 遮罩规则要注意：

  | 遮罩格式 | 修改区域 | 保留区域 |
  |---|---|---|
  | RGBA PNG（OpenAI 约定） | 透明像素 | 不透明像素 |
  | 灰度 / RGB 图片（工作台约定） | 白色 | 黑色 |

  适配层会自动把 OpenAI 的“透明=修改”转换成工作台的“白色=修改”。遮罩必须与原图宽高一致，否则返回 400，不会自动缩放。

#### Agent 配置建议

| 配置项 | 建议值 |
|---|---|
| Base URL | `http://<SERVER_IP>:8001/v1` |
| Model | `qwen-image-2.1-turbo` |
| Size | `768x768`（`/health` 返回的 `allowed_sizes` 包含 1024 时才使用 1024） |
| Timeout | 不低于 660 秒 |
| Max retries | `0`，由 Agent 按错误码决定是否重试 |
| 并发 | 同一时间只提交一个任务 |

* 常见错误码：

  | 状态码 | 原因 | 处理方式 |
  |---|---|---|
  | `400` | 参数、尺寸不支持，遮罩尺寸不一致，`n` 不为 1 | 修正请求 |
  | `401` | API Key 缺失或错误 | 检查 `Authorization: Bearer ...` |
  | `413` / `415` | 图片超过 20 MiB，或不是 PNG/JPEG/WebP | 压缩或转换格式 |
  | `429` | 排队已满（1 个执行中 + 最多 2 个等待） | 等待 5～15 秒后重试 |
  | `501` | 调用了聊天接口 | 改用 Images API |
  | `502` / `503` | 工作台未启动或未就绪 | 检查 8000 服务和 `/health` |
  | `504` | 推理超时 | 先确认原任务是否还在执行，不要立即重复提交 |

  完整的对接说明见 [AGENT_INTEGRATION.md](./code/qwen-image-2.1-turbo/docs/AGENT_INTEGRATION.md)。

### 日常启动与检查

* 服务器重启后，需要按顺序在三个终端中重新启动服务：

  ```bash
  # 终端 1：模型推理
  conda activate qwen-image21
  bash /mnt/data/ai-inference/scripts/run-qwen-image21-server.sh

  # 终端 2：Web 工作台
  conda activate qwen-image21
  ENABLE_1024=0 python /mnt/data/ai-inference/scripts/qwen_image_gateway.py

  # 终端 3：Images API 适配层
  conda activate qwen-image21
  bash /mnt/data/ai-inference/run-openai-compat.sh
  ```

* 检查端口、资源和服务状态：

  ```bash
  ss -lntp | grep -E ':1234|:8000|:8001'
  nvidia-smi
  free -h
  curl -fsS http://127.0.0.1:8000/health | python -m json.tool
  curl -fsS http://127.0.0.1:8001/health | python -m json.tool
  ```

### 常见问题

| 现象 | 原因 | 处理方式 |
|---|---|---|
| 编译报 `._add-id.cu` | Mac 打包带上了 `._*` 元数据文件 | 清理 `._*` 后重新编译 |
| 命令行能生图，网页返回 502 | `sd-server` 未启动，或 `1234` 端口不可访问 | 启动 `sd-server` 并检查端口 |
| 局域网打不开网页 | 工作台未启动，或防火墙拦截 8000 端口 | 检查进程和防火墙 |
| 编辑图片几乎没有变化 | 缺少 `--llm_vision`、`preset=qwen` 或 `--strength 1` | 对照本文的 `sd-server` 启动参数 |
| 改发型后残留发丝 | 遮罩没有覆盖全部需要重绘的区域 | 扩大涂抹范围 |
| 1024×1024 卡死 | 显存或内存峰值过高 | 回退到 768，停止其他 GPU 任务 |
| 启动适配层提示 `Run apply.sh first` | `.env.openai-image` 不存在 | 执行 `install.sh` 生成配置 |
| Agent 配置了 OpenAI 却不出图 | Agent 只调用了聊天接口 | 确认 Agent 调用的是 Images API |

### 安全注意事项

* `1234` 只监听本机，不要对外开放。
* `8000` 工作台不鉴权。即使 `8001` 设置了 API Key，能直接访问 `8000` 也等于绕过了鉴权，只能在可信局域网中使用。
* 跨网段或公网访问时，需要通过防火墙限制来源 IP，并使用 HTTPS 或 VPN。
* `.env.openai-image`、模型文件、日志不要提交到 Git；API Key 不要写进前端页面或 Agent 的提示词。

### 验证情况

| 能力 | 状态 |
|---|---|
| 768×768 文生图、整图编辑、局部涂抹编辑（Web 工作台） | 已验证 |
| 服务器本机调用 8001 的 `/v1/models`、`/v1/images/generations` | 已验证 |
| 8001 的整图编辑、遮罩编辑 | 已实现，未实测 |
| 其他机器上的 Agent 通过局域网调用 8001 | 未实测 |
| 1024×1024 稳定运行 | 未验证，曾出现卡死 |
| `install.sh` 在 GPU 服务器上完整安装 | 未实测，仅模拟测试 |

### 配套文件

* 配套目录 [qwen-image-2.1-turbo](./code/qwen-image-2.1-turbo/README.md) 包含服务器上实际运行的源码（未包含模型权重和 stable-diffusion.cpp）：

  ```text
  qwen-image-2.1-turbo/
  ├── source/
  │   ├── scripts/
  │   │   ├── run-qwen-image21-server.sh   # sd-server 启动脚本
  │   │   ├── qwen_image_gateway.py        # Web 工作台（FastAPI）
  │   │   └── openai_compat_gateway.py     # OpenAI Images API 适配层
  │   ├── web/index.html                   # 工作台网页
  │   ├── run-openai-compat.sh             # 适配层启动脚本
  │   ├── requirements.txt                 # Python 依赖
  │   ├── install.sh                       # 安装脚本
  │   ├── examples/openai_sdk_example.py   # SDK 调用示例
  │   └── tests/test_adapter.py            # 适配层离线测试
  ├── docs/AGENT_INTEGRATION.md            # Agent 对接说明
  └── images/                              # 本文截图
  ```

### 参考文献

* [Qwen-Image-2.1 官方模型](https://huggingface.co/Qwen/Qwen-Image-2.1)
* [ModelScope：Qwen-Image-2.1-Turbo-GGUF](https://www.modelscope.cn/models/unsloth/Qwen-Image-2.1-Turbo-GGUF)
* [Qwen3-VL-8B-Instruct-GGUF](https://huggingface.co/unsloth/Qwen3-VL-8B-Instruct-GGUF)
* [Qwen-Image-2.1 VAE](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/blob/main/vae/qwen_image_2.1_vae_bf16.safetensors)
* [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)
* [stable-diffusion.cpp 编译文档](https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/build.md)
* [stable-diffusion.cpp Qwen Image 2.1 使用文档](https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/qwen_image_2.1.md)
* [stable-diffusion.cpp Server API](https://github.com/leejet/stable-diffusion.cpp/blob/master/examples/server/api.md)
* [Issue #1779：/v1/images/edits always forces img2img](https://github.com/leejet/stable-diffusion.cpp/issues/1779)
