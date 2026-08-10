# LIDAR Viewer 显示端技术手册
## 版本: v4 | 日期: 2026-06-17

---

## 一、系统架构总览

```
GMod (游戏)                   Python 中继                  浏览器 3D 查看器
┌──────────────┐   file.Append  ┌───────────────┐  WebSocket  ┌──────────────────┐
│ lidar_core   │──────────────▶│ server.py      │───────────▶│ viewer.html       │
│ cl_scanner   │  data/        │ FastAPI+WS     │  JSON帧    │ Three.js + WebGL  │
│ .lua         │  lidar_pipe   │ :21384         │  :21384/ws │ 独立HTML文件       │
│              │  .txt         │                │            │                  │
│ 采集射线      │               │ 文件管道尾随     │            │ GPU点云渲染       │
│ 碰撞过滤      │               │ HTTP端点(回退)   │            │ 三摄模式          │
│ 紧凑编码      │               │ 帧解析+广播      │            │ 累积/实时建图      │
└──────────────┘               └───────────────┘            └──────────────────┘
```

---

## 二、文件清单

### 2.1 显示端核心文件

| 文件 | 路径 | 用途 |
|------|------|------|
| **viewer.html** | `garrysmod/lidar_server/viewer.html` | 3D查看器主文件，单文件HTML+CSS+JS，v4重写版 |
| **viewer_v3.html** | `garrysmod/lidar_server/viewer_v3.html` | v3历史备份 |

### 2.2 中继服务器

| 文件 | 路径 | 用途 |
|------|------|------|
| **server.py** | `garrysmod/lidar_server/server.py` | Python中继服务器 |
| **requirements.txt** | `garrysmod/lidar_server/requirements.txt` | Python依赖 |

### 2.3 GMod采集端

| 文件 | 路径 | 用途 |
|------|------|------|
| **cl_scanner.lua** | `garrysmod/addons/lidar_core/lua/lidar_core/cl_scanner.lua` | GMod射线采集引擎 |
| **lidar_loader.lua** | `garrysmod/addons/lidar_core/lua/autorun/lidar_loader.lua` | Addon加载器 |
| **addon.json** | `garrysmod/addons/lidar_core/addon.json` | Addon元数据 |

### 2.4 数据管道文件(运行时生成)

| 文件 | 路径 | 用途 |
|------|------|------|
| **lidar_pipe.txt** | `garrysmod/data/lidar_pipe.txt` | GMod写入、Python读取的管道文件 |

---

## 三、技术栈详情

### 3.1 浏览器端 (viewer.html)

| 技术 | 版本/来源 | 用途 |
|------|-----------|------|
| **Three.js** | 0.160.0 (CDN: unpkg) | WebGL 2.0 3D渲染引擎 |
| **OrbitControls** | Three.js addon | 轨道摄像机控制 |
| **ES Modules** | 浏览器原生 importmap | 模块加载 |
| **WebSocket** | 浏览器原生 API | 实时数据接收 |
| **Canvas 2D** | 浏览器原生 | 动态纹理生成(文本标签) |
| **CSS3** | 原生 | 侧边栏动画、暗色主题 |

### 3.2 Python中继端 (server.py)

| 技术 | 用途 |
|------|------|
| **FastAPI** | HTTP端点框架(`/points` POST接收, `/health` GET) |
| **uvicorn** | ASGI服务器 |
| **websockets** | WebSocket协议支持 |
| **asyncio** | 异步IO(文件轮询+网络并发) |

### 3.3 GMod端 (cl_scanner.lua)

| API | 用途 |
|-----|------|
| `util.TraceLine()` | 射线碰撞检测 |
| `file.Append()` | 数据写入管道文件 |
| `http.Post()` | HTTP模式回退 |
| `LocalPlayer():EyePos()` / `EyeAngles()` | 玩家位置/视角 |
| `hook.Add("Think", ...)` | 每帧执行 |
| `concommand.Add()` | 控制台命令注册 |
| `SysTime()` | 高精度时间(流体发射计算) |
| `timer.Simple()` | 延迟执行 |
| `chat.AddText()` | 聊天栏反馈 |

---

## 四、数据格式规范

### 4.1 管道文件格式 (GMod→Python)

```
头部行: timestamp player_x player_y player_z yaw pitch
点行:   x10 y10 z10 nx100 ny100 nz100
帧尾:   --FRAME_END--

示例:
1000000.000 -9772.0 0.0 0.0 90.0 0.0
-97720 0 0 0 100 0
-97715 5 10 3 98 5
...
--FRAME_END--
```

**编码规则:**
- 坐标: ×10取整(0.1 HU精度)，还原时÷10
- 法线: ×100取整(0.01精度)，还原时÷100
- 头部6字段: `unix_ts px py pz yaw_deg pitch_deg`
- 每行6个空格分隔整数

### 4.2 WebSocket JSON格式 (Python→浏览器)

```json
{
  "timestamp": 1000000.0,
  "player_pos": {"x": -9772.0, "y": 0.0, "z": 0.0},
  "player_ang": {"yaw": 90.0, "pitch": 0.0},
  "points": [
    {"x": -9772.0, "y": 0.0, "z": 0.0, "nx": 0.0, "ny": 1.0, "nz": 0.0},
    ...
  ],
  "count": 400
}
```

**注意:** 坐标/法线已在Python端还原为浮点数。`player_ang`可能为null(旧数据)。

---

## 五、坐标系转换

```
Source引擎 (GMod)              Three.js
─────────────────────────────────────────
X轴 (右/东)          ──不变──▶  X轴
Y轴 (前/北)          ──取反──▶  -Z轴
Z轴 (上)             ──不变──▶  Y轴

转换函数 (JS):
function s2t(x, y, z) { return {x:x, y:z, z:-y}; }

GMod yaw (度) ──转换──▶ Three.js rotation.y:
  pYaw = MathUtils.degToRad(-yaw + 90)
```

**重要:** 面板显示的是原始GMod坐标(X,Y,Z)，方便用户对照游戏内位置。3D场景内使用转换后坐标。

---

## 六、viewer.html 核心架构 (v4)

### 6.1 设计原则

v4 从零重写，遵循"少即是多"原则：
- 场景元素 **7个** (v3: 8个, v3-extended: 13个) — 去除了坐标标签、指南针、田字格竖柱、高空参考面
- 代码组织为 **16个清晰分段**，每个模块职责单一
- 地面网格 **8192×8192, 256步进** — 匹配扫描范围(3072 HU)且足够扩展
- 中心十字线为唯一高亮基准，简洁提供空间参考
- 面板显示原始 Source 坐标，方便与游戏内对照

### 6.2 状态变量

```javascript
camMode:    1|2|3        // 1=第一人称, 2=第三人称, 3=自由轨道
accumulate: true|false    // 累积建图 vs 实时扫描
pPos:       Vector3       // 玩家在Three.js空间的位置(转换后)
pYaw:       float         // 玩家朝向角(弧度, Three.js坐标系)
chaseDist:  float         // 第三人称追尾距离(50~3000,滚轮调节)
chaseH:     float         // 第三人称高度(20~1500)
activeCount:int           // 当前渲染点数
totalRcvd:  int           // 历史总接收点数
gridMap:    Map<string>   // 空间哈希去重表
pendingFrames:[]          // WS消息队列(合并刷新)
dirty:      bool          // 脏标记
```

### 6.3 场景对象 (精简)

| 对象 | 类型 | 说明 |
|------|------|------|
| scene.background | Color(0x0a0e14) | 暗色背景 |
| scene.fog | FogExp2(0x0a0e14, 0.00003) | 指数雾 |
| 地面网格 | Line×62 | 8192×8192, 256步进, 暗绿#142818 |
| 中心十字 | Line×2 | 亮绿#00ff40, ±4200单位, depthTest=false |
| 玩家标记 | Group(Sphere+Torus+Cone) | 白球+绿光环+箭头, 呼吸动画 |
| 点云 | Points(BufferGeometry) | MAX=600000, AdditiveBlending |

### 6.4 渲染管线

```
requestAnimationFrame
  ├─ 排空 pendingFrames → 逐个调 ingestFrame()
  ├─ updateCamera():
  │   ├─ 模式1: lerp到玩家眼高+64, 看向pYaw方向
  │   ├─ 模式2: lerp到玩家背后(chaseDist, chaseH), 目标=pPos
  │   └─ 模式3: 不做任何事(完全手动OrbitControls)
  ├─ chaseDist/chaseH边界钳制(50~3000 / 20~1500)
  ├─ controls.update()
  ├─ 玩家标记呼吸动画
  └─ renderer.render()
```

### 6.5 模组结构 (16段)

```
 1. CONSTANTS       — WS_URL, MAX_PTS, CELL, GRID尺寸, 色阶范围
 2. DOM REFS        — 集中式dom{}对象
 3. STATE           — 单一state{}对象
 4. THREE.JS SETUP  — scene, camera, renderer, OrbitControls
 5. SCENE ELEMENTS  — 5a.网格 5b.十字 5c.玩家标记 5d.点云
 6. UTILITIES       — src2three(), heightColor(), cellKey()
 7. POINT INGEST    — ingestFrame() 累积/实时双模式
 8. CAMERA UPDATE   — updateCamera() 三模式
 9. PUBLIC ACTIONS  — window.actions{setCam,setAccumulate,clearPoints,topDown,exportPLY}
10. WEBSOCKET       — connect/reconnect/queue
11. KEYBOARD        — 快捷键监听
12. PANEL TOGGLE    — 折叠/展开
13. MOUSE WHEEL     — 第三人称距离调节
14. RESIZE          — 窗口大小适配
15. RENDER LOOP     — animate() 主循环
16. INIT            — 启动
```

### 6.6 用户交互

| 操作 | 方法 |
|------|------|
| 切换摄像机 | 按钮 或 键 1/2/3 |
| 轨道旋转 | 鼠标左键拖拽 |
| 缩放 | 滚轮 |
| 平移 | 鼠标右键拖拽 |
| 第三视角调距离/高度 | 滚轮(仅camMode=2) |
| 调点大小 | 键 [ / ] (1.0~10.0, 步进0.5) |
| 累积/实时 | 按钮 或 键 A/L |
| 清除点云 | 按钮 或 键 R |
| 快速俯视 | 按钮 或 键 T |
| 导出PLY | 按钮 或 键 E |
| 折叠面板 | ☰按钮 |

---

## 七、server.py 核心架构

### 7.1 双通道数据接收

| 通道 | 协议 | 端点 | 触发 |
|------|------|------|------|
| 文件管道 | 文件尾随(asyncio轮询) | `data/lidar_pipe.txt` | 每5ms检查文件增量 |
| HTTP | POST | `/points` | GMod http.Post回退 |

### 7.2 管道监视器流程

```
pipe_watcher() [后台asyncio任务]
  loop:
    sleep(0.005)  // 5ms轮询
    if 文件存在 且 文件变大:
      read新字节
      按--FRAME_END--分割帧
      解析头部(6字段)
      解析点行(6字段)
      构建JSON frame
      broadcast_frame(frame)
```

### 7.3 广播函数

```python
broadcast_frame(frame):
  latest_frame = frame  # 缓存给新连接
  for ws in ws_clients:
    ws.send_text(json.dumps(frame))
  清理断线客户端
```

### 7.4 生命周期

```python
@app.on_event("startup")
  PIPE_DIR.mkdir()           # 确保data目录存在
  asyncio.create_task(pipe_watcher())  # 启动文件监视
```

---

## 八、已知问题与注意事项

### 8.1 Three.js 0.160 兼容性
- `Float32BufferAttribute` 在 0.160 中可用 (v4直接使用，避免MathUtils依赖)
- `importmap` 使用CDN加载，需要网络连接
- `outputColorSpace = THREE.SRGBColorSpace` (正确API)
- v4 使用本地 `DEG2RAD` 常量，不依赖 `THREE.MathUtils`

### 8.2 WebSocket重连
- 断线后3秒自动重连
- 重连时服务器发送缓存的最新帧
- 连接状态显示在面板底部(绿点/红点)

### 8.3 累积模式下的"角落丢失"
- 这不是bug，是去重机制的正常行为
- 已扫描表面不会被重复记录
- 走到新区域即恢复建图速度

### 8.4 性能瓶颈
- 点云去重(Map<string>): O(1)但字符串键有分配开销
- 600000点GPU缓冲区预分配约14MB显存
- 文件管道5ms轮询在SSD上足够快

### 8.5 部署注意
- Python服务器需要手动启动: `python server.py`
- GMod需在同一台机器(localhost)
- 浏览器打开 `http://127.0.0.1:21384/`
- GMod控制台: `lidar_start` 开始扫描

---

## 九、GMod采集端参数 (cl_scanner.lua)

| 参数 | 当前值 | 说明 |
|------|--------|------|
| RAY_RATE | 12000 | 每秒射线数 |
| MAX_PER_FRAME | 220 | 单帧最大射线数 |
| BATCH_SIZE | 180 | 累积点数后写入文件 |
| BURST_SECS | 3 | 初始爆发持续秒数 |
| BURST_MULT | 4 | 爆发速率倍数 |
| MAX_DIST | 3072 | 最大扫描距离(HU) |
| GRID_CELL | 6 | 内部去重网格(HU, Lua侧未使用) |
| JITTER_DEG | 2.5 | 射线方向随机抖动(度) |
| SPHERE_STRIDE | 10000 | 球面跨步(每帧射线均匀分布全球面) |
| PIPE_MODE | true | 文件管道模式 |
| PIPE_FILE | "lidar_pipe.txt" | 管道文件名 |

### 射线分层权重

| 距离层 | 最大距离 | 权重 |
|--------|---------|------|
| 近距 | 256 HU | 60% |
| 中距 | 768 HU | 25% |
| 远距 | 2048 HU | 15% |

### 碰撞过滤清单(Lua侧丢弃)

```
纹理过滤: tools/toolsclip, tools/toolsplayerclip, tools/toolsskybox,
          tools/toolstrigger, tools/toolsnodraw, tools/toolsblack,
          tools/toolsinvisible, tools/toolsareaportal, tools/toolsoccluder,
          tools/toolshint, tools/toolsskip
实体过滤: water类, func_water, trigger_teleport, trigger_hurt,
          func_areaportal, func_occluder
其他: HitSky, 距离>MAX_DIST
```

---

## 十、快速启动检查清单

1. 启动Python: `cd garrysmod/lidar_server && python server.py`
2. 打开浏览器: `http://127.0.0.1:21384/`
3. 启动GMod, 进入地图
4. 控制台: `lidar_start`
5. 看到聊天提示 `✓ 管道就绪 → data/lidar_pipe.txt`
6. 浏览器中出现点云

---

## 附录: 文件依赖图

```
viewer.html
  ├── three@0.160.0 (CDN importmap)
  │   └── OrbitControls (addon)
  ├── server.py (间接依赖: WebSocket推送)
  │   ├── fastapi
  │   ├── uvicorn
  │   └── asyncio (stdlib)
  └── lidar_pipe.txt (运行时数据源)
      └── cl_scanner.lua (数据生产者)
          ├── garrysmod Lua API
          └── lidar_loader.lua (入口)
```
