# Media Renamer for Infuse + TMDB

自动将 NAS 上下载的影视资源按 Infuse 规范重命名。

## 功能

- 🎬 **自动识别**：通过 TMDB API 搜索匹配电影/剧集
- 🧹 **智能清洗**：自动去除文件名中的编码、字幕、质量等标签
- 📺 **Infuse 规范**：输出 Infuse 标准命名格式，元数据自动加载
- 🔄 **自动执行**：无需手动确认，支持 JSON 输出

## 快速开始

```bash
# 设置 TMDB API Key（免费获取: https://www.themoviedb.org/settings/api）
export TMDB_API_KEY="你的key"

# 设置 NAS 挂载路径
export NAS_MEDIA_PATH="/Volumes/你的NAS路径/Videos"

# 预览重命名
python3 media_rename.py --dir "目录名"

# 执行重命名
python3 media_rename.py --dir "目录名" --execute --json
```

## 输出格式

### 电影
```
Title (Year) {tmdb-xxxxx}.ext
```

### 剧集
```
Title (Year)/Season N/Title SXXEXX.ext
```

## 依赖

- Python 3（标准库，无需 pip）
- curl（macOS 自带）
- NAS SMB 挂载

## License

MIT
