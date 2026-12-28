import os
import itertools
import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title="智慧刷卡指南", layout="wide")

CATEGORIES = ["外送", "超商", "網購", "交通", "海外"]

@st.cache_data
def load_data():
    path = "money101_cards_analyzed.csv" if os.path.exists("money101_cards_analyzed.csv") else "money101_cards_clean.csv"
    df = pd.read_csv(path)
    df["指定通路標籤"] = df["指定通路標籤"].fillna("一般消費").astype(str)
    return df

def get_cap_value(raw_cap, default_cap):
    if str(raw_cap).strip() == "無上限":
        return float("inf")
    try:
        val = float(raw_cap)
        return val if not np.isnan(val) else float(default_cap)
    except (ValueError, TypeError):
        return float(default_cap)

def calc_single_card(card_tags, bonus_rate, cap, spend_dict, base_rate=0.01):
    """計算單卡在各通路的實質回饋金額（扣除每月回饋上限）"""
    bonus_spend = 0.0
    base_spend = 0.0
    for cat, amt in spend_dict.items():
        if amt <= 0:
            continue
        if cat in card_tags:
            bonus_spend += amt
        else:
            base_spend += amt

    # 加碼回饋受每月上限限制；超過封頂消費額的部分退回基本回饋率
    if bonus_rate > base_rate and cap != float("inf"):
        max_bonus_spend = cap / bonus_rate
        if bonus_spend > max_bonus_spend:
            effective_bonus = cap
            overflow_spend = bonus_spend - max_bonus_spend
            effective_base = (base_spend + overflow_spend) * base_rate
        else:
            effective_bonus = bonus_spend * bonus_rate
            effective_base = base_spend * base_rate
    else:
        effective_bonus = bonus_spend * bonus_rate
        effective_base = base_spend * base_rate

    return round(effective_bonus + effective_base, 1)

def prepare_cards(df, default_cap):
    cards = []
    for _, row in df.iterrows():
        tags = set(row["指定通路標籤"].split(","))
        bonus_rate = float(row["標榜回饋率(%)"]) / 100.0
        cap = get_cap_value(row["每月回饋上限(元)"], default_cap)
        cards.append({
            "bank": row["發卡銀行"],
            "name": row["卡片名稱"],
            "rate_pct": float(row["標榜回饋率(%)"]),
            "rate": bonus_rate,
            "cap_label": "無上限" if cap == float("inf") else f"{int(cap)} 元",
            "cap": cap,
            "tags": tags,
            "tags_str": row["指定通路標籤"],
        })
    return cards

# ========================
# 側邊欄：消費金額滑桿
# ========================
st.sidebar.header("每月消費情境設定 (NT$)")

preset = st.sidebar.radio(
    "快速套用情境",
    ["自訂消費", "大學生日常 (月花 8,000)", "小資上班族 (月花 20,000)", "出國旅遊月 (月花 40,000)"]
)

defaults = {
    "自訂消費":       (2000, 1500, 3000, 1500, 0),
    "大學生日常 (月花 8,000)": (2000, 1500, 2500, 2000, 0),
    "小資上班族 (月花 20,000)": (4000, 2000, 6000, 3000, 5000),
    "出國旅遊月 (月花 40,000)": (2000, 1000, 4000, 3000, 30000),
}[preset]

spend = {
    "外送": st.sidebar.slider("外送平台 (Uber Eats / foodpanda)", 0, 20000, defaults[0], 500),
    "超商": st.sidebar.slider("四大超商日常消費", 0, 10000, defaults[1], 500),
    "網購": st.sidebar.slider("網路購物 / 行動支付", 0, 30000, defaults[2], 500),
    "交通": st.sidebar.slider("大眾交通 / 加油通勤", 0, 15000, defaults[3], 500),
    "海外": st.sidebar.slider("海外刷卡 / 國外旅遊", 0, 60000, defaults[4], 1000),
}

st.sidebar.markdown("---")
st.sidebar.subheader("試算參數設定")
default_cap = st.sidebar.slider("未標示上限卡片之預設月上限 (元)", 100, 2000, 500, 100)
base_rate_pct = st.sidebar.slider("非指定通路／超額基本回饋率 (%)", 0.5, 2.0, 1.0, 0.5)
base_rate = base_rate_pct / 100.0

total_spend = sum(spend.values())

# ========================
# 主畫面
# ========================
st.title("智慧刷卡指南：信用卡實質回饋推薦系統")
st.caption("結合 Money101 爬蟲資料與上限扣除演算法，即時算出最佳單卡與雙卡互補組合")

df = load_data()
cards = prepare_cards(df, default_cap)

if total_spend == 0:
    st.warning("請在左側滑桿輸入至少一項消費金額以開始試算。")
    st.stop()

# 1. 計算所有單卡實質回饋
single_results = []
for c in cards:
    cb = calc_single_card(c["tags"], c["rate"], c["cap"], spend, base_rate)
    eff_rate = (cb / total_spend) * 100
    single_results.append({
        "發卡銀行": c["bank"],
        "卡片名稱": c["name"],
        "標榜回饋率(%)": c["rate_pct"],
        "每月上限": c["cap_label"],
        "指定通路": c["tags_str"],
        "預估實質回饋(元)": cb,
        "實質回饋率(%)": round(eff_rate, 2)
    })

single_df = pd.DataFrame(single_results).sort_values("預估實質回饋(元)", ascending=False).reset_index(drop=True)
best_single = single_df.iloc[0]

# 2. 暴力枚舉計算最佳雙卡互補組合（各通路自動分配給回饋率較高的卡片）
best_pair = None
best_pair_cb = -1.0
best_assignment = {}

for c1, c2 in itertools.combinations(cards, 2):
    spend_1 = {cat: 0.0 for cat in CATEGORIES}
    spend_2 = {cat: 0.0 for cat in CATEGORIES}
    assign = {}
    for cat, amt in spend.items():
        if amt <= 0:
            continue
        r1 = c1["rate"] if cat in c1["tags"] else base_rate
        r2 = c2["rate"] if cat in c2["tags"] else base_rate
        if r1 > r2 or (r1 == r2 and c1["cap"] >= c2["cap"]):
            spend_1[cat] = amt
            assign[cat] = c1["name"]
        else:
            spend_2[cat] = amt
            assign[cat] = c2["name"]

    cb_total = (
        calc_single_card(c1["tags"], c1["rate"], c1["cap"], spend_1, base_rate)
        + calc_single_card(c2["tags"], c2["rate"], c2["cap"], spend_2, base_rate)
    )
    if cb_total > best_pair_cb:
        best_pair_cb = round(cb_total, 1)
        best_pair = (c1, c2)
        best_assignment = assign

# 頂部關鍵指標卡片
gain_ntd = round(best_pair_cb - best_single["預估實質回饋(元)"], 1)
pair_eff_rate = round((best_pair_cb / total_spend) * 100, 2)

col1, col2, col3, col4 = st.columns(4)
col1.metric("本月總消費", f"NT$ {total_spend:,}")
col2.metric("最佳單卡回饋", f"NT$ {best_single['預估實質回饋(元)']:.0f}", f"實質 {best_single['實質回饋率(%)']}%")
col3.metric("最佳雙卡回饋", f"NT$ {best_pair_cb:.0f}", f"實質 {pair_eff_rate}%")
col4.metric("雙卡邊際增益", f"+NT$ {gain_ntd:.0f}", f"+{round(pair_eff_rate - best_single['實質回饋率(%)'], 2)}%")

st.markdown("---")

# 推薦結果與圖表並排
left_col, right_col = st.columns([1.2, 1])

with left_col:
    st.subheader("單卡實質回饋排行榜 (Top 10)")
    top10 = single_df.head(10)
    fig = px.bar(
        top10.iloc[::-1],
        x="預估實質回饋(元)",
        y="卡片名稱",
        color="實質回饋率(%)",
        text="預估實質回饋(元)",
        orientation="h",
        color_continuous_scale="Blues",
    )
    fig.update_layout(height=420, margin=dict(l=10, r=10, t=20, b=10), yaxis_title="")
    st.plotly_chart(fig, use_container_width=True)

with right_col:
    st.subheader("最佳雙卡互補組合建議")
    st.success(f"**主力卡 A**：{best_pair[0]['name']}（上限：{best_pair[0]['cap_label']}）\n\n"
               f"**互補卡 B**：{best_pair[1]['name']}（上限：{best_pair[1]['cap_label']}）")

    assign_df = pd.DataFrame([
        {"消費通路": cat, "本月金額(元)": spend[cat], "建議刷卡": card_name}
        for cat, card_name in best_assignment.items()
    ])
    st.dataframe(assign_df, use_container_width=True, hide_index=True)

st.subheader("完整試算明細表")
st.dataframe(single_df, use_container_width=True, hide_index=True)
