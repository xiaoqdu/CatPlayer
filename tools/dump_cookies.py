"""从本机浏览器导出 cookie 为 Netscape 格式（cookies.txt），供 yt-dlp 复用。

用法:
    python tools/dump_cookies.py [chrome|edge|firefox] [输出路径]
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'yt-dlp'))

from yt_dlp.cookies import YoutubeDLCookieJar, extract_cookies_from_browser


def main():
    browser = sys.argv[1] if len(sys.argv) > 1 else 'chrome'
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cookies.txt')

    print(f'读取 {browser} cookie ...')
    jar = extract_cookies_from_browser(browser)
    jar.save(out, ignore_discard=True, ignore_expires=False)

    hosts = {}
    for c in jar:
        hosts.setdefault(c.domain, 0)
        hosts[c.domain] += 1
    print(f'共 {len(jar)} 条 cookie，已写入 {out}')
    for d in sorted(hosts, key=lambda x: -hosts[x])[:12]:
        print(f'  {d}: {hosts[d]}')
    print('抖音相关:', {k: v for k, v in hosts.items() if 'douyin' in k or 'bytedance' in k or 'amemv' in k})


if __name__ == '__main__':
    main()