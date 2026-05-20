#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Nature网站爬虫脚本
用于爬取Nature网站上的文章信息，包括文章ID、标题、日期、作者信息等
（最终版：结合了精确日期筛选和原始的详细信息提取逻辑）
"""

import requests
import csv
import time
import json
import re
import os
from bs4 import BeautifulSoup
from urllib.parse import urlencode, urljoin
from typing import List, Dict, Optional
import logging
from datetime import datetime

# 设置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class NatureCrawler:
    def __init__(self):
        self.base_url = "https://www.nature.com"
        self.search_url = "https://www.nature.com/search"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
        })

    def load_keywords(self, csv_file: str) -> List[Dict[str, str]]:
        """加载关键词CSV文件"""
        keywords = []
        try:
            encodings = ['utf-8', 'utf-8-sig', 'gbk', 'gb2312', 'latin-1']
            for encoding in encodings:
                try:
                    with open(csv_file, 'r', encoding=encoding) as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            if row.get('keyword') and row.get('id'):
                                keywords.append({
                                    'id': row['id'],
                                    'keyword': row['keyword'].strip()
                                })
                    logger.info(f"成功加载 {len(keywords)} 个关键词 (编码: {encoding})")
                    return keywords
                except UnicodeDecodeError:
                    continue
            logger.error(f"加载关键词文件 '{csv_file}' 失败，请检查文件是否存在和编码。")
            return []
        except Exception as e:
            logger.error(f"加载关键词文件失败: {e}")
            return []

    def search_articles(self, keyword: str) -> List[str]:
        """
        根据关键词搜索最近30天的文章，并返回所有匹配的文章链接列表。
        """
        article_links = []
        page = 1

        while True:
            try:
                # 构建带有 "last_30_days" 日期范围的搜索URL
                params = {
                    'q': keyword,
                    'page': page,
                    'order': 'date_desc',
                    'date_range': 'last_30_days'
                }

                search_url = f"{self.search_url}?{urlencode(params)}"
                logger.info(f"搜索关键词: '{keyword}', 第 {page} 页, 日期范围: 最近30天")

                response = self.session.get(search_url, timeout=30)
                response.raise_for_status()

                soup = BeautifulSoup(response.content, 'html.parser')

                # 查找文章链接
                article_elements = soup.select('li.app-article-list-row__item h3.c-card__title a')

                if not article_elements:
                    logger.info(f"关键词 '{keyword}' 第 {page} 页没有找到更多文章，该关键词搜索结束")
                    break

                new_links_found = False
                for element in article_elements:
                    href = element.get('href')
                    if href and '/articles/' in href:
                        full_url = urljoin(self.base_url, href)
                        if full_url not in article_links:
                            article_links.append(full_url)
                            new_links_found = True

                if not new_links_found:
                    logger.info(f"关键词 '{keyword}' 第 {page} 页未发现新文章链接，搜索结束")
                    break

                time.sleep(2)
                page += 1

            except requests.exceptions.RequestException as e:
                logger.error(f"搜索关键词 '{keyword}' 第 {page} 页时网络请求出错: {e}")
                break

        logger.info(f"关键词 '{keyword}' 在最近30天内共找到 {len(article_links)} 篇文章")
        return article_links

    def extract_article_info(self, article_url: str) -> Optional[Dict]:
        """提取单篇文章的详细信息"""
        try:
            response = self.session.get(article_url, timeout=30)
            response.raise_for_status()

            soup = BeautifulSoup(response.content, 'html.parser')

            article_id = self.extract_article_id(article_url)
            title = self.extract_title(soup)
            published_date = self.extract_published_date(soup)
            authors = self.extract_authors(soup)

            if not title or not authors:
                logger.warning(f"文章 {article_url} 缺少必要信息或无带邮箱的作者，跳过")
                return None

            return {
                'article_id': article_id,
                'title': title,
                'published_date': published_date,
                'authors': authors,
                'url': article_url
            }

        except Exception as e:
            logger.error(f"提取文章信息失败 {article_url}: {e}")
            return None

    def extract_article_id(self, url: str) -> str:
        """从URL中提取文章ID"""
        match = re.search(r'/articles/([^/?]+)', url)
        return match.group(1) if match else ""

    def extract_title(self, soup: BeautifulSoup) -> str:
        """提取文章标题"""
        title_selectors = [
            'h1[data-test="article-title"]',
            'h1.c-article-title',
            'h1.article-title',
            'h1',
            '[data-test="article-title"]'
        ]
        for selector in title_selectors:
            title_elem = soup.select_one(selector)
            if title_elem:
                return title_elem.get_text().strip()
        return ""

    def extract_published_date(self, soup: BeautifulSoup) -> str:
        """提取发表日期（恢复为原始复杂版本）"""
        published_date = ""
        # 方法4: 优先从meta标签获取
        meta_published = soup.find('meta', {'name': 'citation_publication_date'})
        if meta_published and meta_published.get('content'):
            return meta_published.get('content', '')

        # 方法1: 查找包含"Published:"文本的元素
        published_elements = soup.find_all(text=re.compile(r'Published:\s*\d+', re.I))
        for elem in published_elements:
            parent = elem.parent
            if parent:
                text = parent.get_text().strip()
                date_match = re.search(r'Published:\s*([^|]+)', text, re.I)
                if date_match:
                    published_date = date_match.group(1).strip()
                    break
        if published_date: return published_date

        # 方法3: 查找所有包含日期的元素
        date_elements = soup.find_all(['time', 'span', 'div'], string=re.compile(r'\d{1,2}\s+\w+\s+\d{4}'))
        for elem in date_elements:
            text = elem.get_text().strip()
            if 'Published:' in text or 'published' in text.lower():
                date_match = re.search(r'(\d{1,2}\s+\w+\s+\d{4})', text)
                if date_match:
                    published_date = date_match.group(1)
                    break
        if published_date: return published_date

        # 方法5: 查找所有文本节点中的日期
        all_text = soup.get_text()
        date_patterns = [
            r'Published:\s*(\d{1,2}\s+\w+\s+\d{4})',
            r'(\d{1,2}\s+\w+\s+\d{4})',
            r'(\d{4}-\d{2}-\d{2})'
        ]
        for pattern in date_patterns:
            match = re.search(pattern, all_text, re.I)
            if match:
                published_date = match.group(1) if 'Published:' in pattern else match.group(0)
                break

        return published_date

    def extract_authors(self, soup: BeautifulSoup) -> List[Dict]:
        """提取作者信息（恢复为原始复杂版本）"""
        authors = []
        logger.info("开始提取作者信息...")

        # 方法1: 从JavaScript dataLayer中提取作者名，从mailto链接中提取邮箱
        authors = self.extract_authors_from_js_and_mailto(soup)
        if authors:
            logger.info(f"从JavaScript和mailto链接找到 {len(authors)} 个作者")
            return authors

        # 方法2: 查找作者列表中的邮箱链接
        logger.info("尝试查找邮箱链接")
        email_links = soup.find_all('a', href=re.compile(r'mailto:', re.I))
        logger.info(f"找到 {len(email_links)} 个邮箱链接")

        for link in email_links:
            email = link.get('href', '').replace('mailto:', '')
            if email:
                author_name = link.get_text().strip()
                if author_name and self.is_valid_author_name(author_name):
                    authors.append({'name': author_name, 'email': email})
                    logger.info(f"找到作者: {author_name} - {email}")

        # 方法3: 查找所有邮箱，然后匹配作者名
        if not authors:
            logger.info("尝试备用方法：先找邮箱再匹配作者名")
            authors = self.extract_authors_alternative(soup)

        logger.info(f"总共找到 {len(authors)} 个有邮箱的作者")
        return authors

    def extract_authors_from_js_and_mailto(self, soup: BeautifulSoup) -> List[Dict]:
        """从JavaScript dataLayer和mailto链接中提取作者信息"""
        authors = []
        try:
            author_names = []
            script_tags = soup.find_all('script', type='application/ld+json')
            for script in script_tags:
                try:
                    data = json.loads(script.string)
                    if 'mainEntity' in data and 'author' in data['mainEntity']:
                        authors_data = data['mainEntity']['author']
                        if isinstance(authors_data, list):
                            for author in authors_data:
                                if isinstance(author, dict) and 'name' in author:
                                    author_names.append(author['name'])
                                elif isinstance(author, str):
                                    author_names.append(author)
                except:
                    continue

            if not author_names:
                script_tags = soup.find_all('script')
                for script in script_tags:
                    if script.string and 'dataLayer' in script.string and 'authors' in script.string:
                        try:
                            match = re.search(r'"authors":\[(.*?)\]', script.string)
                            if match:
                                authors_str = match.group(1)
                                author_matches = re.findall(r'"([^"]+)"', authors_str)
                                author_names.extend(author_matches)
                        except:
                            continue

            logger.info(f"从JavaScript中找到 {len(author_names)} 个作者名")
            email_links = soup.find_all('a', href=re.compile(r'mailto:', re.I))
            logger.info(f"找到 {len(email_links)} 个mailto链接")

            for link in email_links:
                email = link.get('href', '').replace('mailto:', '')
                if email:
                    author_name = link.get_text().strip()
                    if author_name and self.is_valid_author_name(author_name):
                        authors.append({'name': author_name, 'email': email})
                        logger.info(f"从mailto链接找到作者: {author_name} - {email}")

            if author_names and len(authors) < len(email_links):
                for link in email_links:
                    email = link.get('href', '').replace('mailto:', '')
                    if email and not any(author['email'] == email for author in authors):
                        link_text = link.get_text().strip()
                        for author_name in author_names:
                            if (author_name.lower() in link_text.lower() or link_text.lower() in author_name.lower()):
                                authors.append({'name': author_name, 'email': email})
                                logger.info(f"匹配到作者: {author_name} - {email}")
                                break
        except Exception as e:
            logger.error(f"从JavaScript和mailto链接提取作者失败: {e}")
        return authors

    def extract_authors_alternative(self, soup: BeautifulSoup) -> List[Dict]:
        """备用方法提取作者信息"""
        authors = []
        email_pattern = re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}')
        emails = list(set(email_pattern.findall(str(soup))))
        logger.info(f"在页面中找到 {len(emails)} 个唯一邮箱")

        for email in emails:
            author_name = self.find_author_name_near_email(soup, email)
            if author_name:
                authors.append({'name': author_name, 'email': email})
                logger.info(f"匹配到作者: {author_name} - {email}")
        return authors

    def find_author_name_near_email(self, soup: BeautifulSoup, email: str) -> str:
        """查找邮箱附近的作者名"""
        email_elem = soup.find(text=re.compile(re.escape(email)))
        if email_elem:
            parent = email_elem.parent
            for elem in [parent] + list(parent.find_previous_siblings()) + list(parent.find_next_siblings()):
                text = elem.get_text().strip()
                if self.is_valid_author_name(text):
                    return text

            current = email_elem.parent
            for _ in range(5):
                if current:
                    author_links = current.find_all('a')
                    for link in author_links:
                        text = link.get_text().strip()
                        if self.is_valid_author_name(text):
                            return text
                    current = current.parent
                else:
                    break
        return ""

    def is_valid_author_name(self, text: str) -> bool:
        """验证是否为有效的作者名"""
        invalid_texts = [
            'skip to main content', 'about', 'contact', 'privacy', 'terms', 'cookie',
            'published', 'article', 'journal', 'nature', 'doi', 'issn', 'volume',
            'abstract', 'introduction', 'methods', 'results', 'discussion',
            'author information', 'et al', 'correspondence'
        ]
        text_lower = text.lower().strip()
        if not text or len(text) < 3 or len(text) > 50:
            return False
        for invalid in invalid_texts:
            if invalid in text_lower:
                return False
        if re.search(r'[\d#@$%^&*()_+=\[\]{}|\\;:"<>?,/]', text):
            return False
        return ' ' in text and len(text.split()) <= 5

    def save_to_csv(self, data: List[Dict], output_file: str, append_mode: bool = False):
        """保存数据到CSV文件"""
        try:
            file_exists = append_mode and os.path.exists(output_file)
            with open(output_file, 'a' if append_mode else 'w', newline='', encoding='utf-8-sig') as f:
                fieldnames = ['keyword_id', 'keyword', 'article_id', 'title',
                              'published_date', 'author_name', 'author_email']
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                if not file_exists:
                    writer.writeheader()

                for item in data:
                    for author in item['authors']:
                        writer.writerow({
                            'keyword_id': item['keyword_id'],
                            'keyword': item['keyword'],
                            'article_id': item['article_id'],
                            'title': item['title'],
                            'published_date': item['published_date'],
                            'author_name': author['name'],
                            'author_email': author['email']
                        })
            mode_text = "追加" if append_mode else "保存"
            logger.info(f"数据已{mode_text}到 {output_file}")
        except Exception as e:
            logger.error(f"保存CSV文件失败: {e}")

    def crawl(self, keywords_file: str, output_file: str):
        """主爬取函数"""
        logger.info("设置搜索日期范围为: 最近30天")

        keywords = self.load_keywords(keywords_file)
        if not keywords:
            return

        is_first_write = not os.path.exists(output_file)

        for i, keyword_info in enumerate(keywords, 1):
            keyword = keyword_info['keyword']
            keyword_id = keyword_info['id']
            logger.info(f"处理关键词 {i}/{len(keywords)}: {keyword}")

            article_links = self.search_articles(keyword)
            keyword_data = []

            for j, article_url in enumerate(article_links, 1):
                logger.info(f"  处理文章 {j}/{len(article_links)}: {article_url}")
                article_info = self.extract_article_info(article_url)
                if article_info and article_info.get('authors'):
                    article_info['keyword_id'] = keyword_id
                    article_info['keyword'] = keyword
                    keyword_data.append(article_info)
                time.sleep(1)

            if keyword_data:
                self.save_to_csv(keyword_data, output_file, append_mode=not is_first_write)
                is_first_write = False
                logger.info(f"关键词 '{keyword}' 处理完成，已保存/追加 {len(keyword_data)} 篇文章的数据")
            else:
                logger.info(f"关键词 '{keyword}' 在最近30天内没有找到可用的数据")
            time.sleep(3)
        logger.info("所有关键词爬取完成。")


def main():
    """主函数"""
    crawler = NatureCrawler()
    keywords_file = "keyword2.csv"
    output_file = "nature_articles_5_10.csv"
    crawler.crawl(keywords_file, output_file)


if __name__ == "__main__":
    main()