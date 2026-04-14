#!/usr/bin/env python3
"""
Media File Renamer for Infuse + TMDB
=====================================
处理 NAS 上指定子目录内的媒体文件 → TMDB API 搜索匹配 → 按 Infuse 规范重命名

使用方式：
  python3 media_rename.py --dir "子目录名"                    # 预览
  python3 media_rename.py --dir "子目录名" --execute          # 执行
  python3 media_rename.py --dir "子目录名" --type movie       # 强制电影
  python3 media_rename.py --dir "子目录名" --type tv          # 强制剧集

输出：JSON 格式结果（供调用方解析后推送到飞书）
"""

import os
import sys
import json
import re
import time
import shutil
import subprocess
from pathlib import Path
from typing import Optional

# === 配置 ===
# 获取 TMDB API Key: https://www.themoviedb.org/settings/api
TMDB_API_KEY = os.environ.get("TMDB_API_KEY", "YOUR_TMDB_API_KEY_HERE")
TMDB_BASE = "https://api.tmdb.org/3"
# 如需代理，设置环境变量 HTTP_PROXY，如: export HTTP_PROXY=http://127.0.0.1:7890
PROXY_URL = os.environ.get("HTTP_PROXY", "")

# NAS SMB 挂载路径
# 修改为你的实际挂载路径，或设置环境变量 NAS_MEDIA_PATH
NAS_BASE_PATH = Path(
    os.environ.get("NAS_MEDIA_PATH", "/Volumes/你的NAS挂载路径/Videos")
)

# 频率限制退避
REQUEST_INTERVAL = 0.5
MAX_RETRIES = 3

# 视频文件扩展名
VIDEO_EXTS = {'.mp4', '.mkv', '.avi', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.ts', '.iso', '.rmvb'}

# 文件名清洗正则
CLEANUP_PATTERNS = [
    r'\[[^\]]*\]',
    r'\{[^\}]*\}',
    r'【[^】]*】',
    r'「[^」]*」',
    r'\b(BluRay|WEB-DL|WEBRip|HDTV|HDRip|BDRip|CAM|TS|TC|DVDScr|HDCAM|UHD|BDR)\b',
    r'\b(HDR10\+|HDR10|DV|Dolby\s*Vision|DoVi)\b',  # 具体版本优先
    r'\b(1080p|720p|480p|2160p|4K|HDR|SDR|SD|HEVC)\b',  # 通用 HDR 放后面
    r'\b(x264|x265|h264|h265|AVC|HEVC)\b',
    r'\b(AAC|AC3|DDP?5\.1|DTS|FLAC|TrueHD|Atmos|2\.0|5\.1|7\.1)\b',
    r'\b(CHS|CHT|ENG|JPN|KOR|CN|TW)\b',
    r'(简体中字|繁体中字|中英双语|内封字幕|外挂字幕|精校|精修|机翻|校对|翻译|中字|字幕|字幕组|内嵌)',
    r'\b(国|粤|英|日|韩)(语|配|音)\b',
    r'\b\d+fps\b',
    r'\bWEB\b',
    r'\bS\d{1,2}\b',  # S01, S02 等季号
    r'PLUS',  # HDR10.PLUS 残留
    r'\bAMZN\b',  # Amazon 源标记
]

# 季/集匹配正则
SEASON_EPISODE_PATTERNS = [
    re.compile(r'[Ss](\d{1,2})[Ee](\d{1,3})'),
    re.compile(r'[Ss](\d{1,2})\s*[._-]\s*(\d{1,3})'),
    re.compile(r'第\s*(\d{1,2})\s*季'),
    re.compile(r'[Ee]p?\.?\s*(\d{1,3})'),
    re.compile(r'(\d{1,2})\s*[xX×]\s*(\d{1,3})'),  # 1x01
]


def list_video_files(dir_path: Path) -> list:
    """列出目录中的视频文件（不递归）"""
    if not dir_path.exists():
        return []
    files = []
    for f in dir_path.iterdir():
        if f.is_file() and f.suffix.lower() in VIDEO_EXTS:
            files.append(f.name)
    return sorted(files)


def tmdb_request(endpoint: str, params: dict = None) -> dict:
    """发送 TMDB API 请求（curl + api_key + 可选代理，带重试）"""
    url = f"{TMDB_BASE}{endpoint}?api_key={TMDB_API_KEY}"
    cmd = ["curl", "-s", "-m", "15",
           "-H", "Accept: application/json", "-G", url]
    # 有代理时才加 -x 参数
    if PROXY_URL:
        cmd.insert(3, "-x")
        cmd.insert(4, PROXY_URL)
    if params:
        for k, v in params.items():
            cmd.extend(["--data-urlencode", f"{k}={v}"])

    for attempt in range(MAX_RETRIES):
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            if result.returncode != 0 or not result.stdout.strip():
                raise Exception(f"curl rc={result.returncode}, err={result.stderr[:100]}")
            data = json.loads(result.stdout)
            return data
        except json.JSONDecodeError:
            return {}
        except subprocess.TimeoutExpired:
            if attempt < MAX_RETRIES - 1:
                time.sleep(2 ** attempt)
                continue
            return {}
        except Exception:
            if attempt < MAX_RETRIES - 1:
                time.sleep(2 ** attempt)
                continue
            return {}
        finally:
            time.sleep(REQUEST_INTERVAL)

    return {}


def search_movie(query: str, year: str = None) -> Optional[dict]:
    """搜索电影，返回最佳匹配"""
    result = tmdb_request("/search/movie", {"query": query, "language": "zh-CN"})
    results = result.get("results", [])
    if year and results:
        for r in results:
            if r.get("release_date", "")[:4] == year:
                return r
    return results[0] if results else None


def search_tv(query: str, year: str = None) -> Optional[dict]:
    """搜索剧集，返回最佳匹配"""
    result = tmdb_request("/search/tv", {"query": query, "language": "zh-CN"})
    results = result.get("results", [])
    if year and results:
        for r in results:
            if r.get("first_air_date", "")[:4] == year:
                return r
    return results[0] if results else None


def clean_filename(filename: str) -> tuple:
    """清洗文件名，返回 (标题, 年份)"""
    name = Path(filename).stem

    # 先去掉季号标记（避免 S01 混入搜索词）
    name = re.sub(r'[Ss]\d{1,2}\b', '', name)  # S01, S1
    name = re.sub(r'第\s*\d{1,2}\s*季', '', name)  # 第一季
    name = re.sub(r'Season\s*\d{1,2}', '', name, flags=re.IGNORECASE)

    # 提取年份
    year_match = re.search(r'[(\[.\s_-](19|20)(\d{2})[)\].\s_-]', name)
    year = None
    if year_match:
        year = year_match.group(0).strip('()[] ._-')
        name = name[:year_match.start()] + ' ' + name[year_match.end():]  # 去掉年份
    # 兜底：文件名末尾的年份
    if not year:
        tail_match = re.search(r'(?:^|[.\s_-])(19|20)(\d{2})$', name)
        if tail_match:
            year = tail_match.group(0).strip(' ._-')
            name = name[:tail_match.start()].rstrip(' ._-,')

    # 清理各种标签
    for pattern in CLEANUP_PATTERNS:
        name = re.sub(pattern, ' ', name, flags=re.IGNORECASE)

    # 清理连续标点
    name = re.sub(r'[.\-_]{2,}', ' ', name)
    name = re.sub(r'\s+', ' ', name).strip()

    # 去掉首尾数字（但不是年份）
    name = re.sub(r'^\d+\s+', '', name)
    name = name.strip(' ._-,')

    return name, year


def detect_media_type(filenames: list, subdir_name: str) -> str:
    """根据文件名和目录名判断是电影还是剧集"""
    # 单个视频文件 → 电影（优先判断，避免文件名中的 S21 等误判）
    if len(filenames) == 1:
        # 除非目录名明确标记季
        if re.search(r'[Ss]\d{1,2}\b|[Ss]eason|第.季', subdir_name):
            return "tv"
        return "movie"

    # 多个文件 → 检查季/集标记
    text = ' '.join(filenames) + ' ' + subdir_name
    for pattern in SEASON_EPISODE_PATTERNS:
        if pattern.search(text):
            return "tv"

    # 目录名包含 season/季/S01 → 剧集
    if re.search(r'season|第.季|[Ss]\d{1,2}\b', subdir_name, re.IGNORECASE):
        return "tv"

    # 多个文件 → 可能是剧集
    if len(filenames) > 2:
        return "tv"

    return "movie"


def extract_season_episode(filename: str) -> tuple:
    """提取季号和集号，返回 (season, episode)"""
    for pattern in SEASON_EPISODE_PATTERNS:
        match = pattern.search(filename)
        if match:
            groups = match.groups()
            if len(groups) == 2:
                return int(groups[0]), int(groups[1])
            elif len(groups) == 1:
                return int(groups[0]), 0
    return 1, 0


def build_movie_path(title: str, year: str, tmdb_id: int, original_filename: str) -> str:
    """电影: Title (Year) {tmdb-xxxxx}.ext
    加 TMDB ID 标签让 Infuse 100% 精准匹配
    """
    ext = Path(original_filename).suffix
    if year and tmdb_id:
        return f"{title} ({year}) {{tmdb-{tmdb_id}}}{ext}"
    elif year:
        return f"{title} ({year}){ext}"
    else:
        return f"{title}{ext}"


def build_tv_path(title: str, year: str, season: int, episode: int, original_filename: str) -> str:
    """剧集: Title (Year)/Season 1/Title SXXEXX.ext
    Infuse 推荐格式：季号用 Season N 子目录，文件名包含 SXXEXX
    """
    ext = Path(original_filename).suffix
    folder = f"{title} ({year})" if year else title
    season_folder = f"Season {season}" if season > 0 else "Season 0"
    s = f"S{season:02d}"
    if episode > 0:
        file = f"{title} {s}E{episode:02d}{ext}"
    else:
        file = f"{title} {s}{ext}"
    return f"{folder}/{season_folder}/{file}"


def process_subdirectory(subdir_name: str, media_type: str = None, execute: bool = False) -> dict:
    """
    处理指定子目录
    返回 JSON 格式结果
    """
    result = {
        "subdir": subdir_name,
        "status": "pending",
        "type": None,
        "tmdb_match": None,
        "files": [],
        "renames": [],
        "errors": [],
    }

    subdir_path = NAS_BASE_PATH / subdir_name

    # 1. 检查目录是否存在
    if not subdir_path.exists():
        result["status"] = "error"
        result["errors"].append(f"目录不存在: {subdir_path}")
        return result

    # 2. 列出视频文件
    files = list_video_files(subdir_path)
    if not files:
        result["status"] = "error"
        result["errors"].append(f"目录中未找到视频文件: {subdir_path}")
        return result

    result["files"] = files

    # 3. 判断类型
    if media_type:
        detected_type = media_type
    else:
        detected_type = detect_media_type(files, subdir_name)
    result["type"] = detected_type

    # 4. 清洗目录名，搜索 TMDB
    query, year = clean_filename(subdir_name)
    if not query or len(query) < 2:
        # 用第一个文件名来搜索
        query, year = clean_filename(files[0])

    # 5. TMDB 搜索
    if detected_type == "movie":
        match = search_movie(query, year)
    else:
        match = search_tv(query, year)

    if not match:
        result["status"] = "error"
        result["errors"].append(f"TMDB 未找到匹配: 搜索词='{query}', 年份={year}, 类型={detected_type}")
        return result

    # 获取标准化信息
    if detected_type == "movie":
        tmdb_title = match.get("title", query)
        tmdb_year = match.get("release_date", "")[:4] or year
        tmdb_id = match.get("id")
        tmdb_overview = match.get("overview", "")[:100]
    else:
        tmdb_title = match.get("name", query)
        tmdb_year = match.get("first_air_date", "")[:4] or year
        tmdb_id = match.get("id")
        tmdb_overview = match.get("overview", "")[:100]

    result["tmdb_match"] = {
        "title": tmdb_title,
        "year": tmdb_year,
        "id": tmdb_id,
        "overview": tmdb_overview,
        "type": detected_type,
    }

    # 6. 生成重命名方案
    renames = []
    for filename in files:
        src_path = subdir_path / filename

        if detected_type == "movie":
            new_rel = build_movie_path(tmdb_title, tmdb_year, tmdb_id, filename)
        else:
            season, episode = extract_season_episode(filename)
            new_rel = build_tv_path(tmdb_title, tmdb_year, season, episode, filename)

        dst_path = NAS_BASE_PATH / new_rel
        renames.append({
            "src": filename,
            "dst": new_rel,
            "src_path": str(src_path),
            "dst_path": str(dst_path),
        })

    result["renames"] = renames

    # 7. 执行重命名
    if execute:
        success_count = 0
        for r in renames:
            try:
                src = Path(r["src_path"])
                dst = Path(r["dst_path"])
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                r["done"] = True
                success_count += 1
            except Exception as e:
                r["done"] = False
                result["errors"].append(f"重命名失败: {r['src']} → {r['dst']}: {e}")

        if result["errors"]:
            result["status"] = "partial"
        else:
            result["status"] = "success"

        # 清理原子目录（如果所有文件都移走了且目录为空）
        if success_count == len(files) and subdir_path.exists():
            try:
                remaining = list(subdir_path.iterdir())
                if not remaining:
                    subdir_path.rmdir()
            except Exception:
                pass
    else:
        result["status"] = "preview"

    return result


def format_report(result: dict) -> str:
    """格式化结果报告（用于飞书通知）"""
    lines = []

    if result["status"] == "error":
        lines.append("❌ 媒体重命名失败")
        lines.append(f"📂 目录: {result['subdir']}")
        for err in result["errors"]:
            lines.append(f"  • {err}")
        return "\n".join(lines)

    match = result["tmdb_match"]
    lines.append("✅ 媒体重命名完成")
    lines.append(f"📂 目录: {result['subdir']}")
    lines.append(f"{'🎬' if match['type'] == 'movie' else '📺'} TMDB 匹配: {match['title']} ({match['year']}) [ID:{match['id']}]")
    lines.append(f"📝 简介: {match['overview']}...")
    lines.append("")
    lines.append("重命名详情:")

    for r in result["renames"]:
        status = "✅" if r.get("done") else "📋"
        lines.append(f"  {status} {r['src']}")
        lines.append(f"     → {r['dst']}")

    if result["errors"]:
        lines.append("")
        lines.append("⚠️ 错误:")
        for err in result["errors"]:
            lines.append(f"  • {err}")

    return "\n".join(lines)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Media File Renamer for Infuse + TMDB")
    parser.add_argument("--dir", type=str, required=True, help="要处理的子目录名")
    parser.add_argument("--type", type=str, choices=["movie", "tv"], help="强制指定类型")
    parser.add_argument("--execute", action="store_true", help="执行重命名（默认仅预览）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式（供程序解析）")
    args = parser.parse_args()

    result = process_subdirectory(args.dir, args.type, args.execute)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        report = format_report(result)
        print(report)
