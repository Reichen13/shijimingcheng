import streamlit as st
import pandas as pd
import datetime
from dateutil import parser
import uuid
import time
import io
import sqlite3
import hashlib
import re # 正则表达式，用于动态列匹配

# --- 尝试导入高级库 ---
try:
    import plotly.express as px
    HAS_PLOTLY = True
except ImportError:
    HAS_PLOTLY = False

try:
    from github import Github, InputFileContent
    HAS_GITHUB = True
except ImportError:
    HAS_GITHUB = False

# --- 页面配置 ---
st.set_page_config(
    page_title="世纪名城 ERP | V27.0 企业增强版", 
    layout="wide", 
    page_icon="🏙️",
    initial_sidebar_state="expanded"
)

# ==============================================================================
# 0. 核心工具与数据库层 (SQLite 集成)
# ==============================================================================

DB_FILE = "property_erp.db"

def get_db_connection():
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    return conn

def init_db_tables():
    """初始化 SQLite 表结构"""
    conn = get_db_connection()
    c = conn.cursor()
    
    # 定义表结构 SQL
    tables_sql = [
        """CREATE TABLE IF NOT EXISTS ledger (
            流水号 TEXT PRIMARY KEY, 房号 TEXT, 业主 TEXT, 费用类型 TEXT, 
            应收 REAL, 实收 REAL, 减免金额 REAL, 欠费 REAL, 
            收费区间 TEXT, 状态 TEXT, 收费日期 TEXT, 收据编号 TEXT, 
            备注 TEXT, 操作人 TEXT, 来源文件 TEXT, 归属年月 TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS parking_ledger (
            流水号 TEXT PRIMARY KEY, 车位编号 TEXT, 车位类型 TEXT, "业主/车主" TEXT, 
            联系电话 TEXT, 收费起始 TEXT, 收费截止 TEXT, 单价 REAL, 
            应收 REAL, 实收 REAL, 减免金额 REAL, 欠费 REAL, 
            收据编号 TEXT, 收费日期 TEXT, 备注 TEXT, 操作人 TEXT, 收费区间 TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS rooms_db (
            房号 TEXT PRIMARY KEY, 业主 TEXT, 联系电话 TEXT, 备用电话 TEXT, 
            房屋状态 TEXT, 收费面积 REAL, 物业费单价 REAL, "物业费标准/年" REAL, "电梯费标准/年" REAL
        )""",
        """CREATE TABLE IF NOT EXISTS waiver_requests (
            申请单号 TEXT PRIMARY KEY, 房号 TEXT, 业主 TEXT, 费用类型 TEXT, 
            原应收 REAL, 申请减免金额 REAL, 拟实收 REAL, 申请原因 TEXT, 
            申请人 TEXT, 申请时间 TEXT, 审批状态 TEXT, 审批意见 TEXT, 审批人 TEXT, 关联账单号 TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS wallet_db (
            房号 TEXT PRIMARY KEY, 业主 TEXT, 账户余额 REAL, 最后更新时间 TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS transaction_log (
            流水号 TEXT PRIMARY KEY, 时间 TEXT, 房号 TEXT, 交易类型 TEXT, 
            发生金额 REAL, 账户余额快照 REAL, 关联单号 TEXT, 备注 TEXT, 操作人 TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 时间 TEXT, 操作人 TEXT, 动作 TEXT, 详情 TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS master_units (
            房号 TEXT PRIMARY KEY, 资源类型 TEXT, 计费面积 REAL, 状态 TEXT, 所属项目 TEXT, 交付日期 TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS master_relations (
            关系流水号 TEXT PRIMARY KEY, 房号 TEXT, 客户姓名 TEXT, 身份角色 TEXT, 
            是否缴费人 TEXT, 开始日期 TEXT, 结束日期 TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS master_fees (
            标准代码 TEXT PRIMARY KEY, 费用名称 TEXT, 财务科目 TEXT, 税率 REAL, 
            单价 REAL, 计费周期 TEXT, 计算公式 TEXT
        )"""
    ]
    
    for sql in tables_sql:
        c.execute(sql)
    conn.commit()
    conn.close()

# 初始化数据库
init_db_tables()

# --- 数据加载与同步工具 ---

def load_data_from_db():
    """从 SQLite 加载数据到 Session State"""
    conn = get_db_connection()
    try:
        st.session_state.ledger = pd.read_sql("SELECT * FROM ledger", conn).fillna("")
        st.session_state.parking_ledger = pd.read_sql("SELECT * FROM parking_ledger", conn).fillna("")
        st.session_state.rooms_db = pd.read_sql("SELECT * FROM rooms_db", conn).fillna("")
        st.session_state.waiver_requests = pd.read_sql("SELECT * FROM waiver_requests", conn).fillna("")
        st.session_state.wallet_db = pd.read_sql("SELECT * FROM wallet_db", conn).fillna("")
        st.session_state.audit_logs = pd.read_sql("SELECT * FROM audit_logs", conn).fillna("")
        st.session_state.transaction_log = pd.read_sql("SELECT * FROM transaction_log", conn).fillna("")
        st.session_state.master_units = pd.read_sql("SELECT * FROM master_units", conn).fillna("")
        st.session_state.master_relations = pd.read_sql("SELECT * FROM master_relations", conn).fillna("")
        st.session_state.master_fees = pd.read_sql("SELECT * FROM master_fees", conn).fillna("")
        
        # 强制转换数字列，防止加载为字符串
        numeric_cols = ['应收', '实收', '减免金额', '欠费', '账户余额', '发生金额', '计费面积', '收费面积', '单价']
        for df in [st.session_state.ledger, st.session_state.wallet_db, st.session_state.master_units]:
            for col in df.columns:
                if col in numeric_cols:
                    df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)
                    
    except Exception as e:
        st.error(f"数据库加载失败: {e}")
    finally:
        conn.close()

def save_df_to_db(df, table_name, if_exists='replace'):
    """将 DataFrame 保存回 SQLite"""
    conn = get_db_connection()
    try:
        # 为了防止数据类型问题，统一转换为字符串存储非数字列，或者直接存储
        # 简单起见，这里直接 dump，生产环境建议用 UPDATE 语句
        df.to_sql(table_name, conn, if_exists=if_exists, index=False)
        conn.commit()
    except Exception as e:
        st.error(f"保存数据失败 ({table_name}): {e}")
    finally:
        conn.close()

def safe_concat(df_list):
    non_empty = [d for d in df_list if not d.empty]
    if not non_empty: return pd.DataFrame()
    return pd.concat(non_empty, ignore_index=True)

# 密码哈希工具
def hash_pwd(password):
    return hashlib.sha256(str(password).encode()).hexdigest()

def init_session():
    # 用户权限 (内存中配置即可，也可以存库)
    if 'user_db_df' not in st.session_state:
        # 默认密码均为 123
        default_pwd_hash = hash_pwd("123")
        default_users = [
            {"username": "admin", "password": default_pwd_hash, "role": "管理员"}, 
            {"username": "audit", "password": default_pwd_hash, "role": "审核员"},
            {"username": "clerk", "password": default_pwd_hash, "role": "录入员"},
            {"username": "cfo", "password": default_pwd_hash, "role": "财务总监"}
        ]
        st.session_state.user_db_df = pd.DataFrame(default_users)

    if 'parking_types' not in st.session_state:
        st.session_state.parking_types = ["产权车位", "月租车位", "子母车位", "临时车位"]
    
    if 'logged_in' not in st.session_state:
        st.session_state.logged_in = False
        st.session_state.username = ""
        st.session_state.user_role = ""
    
    # 首次加载数据库
    if 'ledger' not in st.session_state:
        load_data_from_db()
        # 初始化默认数据（如果是空库）
        if st.session_state.master_fees.empty:
            init_fees = pd.DataFrame([{"标准代码": "WY-01", "费用名称": "物业费", "财务科目": "6001", "税率": 0.06, "单价": 2.5, "计费周期": "月", "计算公式": "单价*面积"}])
            st.session_state.master_fees = init_fees
            save_df_to_db(init_fees, 'master_fees')

init_session()

# --- 核心工具 ---

def clean_currency(val):
    if pd.isna(val) or str(val).strip() == "" or str(val).lower() == 'nan': return 0.0
    clean_str = str(val).replace(',', '').replace('¥', '').replace('￥', '').strip()
    try: 
        # 优化：保留两位小数
        return round(float(clean_str), 2)
    except: return 0.0

def clean_string_key(val):
    if pd.isna(val): return "未知"
    return str(val).strip()

def log_action(user, action, detail):
    new_log = pd.DataFrame([{
        "时间": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "操作人": str(user), "动作": str(action), "详情": str(detail)
    }])
    st.session_state.audit_logs = safe_concat([st.session_state.audit_logs, new_log])
    # 实时写入数据库
    save_df_to_db(new_log, 'audit_logs', if_exists='append')

def update_wallet(room, owner, amount, trans_type, ref_id, remark, user):
    """
    更新钱包逻辑 - 优化为数据库事务操作
    """
    amount = round(amount, 2)
    conn = get_db_connection()
    c = conn.cursor()
    try:
        now_str = str(datetime.datetime.now())
        
        # 1. 检查是否存在
        c.execute("SELECT 账户余额 FROM wallet_db WHERE 房号=?", (room,))
        res = c.fetchone()
        
        if res:
            current_bal = res[0]
            new_bal = round(current_bal + amount, 2)
            c.execute("UPDATE wallet_db SET 账户余额=?, 最后更新时间=? WHERE 房号=?", (new_bal, now_str, room))
        else:
            new_bal = amount
            c.execute("INSERT INTO wallet_db (房号, 业主, 账户余额, 最后更新时间) VALUES (?, ?, ?, ?)", 
                      (room, owner, new_bal, now_str))
        
        # 2. 写入流水
        c.execute("""
            INSERT INTO transaction_log (流水号, 时间, 房号, 交易类型, 发生金额, 账户余额快照, 关联单号, 备注, 操作人)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (str(uuid.uuid4())[:8], now_str, room, trans_type, amount, new_bal, ref_id, remark, user))
        
        conn.commit()
        
        # 3. 刷新 Session State
        load_data_from_db() 
        return True
    except Exception as e:
        st.error(f"钱包更新失败: {e}")
        return False
    finally:
        conn.close()

# --- Gist 同步 (保留作为云端备份) ---

def get_gist_client():
    try:
        # 建议：在 st.secrets 中配置 token
        token = st.secrets.connections.github.token
        g = Github(token)
        return g
    except: return None

def save_to_gist():
    if not HAS_GITHUB: 
        st.warning("未检测到 Github 库或 Secrets 配置，无法云端同步。")
        return False
    g = get_gist_client()
    if not g: return False
    try:
        gist_id = st.secrets.connections.github.gist_id
        gist = g.get_gist(gist_id)
        files_content = {}
        # 将内存中的 DataFrame 转为 CSV 字符串上传
        tables = [
            ("ledger.csv", st.session_state.ledger), 
            ("parking.csv", st.session_state.parking_ledger),
            ("rooms.csv", st.session_state.rooms_db), 
            ("wallet.csv", st.session_state.wallet_db),
            ("audit.csv", st.session_state.audit_logs),
            ("master_units.csv", st.session_state.master_units),
            ("master_fees.csv", st.session_state.master_fees)
        ]
        for fname, df in tables:
            files_content[fname] = InputFileContent(df.fillna("").astype(str).to_csv(index=False))
        gist.edit(files=files_content)
        return True
    except Exception as e:
        st.error(f"Github 同步失败: {e}")
        return False

# --- 导入解析逻辑 ---

def smart_read_excel(file):
    try:
        if file.name.endswith('.csv'): return pd.read_csv(file, dtype=str)
        else: return pd.read_excel(file, dtype=str)
    except Exception as e:
        return None

# ==============================================================================
# V27.0 核心逻辑: 增强型动态宽表解析器
# ==============================================================================
# --- 新增工具函数：生成标准模板 ---
def create_template_excel():
    """
    在内存中生成一个包含示例数据的标准 Excel 模板
    """
    # 创建示例数据字典
    data = [
        {
            "房号": "1-101", "客户名": "张三", "收费面积": 100.00,
            # 第一组费用 (示例：物业费)
            "物业费_名称": "物业费", 
            "物业费_欠费": 0, "物业费_欠费期间": "", 
            "物业费_预缴": 2400, "物业费_预缴期间": "2024全年",
            # 第二组费用 (示例：水费)
            "水费_名称": "水费", 
            "水费_欠费": 45.6, "水费_欠费期间": "2023-12", 
            "水费_预缴": 0, "水费_预缴期间": ""
        },
        {
            "房号": "1-102", "客户名": "李四", "收费面积": 89.50,
            # 第一组费用
            "物业费_名称": "物业费", 
            "物业费_欠费": 1500, "物业费_欠费期间": "2023/01-2023/06", 
            "物业费_预缴": 0, "物业费_预缴期间": "",
            # 第二组费用
            "水费_名称": "水费", 
            "水费_欠费": 0, "水费_欠费期间": "", 
            "水费_预缴": 100, "水费_预缴期间": "预存水费"
        }
    ]
    
    df_template = pd.DataFrame(data)
    
    # 使用 BytesIO 在内存中写入 Excel
    output = io.BytesIO()
    # 需要依赖 openpyxl 引擎
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df_template.to_excel(writer, index=False, sheet_name='导入模板')
        
    return output.getvalue()

def process_historical_batch(df_raw, user):
    """
    优化：动态识别所有 '收费项目X_名称' 列，不再硬编码 1 和 2。
    """
    imported_bills = []
    wallet_updates = []
    new_units = []
    
    success_count = 0
    
    # 强制去除列名空格
    df_raw.columns = df_raw.columns.str.strip()
    columns = df_raw.columns.tolist()
    
    # 1. 动态查找所有的收费项目组前缀
    # 正则匹配：找到所有以此结尾的列 '..._名称'
    fee_groups = set()
    for col in columns:
        if "_名称" in col:
            prefix = col.split("_名称")[0] # 例如 "收费项目1"
            fee_groups.add(prefix)
            
    sorted_groups = sorted(list(fee_groups)) # 排序保证处理顺序
    
    for idx, row in df_raw.iterrows():
        try:
            # 1. 基础信息提取
            room = clean_string_key(row.get('房号'))
            if not room or room == 'nan': continue
            
            owner = str(row.get('客户名', '未知')).strip()
            area = clean_currency(row.get('收费面积', 0))
            
            # 自动补全档案
            # 优化：检查 Session State 避免重复
            if room not in st.session_state.master_units['房号'].values:
                new_units.append({
                    "房号": room, "资源类型": "导入生成", "计费面积": area, 
                    "状态": "导入", "所属项目": "历史导入", "交付日期": "2023-01-01"
                })

            # 2. 动态循环处理所有识别到的费用组
            for prefix in sorted_groups:
                # 动态构造列名
                col_name = f'{prefix}_名称'
                col_owe = f'{prefix}_欠费'
                col_owe_p = f'{prefix}_欠费期间'
                col_pre = f'{prefix}_预缴'
                col_pre_p = f'{prefix}_预缴期间'
                
                # 获取费用名称
                fee_name = str(row.get(col_name, '')).strip()
                if not fee_name or fee_name == 'nan': continue 
                
                # --- 处理欠费 (Ledger) ---
                owe_amt = clean_currency(row.get(col_owe, 0))
                if owe_amt > 0:
                    period = str(row.get(col_owe_p, '历史欠费'))
                    imported_bills.append({
                        "流水号": f"HIS-{uuid.uuid4().hex[:6]}",
                        "房号": room, "业主": owner, "费用类型": fee_name,
                        "应收": owe_amt, "实收": 0.0, "减免金额": 0.0, "欠费": owe_amt,
                        "收费区间": period, "归属年月": period[:7],
                        "状态": "历史欠费", "收费日期": "", "操作人": user,
                        "来源文件": "历史批量导入", "备注": "期初欠费"
                    })
                
                # --- 处理预缴 (Wallet) ---
                pre_amt = clean_currency(row.get(col_pre, 0))
                if pre_amt > 0:
                    period_pre = str(row.get(col_pre_p, ''))
                    wallet_updates.append({
                        "房号": room, "业主": owner, "金额": pre_amt,
                        "备注": f"历史预存-{fee_name}({period_pre})"
                    })
            
            success_count += 1
            
        except Exception as e:
            st.error(f"解析第 {idx} 行出错: {e}")
            continue
            
    return imported_bills, wallet_updates, new_units, success_count

# ==============================================================================
# 1. 登录与主框架
# ==============================================================================

def check_login():
    if not st.session_state.logged_in:
        c1, c2, c3 = st.columns([1,2,1])
        with c2:
            st.markdown("## 🔐 世纪名城 ERP | V27.0 增强版")
            st.info("默认账号: admin / cfo / clerk (密码: 123)")
            user = st.text_input("账号")
            pwd = st.text_input("密码", type="password")
            
            if st.button("登录", use_container_width=True):
                clean_user = user.strip().lower()
                clean_pwd_hash = hash_pwd(pwd.strip()) # 优化：哈希比对
                
                user_df = st.session_state.user_db_df
                match = user_df[user_df['username'] == clean_user]
                
                if not match.empty and str(match.iloc[0]['password']) == clean_pwd_hash:
                    st.session_state.logged_in = True
                    st.session_state.username = clean_user
                    st.session_state.user_role = match.iloc[0]['role']
                    st.success("登录成功！")
                    time.sleep(0.5)
                    st.rerun()
                else: 
                    st.error("账号或密码错误")
        return False
    return True

def main():
    if not check_login(): return
    role = st.session_state.user_role
    user = st.session_state.username
    
    with st.sidebar:
        st.title("🏢 世纪名城")
        st.caption(f"👤 {user} | {role} | V27.0")
        
        menu_items = []
        menu_items.append("📊 运营驾驶舱")
        if role in ["管理员", "财务总监"]: menu_items.append("💰 财务决策中心")
        if role in ["管理员", "录入员"]: menu_items.extend(["📝 应收开单", "💸 收银与充值", "🅿️ 车位管理", "📥 数据导入"])
        if role in ["管理员", "审核员", "财务总监"]: menu_items.append("📨 减免管理中心")
        if role in ["管理员", "审核员", "财务总监"]: menu_items.append("⚙️ 基础配置 (Master)") 
        menu_items.extend(["🔍 综合查询", "👤 个人中心"])
        if role == "管理员": menu_items.extend(["🛡️ 审计日志", "👥 账号管理"])
        menu_items = list(dict.fromkeys(menu_items)) 
        menu = st.radio("功能导航", menu_items)
        st.divider()
        
        # 优化：明确区分本地保存和云备份
        if st.button("💾 强制保存到本地 DB"):
            # 将 Session State 的修改强制刷入 DB (主要用于 Master Data 编辑器)
            save_df_to_db(st.session_state.master_units, "master_units")
            save_df_to_db(st.session_state.master_fees, "master_fees")
            save_df_to_db(st.session_state.rooms_db, "rooms_db")
            st.success("已保存到 property_erp.db")
            
        if HAS_GITHUB:
            with st.expander("☁️ 云端备份 (Gist)"):
                if st.button("上传备份"):
                    if save_to_gist(): st.success("已上传备份")
        
        if st.button("退出登录"):
            st.session_state.logged_in = False
            st.rerun()

    # ==========================================================================
    # V27.0 逻辑: 历史数据导入
    # ==========================================================================
    if menu == "📥 数据导入":
        st.title("📥 数据导入中心")
        
        t1, t2 = st.tabs(["🏗️ 历史数据批量导入 (期初)", "📜 银行流水对账 (预留)"])
        
        with t1:
                # ... (上接 main 函数中的 menu 判断) ...
    if menu == "📥 数据导入":
        st.title("📥 数据导入中心")
        
        t1, t2 = st.tabs(["🏗️ 历史数据批量导入 (期初)", "📜 银行流水对账 (预留)"])
        
        with t1:
            st.markdown("### 📊 历史欠费与预存一键导入")
            
            # === 新增代码开始: 模板下载区域 ===
            with st.expander("📝 第一步：获取标准模板 (推荐)", expanded=True):
                st.info("如果您是第一次使用，请下载标准模板。模板中包含`物业费`和`水费`两组示例，您可以根据需要修改列名（例如将`水费`改为`车位费`），只要保留`_名称`、`_欠费`等后缀即可。")
                
                # 实时生成模板文件
                template_byte = create_template_excel()
                
                c_dl, c_ph = st.columns([1, 2])
                with c_dl:
                    st.download_button(
                        label="📥 点击下载 Excel 标准模板",
                        data=template_byte,
                        file_name="世纪名城_历史数据导入模板.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        use_container_width=True
                    )
            # === 新增代码结束 ===

            st.markdown("---")
            st.markdown("### 📤 第二步：上传数据文件")
            st.caption("""
            **列名规则提示:**
            * 核心列: `房号`, `客户名`, `收费面积` (必填)
            * 动态费用列: `XX_名称`, `XX_欠费`, `XX_预缴`... (系统会自动识别 XX 为费用类型)
            """)
            
            up_his = st.file_uploader("选择整理好的 Excel 文件", key="his_up")
            
            if up_his and st.button("🚀 开始清洗并导入"):
                # ... (后续原有的导入逻辑保持不变) ...
            st.markdown("### 📊 历史欠费与预存一键导入")
            st.info("""
            **功能说明：** 系统将自动识别 Excel 中所有包含 `_名称` 的列并成组解析。
            
            **Excel 模板列名要求:**
            * 必须: `房号`, `客户名`, `收费面积`
            * 动态组 (N组): `xx_名称`, `xx_欠费`, `xx_欠费期间`, `xx_预缴`, `xx_预缴期间`
            * 例如: `物业费_名称`, `物业费_欠费`...
            """)
            
            up_his = st.file_uploader("上传历史数据 Excel", key="his_up")
            
            if up_his and st.button("🚀 开始清洗并导入"):
                df_raw = smart_read_excel(up_his)
                if df_raw is not None:
                    # 调用 V27 解析引擎
                    bills, wallets, units, count = process_historical_batch(df_raw, user)
                    
                    if count > 0:
                        # 1. 存入欠费 (Ledger) -> 直接追加到 DB
                        if bills:
                            df_bills = pd.DataFrame(bills)
                            save_df_to_db(df_bills, 'ledger', if_exists='append')
                        
                        # 2. 存入钱包 (Wallet) -> 调用优化后的 update_wallet
                        for w in wallets:
                            update_wallet(w['房号'], w['业主'], w['金额'], "期初导入", "系统", w['备注'], user)
                            
                        # 3. 补全档案 (Master)
                        if units:
                            df_units = pd.DataFrame(units)
                            save_df_to_db(df_units, 'master_units', if_exists='append')
                            # 同步到 rooms_db
                            nr = df_units[['房号', '计费面积']].rename(columns={'计费面积':'收费面积'})
                            save_df_to_db(nr, 'rooms_db', if_exists='append')

                        st.success(f"✅ 处理完成！解析了 {count} 行数据。已自动写入本地数据库。")
                        st.write(f"- 生成欠费单据: {len(bills)} 笔")
                        st.write(f"- 预存充值记录: {len(wallets)} 笔")
                        
                        load_data_from_db() # 刷新显示
                        log_action(user, "历史导入", f"导入文件 {up_his.name}, 解析 {count} 行")
                    else:
                        st.warning("❌ 未解析到有效数据，请检查列名格式。")

    # ==========================================================================
    # Master 配置
    # ==========================================================================
    elif menu == "⚙️ 基础配置 (Master)":
        st.title("⚙️ 基础数据维护")
        if role == "录入员": st.error("无权访问")
        else:
            st.caption("⚠️ 提示：在此页面修改后，请点击下方的“保存”按钮以写入数据库。")
            t1, t2, t3 = st.tabs(["🏗️ 资源档案表", "👥 客户关系表", "💰 收费标准表"])
            with t1:
                df_u = st.session_state.master_units.copy()
                if '计费面积' in df_u.columns: df_u['计费面积'] = df_u['计费面积'].apply(clean_currency)
                ed_u = st.data_editor(df_u, num_rows="dynamic", use_container_width=True, key="ed_u")
                if st.button("保存资源数据"):
                    save_df_to_db(ed_u, "master_units")
                    # 同步 rooms
                    nr = pd.DataFrame(); nr['房号'] = ed_u['房号']; 
                    save_df_to_db(nr, "rooms_db")
                    load_data_from_db()
                    st.success("已保存到数据库")

            with t2:
                ed_r = st.data_editor(st.session_state.master_relations, num_rows="dynamic", use_container_width=True, key="ed_r")
                if st.button("保存客户关系"): 
                    save_df_to_db(ed_r, "master_relations")
                    load_data_from_db()
                    st.success("OK")

            with t3:
                df_f = st.session_state.master_fees.copy()
                if '单价' in df_f.columns: df_f['单价'] = df_f['单价'].apply(clean_currency)
                ed_f = st.data_editor(df_f, num_rows="dynamic", use_container_width=True, key="ed_f")
                if st.button("保存收费标准"): 
                    save_df_to_db(ed_f, "master_fees")
                    load_data_from_db()
                    st.success("OK")

    # ==========================================================================
    # 运营驾驶舱
    # ==========================================================================
    elif menu == "📊 运营驾驶舱":
        st.title("📊 运营状况概览")
        # 优化：防止数据未加载
        if st.session_state.ledger.empty: load_data_from_db()
            
        df_prop = st.session_state.ledger.copy()
        df_park = st.session_state.parking_ledger.copy()
        df_wallet = st.session_state.wallet_db.copy()
        
        if not df_park.empty:
            df_park = df_park.rename(columns={'车位编号': '房号', '业主/车主': '业主'})
            for col in ['应收', '实收', '减免金额']:
                if col not in df_park.columns: df_park[col] = 0.0
        
        df_all = safe_concat([df_prop, df_park])
        
        if df_all.empty and df_wallet.empty:
            st.info("👋 暂无数据。请先导入数据或手动开单。")
        else:
            # 优化：统一数据清洗
            for col in ['应收', '实收', '减免金额']:
                if col in df_all.columns: df_all[col] = df_all[col].apply(clean_currency)
                else: df_all[col] = 0.0
            
            df_all['余额'] = df_all['应收'] - df_all['实收'] - df_all['减免金额']
            agg = df_all.groupby(['房号', '业主'])['余额'].sum().reset_index()
            
            total_income = df_all['实收'].sum()
            total_arrears = agg[agg['余额'] > 0.1]['余额'].sum()
            
            total_prepay = 0.0
            if not df_wallet.empty and '账户余额' in df_wallet.columns:
                df_wallet['账户余额'] = df_wallet['账户余额'].apply(clean_currency)
                total_prepay = df_wallet['账户余额'].sum()
            
            c1, c2, c3 = st.columns(3)
            c1.metric("累计总实收", f"¥{total_income:,.2f}")
            c2.metric("当前总欠费", f"¥{total_arrears:,.2f}", delta="需重点催收", delta_color="inverse")
            c3.metric("资金池沉淀", f"¥{total_prepay:,.2f}", delta="可用资金")
            
            st.divider()
            t1, t2 = st.tabs(["🚨 欠费排名 (Top 20)", "💰 预存排名 (Top 20)"])
            with t1:
                top_owe = agg[agg['余额'] > 1.0].sort_values('余额', ascending=False).head(20)
                if not top_owe.empty: 
                    st.dataframe(top_owe.style.format({'余额': '{:.2f}'}), use_container_width=True)
                else: st.success("🎉 无大额欠费")
            with t2:
                if not df_wallet.empty:
                    top_wal = df_wallet.sort_values('账户余额', ascending=False).head(20)
                    st.dataframe(top_wal[['房号','业主','账户余额']].style.format({'账户余额': '{:.2f}'}), use_container_width=True)
                else: st.info("无钱包数据")

    # ==========================================================================
    # 财务决策中心
    # ==========================================================================
    elif menu == "💰 财务决策中心":
        st.title("💰 财务决策支持中心 (BI)")
        df = st.session_state.ledger.copy()
        if df.empty:
            st.warning("暂无财务数据。")
        else:
            for col in ['应收', '实收', '减免金额', '欠费']:
                df[col] = df[col].apply(clean_currency)
            
            total_ys = df['应收'].sum()
            total_ss = df['实收'].sum() + df['减免金额'].sum()
            col_rate = (total_ss / total_ys * 100) if total_ys > 0 else 0.0
            
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("本月权责收缴率", f"{col_rate:.1f}%")
            k2.metric("清欠回收总额", f"¥{df['实收'].sum():,.0f}")
            k3.metric("当前欠费总额", f"¥{df['欠费'].sum():,.0f}", delta_color="inverse")
            k4.metric("无效成本(减免)", f"¥{df['减免金额'].sum():,.0f}", delta_color="inverse")
            st.divider()
            
            if total_ys > 0:
                c1, c2 = st.columns(2)
                with c1:
                    st.subheader("📉 收入构成")
                    if '费用类型' in df.columns:
                        fee_agg = df.groupby("费用类型")[['应收', '实收']].sum().reset_index()
                        st.bar_chart(fee_agg.set_index("费用类型"))
                with c2:
                    st.subheader("📅 月度收缴趋势")
                    if '归属年月' in df.columns:
                        df['归属年月'] = df['归属年月'].fillna('历史')
                        trend_agg = df.groupby("归属年月")['实收'].sum()
                        st.line_chart(trend_agg)

    # ==========================================================================
    # 减免管理
    # ==========================================================================
    elif menu == "📨 减免管理中心":
        st.title("📨 减免与优惠管理")
        tab1, tab2 = st.tabs(["➕ 发起减免申请", "✅ 审批处理"])
        with tab1:
            c_r, c_b = st.columns([1, 2])
            room_list = st.session_state.master_units['房号'].unique() if not st.session_state.master_units.empty else []
            sel_room = c_r.selectbox("房号", room_list, key="w_r")
            
            df = st.session_state.ledger.copy()
            df['欠费'] = df['欠费'].apply(clean_currency)
            unpaid = df[(df['房号']==sel_room) & (df['欠费']>0.1)]
            
            if unpaid.empty: st.info("该房间无欠费。")
            else:
                bill_opts = {f"{r['费用类型']} (欠¥{r['欠费']})": r['流水号'] for i, r in unpaid.iterrows()}
                sel_bill = c_b.selectbox("选择账单", list(bill_opts.keys()))
                bid = bill_opts[sel_bill]
                
                with st.form("waiver_apply"):
                    amt = st.number_input("申请减免金额", min_value=0.0, step=10.0)
                    reason = st.text_area("减免原因")
                    if st.form_submit_button("提交申请"):
                        target = unpaid[unpaid['流水号']==bid].iloc[0]
                        if amt > target['欠费']: st.error("金额过大，不能超过欠费额")
                        else:
                            req = pd.DataFrame([{
                                '申请单号': str(uuid.uuid4())[:6], '房号': sel_room, '业主': target['业主'],
                                '费用类型': target['费用类型'], '原应收': target['应收'],
                                '申请减免金额': amt, '申请原因': reason, 
                                '申请人': user, '申请时间': str(datetime.date.today()),
                                '审批状态': '待审批', '关联账单号': bid
                            }])
                            save_df_to_db(req, 'waiver_requests', if_exists='append')
                            load_data_from_db()
                            st.success("已提交申请，待审核。")
        with tab2:
            if role not in ["管理员", "审核员"]: st.warning("需审批权限")
            else:
                # 重新加载确保数据最新
                pend = st.session_state.waiver_requests[st.session_state.waiver_requests['审批状态']=='待审批']
                if pend.empty: st.info("🎉 无待办审批")
                else:
                    st.dataframe(pend)
                    c1, c2 = st.columns(2)
                    target_id = c1.selectbox("选择审批单号", pend['申请单号'])
                    if c2.button("✅ 批准"):
                        # 1. 更新申请表状态 (DB)
                        conn = get_db_connection()
                        c = conn.cursor()
                        c.execute("UPDATE waiver_requests SET 审批状态='已通过', 审批人=? WHERE 申请单号=?", (user, target_id))
                        
                        # 获取申请详情
                        row = pend[pend['申请单号'] == target_id].iloc[0]
                        bid = row['关联账单号']
                        amt = float(row['申请减免金额'])
                        
                        # 2. 更新账单 (DB)
                        # 先查当前账单
                        c.execute("SELECT 减免金额, 欠费 FROM ledger WHERE 流水号=?", (bid,))
                        l_res = c.fetchone()
                        if l_res:
                            cur_w, cur_o = l_res
                            new_w = cur_w + amt
                            new_o = cur_o - amt
                            status = '已结清(减免)' if new_o < 0.01 else '部分减免'
                            if new_o < 0.01: status = '已结清(减免)' # 保持原逻辑
                            
                            c.execute("UPDATE ledger SET 减免金额=?, 欠费=?, 状态=? WHERE 流水号=?", 
                                      (new_w, new_o, status, bid))
                            conn.commit()
                            conn.close()
                            
                            load_data_from_db()
                            st.success("审批通过，账单已更新。"); time.sleep(1); st.rerun()
                        else:
                            conn.close()
                            st.error("关联账单未找到")

    # ==========================================================================
    # 收银台
    # ==========================================================================
    elif menu == "💸 收银与充值":
        st.title("💸 收银台")
        r_list = st.session_state.master_units['房号'].unique() if not st.session_state.master_units.empty else []
        r = st.selectbox("房号", r_list)
        
        # 实时查询余额
        bal = 0.0
        conn = get_db_connection()
        res = conn.execute("SELECT 账户余额 FROM wallet_db WHERE 房号=?", (r,)).fetchone()
        conn.close()
        if res: bal = res[0]
        
        st.metric("钱包余额", f"¥{bal:,.2f}")
        t1, t2 = st.tabs(["充值", "缴费"])
        with t1:
            a = st.number_input("金额", step=100.0)
            if st.button("充值"):
                if update_wallet(r, "未知", a, "充值", "", "前台充值", user):
                    st.success("充值成功"); time.sleep(0.5); st.rerun()
        with t2:
            df = st.session_state.ledger.copy()
            df['欠费'] = df['欠费'].apply(clean_currency)
            unpaid = df[(df['房号']==r) & (df['欠费']>0.1)]
            
            if not unpaid.empty:
                opts = {f"{x['费用类型']} 欠{x['欠费']}": x['流水号'] for i,x in unpaid.iterrows()}
                sels = st.multiselect("支付账单", list(opts.keys()))
                
                if sels and st.button("余额支付"):
                    tot = sum([unpaid[unpaid['流水号']==opts[k]].iloc[0]['欠费'] for k in sels])
                    if bal >= tot:
                        # 1. 扣款
                        update_wallet(r, "未知", -tot, "消费", "批量", "前台缴费", user)
                        
                        # 2. 销账 (DB 操作)
                        conn = get_db_connection()
                        c = conn.cursor()
                        for k in sels:
                            bid = opts[k]
                            # 获取当前欠费
                            c.execute("SELECT 欠费, 实收 FROM ledger WHERE 流水号=?", (bid,))
                            cur = c.fetchone()
                            if cur:
                                pay_amt = cur[0] # 全额付
                                new_ss = cur[1] + pay_amt
                                c.execute("UPDATE ledger SET 实收=?, 欠费=0, 状态='已缴' WHERE 流水号=?", (new_ss, bid))
                        conn.commit()
                        conn.close()
                        
                        load_data_from_db()
                        st.success("支付成功"); time.sleep(1); st.rerun()
                    else: st.error("余额不足，请先充值")
            else: st.info("无欠费")

    elif menu == "📝 应收开单":
        st.title("📝 手工开单")
        with st.form("quick_bill"):
            r_list = st.session_state.master_units['房号'].unique() if not st.session_state.master_units.empty else []
            r = st.selectbox("房号", r_list)
            f_list = st.session_state.master_fees['费用名称'].unique() if not st.session_state.master_fees.empty else ["物业费"]
            t = st.selectbox("科目", f_list)
            a = st.number_input("金额", 100.0)
            if st.form_submit_button("生成账单"):
                nb = pd.DataFrame([{
                    "流水号":str(uuid.uuid4())[:8], "房号":r, "费用类型":t, "应收":a, "实收":0, 
                    "减免金额":0, "欠费":a, "状态":"未缴", "归属年月":datetime.date.today().strftime("%Y-%m"), 
                    "操作人":user, "来源文件":"手工"
                }])
                save_df_to_db(nb, 'ledger', if_exists='append')
                load_data_from_db()
                st.success("开单成功")

    elif menu == "🅿️ 车位管理":
        st.title("🅿️ 车位管理")
        st.info("功能开发中，数据结构已就绪")
        st.dataframe(st.session_state.parking_ledger)

    elif menu == "🔍 综合查询":
        st.title("🔍 综合数据查询")
        # 优化：分页显示，防止卡顿
        df = st.session_state.ledger
        st.markdown(f"共 {len(df)} 条记录")
        st.dataframe(df.head(1000)) # 仅展示前1000条

    elif menu == "🛡️ 审计日志":
        st.title("🛡️ 操作审计")
        st.dataframe(st.session_state.audit_logs.sort_values('时间', ascending=False))
        
    elif menu == "👥 账号管理":
        st.title("👥 系统账号")
        st.dataframe(st.session_state.user_db_df[['username', 'role']])

if __name__ == "__main__":
    main()

