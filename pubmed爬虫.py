# -*- coding: utf-8 -*-
import requests
import xml.etree.ElementTree as ET
import re
import argparse
import csv
import sys
import os
import time


def make_request_with_retry(url, params, max_retries=5):
    """
    执行一个带有限重试功能的GET请求。
    如果遇到网络或服务器临时错误，会重试指定次数，并采用指数退避策略。
    """
    initial_delay = 5  # 初始等待5秒
    delay = initial_delay

    # 禁用代理，强制使用本地直连网络
    proxies = {
        "http": None,
        "https": None
    }

    for attempt in range(max_retries):
        try:
            # 在此处加入了 proxies 参数
            response = requests.get(url, params=params, proxies=proxies, timeout=30)  # 增加30秒超时
            response.raise_for_status()  # 如果状态码是 4xx 或 5xx，则抛出异常
            return response
        except requests.exceptions.RequestException as e:
            print(f"\n网络请求时发生错误: {e}", file=sys.stderr)
            if attempt < max_retries - 1:
                print(f"将在 {delay} 秒后进行第 {attempt + 2}/{max_retries} 次重试...", file=sys.stderr)
                time.sleep(delay)
                # 指数退避，但最长等待时间不超过60秒
                delay = min(delay * 2, 60)
            else:
                print(f"已达到最大重试次数 ({max_retries})，请求失败。", file=sys.stderr)
                return None  # 所有重试均失败
    return None


def get_full_text(element):
    """
    智能获取XML节点下的完整文本，包括所有子标签内的文本。
    """
    if element is None:
        return ""
    return "".join(element.itertext()).strip()


def search_pubmed_pmids(keyword, start_date, end_date, api_key=None):
    """
    根据单个关键词和日期范围在PubMed中搜索，并返回PMID列表。
    如果请求失败，返回 None。
    """
    base_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    search_term = f'({keyword}) AND ("{start_date}"[PDAT] : "{end_date}"[PDAT])'

    params_count = {"db": "pubmed", "term": search_term, "retmode": "xml"}
    if api_key:
        params_count['api_key'] = api_key

    try:
        print(f"正在为关键词 '{keyword}' 查询匹配的论文总数...")
        response_count = make_request_with_retry(base_url, params_count)
        if response_count is None: return None  # 请求失败

        root_count = ET.fromstring(response_count.content)
        count_element = root_count.find("Count")

        if count_element is None or int(count_element.text) == 0:
            print(f"关键词 '{keyword}' 在指定日期范围内未找到匹配的论文。")
            return []

        total_count = int(count_element.text)
        print(f"共找到 {total_count} 篇相关论文。")

        print("正在获取所有论文的PMID...")
        params_fetch = {"db": "pubmed", "term": search_term, "retmax": total_count, "retmode": "xml"}
        if api_key:
            params_fetch['api_key'] = api_key

        response_fetch = make_request_with_retry(base_url, params_fetch)
        if response_fetch is None: return None  # 请求失败

        root_fetch = ET.fromstring(response_fetch.content)
        id_list_element = root_fetch.find("IdList")

        return [id_element.text for id_element in id_list_element.findall("Id")] if id_list_element is not None else []

    except ET.ParseError as e:
        print(f"解析XML响应时发生错误: {e}", file=sys.stderr)
        return []  # 解析错误不视为网络失败，返回空列表
    except Exception as e:
        print(f"为关键词 '{keyword}' 搜索时发生未知错误: {e}", file=sys.stderr)
        return []


def find_email(text):
    """
    在给定文本中查找所有不重复的电子邮件地址。
    """
    email_regex = r'[\w\.-]+@[\w\.-]+\.\w+'
    return list(set(re.findall(email_regex, text)))


def fetch_author_email_records(pmid_list, api_key=None):
    """
    根据 PMID 列表批量获取论文信息，并返回一个作者-邮箱记录的列表。
    如果请求失败，返回 None。
    """
    base_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    ids_str = ",".join(pmid_list)
    params = {"db": "pubmed", "id": ids_str, "retmode": "xml", "rettype": "abstract"}
    if api_key:
        params['api_key'] = api_key

    author_email_records = []

    try:
        response = make_request_with_retry(base_url, params)
        if response is None: return None  # 请求失败

        root = ET.fromstring(response.content)

        for article in root.findall(".//PubmedArticle"):
            pmid_element = article.find(".//PMID")
            if pmid_element is None: continue

            paper_info = {
                "pmid": pmid_element.text,
                "title": get_full_text(article.find(".//ArticleTitle")) or "未找到",
                "publication_date": "未找到",
                "entrez_date": "未找到"
            }

            pub_date_element = article.find(".//Article/Journal/JournalIssue/PubDate")
            if pub_date_element is not None:
                year, month, day = pub_date_element.find("Year"), pub_date_element.find("Month"), pub_date_element.find(
                    "Day")
                medline_date = pub_date_element.find("MedlineDate")
                date_parts = [p.text for p in [year, month, day] if p is not None and p.text]
                paper_info["publication_date"] = "-".join(date_parts) if date_parts else (
                    medline_date.text if medline_date is not None else "未找到")

            history = article.find(".//PubmedData/History")
            if history is not None:
                for pub_date in history.findall("PubMedPubDate"):
                    if pub_date.attrib.get("PubStatus") == "entrez":
                        year, month, day = pub_date.find("Year"), pub_date.find("Month"), pub_date.find("Day")
                        date_parts = [p.text.zfill(2) if p.tag != 'Year' else p.text for p in [year, month, day] if
                                      p is not None and p.text]
                        if date_parts:
                            paper_info["entrez_date"] = "-".join(date_parts)
                        break

            author_list = article.find(".//AuthorList")
            if author_list is not None:
                for author in author_list.findall(".//Author"):
                    author_name = " ".join(
                        filter(None, [get_full_text(author.find("ForeName")), get_full_text(author.find("LastName"))]))
                    affiliation_info = author.find(".//AffiliationInfo/Affiliation")

                    if author_name and affiliation_info is not None:
                        emails_found = find_email(get_full_text(affiliation_info))
                        for email in emails_found:
                            author_email_records.append({"author": author_name, "email": email, **paper_info})

        return author_email_records

    except ET.ParseError as e:
        print(f"\n解析详情时出错: {e}", file=sys.stderr)
        return []


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从CSV文件读取关键词，搜索PubMed，并将有邮箱的作者信息存入新的CSV文件。")
    parser.add_argument("input_file", type=str, default="keyword2.csv",
                        help="包含 'id' 和 'keyword' 列的输入CSV文件路径。")
    parser.add_argument("--start_date", type=str, default="2026/04/08", help="开始日期 (格式: YYYY/MM/DD)。")
    parser.add_argument("--end_date", type=str, default="2026/05/10", help="结束日期 (格式: YYYY/MM/DD)。")
    args = parser.parse_args()

    # --- 在此处加入您的 API Key ---
    API_KEY = "1dc0fda5e16412fa9fe8dd265d51707ab409"

    keywords_to_process = []
    try:
        with open(args.input_file, mode='r', encoding='gbk') as infile:
            reader = csv.DictReader(infile)
            keywords_to_process = [{'id': row['id'], 'keyword': row['keyword']} for row in reader if
                                   'id' in row and 'keyword' in row and row['keyword']]
    except FileNotFoundError:
        print(f"错误: 输入文件 '{args.input_file}' 未找到。", file=sys.stderr)
        sys.exit(1)

    if not keywords_to_process:
        print("错误: 输入的CSV文件为空或缺少 'id'/'keyword' 列。", file=sys.stderr)
        sys.exit(1)

    base_name = os.path.splitext(os.path.basename(args.input_file))[0]
    output_filename = f"{base_name}_result.csv"
    headers = ["Input ID", "Input Keyword", "PMID", "Title", "Publication Date", "Entrez Date", "Author", "Email"]
    BATCH_SIZE = 150
    failed_keywords = []

    try:
        with open(output_filename, 'w', newline='', encoding='utf-8-sig') as csvfile:
            writer = csv.writer(csvfile)
            writer.writerow(headers)

            total_keywords = len(keywords_to_process)
            total_records_written = 0

            for index, item in enumerate(keywords_to_process):
                current_id, current_keyword = item['id'], item['keyword']
                print(
                    f"\n{'=' * 60}\n处理中 ({index + 1}/{total_keywords}): ID='{current_id}', Keyword='{current_keyword}'\n{'-' * 60}")

                # 在调用时传入 API Key
                pmids_to_fetch = search_pubmed_pmids(current_keyword, args.start_date, args.end_date, api_key=API_KEY)

                if pmids_to_fetch is None:  # 检查搜索是否最终失败
                    print(f"为关键词 '{current_keyword}' 的搜索请求最终失败，已跳过。", file=sys.stderr)
                    failed_keywords.append(item)
                    continue

                if not pmids_to_fetch: continue

                print(f"\n准备从 {len(pmids_to_fetch)} 篇论文中提取作者邮箱...")

                keyword_failed_in_batch = False
                for i in range(0, len(pmids_to_fetch), BATCH_SIZE):
                    batch_pmids = pmids_to_fetch[i:i + BATCH_SIZE]
                    sys.stdout.write(f"\r正在处理PMID批次... {i + len(batch_pmids)} / {len(pmids_to_fetch)}")
                    sys.stdout.flush()

                    # 在调用时传入 API Key
                    author_records_batch = fetch_author_email_records(pmid_list=batch_pmids, api_key=API_KEY)

                    if author_records_batch is None:  # 检查详情获取是否最终失败
                        print(f"\n为关键词 '{current_keyword}' 的一批PMID详情请求最终失败。", file=sys.stderr)
                        failed_keywords.append(item)
                        keyword_failed_in_batch = True
                        break  # 中断此关键词的后续批次处理

                    for record in author_records_batch:
                        writer.writerow([current_id, current_keyword, record.get('pmid', ''), record.get('title', ''),
                                         record.get('publication_date', ''), record.get('entrez_date', ''),
                                         record.get('author', ''), record.get('email', '')])
                        total_records_written += 1

                    if len(pmids_to_fetch) > BATCH_SIZE and i + BATCH_SIZE < len(pmids_to_fetch):
                        time.sleep(0.5)

                if keyword_failed_in_batch:
                    continue

            print(f"\n\n{'=' * 60}\n所有关键词处理完成。")
            print(f"共写入 {total_records_written} 条作者-邮箱记录。")
            print(f"最终结果已保存到文件: {output_filename}")

    except IOError as e:
        print(f"\n写入文件时发生错误: {e}", file=sys.stderr)

    # --- 新增功能：在脚本末尾打印失败的关键词报告 ---
    if failed_keywords:
        # 去重
        unique_failed_tuples = {tuple(d.items()) for d in failed_keywords}
        unique_failed_list = [dict(t) for t in unique_failed_tuples]

        print(f"\n--- {'!' * 10} 最终失败报告 {'!' * 10} ---")
        print("以下关键词因网络请求在多次重试后仍失败，未能完全处理：")
        for item in unique_failed_list:
            print(f"  - ID: {item['id']}, Keyword: {item['keyword']}")
        print("-" * 46)
    else:
        print("\n所有关键词均处理成功，无失败记录。")