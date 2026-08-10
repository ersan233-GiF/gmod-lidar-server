"""
LIDAR Server v2 — GMod 点云中继服务器 (双通道)
================================================
通道一: HTTP POST  /points     (传统模式)
通道二: 文件管道  data/lidar_pipe.txt  (命名管道模式, ~1ms延迟)

启动: python server.py
"""

import asyncio
import json
import os
import time
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
HTTP_PORT = 21384
HOST = "127.0.0.1"
MAX_POINTS_CACHE = 200_000

# 文件管道配置
PIPE_DIR  = Path(__file__).parent.parent / "data"   # garrysmod/data/
PIPE_FILE = PIPE_DIR / "lidar_pipe.txt"
PIPE_POLL_INTERVAL = 0.002  # 2ms 轮询间隔 (5→2ms)

# 全局文件读取偏移
_pipe_offset = 0
_pipe_inode = None

# ---------------------------------------------------------------------------
# 应用
# ---------------------------------------------------------------------------
app = FastAPI(title="LIDAR Server", version="1.0")

# 最新一帧缓存 (用于新连接)
latest_frame: dict | None = None
# 地图元数据
map_meta: dict | None = None
# 所有 WebSocket 客户端
ws_clients: set[WebSocket] = set()

# ---------------------------------------------------------------------------
# 紧凑文本解析
# 格式: "x10 y10 z10 nx100 ny100 nz100"
# 每行一个点，6个空格分隔的整数
# ---------------------------------------------------------------------------
def parse_compact(body: str) -> list[dict]:
    """解析 GMod 发来的紧凑文本格式，返回点列表。"""
    points = []
    lines = body.strip().split("\n")

    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 6:
            try:
                ints = [int(p) for p in parts[:6]]
                points.append({
                    "x": ints[0] / 10.0,   # 还原坐标 (×10编码)
                    "y": ints[1] / 10.0,
                    "z": ints[2] / 10.0,
                    "nx": ints[3] / 100.0, # 还原法线 (×100编码)
                    "ny": ints[4] / 100.0,
                    "nz": ints[5] / 100.0,
                })
            except ValueError:
                continue

    return points


def parse_header_line(line: str) -> dict | None:
    """解析头部行: 'timestamp player_x player_y player_z [yaw pitch]'"""
    parts = line.strip().split()
    if len(parts) >= 4:
        try:
            hdr = {
                "timestamp": float(parts[0]),
                "player_pos": {
                    "x": float(parts[1]),
                    "y": float(parts[2]),
                    "z": float(parts[3]),
                },
            }
            if len(parts) >= 6:
                hdr["player_ang"] = {
                    "yaw": float(parts[4]),
                    "pitch": float(parts[5]),
                }
            return hdr
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------------------
# HTTP: 接收 GMod 数据
# ---------------------------------------------------------------------------
@app.post("/points")
async def receive_points(request: Request):
    """GMod POST 点云数据到此端点。"""
    global latest_frame, ws_clients

    body = await request.body()
    text = body.decode("utf-8", errors="replace")

    # 分离头部和点数据
    lines = text.strip().split("\n")
    header = None
    point_lines = []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        # 头部行: 4个字段 (timestamp, px, py, pz)
        if len(parts) >= 6 and header is None:
            header = parse_header_line(line)
            if header:
                continue
        # 点数据行: 6个字段
        if len(parts) >= 6:
            point_lines.append(line)

    points = parse_compact("\n".join(point_lines))

    if not points:
        return JSONResponse({"ok": True, "received": 0, "note": "no valid points"})

    # 构建帧数据并广播
    frame = {
        "timestamp": header["timestamp"] if header else time.time(),
        "player_pos": header["player_pos"] if header else {"x": 0, "y": 0, "z": 0},
        "player_ang": header.get("player_ang") if header else None,
        "points": points,
        "count": len(points),
    }
    await broadcast_frame(frame)

    print(f"[HTTP] ← GMod: {len(points)} 点, WS客户端={len(ws_clients)}")

    return JSONResponse({"ok": True, "received": len(points)})


# ---------------------------------------------------------------------------
# WebSocket: 推送给渲染端
# ---------------------------------------------------------------------------
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """渲染端 (viewer.html) 连接此端点接收实时点云。"""
    await ws.accept()
    ws_clients.add(ws)
    print(f"[WS] + 客户端连接 (总数={len(ws_clients)})")

    # 发送最新缓存帧和地图元数据
    if map_meta:
        try:
            await ws.send_text(json.dumps({"map_meta": map_meta}, separators=(",", ":")))
        except Exception:
            pass
    if latest_frame:
        try:
            await ws.send_text(json.dumps(latest_frame, separators=(",", ":")))
        except Exception:
            pass

    try:
        while True:
            # 保持连接，等待客户端消息 (心跳/ping/status)
            data = await ws.receive_text()
            if data == "ping":
                await ws.send_text("pong")
            elif data == "status":
                # 返回最新扫描状态
                if latest_frame:
                    await ws.send_text(json.dumps(latest_frame, separators=(",", ":")))
            elif data.startswith("cmd:"):
                # 命令中转: viewer → cmd文件 → GMod 读取
                cmd = data[4:]
                cmd_file = PIPE_DIR / "lidar_cmd.txt"
                try:
                    cmd_file.write_text(cmd)
                    print(f"[CMD] viewer → GMod: {cmd}")
                except Exception:
                    pass
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        ws_clients.discard(ws)
        print(f"[WS] - 客户端断开 (总数={len(ws_clients)})")


# ---------------------------------------------------------------------------
# 广播辅助: 把帧数据推送给所有 WebSocket 客户端
# ---------------------------------------------------------------------------
async def broadcast_frame(frame: dict):
    """推送点云帧到所有连接的 WebSocket 客户端。"""
    global latest_frame, ws_clients, map_meta
    if map_meta:
        frame["map_meta"] = map_meta
    latest_frame = frame
    if not ws_clients:
        return
    msg = json.dumps(frame, separators=(",", ":"))
    # 复制集合避免迭代时修改 (fix: "Set changed size during iteration")
    dead = set()
    for ws in list(ws_clients):
        try:
            await ws.send_text(msg)
        except Exception:
            dead.add(ws)
    ws_clients -= dead


# ---------------------------------------------------------------------------
# 文件管道监视器: 实时尾随 data/lidar_pipe.txt
# 模拟命名管道行为 — GMod file.Append → Python 异步读取
# ---------------------------------------------------------------------------
async def pipe_watcher():
    """后台任务: 持续监视管道文件的新增内容。"""
    global _pipe_offset, _pipe_inode, map_meta

    print(f"[PIPE] 监视文件: {PIPE_FILE}")
    print(f"[PIPE] 目录存在: {PIPE_DIR.exists()}, 文件存在: {PIPE_FILE.exists()}")

    while True:
        try:
            # 文件可能被 GMod 重新创建 (轮转)
            if PIPE_FILE.exists():
                stat = PIPE_FILE.stat()
                current_inode = stat.st_ino if hasattr(stat, 'st_ino') else stat.st_size

                # 新文件或文件被截断 → 重置偏移
                if _pipe_inode is not None and current_inode != _pipe_inode:
                    print(f"[PIPE] 文件已轮转, 重置偏移")
                    _pipe_offset = 0
                _pipe_inode = current_inode

                if stat.st_size > _pipe_offset:
                    with open(PIPE_FILE, "rb") as f:
                        f.seek(_pipe_offset)
                        new_data = f.read()
                        _pipe_offset = f.tell()

                    if new_data:
                        text = new_data.decode("utf-8", errors="replace")
                        # 检测 POS 行 (位置心跳, 20Hz)
                        for line in text.split("\n"):
                            line = line.strip()
                            if line.startswith("POS "):
                                parts = line.split()
                                if len(parts) >= 6:
                                    try:
                                        pos_frame = {
                                            "player_pos": {"x": float(parts[1]), "y": float(parts[2]), "z": float(parts[3])},
                                            "player_ang": {"yaw": float(parts[4]), "pitch": float(parts[5])},
                                        }
                                        await broadcast_frame(pos_frame)
                                    except ValueError:
                                        pass
                        # 先检测 STATUS 行
                        for line in text.split("\n"):
                            line = line.strip()
                            if line.startswith("STATUS "):
                                parts = line.split()
                                if len(parts) >= 7:
                                    status_frame = {
                                        "type": "status",
                                        "active": parts[1] == "true",
                                        "burst": parts[2] == "true",
                                        "rays_sec": int(parts[3]),
                                        "pts_sec": int(parts[4]),
                                        "total_rays": int(parts[5]),
                                        "total_points": int(parts[6]),
                                        "sector_pct": int(parts[7]) if len(parts) >= 8 else 0,
                                    }
                                    # 扫描停止时清除地图元数据
                                    if not status_frame["active"]:
                                        map_meta = None
                                    await broadcast_frame(status_frame)
                        # 先检测 MAP_INFO 行
                        for line in text.split("\n"):
                            line = line.strip()
                            if line.startswith("MAP_INFO"):
                                parts = line.split()
                                if len(parts) >= 10:
                                    map_meta = {
                                        "map": parts[1],
                                        "min": [float(parts[2]), float(parts[3]), float(parts[4])],
                                        "max": [float(parts[5]), float(parts[6]), float(parts[7])],
                                        "spawn": [float(parts[8]), float(parts[9]), float(parts[10])],
                                    }
                                    print(f"[PIPE] 地图元数据: {map_meta['map']} 范围 X[{map_meta['min'][0]:.0f},{map_meta['max'][0]:.0f}] Y[{map_meta['min'][1]:.0f},{map_meta['max'][1]:.0f}]")
                                    # 立即广播 map_meta 帧
                                    await broadcast_frame({"map_meta": map_meta})
                        # 按 --FRAME_END-- 分割帧
                        frames = text.split("--FRAME_END--")
                        for raw in frames:
                            raw = raw.strip()
                            if not raw:
                                continue
                            # 解析帧
                            lines = raw.strip().split("\n")
                            header = None
                            point_lines = []
                            for line in lines:
                                line = line.strip()
                                if not line:
                                    continue
                                # 跳过 STATUS / MAP_INFO / POS 行 (它们单独处理)
                                if line.startswith("STATUS ") or line.startswith("MAP_INFO ") or line.startswith("POS "):
                                    continue
                                parts = line.split()
                                if len(parts) >= 6 and header is None:
                                    header = parse_header_line(line)
                                    if header:
                                        continue
                                if len(parts) >= 6:
                                    point_lines.append(line)

                            points = parse_compact("\n".join(point_lines))
                            if points:
                                frame = {
                                    "timestamp": header["timestamp"] if header else time.time(),
                                    "player_pos": header["player_pos"] if header else {"x":0,"y":0,"z":0},
                                    "player_ang": header.get("player_ang") if header else None,
                                    "points": points,
                                    "count": len(points),
                                }
                                await broadcast_frame(frame)

        except Exception as e:
            print(f"[PIPE] 读取异常: {e}")

        await asyncio.sleep(PIPE_POLL_INTERVAL)


# ---------------------------------------------------------------------------
# 启动事件: 开启管道监视器
# ---------------------------------------------------------------------------
@app.on_event("startup")
async def startup():
    global latest_frame, _pipe_offset, map_meta
    # 清空旧缓存
    latest_frame = None
    map_meta = None
    _pipe_offset = 0
    # 删除旧管道文件
    if PIPE_FILE.exists():
        try:
            PIPE_FILE.unlink()
            print(f"[PIPE] 已删除旧管道文件")
        except PermissionError:
            print(f"[PIPE] 管道文件被占用, 跳过删除")
    # 确保 data 目录存在
    PIPE_DIR.mkdir(parents=True, exist_ok=True)
    # 启动管道监视后台任务
    asyncio.create_task(pipe_watcher())


# ---------------------------------------------------------------------------
# 健康检查
# ---------------------------------------------------------------------------
@app.get("/health")
async def health():
    return {
        "status": "ok",
        "pipe_file": str(PIPE_FILE),
        "pipe_exists": PIPE_FILE.exists(),
        "pipe_offset": _pipe_offset,
        "ws_clients": len(ws_clients),
        "latest_points": len(latest_frame["points"]) if latest_frame else 0,
    }


# ---------------------------------------------------------------------------
# 静态文件: 渲染面板
# ---------------------------------------------------------------------------
STATIC_DIR = Path(__file__).parent
_VIEWER = STATIC_DIR / "viewer.html"
if not _VIEWER.exists():
    _VIEWER = STATIC_DIR / "viewer_v3.html"
if _VIEWER.exists():
    @app.get("/")
    async def viewer():
        return HTMLResponse(_VIEWER.read_text(encoding="utf-8"))

_RAYS = STATIC_DIR / "rays.html"
if _RAYS.exists():
    @app.get("/rays")
    async def rays_viewer():
        return HTMLResponse(_RAYS.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("=" * 56)
    print("  LIDAR Server v2 — GMod 点云中继服务器 (双通道)")
    print(f"  通道一 (HTTP):     http://{HOST}:{HTTP_PORT}/points")
    print(f"  通道二 (文件管道):  {PIPE_FILE}")
    print(f"  3D 面板:           http://{HOST}:{HTTP_PORT}/")
    print(f"  WebSocket:          ws://{HOST}:{HTTP_PORT}/ws")
    print("=" * 56)
    uvicorn.run(app, host=HOST, port=HTTP_PORT, log_level="info")
