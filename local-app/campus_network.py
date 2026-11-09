"""校园网 SOCKS 代理配置。

背景：后端访问 P40 内网服务（172.27.111.135:*）需要经 EasyConnect 建立的
SOCKS5 通道。代理地址集中在 .env 的 CAMPUS_SOCKS_PROXY_URL，便于在
「容器内 EasyConnect」与「宿主机 SSH 隧道」之间切换，避免把地址散落在代码里。

约定（见 docs/historical-notes/p40-temporary-ssh-tunnel.md）：
    - 未设置 CAMPUS_SOCKS_PROXY_URL  -> 使用默认 socks5://easyconnect_cell:1080
    - 设为 socks5h://host.docker.internal:1081 -> 走宿主机 SSH 隧道
    - 设为空 / none / off / direct    -> 不使用代理（直连内网）

campus_proxies() 的返回值直接传给 requests 的 proxies 参数：
    dict  -> 启用代理
    None  -> 交给 requests 按环境变量处理（与原实现的 `if use_socks else None` 一致）
"""

import os

DEFAULT_SOCKS_PROXY_URL = "socks5://easyconnect_cell:1080"

_DISABLED_VALUES = {"", "none", "off", "direct", "false", "0"}

__all__ = ["DEFAULT_SOCKS_PROXY_URL", "campus_socks_proxy_url", "campus_proxies"]


def campus_socks_proxy_url():
    """返回当前生效的 SOCKS 代理地址；返回空串表示不使用代理。

    在函数内读取环境变量（而非模块级常量），这样 config.py 的 load_dotenv()
    无论先后被 import，都能拿到 .env 中的值。
    """
    raw = os.environ.get("CAMPUS_SOCKS_PROXY_URL")
    if raw is None:
        return DEFAULT_SOCKS_PROXY_URL
    url = raw.strip()
    if url.lower() in _DISABLED_VALUES:
        return ""
    return url


def campus_proxies():
    """构造 requests 用的 proxies 字典；禁用代理时返回 None。"""
    url = campus_socks_proxy_url()
    if not url:
        return None
    return {"http": url, "https": url}
