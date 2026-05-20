import pandas as pd
import time
from datetime import datetime, timedelta
import os
import tempfile
import shutil
import random

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, ElementClickInterceptedException

from typing import Optional, List, Dict, Any


def find_element_by_selectors(driver: WebDriver, selectors: List[str]) -> Optional[WebElement]:
    """按顺序尝试CSS选择器列表，返回第一个找到的元素。"""
    for selector in selectors:
        try:
            element = driver.find_element(By.CSS_SELECTOR, selector)
            if element.is_displayed():
                return element
        except NoSuchElementException:
            continue
    return None


def extract_authors_with_emails_interactive(driver: WebDriver, common_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """备用策略：通过模拟点击弹窗来提取作者和邮箱，确保配对正确。"""
    authors_data = []
    wait = WebDriverWait(driver, 8)
    try:
        num_cor_authors = len(driver.find_elements(By.CSS_SELECTOR, ".corresponding-author a[aria-controls]"))
        if num_cor_authors == 0:
            return []

        print(f"      -> (交互模式) 发现 {num_cor_authors} 位通讯作者，开始逐个处理...")
        for i in range(num_cor_authors):
            try:
                trigger_elements = driver.find_elements(By.CSS_SELECTOR, ".corresponding-author a[aria-controls]")
                if i >= len(trigger_elements): break

                trigger = wait.until(EC.element_to_be_clickable(trigger_elements[i]))
                popup_id = trigger.get_attribute("aria-controls")
                if not popup_id: continue

                driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", trigger)
                time.sleep(0.2)
                trigger.click()

                popup = wait.until(EC.visibility_of_element_located((By.ID, popup_id)))

                author_name = popup.find_element(By.CSS_SELECTOR, ".heading").text.strip()
                email = popup.find_element(By.CSS_SELECTOR, "a[href^='mailto:']").get_attribute('href').replace(
                    'mailto:', '').strip()

                if author_name and email:
                    data = common_data.copy()
                    data.update({'author': author_name, 'email': email})
                    authors_data.append(data)

                popup.find_element(By.CSS_SELECTOR, "button.dropBlock__ctrl--close").click()
                wait.until(EC.invisibility_of_element_located((By.ID, popup_id)))
            except Exception:
                continue
    except Exception:
        pass
    return authors_data


def extract_authors_with_emails_fast(driver: WebDriver, common_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """首选策略：快速直接地从静态HTML中提取作者和邮箱。"""
    authors_data = []
    try:
        authors = driver.find_elements(By.CSS_SELECTOR, "div.contributors span[property='author']")
        for author_element in authors:
            try:
                mail_link = author_element.find_element(By.CSS_SELECTOR, "a[href^='mailto:']")
                email = mail_link.get_attribute('href').replace('mailto:', '').strip()

                author_name_element = author_element.find_element(By.CSS_SELECTOR, 'a')
                author_name = author_name_element.text.strip() or author_name_element.get_attribute(
                    'aria-label') or "N/A"

                data = common_data.copy()
                data.update({'author': author_name, 'email': email})
                authors_data.append(data)
            except NoSuchElementException:
                continue
    except Exception as e:
        print(f"      -> 快速提取时出错: {e}")
    return authors_data


def scrape_thelancet_articles(keyword_df, max_articles_per_keyword=150,
                              output_filename="thelancet_articles.csv"):
    # --- 改动1：使用固定的用户数据目录 ---
    script_dir = os.path.dirname(os.path.abspath(__file__))
    profile_dir = os.path.join(script_dir, "chrome_user_data_lancet")
    if not os.path.exists(profile_dir):
        os.makedirs(profile_dir)
    print(f"本次运行使用固定的用户数据目录: {profile_dir}")
    print("注意：第一次运行可能需要手动登录或过验证，后续运行将自动复用Cookies。")

    driver = None
    try:
        print("正在初始化 undetected-chromedriver...")
        options = uc.ChromeOptions()
        options.add_argument(f"--user-data-dir={profile_dir}")  # 绑定固定目录
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-gpu")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--start-maximized")
        # options.add_argument("--no-proxy-server") # 如果你需要梯子访问，建议注释掉这一行

        # 保持你原有的 Chrome 路径设置
        chrome_path = r"C:\Program Files\Google\Chrome Beta\Application\chrome.exe"

        driver = uc.Chrome(
            options=options,
            browser_executable_path=chrome_path
        )
        print("WebDriver 初始化成功！")

        # 设置较长的页面加载超时，给手动验证留时间
        driver.set_page_load_timeout(120)

        try:
            driver.get("https://www.thelancet.com/")
            # 这里的等待时间稍微缩短，因为如果是老用户可能没有Cookie横幅
            try:
                cookie_btn = WebDriverWait(driver, 5).until(
                    EC.element_to_be_clickable((By.ID, "onetrust-accept-btn-handler"))
                )
                cookie_btn.click()
                print("  -> Cookie横幅已接受。")
            except TimeoutException:
                print("  -> 未出现Cookie横幅（可能已记录），继续。")
        except Exception:
            print("  -> 访问主页出错，尝试直接搜索。")

        # 初始化CSV文件
        if not os.path.exists(output_filename):
            pd.DataFrame(columns=[
                'keyword_id', 'keyword', 'article_id', 'title',
                'publication_date', 'author', 'email'
            ]).to_csv(output_filename, index=False, encoding='utf-8-sig')

        date_to_obj = datetime.now()
        date_from_obj = date_to_obj - timedelta(days=30)
        date_from = date_from_obj.strftime('%Y%m%d')
        date_to = date_to_obj.strftime('%Y%m%d')
        date_range_param = f"{date_from}-{date_to}"
        print(f"搜索日期范围设置为: {date_from_obj.strftime('%Y-%m-%d')} 到今天")

        for index, row in keyword_df.iterrows():
            keyword_id = row['id']
            keyword = row['keyword']
            print(f"\n===== 开始处理关键词: '{keyword}' (ID: {keyword_id}) =====")

            all_authors_for_keyword = []
            try:
                search_url = (f"https://www.thelancet.com/action/doSearch?text1={keyword.replace(' ', '+')}"
                              f"&field1=AllField&Ppub={date_range_param}")
                print(f"  [1/3] 正在导航至搜索页面...")
                driver.get(search_url)

                all_article_links = []
                page_num = 1
                while True:
                    print(f"    - 正在处理第 {page_num} 页...")
                    try:
                        # 尝试等待搜索结果列表加载（15秒超时）
                        WebDriverWait(driver, 15).until(
                            EC.presence_of_element_located((By.CSS_SELECTOR, "li.search__item"))
                        )
                    except TimeoutException:
                        # === 修改：超时后自动判断，绝不暂停 ===
                        page_source = driver.page_source

                        # 检查是否是因为“真的没搜到结果”
                        # Cell Press / Lancet 通常显示 "No results found" 或 "found 0 results"
                        if "No results found" in page_source or "found 0 results" in page_source or "Search for" in page_source:
                            if page_num == 1:
                                print(f"  -> [正常] 关键词 '{keyword}' 无搜索结果，跳过。")
                            else:
                                print(f"  -> [正常] 没有更多搜索结果页了。")
                            break  # 正常退出翻页循环

                        # 如果没有“无结果”提示，却加载不出来，说明被拦截或网络差
                        print(f"  -> [跳过] 第 {page_num} 页加载超时（可能被反爬拦截），不再尝试此页。")
                        break  # 放弃当前关键词的剩余翻页，避免死循环
                        # ========================================

                    article_elements = driver.find_elements(By.CSS_SELECTOR, 'h2.meta__title a[href]')
                    current_page_links = [elem.get_attribute('href') for elem in article_elements]

                    if not current_page_links:
                        if page_num == 1: print(f"  -> 未提取到链接，结束翻页。")
                        break

                    all_article_links.extend(current_page_links)
                    print(f"      -> 本页找到 {len(current_page_links)} 篇。累计 {len(all_article_links)} 篇。")

                    if len(all_article_links) >= max_articles_per_keyword:
                        print(f"    -> 达到 {max_articles_per_keyword} 篇上限，停止翻页。")
                        break

                    try:
                        next_button = driver.find_element(By.CSS_SELECTOR, "a.pagination__btn--next")
                        if "disabled" in next_button.get_attribute("class") or not next_button.is_enabled():
                            print("    -> 已是最后一页。")
                            break
                        driver.execute_script("arguments[0].scrollIntoView(true);", next_button)
                        time.sleep(random.uniform(2, 4))  # 增加一点随机延时
                        next_button.click()
                        page_num += 1
                    except NoSuchElementException:
                        print("    -> 未找到'下一页'按钮，已是最后一页。")
                        break

                if len(all_article_links) > max_articles_per_keyword:
                    all_article_links = all_article_links[:max_articles_per_keyword]

                if not all_article_links: continue

                print(f"  [2/3] 链接收集完毕，共 {len(all_article_links)} 篇。")
                print(f"  [3/3] 开始提取数据...")

                for i, link in enumerate(all_article_links, 1):
                    print(f"    - 文章 {i}/{len(all_article_links)}: {link}")
                    try:
                        driver.get(link)

                        # === 修改：文章页超时直接跳过，不暂停 ===
                        try:
                            # 等待作者栏加载
                            WebDriverWait(driver, 20).until(
                                EC.visibility_of_element_located((By.CSS_SELECTOR, "div.contributors"))
                            )
                        except TimeoutException:
                            print(f"      -> [跳过] 文章页面加载超时（可能需要验证或加载失败），跳过此篇。")
                            continue  # 直接进入下一篇文章循环
                        # ========================================

                        # (可选) 尝试移除遮罩层，不报错即可
                        try:
                            overlay = driver.find_element(By.CLASS_NAME, "onetrust-pc-dark-filter")
                            driver.execute_script("arguments[0].remove();", overlay)
                        except:
                            pass

                        # 展开作者列表
                        try:
                            show_more_button = WebDriverWait(driver, 5).until(
                                EC.element_to_be_clickable((By.CSS_SELECTOR, 'span[data-action="reveal"]')))
                            driver.execute_script("arguments[0].click();", show_more_button)
                            time.sleep(1)
                        except Exception:
                            # 很多时候不需要展开，或者没有这个按钮，直接忽略
                            pass

                        title_selectors = ["h1[property='name']", "h1.article-header__title", "h1"]
                        title_elem = find_element_by_selectors(driver, title_selectors)
                        title = title_elem.text.strip() if title_elem else "N/A"

                        date_selectors = ["span.meta-panel__onlineDate", "span.article-header__update-date__date"]
                        date_elem = find_element_by_selectors(driver, date_selectors)
                        pub_date_str = date_elem.text.strip() if date_elem else "N/A"

                        common_article_data = {'keyword_id': keyword_id, 'keyword': keyword, 'article_id': link,
                                               'title': title, 'publication_date': pub_date_str}

                        # 提取逻辑保持不变
                        extracted_authors = extract_authors_with_emails_fast(driver, common_article_data)
                        if not extracted_authors:
                            extracted_authors = extract_authors_with_emails_interactive(driver, common_article_data)

                        if extracted_authors:
                            all_authors_for_keyword.extend(extracted_authors)

                        # 增加随机等待，降低反爬频率
                        time.sleep(random.uniform(3, 6))

                    except Exception as e:
                        print(f"      -> 处理文章时发生错误 (跳过): {e}")

            except Exception as e:
                print(f"  -> 处理关键词 '{keyword}' 时发生严重错误: {e}")

            if all_authors_for_keyword:
                df = pd.DataFrame(all_authors_for_keyword)
                df.to_csv(output_filename, mode='a', header=False, index=False, encoding='utf-8-sig')
                print(f"  -> 保存点：已将 '{keyword}' 的 {len(all_authors_for_keyword)} 条数据追加。")

    except Exception as e:
        print(f"脚本在执行过程中发生严重错误: {e}")

    finally:
        print("\n===== 准备收尾工作... =====")
        if driver:
            driver.quit()

        # --- 改动4：彻底删除清理临时目录的代码 ---
        # 必须保留目录，以便下次运行时复用 Cookies
        print(f"注意：用户数据已保存在 {profile_dir}，请勿手动删除以保持登录状态。")


def deduplicate_csv(filename="thelancet_articles.csv"):
    """读取CSV文件，根据'email'列去重，然后覆盖原文件"""
    if not os.path.exists(filename):
        print(f"文件 {filename} 不存在，无需去重。")
        return

    print(f"\n===== 开始对 {filename} 进行去重... =====")
    try:
        df = pd.read_csv(filename)
        original_rows = len(df)
        if 'email' not in df.columns:
            print("文件中没有 'email' 列，无法去重。")
            return

        df_dedup = df.drop_duplicates(subset=['email'], keep='first')
        deduped_rows = len(df_dedup)

        df_dedup.to_csv(filename, index=False, encoding='utf-8-sig')
        print(f"去重完成！共移除 {original_rows - deduped_rows} 个重复项。")

    except pd.errors.EmptyDataError:
        print("文件为空，无需去重。")
    except Exception as e:
        print(f"去重过程中发生错误: {e}")


if __name__ == "__main__":
    MAX_ARTICLES = 5000
    OUTPUT_FILE = "thelancet_articles_210_2.csv"

    try:
        keywords_dataframe = pd.read_csv('keyword2 - thelancet.csv', encoding='gbk')
        scrape_thelancet_articles(keywords_dataframe, max_articles_per_keyword=MAX_ARTICLES,
                                  output_filename=OUTPUT_FILE)

        # 爬取结束后，执行去重
        deduplicate_csv(OUTPUT_FILE)

        print("\n===== 全部任务处理完毕。 =====")
    except FileNotFoundError:
        print("致命错误：无法找到 'keyword2 - 副本.csv'。")
    except Exception as e:
        print(f"程序启动时发生严重错误: {e}")