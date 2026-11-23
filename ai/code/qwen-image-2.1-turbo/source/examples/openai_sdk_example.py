"""Run on an Agent machine: pip install openai

Example environment:
  export OPENAI_BASE_URL=http://<SERVER_LAN_IP>:8001/v1
  export OPENAI_API_KEY='<YOUR_API_KEY>'
"""
import base64
import os
from pathlib import Path

from openai import OpenAI

client = OpenAI(
    api_key=os.environ["OPENAI_API_KEY"],
    base_url=os.environ["OPENAI_BASE_URL"],
    timeout=660.0,
    max_retries=0,
)

result = client.images.generate(
    model="qwen-image-2.1-turbo",
    prompt="一只可爱的橘猫坐在阳光下的窗台上，真实摄影风格",
    size="768x768",
    n=1,
)
Path("generated-cat.png").write_bytes(base64.b64decode(result.data[0].b64_json))
print("Saved: generated-cat.png")

# To edit an image, uncomment below and provide reference.png:
# with open("reference.png", "rb") as image:
#     result = client.images.edit(
#         model="qwen-image-2.1-turbo",
#         image=image,
#         prompt="将图中的白色衣服换成黑色短袖 T 恤，保持人物面容和背景不变",
#         size="768x768",
#     )
# Path("edited.png").write_bytes(base64.b64decode(result.data[0].b64_json))

# With a mask, pass mask=open("mask.png", "rb") to images.edit.
# OpenAI-style mask.png should be RGBA with TRANSPARENT pixels where edits are wanted.
# The adapter converts transparent=edit into Studio's white=edit convention.
