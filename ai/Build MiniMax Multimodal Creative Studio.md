# 从零搭建 MiniMax 多模态创作平台：H3 Video、H3 Image、Music3 与 Studio 完整实战

> 这是笔记仓库里的正文。发布到博客时使用 myblog 的 `source/_posts/Build-MiniMax-Multimodal-Creative-Studio.md`。配图和可下载的工作流在 myblog 仓库里，下面的相对路径按两个仓库同级存放来写。博客页面里的路径是 `/img/...` 和 `/downloads/...`。

这篇教程记录一套已经在局域网里跑起来的多模态创作平台：浏览器里可以做视频、图片和音乐，后面分别由三套 ComfyUI 推理。机器在文中叫做 **104** 和 **35**。104 的登录用户是 `bj-ai`，35 的登录用户是 `andy`。地址、目录和端口都按 2026-12-14 的只读核对结果来写。

读命令之前先看这四条，后面每一步都按这个标准取舍：

1. **现网进程已经这样跑。** 启动参数、端口、Conda 环境和健康检查来自当天仍在监听的进程。采集时没有重启服务，也没有新提交一次 GPU 生成。
2. **空机器安装是按现网版本反推的。** `git checkout` 指定标签、安装对应 PyTorch、用 ModelScope 下载权重，这些命令和现网文件名、大小对齐，但 2026-12-14 没有在一台空白服务器上从头跑通。第一次照做时，每一步都要看到预期输出再进行下一步。
3. **资料没有还原的故障，不写成已经找到原因。** H3 Image 的 `detect_k_anchor`、Music3 的 CUDA 初始化失败，以及 `--lowvram` 的完整失败过程，都属于这一类。
4. **不要把实验能力写成已经验收。** Music3 的完整歌曲时长在代码和页面里有入口，已有成片是约 13.5 秒、15 秒和 60 秒。没有一份 180 到 300 秒、且实测时长达到目标的验收记录。

密钥、令牌和 `.env` 里的秘密值不会出现在下面。需要填写的地方一律写成 `<INFERENCE_API_KEY>`。`.env` 保持权限 `600`，不要 `cat` 出来，也不要写进日志。

<a id="toc"></a>

## 目录

- [第一章 项目介绍](#intro)
- [第二章 部署环境与硬件配置](#environment)
  - [104 服务器](#server-104)
  - [35 服务器](#server-35)
  - [软件版本对照](#software-matrix)
- [第三章 整体系统架构](#architecture)
- [第四章 部署前的准备](#prepare)
- [第五章 MiniMax H3 Video](#h3-video)
- [第六章 MiniMax H3 Image](#h3-image)
- [第七章 MiniMax Music3](#music3)
  - [完整歌曲时长的真实状态](#music3-duration)
- [第八章 Inference API](#inference-api)
- [第九章 Creative Studio](#studio)
- [第十章 服务管理与重启](#operations)
- [第十一章 全链路验收](#acceptance)
- [第十二章 踩坑与资料边界](#pitfalls)

<a id="intro"></a>

## 第一章 项目介绍

三套模型各管一种生成，两个 Web 服务负责把它们收成一个可以登录使用的平台。

| 组件 | 做什么 | 跑在哪里 |
| --- | --- | --- |
| H3 Video | 文生视频、图生视频、首尾帧视频 | 104 的 GPU0，ComfyUI `8189` |
| H3 Image | 文生图，现网有 1024 和 2048 两档 | 104 的 GPU2，ComfyUI `8190` |
| Music3 | 文字生成音乐，输出 MP3 | 35 的单张 GPU，ComfyUI `8191` |
| Inference API | 异步任务、鉴权、保存文件、签名下载 | 104 的 `8090`，不加载模型 |
| Creative Studio | 注册登录、三个工作台、个人历史 | 104 的 `8088`，不加载模型 |

Studio 是给人用的页面。它不直接连 ComfyUI。浏览器把提示词交给 Studio，Studio 转给 Inference API，API 再按任务类型调用对应的 ComfyUI。这样换模型、重启某一张卡，不必改页面。

最终页面上能做这些事：注册并登录；在图片工作台写提示词并选择 1024 或 2048；在视频工作台做文生视频、上传参考图，或上传首帧和末帧；在音乐工作台写描述，选择 15、30、60 秒，页面上也能看到完整歌曲时长选项；生成结果进当前账号的历史。删除历史记录不会删除 API 磁盘上的生成文件。

旧的 Native API 端口 **8089 已经退役**。2026-12-14 它没有监听。Studio 只调用 `8090`，Inference API 的启动脚本会拒绝绑定 `8089`。不要把它加回正式方案。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="environment"></a>

## 第二章 部署环境与硬件配置

先看机器，再装软件。三套 ComfyUI 的驱动、PyTorch 和版本都不一样，后面的命令不能互相替换。

有两个容易混的 CUDA 数字。`nvidia-smi` 右上角的 CUDA Version 表示**这块驱动最高能支持到哪一版 CUDA**。PyTorch 轮子名里的 `cu128`、`cu118` 表示**这个 Python 包编译时用的 CUDA**。104 上 `nvidia-smi` 显示 12.9，但两套 PyTorch 装的是 `cu128`。35 上 `nvidia-smi` 显示 12.4，Music3 的 PyTorch 是 `cu118`。安装时以 PyTorch 的轮子为准，不要为了把数字对齐去升级驱动。这次采集没有证明驱动版本是某个故障的原因。

<a id="server-104"></a>

### 104 服务器

| 项 | 2026-12-14 核对到的值 |
| --- | --- |
| 主机名 | `bjai-W580-G20` |
| 系统 | Ubuntu 22.04.5 LTS，内核 `6.8.0-87-generic` |
| CPU | Intel Xeon E5-2680 v4，2 路，56 个逻辑 CPU |
| 内存 | 约 62 GiB。采集时已用约 47 GiB，可用约 13 GiB，2 GiB swap 已满 |
| 系统盘 | `/dev/sda3`，约 1.8 TB，已用 761 GB，还剩约 909 GB |
| 第二块盘 | `/dev/sdb` 约 1.7 TB。它当时没有挂载，用途没有记录 |
| 访问地址 | `192.168.10.104`（eno2）。eno1 是 `192.168.10.200`，文中的检查用 `.104` |
| 驱动 | NVIDIA `575.64.03`。`nvidia-smi` 的 CUDA Version 是 12.9。本机没有 `nvcc` |
| Conda | 25.11.1，安装在 `/home/bj-ai/miniconda3` |

三张卡都是 RTX 2080 Ti，每张 22528 MiB。拓扑上 GPU0 到另外两张卡是 `SYS`，GPU1 和 GPU2 之间是 `PHB`，所以三张卡不能当成同一组高速互联。

| GPU | Bus-Id | NUMA | 采集时谁在用 | 显存占用 |
| --- | --- | --- | --- | --- |
| 0 | `0000:03:00.0` | 节点 0 | H3 Video，`minimax-h3` | 约 19734 MiB |
| 1 | `0000:82:00.0` | 节点 1 | 空闲 | 没有业务进程 |
| 2 | `0000:83:00.0` | 节点 1 | H3 Image，`minimax-h3-image` | 约 18430 MiB |

GPU1 当时是空的。历史笔记里出现过把它用于别的语音服务的说法，当前用途没有留下可核对的规划，本文不给它安排新服务。

![104 上三张 RTX 2080 Ti 的 nvidia-smi 文本](../../myblog/source/img/minimax-multimodal/104-nvidia-smi.png)

这张图是命令输出的文本呈现，不是桌面截图。拓扑的同类记录在下面。

![104 的 GPU 拓扑文本](../../myblog/source/img/minimax-multimodal/104-nvidia-smi-topo.png)

<a id="server-35"></a>

### 35 服务器

| 项 | 2026-12-14 核对到的值 |
| --- | --- |
| 主机名 | `andy-pc` |
| 系统 | Ubuntu 24.04.2 LTS，内核 `6.11.0-19-generic` |
| CPU | Intel i7-10700，8 核 16 线程 |
| 内存 | 31 GiB |
| 磁盘 | 约 1 TB NVMe，根分区采集时大约用了 93% |
| 地址 | `192.168.10.35` |
| GPU | 1 张 RTX 2080 Ti，22528 MiB |
| 驱动 | NVIDIA `550.120`。`nvidia-smi` 的 CUDA Version 是 12.4 |
| Conda | 25.1.1，安装在 `/mnt/data/miniconda3` |

![35 上单张 RTX 2080 Ti 的 nvidia-smi 文本](../../myblog/source/img/minimax-multimodal/35-nvidia-smi.png)

35 的磁盘已经很满。下载 Music3 的大约 11 GiB 权重之前，先看 `df -h /`。空间不够就先清理别的数据，不要指望装完再腾。

<a id="software-matrix"></a>

### 软件版本对照

| 项 | 104 H3 Video | 104 H3 Image | 35 Music3 |
| --- | --- | --- | --- |
| Conda 环境 | `minimax-h3` | `minimax-h3-image` | `minimax-music3` |
| Python | 3.12.15 | 3.11.18 | 3.11.18 |
| PyTorch | 2.10.0+cu128 | 2.9.1+cu128 | 2.7.1+cu118 |
| ComfyUI | 0.38.0，标签 `v0.38.0` | 0.45.0，标签 `v0.45.0` | 0.33.0，标签 `v0.33.0` |
| 端口 | 8189 | 8190 | 8191 |
| 使用的 GPU | `CUDA_VISIBLE_DEVICES=0` | `CUDA_VISIBLE_DEVICES=2` | 唯一一张卡 |
| 现网启动参数 | `--lowvram --reserve-vram 2 --disable-pinned-memory` | `--lowvram --reserve-vram 2` | `--disable-dynamic-vram --disable-async-offload` |

104 上还有三个不加载模型的 Conda 环境：`multimodal-inference-api`（Python 3.11.18，给 8090）、`h3-video-studio`（Python 3.12.16，给 8088）、`model-download`（Python 3.11.18，只用于下载）。名为 `multimodal-creative-studio` 的 Conda 环境在环境列表里不存在，Studio 实际用的是 `h3-video-studio`。

ComfyUI 是一个带网页的节点编辑器。每个方块是一个节点，连线表示数据从加载模型、编码提示词、采样，再到保存文件。浏览器打开对应端口，把 **UI 格式** 的工作流 JSON 拖进去就能看到这些方块。文件名里带 `api` 的 JSON 是给 Inference API 提交用的，拖进网页通常对不上界面。

模型放在各自 ComfyUI 目录的 `models/` 下面，按 `diffusion_models`、`text_encoders`、`vae`、`loras` 分子目录。Video 权重大约 41 GiB，Image 大约 34 GiB，Music3 大约 11 GiB。这只是权重，还要留 ComfyUI、缓存和输出的空间。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="architecture"></a>

## 第三章 整体系统架构

请求从浏览器到模型，经过两个不占显卡的服务，再进入三套彼此独立的 ComfyUI。

```text
浏览器
  → Studio :8088          页面、账号、历史。不保存生成文件本体
    → Inference API :8090  建任务、鉴权、轮询、落盘
         → 图片 Worker → 104 ComfyUI :8190   GPU2
         → 视频 Worker → 104 ComfyUI :8189   GPU0
         → 音乐 Worker → 35  ComfyUI :8191   单卡
```

![采集时整理的架构关系](../../myblog/source/img/minimax-multimodal/architecture.png)

这张图同样是文字关系的呈现，不是监控面板截图。

这样拆有四个直接原因：

- Studio 和 API 不把模型加载进自己的进程，所以重启页面不会卸掉已经占着显存的 ComfyUI。
- Video 和 Image 的 ComfyUI、Python、PyTorch 版本不同，放进同一个 Conda 环境会互相覆盖。
- 一张 22 GB 的卡在现网已经分别被 Video 或 Image 占到大约 18 到 20 GB，两套模型不能再叠到同一张卡上。
- Music3 的进程、Conda 和端口都在 35 上。Inference API 用 `MUSIC_COMFYUI_BASE_URL=http://192.168.10.35:8191` 访问它。把 Music3 单独放在 35 的决策原文没有留在资料里；从显存占用看，它避开了 104 上已经装满的两张卡。这是根据现状作出的理解，不是一份书面设计评审。

端口以 2026-12-14 当天 `ss` 看到的监听为准。

| 端口 | 服务 | 机器 | 监听 | 状态 |
| --- | --- | --- | --- | --- |
| 8088 | Studio | 104 | `0.0.0.0` | 在跑 |
| 8090 | Inference API | 104 | `0.0.0.0` | 在跑。来源还受 CIDR 限制 |
| 8189 | H3 Video | 104 | `0.0.0.0` | 在跑 |
| 8190 | H3 Image | 104 | `0.0.0.0` | 在跑 |
| 8191 | Music3 | 35 | `0.0.0.0` | 在跑 |
| 8089 | 旧 Native API | 104 | 无 | 退役，保持关闭 |

104 上的目录都在 `/home/bj-ai/ai-services/`。

| 目录 | 现在的角色 |
| --- | --- |
| `minimax-h3/` | H3 Video 和它的 ComfyUI |
| `minimax-h3-image/` | H3 Image 和它的 ComfyUI |
| `multimodal-inference-api/` | Inference API |
| `multimodal-creative-studio/` | Studio |
| `h3-video-studio/`、`h3-minimax-native-v2/` | 历史目录，不是当前入口 |
| `minimax-music3/` | 104 上的残留。正式 Music3 在 35 |
| `backups/` | 备份 |

35 的正式目录是 `/home/andy/ai-services/minimax-music3/`，下面有 `ComfyUI/`、`logs/`、`workflows/` 和 `api-test/`。

一次成功的图片请求可以这样理解：

1. 浏览器打开 `http://192.168.10.104:8088`，登录后在图片工作台提交提示词。
2. Studio 用自己的密钥访问本机 `http://127.0.0.1:8090`，创建一个图片任务。HTTP 202 只表示任务已入队。
3. 图片 Worker 把工作流交给 `http://127.0.0.1:8190`。ComfyUI 在 GPU2 上采样。
4. API 把 PNG 存进自己的数据目录，返回带签名的下载地址。
5. Studio 把这次任务记进当前用户的历史。历史库和推理文件库不是同一个 SQLite 文件。

视频走 8189，音乐走 35 的 8191，其余相同。音乐 Worker 数量是 1，图片和视频也是 1。104 上的超时配置是：图片 1800 秒，视频 3600 秒，音乐 5400 秒。仓库文档里的音乐默认超时后来写成 14400 秒，**104 这份正在使用的配置仍是 5400 秒**。不要把文档默认值覆盖到现网，除非你准备单独做一次变更。

健康检查也要按路径理解，不能看到 401 就认为服务挂了：

| 路径 | 含义 | 不带密钥时 |
| --- | --- | --- |
| `GET /healthz` | API 进程还活着，不代表三个模型都能生成 | 200，`{"status":"ok"}` |
| `GET /v1/health` | 图片、视频、音乐 Provider 的状态。顶层状态只汇总图片和视频 | 401 |
| `GET /v2/health` | 视频这一路是否连得上 ComfyUI | 401 |
| `GET /readyz`、`GET /version` | 代码里没有这两条路由 | 也会 401。401 不能当成“接口存在但没授权” |

`/v1/health` 把音乐单独报告。35 暂时连不上时，音乐可以是 `unreachable` 或 `degraded`，图片和视频仍显示自己的状态，`/healthz` 也仍然只表示进程存活。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="prepare"></a>

## 第四章 部署前的准备

这一章只做检查、目录和下载工具。三个模型的 PyTorch 放到后面各章，避免在一个环境里装三套 CUDA。

### 先确认机器

在 104 和 35 上分别执行。每条命令只看一件事。

```bash
cat /etc/os-release | head -n 5
```

预期能看到对应的 Ubuntu 版本：104 是 22.04，35 是 24.04。

```bash
nvidia-smi
```

预期列出 RTX 2080 Ti，驱动版本与上一章的表一致，并且你打算使用的那张卡还有空闲显存。如果目标卡上已经有别的进程，先确认它是不是你自己要重启的服务，再决定是否停止。不要用 `killall python`。

```bash
free -h
df -h /
```

104 采集时 swap 已满、可用内存大约 13 GiB。35 根分区大约 93%。这两项没有在采集当天做清理，所以本文不给一条“已经验证过的清理命令”。空间或内存明显不够时，先处理本机其他数据，再下载模型。

```bash
conda --version
```

104 预期是 Conda 25.11.1，35 预期是 25.1.1。两台机器采集时已经安装好 Miniconda，这次没有重装。一台真正空白的机器需要先安装 Miniconda，再创建后面的环境。官方安装包和安装说明在 [Miniconda 文档](https://www.anaconda.com/docs/getting-started/miniconda/install)。安装器本身没有在 104 或 35 上重新执行过。

### 为什么分成多个 Conda 环境

Conda 环境是一套独立的 Python 和依赖。`minimax-h3` 使用 Python 3.12 和 PyTorch 2.10，`minimax-h3-image` 使用 Python 3.11 和 PyTorch 2.9，`minimax-music3` 使用 PyTorch 2.7。混在一个环境里，后一次 `pip install` 会换掉前一次的 PyTorch，ComfyUI 版本也会对不上。

下载工具再单独放一个环境，是为了不把 `modelscope` 装进推理环境。104 上这个环境叫 `model-download`。

下面这段是按现网环境名整理的创建方式，采集当天没有新建环境。

```bash
conda create -n model-download python=3.11 -y
conda activate model-download
pip install -U modelscope huggingface_hub
```

国内机器优先用 ModelScope。PyPI 可以走清华源：

```bash
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple modelscope
```

特定的 Hugging Face 镜像地址，这次没有做连通性验证，所以不写成必选步骤。GitHub 如果克隆失败，就在能访问的机器上 `clone` 并 `checkout` 到同一标签，再把目录上传到服务器。

### 目录先建好

在 104 上：

```bash
mkdir -p ~/ai-services
```

在 35 上同样执行这一条。三个 ComfyUI 各自拥有完整目录，权重不要交叉摆放。104 的 Video 目录里曾经发现过 Music3 权重残留，那不是 Video 运行所需要的文件。

下载完成后用文件大小核对，不要只看文件名：

```bash
stat -c '%n %s' models/diffusion_models/你刚下载的文件.safetensors
```

`%s` 是字节数。后文每个必需文件都给出了现网字节数。差很多时，多半是下成了另一种量化，或者文件不完整。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="h3-video"></a>

## 第五章 MiniMax H3 Video 部署

Video 跑在 104 的 GPU0。它负责三种 5 秒左右的视频：只写文字（T2V）、给一张参考图（I2V）、给首帧和末帧（FLF）。已复核的样本都是 608×352、H.264 视频加 AAC 音频、时长大约 5.17 秒。接口里的 `768P` 会在响应头里标明实际分辨率仍是 `608x352`。

### 现网已经在用的环境

| 项 | 值 |
| --- | --- |
| 目录 | `/home/bj-ai/ai-services/minimax-h3/ComfyUI` |
| Python | `/home/bj-ai/miniconda3/envs/minimax-h3/bin/python` |
| 端口 / GPU | 8189 / GPU0 |
| 节点 | `custom_nodes/minimax-h3-fp16-exact-star7`，以及 ComfyUI 自带的 `websocket_image_save.py` |

`minimax-h3-fp16-exact-star7` 的上游仓库地址没有留在素材里。空机器可以装到 ComfyUI 和权重，但在补齐同一份节点之前，不要认为工作流已经能跑。本文不编造一条克隆地址。

### 对齐现网版本

以下安装顺序按标签 `v0.38.0` 和 `torch==2.10.0+cu128` 整理，**没有在空白机器上整段复跑**。

```bash
conda create -n minimax-h3 python=3.12 -y
conda activate minimax-h3
```

`python -V` 应显示 3.12。现网精确版本是 3.12.15，新环境的小版本可能略有差别。

```bash
mkdir -p ~/ai-services/minimax-h3
cd ~/ai-services/minimax-h3
git clone https://github.com/comfyanonymous/ComfyUI.git
cd ComfyUI
git checkout v0.38.0
git describe --tags
```

预期标签是 `v0.38.0`。不要随后执行 `git pull` 把目录更新成最新主分支。

```bash
pip install torch==2.10.0 torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
```

然后确认包，而不是看 `nvidia-smi`：

```bash
python -c 'import torch; print(torch.__version__, torch.cuda.is_available())'
```

预期版本字符串里带 `2.10.0` 和 `cu128`，并且 `True`。如果是 `False`，先停在这里看驱动是不是能被这个用户使用，不要继续装 ComfyUI。

```bash
pip install -r requirements.txt
```

### 权重放进 models

仓库是 [Comfy-Org/MiniMax-H3](https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3)。现网工作流用的是 fp8 scaled 和 NVFP4，不要改去下载最大的 bf16。五项合计大约 41 GiB。下载命令按文件名和现网大小整理，当天没有重新下载。

在 `model-download` 环境里，把 `DEST` 指到这套 ComfyUI 的 `models` 目录。

```bash
conda activate model-download
export MS_MODEL=Comfy-Org/MiniMax-H3
export DEST=/home/bj-ai/ai-services/minimax-h3/ComfyUI/models
```

然后一次下一个文件。失败时能看清是哪一个中断。

```bash
modelscope download --model "$MS_MODEL" \
  diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  vae/minimax_h3_video_vae_fp16.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  vae/minimax_h3_audio_vae_fp32.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors \
  --local_dir "$DEST"
```

| 相对路径 | 现网字节数 | 作用 |
| --- | --- | --- |
| `diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors` | 20958205608 | 扩散主模型 |
| `text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 15687142551 | 文本编码器 |
| `vae/minimax_h3_video_vae_fp16.safetensors` | 5207808496 | 视频 VAE |
| `vae/minimax_h3_audio_vae_fp32.safetensors` | 605254808 | 音频 VAE |
| `loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors` | 1956192992 | 现网工作流使用的 Turbo LoRA |

有的说明文字会提到 `int8_convrot`。现网 T2V 用的是表里的 fp8 scaled 和 fp16 VAE。以工作流里实际选中的文件名为准。

ModelScope 不可用时，同一相对路径可以用 Hugging Face 仓库 `Comfy-Org/MiniMax-H3` 下载，再放进相同子目录。

### 按现网参数启动

现网进程和 `start-h3.sh` 一致。脚本在前台运行，终端会一直被它占用。缓存目录指向服务自己的家目录，并打开 Hugging Face 离线变量，避免运行时再去联网拉文件。

```bash
mkdir -p ~/ai-services/minimax-h3/{logs,cache/huggingface,cache/xdg,cache/torch,scripts}
```

启动前确认 GPU0 没有别的占用：

```bash
nvidia-smi
```

然后：

```bash
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate minimax-h3
export CUDA_DEVICE_ORDER=PCI_BUS_ID
export CUDA_VISIBLE_DEVICES=0
cd ~/ai-services/minimax-h3/ComfyUI
python -u main.py --listen 0.0.0.0 --port 8189 \
  --lowvram --reserve-vram 2 --disable-pinned-memory
```

这几个参数的含义是：`--listen 0.0.0.0` 允许局域网访问；`--port 8189` 固定视频端口；`--lowvram` 让 ComfyUI 在 22 GB 卡上把暂时不用的权重移出显存；`--reserve-vram 2` 预留大约 2 GB；`--disable-pinned-memory` 与现网进程一致。`CUDA_DEVICE_ORDER=PCI_BUS_ID` 让 0 号设备按 PCI 顺序对应上一章的 GPU0。

`--lowvram` 在 Video 上是正在使用的参数。Music3 那一章不要抄这个参数。

另开一个终端检查：

```bash
ss -lntp | grep 8189
curl -sS http://127.0.0.1:8189/system_stats
```

`ss` 应看到 `8189` 处于 LISTEN。`system_stats` 的 JSON 里应有 ComfyUI `0.38.0`。浏览器打开 `http://192.168.10.104:8189`。

历史脚本 [start-h3.sh](../../myblog/source/downloads/minimax-multimodal/scripts/start-h3.sh) 就是上面这组环境变量加 `nice`/`ionice`。它没有配套的、已经在服务器上使用过的 stop 脚本。

### 导入工作流并对照样本

把 UI JSON 拖进 ComfyUI 页面。三份都在：

- [T2V](../../myblog/source/downloads/minimax-multimodal/workflows/h3-video/MiniMax-H3-RTX2080Ti-GPU0-T2V.json)
- [I2V](../../myblog/source/downloads/minimax-multimodal/workflows/h3-video/MiniMax-H3-RTX2080Ti-GPU0-I2V.json)
- [FLF](../../myblog/source/downloads/minimax-multimodal/workflows/h3-video/MiniMax-H3-RTX2080Ti-GPU0-FLF.json)

`t2v_api.json`、`i2v_api.json`、`flf_api.json` 留给第八章的 API，不要当作界面工作流导入。

下面这张图是根据 T2V 的真实 JSON 画出来的节点关系，不是把 ComfyUI 窗口缩到一屏后的实机截图。采集时打开 8189 得到的画面主要是加载闪屏，看不清全部节点，所以不用那张图冒充工作流。

![根据 T2V 工作流 JSON 绘制的节点关系](../../myblog/source/img/minimax-multimodal/h3-video-workflow.png)

页面里队列跑通后，输出视频出现在该 ComfyUI 的 `output/`。已有验收样本的规格是 608×352、约 5.17 秒。样本本身放在第十一章，避免在这里和验收各放一遍相同文件。

如果 `system_stats` 连不上，先看三件事：Conda 是不是 `minimax-h3`，8189 是不是被别的进程占用，GPU0 是不是已经 OOM。节点目录缺失时，ComfyUI 能打开，但工作流里的 MiniMax 节点会报找不到类型。这种情况先补节点，不要改驱动版本来试。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="h3-image"></a>

## 第六章 MiniMax H3 Image 部署

Image 使用 104 的 GPU2 和另一套更新的 ComfyUI。它和 Video 分开，是因为 Python、PyTorch、ComfyUI 小版本和显存都不能共用。

### 现网进程

| 项 | 值 |
| --- | --- |
| 目录 | `/home/bj-ai/ai-services/minimax-h3-image/ComfyUI` |
| Conda | `minimax-h3-image`，Python 3.11.18，PyTorch 2.9.1+cu128 |
| ComfyUI | 0.45.0 |
| 端口 / GPU | 8190 / `CUDA_VISIBLE_DEVICES=2` |
| 额外业务节点 | 没有。只有示例节点和 `websocket_image_save.py` |
| 启动参数 | `--lowvram --reserve-vram 2` |

Image 没有一份已经在服务器 `scripts/` 里用过的启动脚本。上面的参数来自 2026-12-14 仍在跑的进程。素材包里的 `ref-h3-image-start.sh` 是按这个进程整理的参考脚本，只做过 `bash -n`，没有实际执行。

### 对齐现网版本

同样是反推步骤，没有在空机器上整段复跑。

```bash
conda create -n minimax-h3-image python=3.11 -y
conda activate minimax-h3-image
mkdir -p ~/ai-services/minimax-h3-image
cd ~/ai-services/minimax-h3-image
git clone https://github.com/comfyanonymous/ComfyUI.git
cd ComfyUI
git checkout v0.45.0
```

```bash
pip install torch==2.9.1 torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
python -c 'import torch; print(torch.__version__, torch.cuda.is_available())'
pip install -r requirements.txt
```

预期版本带 `2.9.1` 和 `cu128`，CUDA 可用。

### 权重

仓库是 [Comfy-Org/MiniMax-H3-Image](https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3-Image)。四项大约 34 GiB。

```bash
conda activate model-download
export MS_MODEL=Comfy-Org/MiniMax-H3-Image
export DEST=/home/bj-ai/ai-services/minimax-h3-image/ComfyUI/models
```

```bash
modelscope download --model "$MS_MODEL" \
  diffusion_models/minimax_h3_image_pruned_w4a8.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  text_encoders/qwen3.5_9b_w4a8_gptq.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  vae/minimax_h3_image_vae_fp16.safetensors \
  --local_dir "$DEST"
```

| 相对路径 | 现网字节数 | 作用 |
| --- | --- | --- |
| `diffusion_models/minimax_h3_image_pruned_w4a8.safetensors` | 12549794530 | UNET，w4a8 |
| `text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 15687142551 | 视觉/文本编码器 |
| `text_encoders/qwen3.5_9b_w4a8_gptq.safetensors` | 7343591088 | 描述用文本编码器 |
| `vae/minimax_h3_image_vae_fp16.safetensors` | 1168505312 | 图像 VAE |

### 启动

```bash
source "$(conda info --base)/etc/profile.d/conda.sh"
conda activate minimax-h3-image
export CUDA_DEVICE_ORDER=PCI_BUS_ID
export CUDA_VISIBLE_DEVICES=2
cd ~/ai-services/minimax-h3-image/ComfyUI
python -u main.py --listen 0.0.0.0 --port 8190 --lowvram --reserve-vram 2
```

这里的 `CUDA_VISIBLE_DEVICES=2` 必须是 2。写成 0 会和 Video 抢同一张卡。

```bash
curl -sS http://127.0.0.1:8190/system_stats
```

预期 JSON 里的 ComfyUI 版本是 `0.45.0`。浏览器访问 `http://192.168.10.104:8190`。

参考脚本（未在采集当天执行）：[ref-h3-image-start.sh](../../myblog/source/downloads/minimax-multimodal/scripts/ref-h3-image-start.sh)、[ref-h3-image-stop.sh](../../myblog/source/downloads/minimax-multimodal/scripts/ref-h3-image-stop.sh)。

### 1MP 和 4MP 工作流

界面工作流：

- 1024 使用 [1mp_clean_v2](../../myblog/source/downloads/minimax-multimodal/workflows/h3-image/minimax_h3_image_t2i_pytorch_attention_1mp_clean_v2.json)
- 2048 使用 [4mp_clean_v2_fixed](../../myblog/source/downloads/minimax-multimodal/workflows/h3-image/minimax_h3_image_t2i_pytorch_attention_4mp_clean_v2_fixed.json)

同目录还有一份不带 `fixed` 的 4MP JSON。现网推荐导入的是 `fixed` 这一份。两份之间具体改了哪个节点，素材没有单独的差异说明。

两份工作流都把注意力后端设为 **pytorch attention**。这是现网 JSON 里的选项，部署时保持这个值。

![根据 1MP 工作流 JSON 绘制的节点关系](../../myblog/source/img/minimax-multimodal/h3-image-1mp-workflow.png)

![根据 4MP 工作流 JSON 绘制的节点关系](../../myblog/source/img/minimax-multimodal/h3-image-4mp-workflow.png)

采集时 GPU2 上这个进程大约占用 18430 MiB。1024 和 2048 各自的生成秒数没有留在素材里，这里不补一个估计值。第十一章有两张已经复核分辨率的图：1024×1024 和 2048×2048。

`t2i_1mp_api.json` 和 `t2i_4mp_api.json` 是 API 格式。Inference API 只接受 `1024x1024` 和 `2048x2048` 这两种 `size`。

如果启动日志里看到 `comfy_kitchen` 探测了 cuda、triton 等后端，那是现网日志里的 INFO，不是一份已经定位的报错。不要据此改驱动。和 `detect_k_anchor` 相关的记录见第十二章。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="music3"></a>

## 第七章 MiniMax Music3 部署

Music3 不放在 104 的空闲 GPU1 上，而是跑在 35 的唯一一张 RTX 2080 Ti 上。104 的 API 通过局域网访问 `http://192.168.10.35:8191`。

### 现网进程

进程从 2026-12-03 14:23 起一直以这组参数运行，2026-12-14 仍在监听。日志里的显存状态是 `NORMAL_VRAM`。命令行里**没有** `--lowvram`，也**没有** `--normalvram`。

| 项 | 值 |
| --- | --- |
| 目录 | `/home/andy/ai-services/minimax-music3/ComfyUI` |
| Conda | `/mnt/data/miniconda3/envs/minimax-music3` |
| Python / PyTorch | 3.11.18 / 2.7.1+cu118 |
| 约束文件 | `torch==2.7.1`，`torchvision==0.22.1`，`torchaudio==2.7.1` |
| ComfyUI | 0.33.0 |
| 端口 | 8191 |
| 启动参数 | `--disable-dynamic-vram --disable-async-offload` |

项目根目录下没有一份已经在用的正式 start/stop 脚本。`comfyui.pid` 里的进程号和当天真实 PID 不一致，那个 pid 文件是过期的，不能拿来发信号。

`--disable-dynamic-vram` 关闭 ComfyUI 按步骤来回搬显存。`--disable-async-offload` 关闭异步卸载。这两个参数是现网命令行的一部分。`--lowvram` 在 Video 和 Image 上是有效配置，在 Music3 上不要先试一遍失败参数再改回来。完整的失败过程没有还原，见第十二章。

### 对齐现网版本

以下步骤没有在空的 35 上复跑。Conda 装在数据盘，激活前先载入那一份，而不是假设它在默认的 `~/miniconda3`。

```bash
source /mnt/data/miniconda3/etc/profile.d/conda.sh
conda create -n minimax-music3 python=3.11 -y
conda activate minimax-music3
mkdir -p ~/ai-services/minimax-music3
cd ~/ai-services/minimax-music3
git clone https://github.com/comfyanonymous/ComfyUI.git
cd ComfyUI
git checkout v0.33.0
```

```bash
pip install torch==2.7.1 torchvision==0.22.1 torchaudio==2.7.1 \
  --index-url https://download.pytorch.org/whl/cu118
python -c 'import torch; print(torch.__version__, torch.cuda.is_available())'
pip install -r requirements.txt
```

预期是 `2.7.1+cu118`，并且 CUDA 可用。不要为了和 104 对齐改成 `cu128`。35 的驱动是 550.120，现网能跑的是这套 `cu118`。

### 三个权重

仓库是 [Comfy-Org/MiniMax-Music-3](https://www.modelscope.cn/models/Comfy-Org/MiniMax-Music-3)。只需要 INT8 ConvRot 这一组，大约 11.1 GiB。fp16 / fp32 变体不是现网文件。

```bash
conda activate model-download
export MS_MODEL=Comfy-Org/MiniMax-Music-3
export DEST=/home/andy/ai-services/minimax-music3/ComfyUI/models
```

```bash
modelscope download --model "$MS_MODEL" \
  diffusion_models/minimax_music3_dit_int8_convrot.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors \
  --local_dir "$DEST"
```

```bash
modelscope download --model "$MS_MODEL" \
  vae/minimax_music3_dav.safetensors \
  --local_dir "$DEST"
```

| 相对路径 | 现网字节数 | 角色 |
| --- | --- | --- |
| `diffusion_models/minimax_music3_dit_int8_convrot.safetensors` | 2502161682 | INT8 ConvRot DiT |
| `text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors` | 9196611886 | INT8 文本编码器 |
| `vae/minimax_music3_dav.safetensors` | 216696128 | DAV / VAE |

### 启动

```bash
source /mnt/data/miniconda3/etc/profile.d/conda.sh
conda activate minimax-music3
cd ~/ai-services/minimax-music3/ComfyUI
python -u main.py --listen 0.0.0.0 --port 8191 \
  --disable-dynamic-vram --disable-async-offload
```

```bash
curl -sS http://127.0.0.1:8191/system_stats
```

预期能返回 JSON，ComfyUI 版本 `0.33.0`。从 104 上再测一次局域网：

```bash
curl -sS -o /dev/null -w "%{http_code}\n" --connect-timeout 3 \
  http://192.168.10.35:8191/system_stats
```

预期 HTTP 200。104 访问不到 8191 时，Studio 里的音乐会在健康检查里变成不可用，图片和视频仍可以正常。

参考脚本只做过语法检查：[ref-music3-start.sh](../../myblog/source/downloads/minimax-multimodal/scripts/ref-music3-start.sh)、[ref-music3-stop.sh](../../myblog/source/downloads/minimax-multimodal/scripts/ref-music3-stop.sh)。

### 工作流

35 上的 API 工作流是 [minimax_music3_t2m_api.json](../../myblog/source/downloads/minimax-multimodal/workflows/music3/minimax_music3_t2m_api.json)。界面用的是 [这份 UI JSON](../../myblog/source/downloads/minimax-multimodal/workflows/music3/minimax-music-3-text-to-music-04479f67187d.json)。

图里是一次文生音乐，不是多段续写。加载三个权重，文本节点接收描述、歌词和 `max_duration`，采样器 30 步、CFG 1.7、`euler/simple`，解码走分块分支，最后保存 MP3。提交时 API 只会改五个字段：描述、歌词、`max_duration`、种子和文件名前缀。

![根据 Music3 工作流 JSON 绘制的节点关系](../../myblog/source/img/minimax-multimodal/music3-workflow.png)

日志里单次提示词大约要 5 到 11 分钟。这个范围来自日志观察，没有和每一次的时长参数逐条对上。

已复核的音频见第十一章：约 60 秒、约 15 秒、约 13.5 秒，都是 44100 Hz 立体声 MP3。

<a id="music3-duration"></a>

### 完整歌曲时长的真实状态

页面和后续代码里有“短片段 / 完整歌曲”的字段，现网成片没有证明目标时长一定生成得出来。分三层看。

**已经在验收记录里跑通的，是短时长。** 2026-12-01 的技术验收结论是 PASS，范围包括 1024 图片、文生视频，以及 `max_duration=15` 的 Music3。那次轮询大约观察了 360 秒，成片大约 15 秒。当时 104 上已验收的 API 提交是 `14f863761a38df3fd8a79902dea2791d0ef37712`。仓库说明写明，后来的 v1.1.0 发布提交当时还没有部署到这台机器。

**契约里把时长定义成预算，不是成片保证。** 后续实现约定：

| 模式 | `target_duration_seconds` | 写进节点的 `max_duration` |
| --- | --- | --- |
| `clip` | 只能是 15、30、60 | 15.0、30.0、60.0 |
| `full_song` | 180 到 300 的整数，含两端 | 原样写成同值浮点数，不会一律改成 300 |
| 旧客户端 | 不传上面两个字段，只传 `max_duration` | 0.04 到 360.0 |

`duration_mode` 和 `target_duration_seconds` 必须同时出现。两个新字段和 `max_duration` 归一化之后不一致，返回 422。节点内部仍按 `round(max_duration * 25)` 估算帧数，上限 9000 帧，也就是 360 秒这条上限的来源。服务不把帧数当作请求字段。

实际秒数来自生成后的 MP3，字段名是 `actual_duration_seconds`。读取时用 Python 标准库扫 MPEG 帧：先跳过 ID3v2；如果第一帧带 `Xing` 或 `Info` 总帧数，只有声明帧数和实际扫到的完整帧数一致时才采用；不一致、读不到完整帧，或者解析出错，字段就是 `null`。任务仍然可以是 `succeeded`。服务不补静音，不截断，也不把目标秒数抄进这个字段。

Studio 页面把目标时长和实测时长分开显示。实测为 `null` 时显示“实际时长未能读取”，播放和下载仍然可以有。代码里没有“明显短于目标就算失败”的判断。

**还没有被真实生成证明的部分：**

- 2026-12-08，浏览器已经发出 `duration_mode` 和 `target_duration_seconds`，104 上当时处理 `/api/generate/music` 的 Python 仍只允许旧字段，返回 422，消息是“请求包含不支持的字段。”请求没有进入 8090。后来的本地代码把这两个字段放进了白名单。这次 422 的现场没有在当天重新部署验证。
- 2026-12-08 的 Studio 验收明确写了：15 秒、180 秒、240 秒、300 秒都没有向 104 提交。
- 2026-12-09 前后的审计记录里，一次 `max_duration=180` 的成片大约 28 秒。同一次审查认为工作流只有一张图、一次采样、一段 MP3，没有续写节点。本地代码不能证明 104 上的节点会按目标长度生成到底。
- 2026-12-14 的音乐工作台截图里能看到 15/30/60 和完整歌曲选项。同一天没有新的 180 到 300 秒成片。素材包里的三首 MP3 仍是约 13.5 秒、15 秒和 60 秒。

因此本文把 15 到 60 秒当作可以按现网复现的路径。完整歌曲按钮和 API 字段可以按契约理解，不能写成“选择 240 秒就会得到大约 240 秒的歌曲”。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="inference-api"></a>

## 第八章 Inference API 部署

Inference API 是 104 上的任务服务，仓库是 [multimodal-inference-api](https://github.com/Garden12138/multimodal-inference-api)。它调用三套 ComfyUI，自己不加载模型。数据库是目录里的 SQLite 文件 `data/inference.db`，不需要单独安装 MySQL。

这里有两套启动方式，必须看你面对的是哪一种。

| 场景 | Python | 怎么启动 |
| --- | --- | --- |
| 104 上已经在跑的服务 | Conda `multimodal-inference-api`，Python 3.11.18 | `python -m inference.runtime` |
| 仓库脚本的首次安装 | 检出目录里的 `.venv` | `bash scripts/install.sh` 然后 `bash scripts/start.sh` |

2026-12-14 的 8090 进程是 Conda 这一套。`scripts/start.sh` 如果发现没有 `.venv` 会直接退出；如果 8090 已经被占用，它也退出，并且不会杀掉现有进程。不要在现网机器上为了“跟 README”再跑一次 `start.sh` 去替换正在服务的进程。

已验收、并且文档写明当时仍对应 104 运行代码的提交是 `14f863761a38df3fd8a79902dea2791d0ef37712`。v1.0.0 只有图片和视频。包含 Music3 短时长验收的是这个提交。之后仓库 README 里的 v1.1.0 发布提交，在那份说明里还没有部署到 104。克隆之后请核对 `git rev-parse HEAD`，不要默认最新 `main` 就是这台机器正在跑的代码。

### 首次安装时脚本会做什么

`bash scripts/install.sh` 面向新目录里的 `.venv`。它安装 `requirements.txt`，只在没有 `.env` 时从示例生成密钥，把 `.env` 设为 `600`、`data/` 设为 `700`。它不覆盖已有 `.env`，不下载模型，不重启 ComfyUI，也不启动 systemd。

示例配置见仓库 `.env.example`。至少这些项要改成部署值，密钥自己生成，不要复用到日志：

```dotenv
INFERENCE_API_KEY=<INFERENCE_API_KEY>
INFERENCE_ALLOWED_CIDRS=127.0.0.1/32,::1/128,192.168.10.90/32
INFERENCE_PUBLIC_BASE_URL=http://192.168.10.104:8090
INFERENCE_HOST=0.0.0.0
INFERENCE_PORT=8090
VIDEO_ALLOW_RESOLUTION_FALLBACK=1
IMAGE_COMFYUI_BASE_URL=http://127.0.0.1:8190
VIDEO_COMFYUI_BASE_URL=http://127.0.0.1:8189
MUSIC_COMFYUI_BASE_URL=http://192.168.10.35:8191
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

上表是 2026-12-14 从 104 的 `.env` 白名单里读到的实际值，不是示例文件的默认值。示例文件把音乐地址写成 `127.0.0.1:8191`，并把音乐超时示例写成别的数字；现网音乐在 35 上，超时是 5400 秒。CIDR 里的 `192.168.10.90/32` 是当时允许的一台内网机器。换环境时改成你自己的来源地址。空的 CIDR 会拒绝所有来源。

`VIDEO_ALLOW_RESOLUTION_FALLBACK=1` 才允许请求体里的 `resolution` 写 `768P`。实际输出仍是 `608x352`，响应头 `X-H3-Native-Resolution` 会写明这一点。

密钥只认 `INFERENCE_API_KEY`。旧名字 `H3_MINIMAX_API_KEY` 只有在主键为空时才生效。两个都写了，运行中用的是主键。

```bash
chmod 600 .env
```

`.venv` 方式的启动脚本会检查这个权限，不是 `600` 或 `400` 就拒绝启动。

### 104 现网这种 Conda 启动

确认 8090 没有被别的程序占用，并且三个 ComfyUI 已经按前面的章节监听。不要先停 Studio。

```bash
conda activate multimodal-inference-api
cd ~/ai-services/multimodal-inference-api
mkdir -p data/logs
nohup "$CONDA_PREFIX/bin/python" -m inference.runtime \
  >> data/logs/inference.log 2>&1 &
echo $! > data/inference.pid
```

这条命令写在部署说明里，并和现网模块名一致。2026-12-14 的采集没有执行它，因为进程已经在跑。

检查：

```bash
curl -sS http://127.0.0.1:8090/healthz
```

预期正文是 `{"status":"ok"}`。

```bash
curl -sS -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8090/v1/health
```

不带密钥时预期 `401`。这表示路由存在并且要求 Bearer，不是服务宕机。

带密钥的检查（把占位符换成你自己的密钥，不要把命令行历史同步到公开日志）：

```bash
curl -sS http://127.0.0.1:8090/v1/health \
  -H "Authorization: Bearer <INFERENCE_API_KEY>"
```

2026-12-14 的只读采集没有使用密钥，所以没有留下这份 200 响应的正文。Studio 当天的 `/api/health` 已经显示 image、video、music 都是 `ok`，说明 Studio 持有的密钥当时能问到这三路。

`.venv` 安装对应的脚本是 [inference-start.sh](../../myblog/source/downloads/minimax-multimodal/scripts/inference-start.sh)、[inference-status.sh](../../myblog/source/downloads/minimax-multimodal/scripts/inference-status.sh) 和 [inference-stop.sh](../../myblog/source/downloads/minimax-multimodal/scripts/inference-stop.sh)。`stop.sh` 只向本目录 pid 文件里的进程发送 `SIGTERM`，不用 `SIGKILL`。

### 三个任务接口

除 `GET /healthz` 外，创建和查询都要：

```http
Authorization: Bearer <INFERENCE_API_KEY>
Content-Type: application/json
```

调用方 IP 还要落在 `INFERENCE_ALLOWED_CIDRS` 里。

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | `/v1/images/generations` | 创建图片任务，HTTP 202 |
| GET | `/v1/images/generations/{task_id}` | 查询图片 |
| POST | `/v2/video_generation` | 创建视频任务 |
| GET | `/v2/query/video_generation/{task_id}` | 查询视频 |
| POST | `/v1/music/generations` | 创建音乐任务，HTTP 202 |
| GET | `/v1/music/generations/{task_id}` | 查询音乐 |
| GET | `/v1/files/{asset_id}` | 下载图片或 MP3。Bearer 或未过期签名 |
| GET | `/v2/files/{task_id}` | 下载视频，必须带未过期签名 |

图片体只需要模型和尺寸。`size` 只能是 `1024x1024` 或 `2048x2048`。`prompt` 去掉首尾空白后是 1 到 4000 个字符。未知字段会 422。

```json
{"model":"MiniMax-H3-Image","prompt":"A cinematic mountain lake at sunrise","size":"1024x1024"}
```

视频的 `duration` 只能是整数 `5`。文生视频的 `ratio` 是 `16:9`。图生和首尾帧可以是 `adaptive`、`16:9` 或省略。图片内容只接受 png、jpeg、webp 的 data URL。可以只有首帧，不能只有末帧。

```json
{
  "model": "MiniMax-H3",
  "content": [{"type": "text", "text": "A cinematic scene"}],
  "resolution": "768P",
  "duration": 5,
  "ratio": "16:9"
}
```

音乐的短片段沿用已经验收过的语义：

```json
{
  "model": "MiniMax-Music3",
  "caption": "warm Rhodes piano and dusty drums",
  "lyrics": "",
  "duration_mode": "clip",
  "target_duration_seconds": 15
}
```

如果 104 上的代码仍是只接受 `max_duration` 的那一版，这个新字段体会 422。那时改为只传 `max_duration`：

```json
{
  "model": "MiniMax-Music3",
  "caption": "warm Rhodes piano and dusty drums",
  "lyrics": "",
  "max_duration": 15
}
```

创建成功只表示入队。状态从 `queued` 到 `submitting`、`running`，结束于 `succeeded`、`failed` 或 `needs_review`。`needs_review` 表示不能确定上游有没有接住这次提交，不要用同一输入自动再创建一次。超时的错误码是 `PROVIDER_TIMEOUT`。

轮询时看状态，不要用固定的 `sleep 10` 判断成败。图片轮询间隔配置是 3 秒，视频和音乐是 5 秒。音乐单次 ComfyUI HTTP 超时在文档里是 120 秒，这是一次 HTTP 的上限，不是整首歌的生成时间。

有 `queued`、`submitting` 或 `running` 任务时，不要为了改配置停 API。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="studio"></a>

## 第九章 MiniMax Creative Studio 部署

Studio 是普通用户打开的网站，仓库是 [multimodal-creative-studio](https://github.com/Garden12138/multimodal-creative-studio)。它只访问 Inference API。浏览器看不到 API 密钥，也不应该去连 8189、8190 或 8191。

### 现网进程

| 项 | 2026-12-14 核对到的值 |
| --- | --- |
| 目录 | `/home/bj-ai/ai-services/multimodal-creative-studio` |
| Conda | `h3-video-studio`，Python 3.12.16，没有装 PyTorch |
| 命令 | `python -m uvicorn app:app --host 0.0.0.0 --port 8088 --workers 1` |
| 启动时间 | 2026-12-08 14:54:53 |
| 上游 | `INFERENCE_API_BASE_URL=http://127.0.0.1:8090` |
| 注册 | `STUDIO_REGISTRATION_ENABLED=true` |
| 会话 | 604800 秒，也就是 7 天 |
| Cookie | `STUDIO_COOKIE_SECURE=false`，因为当前站点是局域网 HTTP |
| 用户库 | SQLite。路径为空时用默认的 `data/studio-users.sqlite3` |

运行中的 Studio 提交号没有写进 2026-12-14 的素材摘要。部署文档里出现过 `feature/user-auth-history`，也出现过更早的接入分支。那些是文档中的检出记录，不能代替一次 `git rev-parse`。空机器克隆后，先在测试端口确认 `/api/health`，再替换 8088。

`STUDIO_COOKIE_SECURE=false` 的含义是 Cookie 可以在 HTTP 上发送。这和当前内网地址匹配。如果以后改成公网 HTTPS，再把这项改成 `true`。这是配置项的含义，不是已经做过的切换。

### 配置和启动

不要把 Studio 放进 ComfyUI 目录，也不要使用 Miniconda base 的 `python3`，更不要使用仓库里过期的 `.venv`。解释器固定成：

```bash
export STUDIO_PYTHON="$HOME/miniconda3/envs/h3-video-studio/bin/python"
test -x "$STUDIO_PYTHON"
"$STUDIO_PYTHON" -c 'import fastapi,uvicorn,requests,multipart,PIL,httpx; print("python-ok")'
```

必须打印 `python-ok`。失败时补这个环境里的依赖，不要改用另一个 Python。

`.env` 里 Studio 需要和 8090 相同的密钥。复制时不要把密钥打印到终端。写完后：

```bash
chmod 600 .env
```

非秘密项的现网值是：

```dotenv
STUDIO_HOST=0.0.0.0
STUDIO_PORT=8088
INFERENCE_API_BASE_URL=http://127.0.0.1:8090
INFERENCE_API_KEY=<与 8090 相同的密钥>
STUDIO_REGISTRATION_ENABLED=true
STUDIO_SESSION_TTL_SECONDS=604800
STUDIO_COOKIE_SECURE=false
```

仓库里的启动脚本只管理 8088。它会探测 8090、8189、8190，但不会启动或停止它们。正式启动前可以先做不改进程的检查：

```bash
STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh --dry-run
```

确认输出没有要求你停掉 ComfyUI 之后：

```bash
STUDIO_PYTHON="$STUDIO_PYTHON" ./scripts/start.sh
```

脚本成功时会请求本机 `/api/health`。也可以手动看：

```bash
curl -sS http://127.0.0.1:8088/api/health
```

2026-12-14 的结果是：

```json
{"web":"ok","inference":"ok","providers":{"image":{"status":"ok"},"video":{"status":"ok"},"music":{"status":"ok"}}}
```

`/healthz` 在 Studio 上是 404，那个路径属于 Inference API。`/docs` 返回 200，Swagger 标题是 Multimodal Creative Studio 0.1.0。

现网这条 uvicorn 命令是进程本身的命令行。脚本是在此之上的管理入口，二者不要理解成两套不同的网站。脚本副本：[studio-start.sh](../../myblog/source/downloads/minimax-multimodal/scripts/studio-start.sh)、[studio-lib.sh](../../myblog/source/downloads/minimax-multimodal/scripts/studio-lib.sh)、[studio-status.sh](../../myblog/source/downloads/minimax-multimodal/scripts/studio-status.sh)、[studio-stop.sh](../../myblog/source/downloads/minimax-multimodal/scripts/studio-stop.sh)。

### 浏览器里怎么用

打开 `http://192.168.10.104:8088`。未登录时是登录页。注册打开时可以建账号，会话保持 7 天。

![Studio 登录页](../../myblog/source/img/minimax-multimodal/studio-login.png)

图片工作台写提示词，选择 1024×1024 或更高一档，提交后在同一页看到结果。下图是 2026-12-14 登录后的真实工作台，浏览器地址栏和用户名已经去掉。

![图片工作台](../../myblog/source/img/minimax-multimodal/studio-image.png)

视频工作台有三种入口。文生视频选择约 5 秒并显示结果：

![文生视频工作台和结果](../../myblog/source/img/minimax-multimodal/studio-video-t2v.png)

图生视频有参考图上传区：

![图生视频的参考图入口](../../myblog/source/img/minimax-multimodal/studio-video-i2v.png)

首尾帧模式同时有首帧和末帧：

![首尾帧视频工作台](../../myblog/source/img/minimax-multimodal/studio-video-flf.png)

音乐工作台有描述、曲风和歌词，以及 15/30/60 秒和完整歌曲选项。截图证明这些控件当时出现在页面上。它不证明长歌曲已经生成到目标时长。

![音乐工作台](../../myblog/source/img/minimax-multimodal/studio-music.png)

已有结果可以在页面里播放并下载 MP3。实测时长和目标时长是两行信息。

![音乐播放和下载](../../myblog/source/img/minimax-multimodal/studio-music-player.png)

历史按当前账号分开。下面是图片历史和视频历史。音乐历史那张截图和上面的音乐工作台是同一张图，这里不再放第二次。

![当前账号的图片历史](../../myblog/source/img/minimax-multimodal/studio-history-image.png)

![当前账号的视频历史](../../myblog/source/img/minimax-multimodal/studio-history-video.png)

删除一条 Studio 历史，只删除这个账号库里的记录。ComfyUI 的 `output/` 和 Inference API 的 `data/outputs` 不会因此被删掉。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="operations"></a>

## 第十章 服务管理与重启

五个服务互相独立。重启 Studio 不会重载模型。重启 API 不会重启三套 ComfyUI。反过来也一样。8089 不在这张表里。

采集当天没有执行启动、停止或重启。下面的检查命令是只读的；停止命令来自现有脚本的规则，执行前仍要先看 cmdline。

### 看端口和进程

在 104 上：

```bash
ss -lntp | grep -E '8088|8089|8090|8189|8190' || true
```

预期 8088、8090、8189、8190 都在 LISTEN，8089 没有输出。

在 35 上：

```bash
ss -lntp | grep 8191 || true
```

看到 PID 之后，先核对命令行和工作目录，再决定它是不是你要操作的那个进程：

```bash
ps -fp <PID>
tr '\0' ' ' < /proc/<PID>/cmdline
echo
readlink -f /proc/<PID>/cwd
```

Video 的工作目录应包含 `minimax-h3/ComfyUI`，且不是 `minimax-h3-image`。Image 应包含 `minimax-h3-image/ComfyUI`。Music3 应包含 `minimax-music3/ComfyUI`。API 的命令行应包含 `inference.runtime`。Studio 的命令行应包含 `uvicorn app:app` 和 `8088`。

### 看显卡

```bash
nvidia-smi
```

104 上还可以看拓扑：

```bash
nvidia-smi topo -m
```

Video 应对应 GPU0，Image 对应 GPU2。35 只有一张卡。

### 健康检查

104：

```bash
curl -sS http://127.0.0.1:8090/healthz
echo
curl -sS http://127.0.0.1:8088/api/health
echo
curl -sS http://127.0.0.1:8189/system_stats
echo
curl -sS http://127.0.0.1:8190/system_stats
echo
```

35：

```bash
curl -sS http://127.0.0.1:8191/system_stats
echo
```

局域网客户端可以把 `127.0.0.1` 换成 `192.168.10.104` 或 `192.168.10.35`。8090 从别的机器访问时，还要落在 CIDR 里，并且除了 `/healthz` 都要带密钥。

### 启动、停止、日志

| 服务 | 启动 | 日志 | 停止时核对什么 |
| --- | --- | --- | --- |
| Video 8189 | `start-h3.sh` 或第五章的前台命令 | 前台脚本的终端输出 | 端口 8189，cwd 是 `minimax-h3/ComfyUI`，然后 `SIGTERM` |
| Image 8190 | 第六章的前台命令 | `~/ai-services/minimax-h3-image/logs/comfyui-8190.log` | 端口 8190，cwd 是 image 那套 ComfyUI |
| Music3 8191 | 第七章的前台命令 | `~/ai-services/minimax-music3/logs/comfyui-8191.log` 或 `comfyui.log` | 端口 8191，cwd 是 35 的 ComfyUI。不要相信过期 pid 文件 |
| API 8090 | Conda 下 `python -m inference.runtime` | `data/logs/inference.log` | pid 文件或端口上的 `inference.runtime`，只发 `SIGTERM` |
| Studio 8088 | `STUDIO_PYTHON=... ./scripts/start.sh` | `logs/studio.log` | 脚本的 `stop.sh` 只处理 8088 |

停止示例只表达规则：先确认身份，再发一次 `SIGTERM`，然后看端口是否消失。

```bash
kill -TERM <已经核对过的PID>
```

等几秒再 `ss`。进程还在，就看日志里的当前任务，不要改成 `kill -9`，也不要 `pkill python`。参考用的 stop 脚本都声明了这一点，并且没有在采集当天执行。

重启的顺序是：确认没有正在跑的任务；只停止你要重启的那一个；用原来的 Conda 和原来的参数启动；再做上面的健康检查。改 API 的 `.env` 之后，只重启 8090。改 Studio 的 `.env` 之后，只重启 8088。

备份 API 数据时也是同样的边界：停止的只能是 API 进程，然后复制 `data/inference.db`、`data/outputs`、`data/inputs` 和 `data/recovery`。有排队或运行中的任务时不要为了备份停进程。`.venv` 脚本里的 `bash scripts/stop.sh` 只适用于那一种安装。Conda 现网按 pid 停止。

故障先落在哪一层：

| 现象 | 先看 |
| --- | --- |
| 页面打不开 | 104 上 8088 是否在听，`logs/studio.log` |
| 页面能开，三个能力都失败 | `curl 127.0.0.1:8090/healthz`，再看 API 日志 |
| 只有音乐失败 | 35 的 8191，以及 104 到 `192.168.10.35:8191` 的 `curl` |
| 只有图片或只有视频失败 | 对应的 8190 或 8189，以及 `nvidia-smi` 上是不是那张卡 |
| 无密钥访问 `/v1/health` 得到 401 | 正常。先加 Bearer，并确认来源 IP 在 CIDR 里 |
| `/readyz` 得到 401 | 这条路由不存在，不能当作就绪检查 |

<p><a href="#toc">↑ 返回目录</a></p>

<a id="acceptance"></a>

## 第十一章 全链路验收

2026-12-14 重新做了端口和健康检查，没有重新排队生成。媒体文件来自此前的验收目录，当天用文件工具复核了分辨率、编码和时长。模式只采用目录名里已经标明的那些。没有标明 T2V、I2V 或 FLF 的视频，不放进这篇教程。

### 当天的服务快照

| 检查 | 结果 |
| --- | --- |
| `104:8090/healthz` | 200，`ok` |
| `104:8088/api/health` | web、inference、image、video、music 都是 `ok` |
| `104:8189/system_stats` | 200，ComfyUI 0.38.0 |
| `104:8190/system_stats` | 200，ComfyUI 0.45.0 |
| `104:8089` | 没有监听 |
| `35:8191` | 在监听 |

这证明五个正式服务当时都活着，并且 Studio 能问到三路 Provider。它不代替一次新的生成。

### 图片

1024×1024，对应 1MP 工作流和 API 的 `1024x1024`。来源是 2026-11-13 左右的验收目录。

![1024 验收图](../../myblog/source/img/minimax-multimodal/rt01-1024.png)

2048×2048，对应约 4MP 的那一档。

![2048 验收图](../../myblog/source/img/minimax-multimodal/rt02-2048.png)

两张图的生成耗时没有和文件一起保存。

### 视频

三支都是 608×352、约 5.17 秒、H.264 + AAC。

文生视频：

<video controls preload="metadata" style="width:100%;max-width:720px">
  <source src="../../myblog/source/img/minimax-multimodal/rt03-t2v.mp4" type="video/mp4">
</video>

图生视频：

<video controls preload="metadata" style="width:100%;max-width:720px">
  <source src="../../myblog/source/img/minimax-multimodal/rt04-i2v.mp4" type="video/mp4">
</video>

首尾帧：

<video controls preload="metadata" style="width:100%;max-width:720px">
  <source src="../../myblog/source/img/minimax-multimodal/rt05-flf.mp4" type="video/mp4">
</video>

### 音乐

三首都能播放，时长就是文件里测到的时长。

约 60 秒，来自 api-test：

<audio controls preload="metadata" style="width:100%;max-width:720px">
  <source src="../../myblog/source/img/minimax-multimodal/music3-api-test-0.mp3" type="audio/mpeg">
</audio>

约 15 秒，来自 ComfyUI 输出：

<audio controls preload="metadata" style="width:100%;max-width:720px">
  <source src="../../myblog/source/img/minimax-multimodal/audio-minimax-music3-00001.mp3" type="audio/mpeg">
</audio>

约 13.5 秒，文件名带 inference 任务前缀：

<audio controls preload="metadata" style="width:100%;max-width:720px">
  <source src="../../myblog/source/img/minimax-multimodal/inference-music3-05c05845.mp3" type="audio/mpeg">
</audio>

### 调用关系是否闭合

当天的证据能闭合到这一步：浏览器所在的机器可以打开 8088；Studio 的健康检查认为 8090 以及三个 Provider 都可用；三个 ComfyUI 的 `system_stats` 返回了各自版本；API 的音乐地址配置指向 35:8191。登录、历史和工作台有 2026-12-14 的真实截图。

没有在 12 月 14 日新提交的部分是：一次全新的图片、视频和音乐任务，以及任意一首达到 180 秒以上的歌曲。

<p><a href="#toc">↑ 返回目录</a></p>

<a id="pitfalls"></a>

## 第十二章 踩坑与资料边界

每条都按同一顺序：当时看到什么，后来怎么查，能确定的原因，现在怎么配，最后验到哪一步。不能确定的写在原因那一格，不往后补。

### 环境被混在一起

Video、Image、Music3、API、Studio 是五个 Conda 环境。现象会是：给 Image 装了依赖之后，Video 的 `torch` 版本变了，或者 Studio 误用了带 CUDA 的解释器。现网目录和 `conda env list` 已经把它们分开。部署时按第二章的表创建，启动前用 `which python` 和 `python -c 'import torch; print(torch.__version__)'` 核对。API 和 Studio 的环境里本来就没有 PyTorch。

### 8089 和双任务

早期页面和旧 Native API 可能各创建一次任务。现在 8089 没有监听，Studio 只调 8090，启动脚本拒绝 8089。早期双任务的完整触发条件没有再追。正式部署不要启动 8089，也不要删除 `h3-minimax-native-v2` 目录来“清理历史”。

### Inference 的 `.venv` 和 Conda

仓库 `start.sh` 要求 `.venv`。104 进程在 Conda `multimodal-inference-api` 里。两套都写在第八章。现网维护用 Conda。新目录的首次安装可以用脚本。不要在已经监听的 8090 上再启动一个。为什么没有收成同一种方式，资料里没有结论。

### H3 Image：`detect_k_anchor` 和 kernel launch failed

有人记得见过 `detect_k_anchor kernel launch failed`。2026-12-14 在 8190 的当前日志里搜索 `detect_k_anchor` 和 `kernel launch failed`，命中数是 0。本地文档里也没有这段原文。错误发生时的 ComfyUI 版本、工作流和驱动都没有还原。

因此不能写修复步骤，也不能归因到 CUDA 驱动偏旧。现网当时能用来生成的配置是：ComfyUI 0.45.0，PyTorch 2.9.1+cu128，工作流选择 pytorch attention，启动参数 `--lowvram --reserve-vram 2`，GPU2。历史验收图仍然是第十一章那两张。

### `comfy_kitchen` 和 INT8 Attention

8190 启动日志里有 `comfy_kitchen` 的后端探测 INFO，其中包括 cuda、triton 被标记为 disabled。这是启动信息，不是一份异常栈。日志里的 int8 字样同样没有对应到一次失败。现网工作流把注意力设成 pytorch attention。部署时保持这个选项。INT8 Attention 有没有造成过更早的失败，没有被证实。

### Music3：CUDA driver initialization failed

35 当前的 8191 日志里，这个字符串的命中数是 0。发生时的环境没有还原。现网是驱动 550.120、PyTorch 2.7.1+cu118、ComfyUI 0.33.0，以及第七章的两个 disable 参数。不要为了这条没有原文的报错去升级 35 的驱动。迁到 35 之后服务正常，也不能反推出当初的根因就是某次驱动初始化。

### Music3：`--lowvram` 和 `--normalvram`

现网命令行没有这两个参数，日志写的是 `NORMAL_VRAM`。有过失败尝试，但完整的报错、版本组合和修改顺序没有留下来。教程直接使用现网参数，不引导先加 `--lowvram` 再排除。

### Music3：`RVQDepthDecoder` 缺少 `_v_block`

这条**发生过**。35 的历史 `comfyui.log` 里有 `AttributeError: RVQDepthDecoder ... no attribute '_v_block'`，栈里涉及到 `comfy_aimdo`。服务后来一直在跑，并且有成功的 MP3，所以问题已经不在当前进程的日常路径上。具体改了哪个提交、哪一个补丁，没有完整还原。再次遇到时，对照 ComfyUI 0.33.0、现网三个权重文件名，以及 `comfy_aimdo` 相关节点的版本，不要按一篇不存在的修复笔记去改源码。

### 模型下载

国内网络下现网文件名已经和 ModelScope 上的大小对过，但没有在采集当天重新下完整包。失败时按文件看 `stat` 的字节数。不要下载“全量 bf16”来代替表中的量化文件。Video 说明文字和子图实际文件不一致时，以子图选中的 fp8 scaled 为准。

### 工作流 JSON 的两种格式

UI JSON 拖进 ComfyUI。带 `api` 的 JSON 交给 Inference API。混用时页面上会缺节点或对不上控件。完整节点图是根据 JSON 绘制的，因为实机窗口在收起侧栏之后仍然看不全子图。

### 端口和进程

`killall python` 或按端口直接 `kill` 会同时打中 API、Studio 和 ComfyUI。第十章的身份核对就是为了避免这个。Music3 的 pid 文件曾经过期，以 `ss` 看到的 PID 为准。

### 多服务一起排错

先分清五层里的哪一层。`/healthz` 为 200 只说明 API 进程在。音乐 Provider 异常不会把这个 200 变成 500。Studio 的 `/api/health` 才会把三路 Provider 一起显示出来。

### 完整歌曲时长

现象、契约和未验收的范围都在第七章。这里只重复结论：短时长有真实 MP3 和 2026-12-01 的 PASS；180 秒任务曾经出现大约 28 秒的成片记录；180 到 300 秒没有被验收成可靠长度。Xing/Info 帧数和实际帧数不一致时，API 把实测时长写成 `null`，任务仍可成功。

### 其他已经确认的行为

- 删除 Studio 历史不等于删除上游文件。这是代码里的设计，2026-12-14 的说明与此一致。
- 35 根分区大约 93%，采集时没有清理。
- 104 的 `/dev/sdb` 未挂载，用途缺失。
- GPU1 空闲，当前用途缺失。
- 图片和视频的单次生成秒数缺失。
- 空白机器从克隆到第一次出图，没有整段复跑。

参考仓库和模型页：

- [multimodal-inference-api](https://github.com/Garden12138/multimodal-inference-api)
- [multimodal-creative-studio](https://github.com/Garden12138/multimodal-creative-studio)
- [ComfyUI](https://github.com/comfyanonymous/ComfyUI)
- [MiniMax-H3（ModelScope）](https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3)
- [MiniMax-H3-Image（ModelScope）](https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3-Image)
- [MiniMax-Music-3（ModelScope）](https://www.modelscope.cn/models/Comfy-Org/MiniMax-Music-3)
- [MiniMax H3 介绍](https://www.minimax.io/blog/minimax-h3)

<p><a href="#toc">↑ 返回目录</a></p>
