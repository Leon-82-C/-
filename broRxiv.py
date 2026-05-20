import pandas as pd
import requests
import time
import re

# ================= 配置区 =================
INPUT_CSV = "keyword2 - 副本.csv"
OUTPUT_CSV = "Springer_BMC_Author_Emails.csv"
# 替换为您在 dev.springernature.com 申请的免费 API KEY
API_KEY = "4da40d3194e562e0535030f2a9e17812"
START_YEAR = "2026"
END_YEAR = "2026"
MAX_RESULTS_PER_KEYWORD = 50


# ==========================================

def extract_emails(text):
    if not isinstance(text, str):
        return ""
    emails = re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', text)
    return ", ".join(list(set(emails)))


def fetch_springer_data(keyword_id, keyword, start_year, end_year, max_results):
    # Springer API 端点 (Meta v2)
    url = "http://api.springernature.com/meta/v2/json"

    # 构建查询：包含关键词，并限制在特定的生物学/医学主题，以及出版年份
    # 可以通过 subject 限制只搜生物医学，避免搜出物理学的无关文章
    query = f'keyword:"{keyword}" AND (subject:"Biology" OR subject:"Medicine") AND year:[{start_year} TO {end_year}]'

    params = {
        'q': query,
        'api_key': API_KEY,
        'p': max_results  # 返回结果数量
    }

    results = []
    try:
        response = requests.get(url, params=params, timeout=15)

        # 如果没有配置 API KEY，会返回 401 错误
        if response.status_code == 401:
            print("    [!] API Key 无效或未配置，请前往 Springer Developer 注册。")
            return []

        response.raise_for_status()
        data = response.json()

        records = data.get('records', [])

        for record in records:
            article_id = record.get('identifier', '')
            title = record.get('title', '')
            pub_date = record.get('publicationDate', '')

            # Springer API 的创作者信息
            creators = record.get('creators', [])
            for creator in creators:
                author_name = creator.get('creator', '')

                # Springer API 有时会在机构信息中包含邮箱，有时直接不给
                # 尽最大可能去提取
                email = ""

                # 很多时候 API 元数据不直接提供 email 字段，我们需要扫描机构信息
                institutions = creator.get('institutions', [])
                for inst in institutions:
                    inst_name = inst.get('institution', '')
                    found_emails = extract_emails(inst_name)
                    if found_emails:
                        email = found_emails
                        break

                if email:
                    results.append({
                        'keyword_id': keyword_id,
                        'Input Keyword': keyword,
                        '文章ID': article_id,
                        '文章Title': title,
                        'Publication Date': pub_date,
                        'Author': author_name,
                        'Email': email
                    })

    except requests.exceptions.RequestException as e:
        print(f"[-] 请求出错 ({keyword}): {e}")

    return results


def main():
    print("=== Springer Nature 官方 API 抓取脚本 ===")

    if API_KEY == "YOUR_API_KEY":
        print("警告：您还没有填入真实的 API_KEY，抓取将失败！")

    try:
        df_keywords = pd.read_csv(INPUT_CSV)
    except Exception as e:
        print(f"读取CSV文件失败: {e}")
        return

    all_extracted_data = []

    for index, row in df_keywords.iterrows():
        k_id = row['id']
        k_word = row['keyword']

        print(f"[{index + 1}/{len(df_keywords)}] 正在检索 Springer/BMC: {k_word} ...")

        data = fetch_springer_data(k_id, k_word, START_YEAR, END_YEAR, MAX_RESULTS_PER_KEYWORD)
        if data:
            all_extracted_data.extend(data)
            print(f"    -> 提取到 {len(data)} 条带邮箱的作者信息")
        else:
            print("    -> 未找到带邮箱的信息 (或受限于API权限)")

        time.sleep(1)  # API 调用频率控制

    if all_extracted_data:
        df_result = pd.DataFrame(all_extracted_data)
        df_result = df_result[
            ['keyword_id', 'Input Keyword', '文章ID', '文章Title', 'Publication Date', 'Author', 'Email']]
        df_result.drop_duplicates(inplace=True)
        df_result.to_csv(OUTPUT_CSV, index=False, encoding='utf-8-sig')
        print(f"\n[+] 抓取完成！共提取 {len(df_result)} 条数据，已保存至 {OUTPUT_CSV}")
    else:
        print("\n[!] 抓取完成，未提取到任何带邮箱的作者数据。")


if __name__ == "__main__":
    main()