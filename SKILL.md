---
name: media-renamer
description: TMDB 媒体文件重命名工具。处理 NAS 上指定子目录内的媒体文件，通过 TMDB API 搜索匹配，按 Infuse 规范自动重命名。支持电影和剧集，自动执行无需确认。
---

# Media Renamer Skill

为 Infuse 播放器自动整理 NAS 上指定子目录的影视资源。

## 工作流

```
用户下载完资源 → 告诉 AI 子目录名 → AI 执行此 skill → 自动重命名 → 通知结果
```

## 核心原则

- **不扫描全量目录**，只处理指定的单个子目录
- **自动执行**，不需要人工确认
- **结果通知**

## 调用方式

```bash
cd ~/.openclaw/workspace/skills/media-renamer/scripts
python3 media_rename.py --dir "<子目录名>" --execute --json
```

参数：
- `--dir "子目录名"`（必填）：NAS Videos 目录下的子目录名，如 `コントが始まるS01.短剧开始啦S01`
- `--execute`（必加）：执行重命名（不加此参数只预览不修改）
- `--type movie` 或 `--type tv`（可选）：强制指定类型，如果自动检测出错时使用
- `--json`（必加）：输出 JSON 格式，供调用方解析

## ⚠️ 重要注意事项

### 1. 执行环境

脚本需要在能同时访问 TMDB API 和 NAS SMB 挂载的机器上运行。

### 2. NAS SMB 必须已挂载

脚本依赖的默认路径：`/Volumes/你的NAS挂载路径/Videos/`
可通过环境变量 `NAS_MEDIA_PATH` 自定义。

**检查挂载**：`mount | grep smbfs`

**如果未挂载**：在 Finder 里重新挂载 SMB 共享。

### 3. TMDB API

脚本使用 `api.tmdb.org`（备用域名，兼容性更好）。

- **获取 API Key**：https://www.themoviedb.org/settings/api
- **设置方式**：`export TMDB_API_KEY="你的key"`
- **代理**：如需要代理访问 TMDB，设置 `export HTTP_PROXY=http://127.0.0.1:端口`

### 4. 目录名里的 S01/Season 会被自动清洗

比如 `コントが始まるS01.短剧开始啦S01` 会被清洗成 `コントが始まる` 去搜索 TMDB。
不需要手动清理目录名，直接传原始子目录名就行。

### 5. 如果自动检测类型出错

极少数情况下可能把单文件电影误判为剧集，用 `--type movie` 强制修正：
```bash
python3 media_rename.py --dir "xxx" --execute --json --type movie
```

## 输出解析

脚本返回 JSON，你需要解析 `status` 字段：

| status | 含义 | 后续动作 |
|--------|------|---------|
| `success` | 全部重命名成功 | 推送成功报告到飞书 |
| `partial` | 部分成功 | 推送成功+失败详情到飞书 |
| `error` | 完全失败 | 推送错误原因到飞书 |
| `preview` | 仅预览（没加 --execute） | 不应出现 |

## Infuse 命名规范（核心规则）

想让 Infuse 自动识别视频元数据，关键在于**严格遵循 TMDB 的命名格式**，让文件名与数据库条目精确匹配。Infuse 的识别逻辑并不"智能"，它主要依赖文件名中的特定关键词（如季号、集号、年份）来向 TMDB 查询，所以**规范的命名是识别成功的前提**。

### 🎬 电影命名规则

推荐使用 `电影名称 (发行年份).扩展名` 的格式。加上年份可以区分同名电影，提高匹配精度。

- **标准格式**：`Inception (2010).mkv` 或 `The Matrix (1999).mp4`
- **高成功率技巧**：如果自动匹配失败，可以在文件名中插入 TMDB 或 IMDb 的专属 ID，让 Infuse 直接锁定目标，实现 100% 精准匹配：
  - `Inception {tmdb-27205}.mkv`
  - `The Matrix {imdb-tt0133093}.mp4`

### 📺 电视剧与动漫命名规则

电视剧和动漫的识别，核心在于 `S00E00`（Season/Episode）这种标准的季集编号格式。

- **标准格式**：`剧集名称 S01E01.mkv`
- **目录结构建议**：将剧集放入按季命名的文件夹中：

```
TV Shows
└── Breaking Bad (2008)     # 剧集主文件夹
    ├── Season 1
    │   ├── Breaking Bad S01E01.mkv
    │   └── ...
    └── Season 2
        └── ...
```

### 🌟 特殊内容处理

| 类型 | 规则 | 示例 |
|------|------|------|
| **特别篇/花絮/OVA** | 归为"第 0 季"，命名 `S00E01` | `Breaking Bad S00E01.mkv` |
| **长篇动漫** | 不划分"季"也要用 `S01` 标识，否则 Infuse 会将所有剧集混在一起 | `Naruto S01E001.mp4` |
| **多版本电影** | 文件名加入版本标签，Infuse 会自动识别并归组。支持：`Director's Cut`, `Extended Cut`, `Theatrical Cut`, `IMAX` | `Get Out (2017) {edition-Alternate Ending}.mp4` |

### ⚠️ 避坑指南

- **特殊字符**：避免在文件名中使用 `\ / : * ? " < > |` 等字符
- **网络协议限制**：通过 UPnP/DLNA 或网盘播放时，深层文件夹路径中的命名方式可能失效（如 `剧名/任意文件夹/S01E02.mkv`）。最保险的做法是确保**文件名本身包含 `S01E02` 这样的明确信息**

### 脚本输出格式对应表

| 类型 | 脚本输出格式 | 说明 |
|------|-------------|------|
| 电影 | `Title (Year) {tmdb-xxxxx}.ext` | 带 TMDB ID 精准匹配 |
| 剧集 | `Title (Year)/Season N/Title SXXEXX.ext` | Season 子目录 + 文件名含 SXXEXX |
| 特别篇 | `Title (Year)/Season 0/Title S00E01.ext` | Season 0 目录 |

## 通知模板

成功时通知：
```
✅ 媒体重命名完成
📂 目录: <subdir>
🎬/📺 TMDB 匹配: <title> (<year>) [ID:<id>]
📝 简介: <overview>...

重命名详情:
  ✅ <原文件名>
     → <新文件名>
  ...
```

失败时通知：
```
❌ 媒体重命名失败
📂 目录: <subdir>
  • <错误原因>
```
