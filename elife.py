import pandas as pd
import requests
import time
import re

# ================= 配置区 =================
INPUT_CSV = "keyword2 - 副本.csv"
OUTPUT_CSV = "eLife_Author_Emails_Result.csv"
START_DATE = "2026-03-04"
END_DATE = "2026-03-13"

# 抓取控制
MAX_TOTAL_ARTICLES_PER_KEYWORD = 10000  # 您可以把这个数字设置得很大（比如 2000），代表您想获取的总数
PER_PAGE_LIMIT = 100  # ⚠️ 绝对不能超过100，这是 eLife API 的硬性规定！


# ==========================================

def extract_emails_from_text(text):
    if not isinstance(text, str):
        return []
    return re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', text)


def fetch_elife_data(keyword_id, keyword, start_date, end_date, max_total):
    search_url = "https://api.elifesciences.org/search"
    results = []
    fetched_count = 0
    page = 1  # 从第 1 页开始抓取

    try:
        while fetched_count < max_total:
            current_per_page = min(PER_PAGE_LIMIT, max_total - fetched_count)

            params = {
                'for': keyword,
                'start-date': start_date,
                'end-date': end_date,
                'per-page': current_per_page,
                'page': page
            }

            res = requests.get(search_url, params=params, timeout=15)

            # 修复点 1：如果 eLife 返回 404，说明已经翻到超出总页数了，直接正常退出循环
            if res.status_code == 404:
                break

            res.raise_for_status()
            search_data = res.json()

            items = search_data.get('items', [])

            if not items:
                break

            print(f"    -> [第 {page} 页] 找到 {len(items)} 篇文章，正在解析作者详情...")

            for item in items:
                article_id = item.get('id')
                title = item.get('title', '')
                pub_date = item.get('published', '')[:10]

                if not article_id:
                    continue

                article_url = f"https://api.elifesciences.org/articles/{article_id}"
                try:
                    art_res = requests.get(article_url, timeout=15)
                    if art_res.status_code != 200:
                        continue

                    art_data = art_res.json()
                    authors = art_data.get('authors', [])

                    for author in authors:
                        if author.get('type') == 'person':
                            name = author.get('name', {}).get('preferred', 'Unknown Author')
                            emails = author.get('emailAddresses', [])

                            if not emails:
                                affiliations = author.get('affiliations', [])
                                for aff in affiliations:
                                    aff_name = aff.get('name', [])
                                    if isinstance(aff_name, list):
                                        emails.extend(extract_emails_from_text(" ".join(aff_name)))

                            if emails:
                                email_str = ", ".join(list(set(emails)))
                                results.append({
                                    'keyword_id': keyword_id,
                                    'Input Keyword': keyword,
                                    'ID': article_id,
                                    'Title': title,
                                    'Publication Date': pub_date,
                                    'Author': name,
                                    'Email': email_str
                                })

                    time.sleep(0.5)

                except Exception as e:
                    print(f"       [!] 抓取文章详情出错 {article_id}: {e}")

            fetched_count += len(items)

            # 修复点 2：如果本页返回的文章数少于我们请求的数量，说明到底了，没必要再去请求下一页了
            if len(items) < current_per_page:
                break

            page += 1

    except requests.exceptions.RequestException as e:
        print(f"[-] 请求出错 ({keyword}): {e}")

    return results


def main():
    print("=== eLife 官方 API 邮箱自动化抓取脚本 (支持自动翻页) ===")
    print(f"时间范围: {START_DATE} TO {END_DATE}")

    try:
        df_keywords = pd.read_csv(INPUT_CSV, encoding='GBK')
        print(f"成功加载文件 {INPUT_CSV}，共 {len(df_keywords)} 个关键词。")
    except Exception as e:
        print(f"读取CSV文件失败: {e}")
        return

    all_extracted_data = []

    for index, row in df_keywords.iterrows():
        k_id = row['id']
        k_word = row['keyword']

        print(f"\n[{index + 1}/{len(df_keywords)}] 检索 eLife: {k_word} ...")

        data = fetch_elife_data(k_id, k_word, START_DATE, END_DATE, MAX_TOTAL_ARTICLES_PER_KEYWORD)
        if data:
            all_extracted_data.extend(data)
            print(f"    => 本次提取到 {len(data)} 个带邮箱的通讯作者")
        else:
            print("    => 未提取到包含邮箱的数据")

        time.sleep(1)

    if all_extracted_data:
        df_result = pd.DataFrame(all_extracted_data)
        df_result = df_result[
            ['keyword_id', 'Input Keyword', 'ID', 'Title', 'Publication Date', 'Author', 'Email']]
        df_result.drop_duplicates(inplace=True)
        df_result.to_csv(OUTPUT_CSV, index=False, encoding='utf-8-sig')
        print(f"\n[+] 抓取完成！共获得 {len(df_result)} 条数据，已保存至 {OUTPUT_CSV}")
    else:
        print("\n[!] 抓取结束，未找到带邮箱的记录。")


if __name__ == "__main__":
    main()