# LIDAR Server — 开发心得与经验

> 版本 v4 · 点云中继服务器 + 3D 查看器 · 半成品

## 项目定位
LIDAR 系统的显示端：接收 `gmod-lidar-core` 产生的点云，通过 WebSocket 推送到浏览器实时 3D 渲染（Three.js + WebGL）。

## 核心技术要点
- **FastAPI + WebSocket**：`server.py` 在 `:21384` 提供 HTTP 端点（回退）+ WebSocket（实时 JSON 帧广播）。
- **文件管道尾随**：读取 GMod 写入的 `data/lidar_pipe.txt`，按增量位置解析紧凑协议，转 JSON 帧。
- **双查看器**：`viewer.html`（v4 重写）为当前主版，`viewer_v3.html` 为历史备份，保留以便对比。
- **协议**：空格分隔整数 → 服务端解析 → JSON 帧（含累积/实时两种建图模式）。

## 踩过的坑
1. **管道读取偏移**：必须记录上次读取位置（Seek offset），否则重复/漏读帧。
2. **WebSocket 背压**：高帧率下浏览器渲染不过来会积压 → 查看器需节流/丢帧策略。
3. **数据量**：8 万射线/s 的原始点太多，服务端要聚合/降采样后再推。
4. **版本兼容**：v3 → v4 协议变化时，查看器与服务器必须同步升级，否则白屏。

## 下一步规划
- [ ] 与 `gmod-lidar-core` 切换 WebSocket 实时模式（替代文件管道）
- [ ] 点云降采样/八叉树优化
- [ ] 录制/回放功能（保存帧序列）

## 关联仓库
- `gmod-lidar-core` — 采集端（本仓库的输入端）
- 详细技术手册见 `TECH_MANUAL.md`
