# LIDAR Server — 架构说明

## 数据流
```
GMod (lidar_core)                 server.py                   浏览器
  file.Append ──▶ data/lidar_pipe.txt ──▶ 尾随读取 + 解析 ──▶ WebSocket ──▶ viewer.html
  (紧凑整数协议)    :21384        (FastAPI+WS)    JSON帧    (Three.js+WebGL)
```

## 文件结构
```
lidar_server/
├── server.py          # Python 中继服务器（FastAPI + WebSocket，端口 21384）
├── viewer.html        # v4 3D 查看器（单文件 HTML+CSS+JS，GPU 渲染、三摄、累积/实时建图）
├── viewer_v3.html     # v3 历史备份
├── TECH_MANUAL.md     # 完整技术手册（架构/协议/管道/参数）
├── requirements.txt   # Python 依赖
└── __pycache__/       # 缓存（不入库）
```

## 使用
```bash
pip install -r requirements.txt
python server.py
# 浏览器打开 http://127.0.0.1:21384
```

## 依赖
- GMod 端 `gmod-lidar-core`
- 管道文件：`garrysmod/data/lidar_pipe.txt`
