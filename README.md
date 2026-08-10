# LIDAR Server — 点云中继服务器 + 3D 查看器

> 状态: **半成品 / 开发中** · 配套 [gmod-lidar-core](https://github.com/ersan233-GiF/gmod-lidar-core)

LIDAR 系统的**显示端**：接收 GMod 采集端（`lidar_core`）产生的点云，通过 WebSocket 推送到浏览器实时 3D 渲染。

## 架构

```
GMod (lidar_core) ──文件管道──▶ server.py (FastAPI+WS) ──WebSocket──▶ viewer.html
  data/lidar_pipe.txt           :21384  JSON帧广播              (Three.js + WebGL)
```

## 文件
| 文件 | 用途 |
|------|------|
| `server.py` | Python 中继服务器（FastAPI + WebSocket，端口 21384，文件管道尾随 + HTTP 端点回退） |
| `viewer.html` | v4 3D 查看器（单文件 HTML+CSS+JS，GPU 点云渲染、累积/实时建图、三摄模式） |
| `viewer_v3.html` | v3 历史备份 |
| `TECH_MANUAL.md` | 完整技术手册（架构/协议/管道/参数） |
| `requirements.txt` | Python 依赖 |

## 使用
```bash
cd lidar_server
pip install -r requirements.txt
python server.py
# 浏览器打开 http://127.0.0.1:21384 查看
```

## 依赖
- GMod 端需安装 `gmod-lidar-core`（采集端）
- 管道文件: `garrysmod/data/lidar_pipe.txt`（GMod 写入、本服务器尾随读取）
