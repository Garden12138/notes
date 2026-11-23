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