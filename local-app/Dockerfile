# 第一阶段：构建阶段
FROM continuumio/miniconda3 AS builder

WORKDIR /app

# 只安装构建必需的系统依赖（使用国内镜像并开启重试，降低 502 导致的构建失败概率）
RUN set -eux; \
    sed -i 's|deb.debian.org|mirrors.aliyun.com|g; s|security.debian.org|mirrors.aliyun.com/debian-security|g' /etc/apt/sources.list.d/debian.sources; \
    apt-get -o Acquire::Retries=5 update; \
    apt-get install -y --no-install-recommends \
    build-essential \
    pkg-config \
    libmariadb-dev-compat \
    libmariadb-dev \
    && rm -rf /var/lib/apt/lists/*

# 复制环境配置文件
COPY web_cell_env.yml .

# 创建conda环境并清理缓存
RUN conda config --set ssl_verify false && \
    conda config --set remote_max_retries 10 && \
    conda config --set remote_connect_timeout_secs 30 && \
    conda config --set remote_read_timeout_secs 120 && \
    conda env create -f web_cell_env.yml && \
    conda clean --all -y && \
    find /opt/conda/envs/web_cell -follow -type f -name '*.a' -delete && \
    find /opt/conda/envs/web_cell -follow -type f -name '*.pyc' -delete && \
    find /opt/conda/envs/web_cell -follow -type f -name '*.js.map' -delete

# 第二阶段：运行时阶段
FROM debian:bookworm-slim

# 安装运行时必需的系统依赖（使用国内镜像并开启重试，降低 502 导致的构建失败概率）
RUN set -eux; \
    sed -i 's|deb.debian.org|mirrors.aliyun.com|g; s|security.debian.org|mirrors.aliyun.com/debian-security|g' /etc/apt/sources.list.d/debian.sources; \
    apt-get -o Acquire::Retries=5 update; \
    apt-get install -y --no-install-recommends \
    libmariadb3 \
    libgl1-mesa-glx \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# 创建非root用户
RUN useradd -m -u 1000 appuser

# 从构建阶段复制conda环境
COPY --from=builder /opt/conda/envs/web_cell /opt/conda/envs/web_cell

# 设置环境变量
ENV PATH=/opt/conda/envs/web_cell/bin:$PATH
ENV CONDA_DEFAULT_ENV=web_cell
ENV PYTHONPATH=/app

WORKDIR /app

# 创建临时目录并设置权限
RUN mkdir -p /app/tmp && chown -R appuser:appuser /app

# 复制应用代码
COPY --chown=appuser:appuser . .

# 切换到非root用户
USER appuser

EXPOSE 5200

CMD ["python", "app.py"]