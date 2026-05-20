import pandas as pd
import pymysql
from typing import List
import re


# ================== 1. 规则定义部分 ==================
class RegionRule:
    def __init__(self, rule_id, rule_name, condition, status=1):
        self.rule_id = rule_id
        self.rulename = rule_name
        self.condition = condition
        self.status = status
        self.details = []


class RuleDetail:
    def __init__(self, string_index, reg_rule, reg_value, condition, status=1):
        self.string_index = string_index
        self.reg_rule = reg_rule
        self.reg_value = reg_value
        self.condition = condition
        self.status = status


def get_region_rules():
    db = pymysql.connect(host='192.168.3.2', user='root', password='ubigene2024@yjsw&..', database='web', port=33306)
    cursor = db.cursor()
    sql = '''SELECT * FROM emails_filter_rule_detail as detail  
             LEFT JOIN emails_filter_rule as rule on detail.rule_id=rule.id 
             WHERE rule.status = 1 and rule.id in (3,4,7,36,34,999)'''
    cursor.execute(sql)
    db_result = cursor.fetchall()
    db.close()

    rules_dict = {}
    for row in db_result:
        rule_id, rule_name = row[14], row[15]
        condition = row[10]
        string_index, reg_rule, reg_value = row[4], row[5], row[6]
        if rule_id not in rules_dict:
            rules_dict[rule_id] = RegionRule(rule_id, rule_name, condition)
        detail = RuleDetail(string_index, reg_rule, reg_value, condition)
        rules_dict[rule_id].details.append(detail)
    return list(rules_dict.values())


def is_domain_match(domain_to_check: str, target_domain: str) -> bool:
    if domain_to_check == target_domain: return True
    if domain_to_check.endswith('.' + target_domain): return True
    return False


# ================== 2. 核心判定逻辑 ==================
def get_primary_region(email: str, region_rules: List[RegionRule]) -> str:
    if not isinstance(email, str) or '@' not in email:
        return '其他邮箱'

    email = email.strip().rstrip('.').lower()
    at_next = email.split('@')[-1]
    last = email.split('.')[-1]

    regions = []
    for rule in region_rules:
        name = rule.rulename
        matched_flag = True
        for detail in rule.details:
            if detail.status == 0: continue

            string_to_check = last if detail.string_index == 'last' else at_next
            match_strings = [s.strip().lower() for s in detail.reg_value.split('\n') if s.strip()]

            is_match = False
            if detail.string_index == 'last':
                is_match = string_to_check in match_strings
            else:
                is_match = any(is_domain_match(string_to_check, target) for target in match_strings)

            if detail.condition == 'or':
                if detail.reg_rule == 'in' and is_match:
                    if name not in regions: regions.append(name)
                elif detail.reg_rule == 'notin' and not is_match:
                    if name not in regions: regions.append(name)
            elif detail.condition == 'and':
                if (detail.reg_rule == 'in' and not is_match) or (detail.reg_rule == 'notin' and is_match):
                    matched_flag = False

        if matched_flag and name not in regions:
            regions.append(name)

        if '排除邮箱' in regions:
            return '排除邮箱'

    return regions[0] if regions else '其他邮箱'


# ================== 3. 主程序 ==================
def process_merged_excel():
    input_file = '大合并总表.xlsx'
    output_file = '最终去重分区总表.xlsx'

    print(f"📥 正在读取合并总表: {input_file} ...")
    try:
        df = pd.read_excel(input_file).fillna('')
        initial_count = len(df)
        print(f"✅ 成功读取，共 {initial_count} 行原始记录")
    except Exception as e:
        print(f"❌ 读取失败，错误: {e}")
        return

    email_col = next((col for col in df.columns if str(col).lower().strip() == 'email'), None)
    if not email_col:
        print(f"❌ 找不到 Email 列！现有列名: {list(df.columns)}")
        return

    print("\n💥 正在执行单元格裂变展开 (处理单行多邮箱)...")
    # 1. 容错处理：有人可能用分号分隔，统统替换成逗号
    df[email_col] = df[email_col].astype(str).str.replace(';', ',')
    # 2. 按逗号切割成列表
    df[email_col] = df[email_col].str.split(',')
    # 3. 核心大招：展开列表！一行变多行
    df = df.explode(email_col)

    print(f"✅ 展开完成，当前数据扩展至 {len(df)} 行。")

    print("\n🧹 正在执行深度数据清洗与跨表去重...")
    # 基础清洗：去首尾空格，去末尾多余的句号
    df[email_col] = df[email_col].astype(str).str.strip().str.rstrip('.')

    # 过滤无效行
    df = df[df[email_col] != '']
    df = df[df[email_col].str.contains('@', na=False)]  # 连 @ 都没有的彻底扔掉

    # 去重
    df['Compare_Email'] = df[email_col].str.lower()
    df = df.drop_duplicates(subset=['Compare_Email'], keep='first')
    df = df.drop(columns=['Compare_Email'])

    print(f"✅ 清洗去重完成: 最终保留独立有效数据 {len(df)} 条")

    print("\n🌐 正在连接数据库获取判定规则...")
    try:
        region_rules = get_region_rules()
    except Exception as e:
        print(f"❌ 获取规则失败: {e}")
        return

    print("🚀 正在批量匹配并分区...")
    df['最终归属区'] = df[email_col].apply(lambda x: get_primary_region(x, region_rules))

    print("\n💾 正在保存至新 Excel ...")
    try:
        with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
            for region_name, group_df in df.groupby('最终归属区'):
                save_df = group_df.drop(columns=['最终归属区'])
                safe_sheet_name = re.sub(r'[\\/*?:\[\]]', '_', region_name)[:31]
                save_df.to_excel(writer, sheet_name=safe_sheet_name, index=False)
                print(f"  - 📂 分区 [{safe_sheet_name}]: {len(save_df)} 条")

        print(f"\n🎉 完美收工！已保存至: {output_file}")
    except Exception as e:
        print(f"❌ 保存失败: {e}")


if __name__ == "__main__":
    process_merged_excel()