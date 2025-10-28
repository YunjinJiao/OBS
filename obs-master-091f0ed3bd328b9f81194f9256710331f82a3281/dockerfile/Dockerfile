FROM ac2-registry.cn-hangzhou.cr.aliyuncs.com/ac2/base:ubuntu24.04-py312

COPY ./requirements.txt /requirements.txt

RUN apt-get update && apt install ffmpeg -y && \
    python -m pip install --upgrade pip && pip install --no-cache-dir -r /requirements.txt


