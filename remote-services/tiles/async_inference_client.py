"""Short inference submission/status/result requests; no long GPU HTTP wait."""
import asyncio
import os
import time
import uuid

import httpx


def response_error(response, action):
    try:
        payload = response.json()
        message = payload.get("message") or payload.get("detail") or payload.get("error")
    except (ValueError, AttributeError):
        message = None
    return RuntimeError(f"{action}失败（HTTP {response.status_code}）：{message or response.reason_phrase}")


async def wait_for_inference_task(client, inference_url, files, data,
                                  progress=None, task_id=None, on_status=None):
    base = inference_url.rsplit('/', 1)[0]
    task_id = task_id or uuid.uuid4().hex
    submission = dict(data, client_task_id=task_id)
    submit_timeout = httpx.Timeout(120, connect=10, write=300)
    for attempt in range(3):
        try:
            for item in files.values():
                stream = item[1] if isinstance(item, tuple) else item
                stream.seek(0)
            response = await client.post(f"{base}/inference_tasks", files=files,
                                         data=submission, timeout=submit_timeout)
            break
        except httpx.TransportError as exc:
            if attempt == 2:
                raise RuntimeError(f"无法提交推理任务 {task_id}：{type(exc).__name__}") from exc
            await asyncio.sleep(2)
    if response.status_code not in {200, 202}:
        raise response_error(response, '提交推理任务')
    remote_id = response.json().get('task_id')
    if remote_id != task_id:
        raise RuntimeError('推理服务返回的任务ID不匹配')
    poll_seconds = float(os.getenv('INFERENCE_POLL_SECONDS', '2'))
    network_grace = float(os.getenv('INFERENCE_NETWORK_GRACE_SECONDS', '300'))
    disconnected_at = None
    while True:
        try:
            status_response = await client.get(f"{base}/inference_tasks/{remote_id}", timeout=30)
            if status_response.status_code >= 500:
                raise httpx.TransportError(f"HTTP {status_response.status_code}")
            if status_response.status_code != 200:
                raise response_error(status_response, f'查询推理任务 {remote_id}')
            snapshot = status_response.json()
            if on_status:
                on_status(snapshot)
            state = snapshot.get('status')
            if state == 'error':
                raise RuntimeError(f"推理任务失败：{snapshot.get('message') or '未知错误'}（任务ID：{remote_id}）")
            if state == 'success':
                result = await client.get(f"{base}/inference_tasks/{remote_id}/result",
                                          timeout=httpx.Timeout(300, connect=10))
                if result.status_code != 200:
                    raise response_error(result, '获取推理结果')
                return result
            disconnected_at = None
            if state not in {'queued', 'running'}:
                raise RuntimeError(f"推理任务状态无效：{state}")
            if progress:
                progress(snapshot.get('progress', 8), snapshot.get('stage', 'inference'),
                         snapshot.get('message', '后台推理中'))
        except httpx.TransportError as exc:
            disconnected_at = disconnected_at or time.monotonic()
            if time.monotonic() - disconnected_at > network_grace:
                raise RuntimeError(f"推理服务连接中断，后台任务 {remote_id} 可能仍在运行：{type(exc).__name__}") from exc
            if progress:
                progress(8, 'reconnecting', f'推理服务暂时无法连接，正在恢复任务 {remote_id}')
        await asyncio.sleep(poll_seconds)
