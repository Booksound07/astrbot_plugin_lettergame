# -*- coding: utf-8 -*-
"""文件消息段下载兜底。

AstrBot 更新后，aiocqhttp 适配器遇到 File 段如果 raw data 里有 url 字段（哪怕它是
"http://undefined:undefinedundefined&isthumb=0" 这种坏的）就直接拿来当 File.url，
结果下载时 requests 报 "Failed to parse"。

这里按顺序尝试：
    1. File 组件自带的 url（能用才用）
    2. File 组件的本地路径 file_
    3. 原始消息段 data 里的 url
    4. 通过 OneBot API 拿：get_private_file_url / get_group_file_url / get_file（url、base64、本地路径都接）
"""

import asyncio
import base64
import shutil
from pathlib import Path
from urllib.parse import urlparse


def _ok_url(url) -> bool:
    u = str(url or "").strip()
    if not u.startswith(("http://", "https://")):
        return False
    try:
        p = urlparse(u)
    except Exception:
        return False
    host = (p.hostname or "").lower()
    if not host or host == "undefined" or "undefined" in u.split("?", 1)[0].lower():
        return False
    return True


def _download_to(url, dest):
    import requests
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    Path(dest).write_bytes(resp.content)


def _raw_file_segments(event):
    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    if raw is None:
        return []
    try:
        message = raw.get("message") if isinstance(raw, dict) else getattr(raw, "message", None)
    except Exception:
        message = None
    if not isinstance(message, list):
        return []
    return [seg for seg in message if isinstance(seg, dict) and seg.get("type") == "file"]


def _write_bytes(dest, data: bytes):
    Path(dest).write_bytes(data)


async def _consume_result(ret, dest) -> bool:
    """把 OneBot API 的返回转成文件写到 dest，成功返回 True（阻塞操作一律进线程）"""
    if ret is None:
        return False
    if isinstance(ret, str):
        if ret.startswith("base64://"):
            try:
                await asyncio.to_thread(_write_bytes, dest, base64.b64decode(ret[len("base64://"):]))
                return True
            except Exception:
                return False
        if ret.startswith(("http://", "https://")) and _ok_url(ret):
            try:
                await asyncio.to_thread(_download_to, ret, dest)
                return True
            except Exception:
                return False
        p = Path(ret)
        try:
            if p.is_file():
                await asyncio.to_thread(shutil.copyfile, p, dest)
                return True
        except OSError:
            return False
        return False

    if isinstance(ret, dict):
        inner = ret.get("data") if isinstance(ret.get("data"), dict) else ret

        b64 = inner.get("base64") or inner.get("file_base64")
        if isinstance(b64, str) and b64:
            try:
                raw_b64 = b64[len("base64://"):] if b64.startswith("base64://") else b64
                await asyncio.to_thread(_write_bytes, dest, base64.b64decode(raw_b64))
                return True
            except Exception:
                pass

        for key in ("url", "file_url", "download_url"):
            u = inner.get(key)
            if _ok_url(u):
                try:
                    await asyncio.to_thread(_download_to, u, dest)
                    return True
                except Exception:
                    pass

        for key in ("file", "path", "file_path"):
            f = inner.get(key)
            if not isinstance(f, str) or not f:
                continue
            if f.startswith("base64://"):
                try:
                    await asyncio.to_thread(_write_bytes, dest, base64.b64decode(f[len("base64://"):]))
                    return True
                except Exception:
                    continue
            if _ok_url(f):
                try:
                    await asyncio.to_thread(_download_to, f, dest)
                    return True
                except Exception:
                    continue
            try:
                fp = Path(f)
                if fp.is_file():
                    await asyncio.to_thread(shutil.copyfile, fp, dest)
                    return True
            except OSError:
                pass
    return False


async def _try_onebot(event, dest, data) -> bool:
    bot = getattr(event, "bot", None)
    if bot is None or not hasattr(bot, "call_action"):
        return False

    raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
    routing = {}
    try:
        self_id = raw.get("self_id") if isinstance(raw, dict) else None
        if self_id:
            routing["self_id"] = self_id
    except Exception:
        pass

    group_id = None
    try:
        group_id = event.get_group_id()
    except Exception:
        pass

    file_id = str(data.get("file_id") or data.get("fileId") or "").strip()
    file_ref = str(data.get("file") or data.get("file_name") or "").strip()

    attempts = []
    if file_id:
        if group_id:
            attempts.append(("get_group_file_url", {"file_id": file_id, "group_id": group_id, **routing}))
        else:
            attempts.append(("get_private_file_url", {"file_id": file_id, **routing}))
        attempts.append(("get_file", {"file_id": file_id, **routing}))
    if file_ref:
        attempts.append(("get_file", {"file": file_ref, **routing}))

    for action, params in attempts:
        try:
            ret = await bot.call_action(action, **params)
        except Exception:
            continue
        if await _consume_result(ret, dest):
            return True
    return False


async def fetch_file_component(event, file_comp, dest) -> None:
    """把 File 组件下载到 dest，失败抛 RuntimeError（带各步原因）"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    errs = []

    # 1. 组件自带 url
    url = (getattr(file_comp, "url", "") or "").strip()
    if _ok_url(url):
        try:
            await asyncio.to_thread(_download_to, url, dest)
            return
        except Exception as e:
            errs.append(f"url: {e}")

    # 2. 组件本地路径
    local = getattr(file_comp, "file_", "") or ""
    if local:
        try:
            p = Path(local)
            if p.is_file():
                await asyncio.to_thread(shutil.copyfile, p, dest)
                return
        except OSError:
            pass

    # 3/4. 原始消息段 + OneBot API
    for seg in _raw_file_segments(event):
        data = seg.get("data") or {}
        u = str(data.get("url") or "").strip()
        if _ok_url(u):
            try:
                await asyncio.to_thread(_download_to, u, dest)
                return
            except Exception as e:
                errs.append(f"raw url: {e}")
        if await _try_onebot(event, dest, data):
            return

    raise RuntimeError("；".join(errs) if errs else "没能从消息里拿到文件")
