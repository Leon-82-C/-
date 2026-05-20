#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import csv
import logging
import os
import random
import time
from datetime import datetime
from typing import List, Dict, Optional
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# 精简日志，仅保留核心时间信息
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')
logger = logging.getLogger(__name__)


class PLOSCrawler:
    def __init__(self, chrome_path: str, driver_path: str):
        self.chrome_path = chrome_path
        self.driver_path = driver_path
        self.driver = None
        self.session = requests.Session()
        self.journals = ['plosone', 'plosbiology', 'ploscompbiol', 'plosgenetics', 'plospathogens', 'plosmedicine',
                         'plosntds']
        self.ensure_driver_alive()

    def ensure_driver_alive(self):
        """确保浏览器驱动存活并进行防检测伪装"""
        try:
            if self.driver:
                _ = self.driver.current_url
                return
        except:
            self.driver = None

        if not self.driver:
            try:
                options = webdriver.ChromeOptions()
                # 初始建议关闭 headless 以便观察是否有验证码
                # options.add_argument('--headless')
                options.add_argument('--disable-gpu')
                options.add_argument('--no-sandbox')
                options.add_argument('--window-size=1920,1080')

                # --- 核心防检测设置 ---
                options.add_experimental_option("excludeSwitches", ["enable-automation"])
                options.add_experimental_option('useAutomationExtension', False)
                options.add_argument("--disable-blink-features=AutomationControlled")
                options.binary_location = self.chrome_path

                service = ChromeService(executable_path=self.driver_path)
                self.driver = webdriver.Chrome(service=service, options=options)

                # 抹除 webdriver 特征
                self.driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
                    "source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
                })
                self.driver.set_page_load_timeout(30)
            except Exception as e:
                logger.error(f"驱动初始化失败: {e}")
                raise

    def search_articles(self, journal: str, keyword: str, start: str, end: str, max_p: int) -> List[str]:
        urls = []
        for p in range(1, max_p + 1):
            self.ensure_driver_alive()
            search_url = (f"https://journals.plos.org/{journal}/search?"
                          f"filterStartDate={start}&filterEndDate={end}&"
                          f"q={quote(keyword)}&sortOrder=DATE_NEWEST_FIRST&page={p}")
            try:
                self.driver.get(search_url)

                # 检测是否有 Cloudflare 拦截
                if "cloudflare" in self.driver.page_source.lower() or "captcha" in self.driver.page_source.lower():
                    logger.warning(f"  [!] 检测到人机验证，请在浏览器中手动点击！")
                    time.sleep(10)

                WebDriverWait(self.driver, 20).until(
                    EC.presence_of_element_located(
                        (By.CSS_SELECTOR, "dt.search-results-title, div.search-results-none-found"))
                )

                # 随机滚动模拟真人
                self.driver.execute_script(f"window.scrollBy(0, {random.randint(400, 800)});")

                soup = BeautifulSoup(self.driver.page_source, 'html.parser')
                if soup.find('div', class_='search-results-none-found'): break

                links = soup.select('dt.search-results-title > a')
                if not links: break

                for tag in links:
                    href = tag.get('href')
                    if href and 'article?id=' in href:
                        full = f"https://journals.plos.org{href}" if href.startswith('/') else href
                        if full not in urls: urls.append(full)

                if len(links) < 10: break
                time.sleep(random.uniform(2, 4))
            except:
                break
        return urls

    def extract_info(self, url: str) -> Optional[Dict]:
        try:
            resp = self.session.get(url, timeout=15)
            soup = BeautifulSoup(resp.content, 'html.parser')
            title = soup.find('h1', id='artTitle')
            if not title: return None

            authors = []
            author_items = soup.select('ul#author-list > li')
            for i, li in enumerate(author_items):
                name_tag = li.find('a', class_='author-name')
                meta_div = soup.find('div', id=f'author-meta-{i}')
                email_tag = meta_div.find('a', href=lambda h: h and h.startswith('mailto:')) if meta_div else None
                if name_tag and email_tag:
                    authors.append(
                        {'n': name_tag.get_text(strip=True), 'e': email_tag['href'].replace('mailto:', '').strip()})

            if not authors: return None

            pub = soup.find('li', id='artPubDate')
            p_date = pub.get_text(strip=True).replace('Published: ', '') if pub else "N/A"
            return {'t': title.get_text(strip=True), 'd': p_date, 'auths': authors, 'u': url}
        except:
            return None

    def run(self, kw_file: str, out_file: str, start: str, end: str, pages: int):
        # 读取关键词
        kws = []
        with open(kw_file, 'r', encoding='gbk') as f:
            reader = csv.DictReader(f)
            for row in reader: kws.append(row)

        total_kws = len(kws)
        if not os.path.exists(out_file):
            with open(out_file, 'w', newline='', encoding='utf-8-sig') as f:
                csv.DictWriter(f, fieldnames=['id', 'keyword', 'title', 'date', 'author', 'email', 'url']).writeheader()

        for idx, row in enumerate(kws, 1):
            kid, kw = row.get('id', '0'), row.get('keyword', '').strip()
            # 进度显示：关键词
            logger.info(f"进度: [{idx}/{total_kws}] | 正在搜索关键词: {kw}")

            all_links = []
            for jnl in self.journals:
                links = self.search_articles(jnl, kw, start, end, pages)
                all_links.extend(links)

            all_links = list(set(all_links))
            total_links = len(all_links)
            logger.info(f"  └─ 找到文章链接: {total_links} 条")

            saved_count = 0
            for a_idx, link in enumerate(all_links, 1):
                # 进度显示：文章详情
                info = self.extract_info(link)
                if info:
                    with open(out_file, 'a', newline='', encoding='utf-8-sig') as f:
                        writer = csv.DictWriter(f,
                                                fieldnames=['id', 'keyword', 'title', 'date', 'author', 'email', 'url'])
                        for a in info['auths']:
                            writer.writerow(
                                {'id': kid, 'keyword': kw, 'title': info['t'], 'date': info['d'], 'author': a['n'],
                                 'email': a['e'], 'url': info['u']})
                    saved_count += 1

                if a_idx % 5 == 0 or a_idx == total_links:
                    logger.info(f"     [文章详情进度] 已处理: {a_idx}/{total_links}")

            logger.info(f"  └─ 本次保存成功: {saved_count} 篇文章数据")
            time.sleep(random.uniform(3, 6))

    def close(self):
        if self.driver: self.driver.quit()


if __name__ == "__main__":
    # --- 路径配置 ---
    CHROME = r"E:\work\biopython\140.0.7339.208_chrome\Chrome-bin\chrome.exe"
    DRIVER = r"E:\work\biopython\chromedriver.exe"

    # --- 运行配置 ---
    # 建议先用 2025 年的日期测试，确保逻辑跑通
    bot = PLOSCrawler(CHROME, DRIVER)
    try:
        bot.run('keyword2 - plos.csv', 'plos_results_210_2.csv', '2026-01-10', '2026-02-05', pages=50)
    finally:
        bot.close()
        logger.info("所有任务处理完毕。")