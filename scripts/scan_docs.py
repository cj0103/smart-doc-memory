#!/usr/bin/env python3
"""
scan_docs.py — 智能文档记忆系统辅助扫描工具
用途：列出目录中所有可处理文档，与 index.json 对比，按哈希判断新增/已修改/未变化
用法：python scan_docs.py <目录路径> [--index-path <index.json路径>] [--json]
"""

import os
import json
import hashlib
import argparse
from datetime import datetime
from pathlib import Path

SUPPORTED_EXTENSIONS = {'.pdf', '.docx', '.doc', '.md', '.txt'}
DEFAULT_INDEX_PATH = os.path.join(os.getcwd(), 'knowledge_base', 'index.json')


def normalize_for_match(s: str) -> str:
    """将中文弯引号等 Unicode 字符归一化，便于文件名匹配"""
    s = s.replace('\u201c', '"').replace('\u201d', '"')  # "" → "
    s = s.replace('\u2018', "'").replace('\u2019', "'")  # '' → '
    s = s.replace('\u00d7', 'X')  # × → X
    s = s.replace('\u00b7', '.')  # · → .
    s = ' '.join(s.split())  # 合并多余空格
    return s


def get_file_hash(filepath: str) -> str:
    """计算文件 SHA256 哈希，用于增量更新判定"""
    h = hashlib.sha256()
    try:
        with open(filepath, 'rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                h.update(chunk)
    except Exception:
        return ''
    return h.hexdigest()


def get_file_mtime(filepath: str) -> str:
    """获取文件最后修改时间，ISO 8601 格式"""
    try:
        mtime = os.path.getmtime(filepath)
        return datetime.fromtimestamp(mtime).strftime('%Y-%m-%dT%H:%M:%S')
    except Exception:
        return ''


def load_index(index_path: str) -> list:
    """加载 index.json，返回已记录的条目列表"""
    if not os.path.exists(index_path):
        return []
    try:
        with open(index_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return []


def build_index_map(index: list) -> dict:
    """构建 归一化文件名 → 条目的映射，用于快速查找（兼容中文弯引号差异）"""
    return {normalize_for_match(item.get('file_name', '')): item for item in index}


def classify_file(filepath: Path, index_map: dict) -> str:
    """
    对单个文件进行分类判定：
    - 'new': 文件名不在 index.json 中
    - 'modified': 文件名存在但哈希不同
    - 'unchanged': 文件名存在且哈希相同
    """
    norm_name = normalize_for_match(filepath.name)
    if norm_name not in index_map:
        return 'new'

    existing = index_map[norm_name]
    existing_hash = existing.get('file_hash', '')
    if not existing_hash:
        # 旧条目没有哈希，视为需要更新
        return 'modified'

    current_hash = get_file_hash(str(filepath))
    if current_hash != existing_hash:
        return 'modified'

    return 'unchanged'


def scan_directory(directory: str, index_path: str = DEFAULT_INDEX_PATH, output_json: bool = False):
    """
    扫描目录，返回新增/已修改/未变化文件分类结果

    Returns:
        dict: {
            'new': [Path, ...],
            'modified': [Path, ...],
            'unchanged': [Path, ...],
            'stats': { 'total': N, 'new': N, 'modified': N, 'unchanged': N }
        }
    """
    directory = Path(directory)
    if not directory.exists():
        print(f'ERROR: 目录不存在: {directory}')
        return {'new': [], 'modified': [], 'unchanged': [], 'stats': {'total': 0, 'new': 0, 'modified': 0, 'unchanged': 0}}

    index = load_index(index_path)
    index_map = build_index_map(index)

    result = {'new': [], 'modified': [], 'unchanged': []}

    for ext in SUPPORTED_EXTENSIONS:
        for f in directory.rglob(f'*{ext}'):
            status = classify_file(f, index_map)
            result[status].append(f)

    stats = {
        'total': sum(len(v) for v in result.values()),
        'new': len(result['new']),
        'modified': len(result['modified']),
        'unchanged': len(result['unchanged'])
    }
    result['stats'] = stats

    if output_json:
        # JSON 输出模式：供 LLM 或其他工具解析
        output = {
            'directory': str(directory),
            'stats': stats,
            'new_files': [
                {
                    'file_name': f.name,
                    'source_path': str(f.resolve()),
                    'file_hash': get_file_hash(str(f)),
                    'last_modified': get_file_mtime(str(f)),
                    'size_kb': round(os.path.getsize(f) / 1024, 1)
                }
                for f in result['new']
            ],
            'modified_files': [
                {
                    'file_name': f.name,
                    'source_path': str(f.resolve()),
                    'file_hash': get_file_hash(str(f)),
                    'last_modified': get_file_mtime(str(f)),
                    'size_kb': round(os.path.getsize(f) / 1024, 1),
                    'old_hash': index_map.get(normalize_for_match(f.name), {}).get('file_hash', '')
                }
                for f in result['modified']
            ]
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        # 人类可读输出
        print(f'\n[扫描目录] {directory}')
        print(f'[全部文档] {stats["total"]} 份')
        print(f'  新增：{stats["new"]} 份 | 已修改：{stats["modified"]} 份 | 未变化：{stats["unchanged"]} 份\n')

        if result['new']:
            print('--- 新增文件 ---')
            for f in result['new']:
                size_kb = os.path.getsize(f) / 1024
                fhash = get_file_hash(str(f))
                mtime = get_file_mtime(str(f))
                print(f'  + {f.name} ({size_kb:.1f} KB)')
                print(f'    路径: {f.resolve()}')
                print(f'    哈希: {fhash[:16]}...  修改时间: {mtime}')
            print()

        if result['modified']:
            print('--- 已修改文件 ---')
            for f in result['modified']:
                size_kb = os.path.getsize(f) / 1024
                fhash = get_file_hash(str(f))
                old_hash = index_map.get(normalize_for_match(f.name), {}).get('file_hash', 'N/A')
                mtime = get_file_mtime(str(f))
                print(f'  * {f.name} ({size_kb:.1f} KB)')
                print(f'    路径: {f.resolve()}')
                print(f'    旧哈希: {old_hash[:16]}... → 新哈希: {fhash[:16]}...')
                print(f'    修改时间: {mtime}')
            print()

        if not result['new'] and not result['modified']:
            print('所有文档均无变化，无需更新。')

    return result


def compute_hash_for_file(filepath: str) -> str:
    """独立计算单个文件的 SHA256 哈希，供外部调用"""
    return get_file_hash(filepath)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='扫描文档目录，按哈希分类新增/已修改/未变化文件')
    parser.add_argument('directory', help='要扫描的目录路径')
    parser.add_argument(
        '--index-path',
        default=DEFAULT_INDEX_PATH,
        help=f'index.json 路径（默认：{DEFAULT_INDEX_PATH}）'
    )
    parser.add_argument(
        '--json',
        action='store_true',
        dest='output_json',
        help='以 JSON 格式输出结果（供工具解析）'
    )
    args = parser.parse_args()
    scan_directory(args.directory, args.index_path, args.output_json)
