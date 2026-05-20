import pandas as pd
import time
from datetime import datetime
import os
import sys
import re

# 第三方库
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException


def scrape_cell_press_fast_version(keyword_df, start_date_str, max_articles_per_keyword=150,
                                   output_filename="cell_press_articles_fast.csv"):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    profile_dir = os.path.join(script_dir, "chrome_user_data_CELL1")

    if not os.path.exists(profile_dir):
        os.makedirs(profile_dir)

    print(f"--- 极速模式启动 ---")

    driver = None
    try:
        options = uc.ChromeOptions()
        options.add_argument(f"--user-data-dir={profile_dir}")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-gpu")

        # --- 禁止图片/CSS/弹窗 (极致加载速度) ---
        prefs = {
            "profile.managed_default_content_settings.images": 2,
            "profile.default_content_setting_values.notifications": 2,
            #"profile.managed_default_content_settings.stylesheets": 2,
            "profile.managed_default_content_settings.cookies": 1,
            "profile.managed_default_content_settings.javascript": 1
        }
        options.add_experimental_option("prefs", prefs)

        # 'eager': DOM加载完立即操作，不等待资源
        options.page_load_strategy = 'eager'

        chrome_path = r"C:\Program Files\Google\Chrome Beta\Application\chrome.exe"  # <--- 请确保这里是你电脑上的正确路径

        # 简单的路径检查
        if not os.path.exists(chrome_path):
            print(f"\n[严重警告] 找不到 Chrome 路径: {chrome_path}")
            print("请在代码中修改 'chrome_path' 变量为你电脑上的实际路径！\n")
            # 如果路径不存在，这里尝试设为 None 让库自己去找，但可能会再次报错
            chrome_path = None

            # 初始化浏览器
        driver = uc.Chrome(
            options=options,
            browser_executable_path=chrome_path  # 显式传入路径修复报错
        )

        driver.implicitly_wait(2)

        # --- 初始化输出文件 ---
        if not os.path.exists(output_filename):
            pd.DataFrame(columns=[
                'keyword_id', 'keyword', 'article_id', 'title',
                'publication_date', 'author', 'email'
            ]).to_csv(output_filename, index=False, encoding='utf-8-sig')

        # --- 日期参数 ---
        date_from_obj = datetime.strptime(start_date_str, '%Y-%m-%d')
        date_from = date_from_obj.strftime('%Y%m%d')
        date_to = datetime.now().strftime('%Y%m%d')
        date_range_param = f"[{date_from} TO {date_to}2359]"

        # --- 关键词循环 ---
        for index, row in keyword_df.iterrows():
            keyword_id = row['id']
            keyword = row['keyword']
            print(f"\n>>> 处理关键词: '{keyword}'")

            all_authors_for_keyword = []

            try:
                search_url = (f"https://www.cell.com/action/doSearch?text1={keyword.replace(' ', '+')}"
                              f"&field1=AllField&Ppub={date_range_param}")

                driver.get(search_url)

                all_article_links = []
                page_num = 1

                # --- 翻页收集链接 ---
                while True:
                    try:
                        WebDriverWait(driver, 5).until(
                            EC.presence_of_element_located((By.CSS_SELECTOR, "li.search__item"))
                        )
                    except TimeoutException:
                        print(f"  [X] 未加载到结果列表或已被反爬拦截")
                        break

                    article_elements = driver.find_elements(By.CSS_SELECTOR, 'h2.meta__title a[href]')
                    current_page_links = [elem.get_attribute('href') for elem in article_elements]

                    if not current_page_links:
                        break

                    all_article_links.extend(current_page_links)
                    print(f"    Page {page_num}: 获取 {len(current_page_links)} 条 (累计 {len(all_article_links)})")

                    if len(all_article_links) >= max_articles_per_keyword:
                        break

                    try:
                        next_button = driver.find_element(By.CSS_SELECTOR, "a.pagination__btn--next")
                        if "disabled" in next_button.get_attribute("class"):
                            break

                        driver.execute_script("arguments[0].click();", next_button)
                        page_num += 1
                        time.sleep(0.5)
                    except NoSuchElementException:
                        break

                all_article_links = all_article_links[:max_articles_per_keyword]

                if not all_article_links:
                    continue

                print(f"  -> 开始极速抓取 {len(all_article_links)} 篇文章...")

                # --- 详情页抓取 ---
                for i, link in enumerate(all_article_links, 1):
                    sys.stdout.write(f"\r    Processing [{i}/{len(all_article_links)}]")
                    sys.stdout.flush()

                    try:
                        driver.get(link)

                        try:
                            WebDriverWait(driver, 4).until(
                                EC.presence_of_element_located((By.CSS_SELECTOR, "div.contributors"))
                            )
                        except TimeoutException:
                            title_lower = driver.title.lower()
                            if "challenge" in title_lower or "robot" in title_lower:
                                # 遇到验证直接跳过
                                continue
                            else:
                                continue

                        title = "N/A"
                        try:
                            # 策略 1: 优先读取 Meta 数据 (不受 CSS 禁用影响，最准)
                            meta_title = driver.find_element(By.CSS_SELECTOR, "meta[name='citation_title']")
                            title = meta_title.get_attribute("content").strip()
                        except:
                            # 策略 2: 如果 Meta 没找到，找页面唯一的 H1，并强制读取隐藏文本
                            try:
                                h1_element = driver.find_element(By.CSS_SELECTOR, "h1")
                                # 使用 textContent 而不是 .text，这样即使 CSS 禁用了也能读到文字
                                title = h1_element.get_attribute("textContent").strip()
                            except:
                                title = "N/A"

                        try:
                            pub_date_str = driver.find_element(By.CSS_SELECTOR,
                                                               "span.meta-panel__onlineDate").text.strip()
                        except:
                            pub_date_str = "N/A"

                        authors = driver.find_elements(By.CSS_SELECTOR, "div.contributors span[property='author']")

                        for author_element in authors:
                            # 查找是否有邮箱链接
                            mail_links = author_element.find_elements(By.CSS_SELECTOR, "a[href^='mailto:']")

                            if mail_links:
                                email = mail_links[0].get_attribute('href').replace('mailto:', '').strip()
                                author_name = "Unknown"

                                try:
                                    # --- 修复逻辑开始 ---
                                    # 策略 1: 尝试直接定位纯净的姓名标签 (Cell Press 标准结构)
                                    try:
                                        name_node = author_element.find_element(By.CSS_SELECTOR, ".loa__author-name")
                                        author_name = name_node.text.strip()
                                    except NoSuchElementException:
                                        # 策略 2: 如果找不到特定class，尝试找内部的第一个链接文本
                                        try:
                                            # 很多时候名字是包裹在第一个 <a> 标签里的
                                            name_node = author_element.find_element(By.CSS_SELECTOR, "a")
                                            # 确保这个链接不是邮箱链接（邮箱链接通常没有文本或文本是空的）
                                            if "mailto" not in name_node.get_attribute("href"):
                                                author_name = name_node.text.strip()
                                            else:
                                                raise Exception("First link is mailto")
                                        except:
                                            # 策略 3: 暴力获取文本并清洗 (兜底方案)
                                            raw_text = author_element.text.split('\n')[0].strip()
                                            # 使用正则去除末尾的数字(上标)、星号、逗号等
                                            # 匹配模式：去除末尾连续的 数字、逗号、星号、†、‡ 等符号
                                            author_name = re.sub(r'[\d,\*\†\‡\§\s]+$', '', raw_text)
                                    # --- 修复逻辑结束 ---

                                except Exception as e:
                                    print(f"Name Extraction Error: {e}")
                                    author_name = "Unknown"

                                all_authors_for_keyword.append({
                                    'keyword_id': keyword_id,
                                    'keyword': keyword,
                                    'article_id': link,
                                    'title': title,
                                    'publication_date': pub_date_str,
                                    'author': author_name,  # 使用清洗后的名字
                                    'email': email
                                })

                    except Exception:
                        continue

                print(f"\n    -> 关键词完成。收集邮箱: {len(all_authors_for_keyword)}")

            except Exception as e:
                print(f"  [Error] 关键词层级错误: {e}")

            if all_authors_for_keyword:
                df = pd.DataFrame(all_authors_for_keyword)
                df.to_csv(output_filename, mode='a', header=False, index=False, encoding='utf-8-sig')

    except Exception as e:
        print(f"Fatal Error: {e}")

    finally:
        if driver:
            try:
                driver.quit()
            except:
                pass


if __name__ == "__main__":
    # 配置区域
    START_DATE = "2026-1-10"
    MAX_ARTICLES = 30000

    try:
        # 读取关键词文件逻辑
        if os.path.exists('keyword2 - cell.csv'):
            keywords_dataframe = pd.read_csv('keyword2.csv', encoding='gbk')
        elif os.path.exists('keyword2 - 副本.csv'):
            keywords_dataframe = pd.read_csv('keyword2.csv', encoding='gbk')
        else:
            keywords_dataframe = pd.DataFrame({'id': [1], 'keyword': ['cancer']})

        scrape_cell_press_fast_version(keywords_dataframe, START_DATE, max_articles_per_keyword=MAX_ARTICLES)

    except Exception as e:
        print(f"Start Error: {e}")