import pandas as pd
import requests
import re
import time

# ================= 配置区 =================
INPUT_CSV = "keyword2.csv"  # 您的关键词文件路径
OUTPUT_CSV = "EuropePMC_Emails_Result.csv"  # 导出的结果文件路径
START_DATE = "2026-04-08"  # 查询起始日期 (YYYY-MM-DD)
END_DATE = "2026-05-10"  # 查询结束日期 (YYYY-MM-DD)
MAX_RESULTS_PER_KEYWORD = 1000  # Europe PMC API 单次查询上限建议设为 1000


# ==========================================

def extract_emails(text):
    """从字符串中用正则表达式提取邮箱"""
    if not isinstance(text, str):
        return ""
    emails = re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', text)
    return ", ".join(list(set(emails)))


def fetch_europe_pmc_data(keyword_id, keyword, start_date, end_date, max_results):
    """请求 Europe PMC API 获取指定关键词和日期的文献及作者信息"""
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"

    # 去掉关键词外层的双引号，使用宽泛匹配
    query = f'({keyword}) AND FIRST_PDATE:[{start_date} TO {end_date}]'

    params = {
        'query': query,
        'format': 'json',
        'resultType': 'core',
        'pageSize': min(max_results, 1000)
    }

    # 强制不使用代理，走本地网络
    proxies = {
        "http": None,
        "https": None
    }

    results = []
    try:
        response = requests.get(url, params=params, proxies=proxies, timeout=15)
        response.raise_for_status()
        data = response.json()

        articles = data.get('resultList', {}).get('result', [])

        for article in articles:
            article_id = article.get('pmid', article.get('id', ''))
            title = article.get('title', '')
            pub_date = article.get('firstPublicationDate', '')

            author_list = article.get('authorList', {}).get('author', [])
            for author in author_list:
                first_name = author.get('firstName', '')
                last_name = author.get('lastName', '')
                author_name = f"{first_name} {last_name}".strip()

                affiliations = author.get('authorAffiliationDetailsList', {}).get('authorAffiliation', [])
                email = ""

                for aff in affiliations:
                    aff_str = aff.get('affiliation', '')
                    found_emails = extract_emails(aff_str)
                    if found_emails:
                        email = found_emails
                        break

                if email:
                    results.append({
                        'keyword_id': keyword_id,
                        'Input Keyword': keyword,
                        'ID': article_id,
                        'Title': title,
                        'Publication Date': pub_date,
                        'Author': author_name,
                        'Email': email
                    })

    except requests.exceptions.RequestException as e:
        print(f"[-] 请求出错 ({keyword}): {e}")

    return results


def main():
    print("=== Europe PMC 文献邮箱自动抓取脚本 (生产版) ===")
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

        print(f"[{index + 1}/{len(df_keywords)}] 正在检索: {k_word} ...", end="")

        data = fetch_europe_pmc_data(k_id, k_word, START_DATE, END_DATE, MAX_RESULTS_PER_KEYWORD)
        if data:
            all_extracted_data.extend(data)
            print(f" 提取到 {len(data)} 条")
        else:
            print(" 未找到带邮箱数据")

        # 控制请求频率，防止被封 IP
        time.sleep(0.5)

    if all_extracted_data:
        df_result = pd.DataFrame(all_extracted_data)
        df_result = df_result[
            ['keyword_id', 'Input Keyword', 'ID', 'Title', 'Publication Date', 'Author', 'Email']]

        df_result.drop_duplicates(inplace=True)
        df_result.to_csv(OUTPUT_CSV, index=False, encoding='utf-8-sig')
        print(f"\n[+] 抓取完成！共提取 {len(df_result)} 条数据，已保存至 {OUTPUT_CSV}")
    else:
        print("\n[!] 抓取完成，未提取到任何数据。")


if __name__ == "__main__":
    main()