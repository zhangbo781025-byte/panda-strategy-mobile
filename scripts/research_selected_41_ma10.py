#!/usr/bin/env python3
# Re-run against refreshed stock-pool data dated 2026-12-30.
# 2026-12-30 rerun: execute full V20/V24 refinement grids on current committed pool data.
"""Per-stock MA10 dual-confirmation comparison on the user's 41-stock watchlist."""
import datetime as dt, json, math, statistics, traceback
from pathlib import Path
import research_indicator_regimes as ind
import research_strategy_families as engine

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"selected-41-ma10-backtest.json"
BUY_COST=0.00126
SELL_COST=0.00176
WATCHLIST=[
("601187","厦门银行"),("600036","招商银行"),("601991","大唐发电"),("600905","三峡能源"),
("601985","中国核电"),("600025","华能水电"),("003816","中国广核"),("001376","百通能源"),
("600900","长江电力"),("600886","国投电力"),("601699","潞安环能"),("601898","中煤能源"),
("601225","陕西煤业"),("601088","中国神华"),("600938","中国海油"),("000157","中联重科"),
("600066","宇通客车"),("600039","四川路桥"),("000568","泸州老窖"),("601668","中国建筑"),
("002049","紫光国微"),("600930","华电新能"),("300476","胜宏科技"),("601868","中国能建"),
("603019","中科曙光"),("601138","工业富联"),("688808","联讯仪器"),("300408","三环集团"),
("002384","东山精密"),("300394","天孚通信"),("688041","海光信息"),("688012","中微公司"),
("688008","澜起科技"),("002371","北方华创"),("603501","豪威集团"),("603296","华勤技术"),
("002938","鹏鼎控股"),("001399","惠科股份"),("000100","TCL科技"),("000725","京东方A"),
("300433","蓝思科技")
]
# Manual broad-sector buckets based on each company's principal business; used only for subgroup diagnostics.
SECTOR_GROUPS={
 "银行":["601187","600036"],
 "电力公用事业":["601991","600905","601985","600025","003816","001376","600900","600886","600930"],
 "煤炭油气":["601699","601898","601225","601088","600938"],
 "工业制造交通基建":["000157","600066","600039","601668","601868"],
 "消费":["000568"],
 "科技电子半导体":["002049","300476","603019","601138","688808","300408","002384","300394","688041","688012","688008","002371","603501","603296","002938","001399","000100","000725","300433"]
}
FILTERS={
 "MA10双日基准": lambda x: True,
 "RSI48-67": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67,
 "RSI48-67+量比1.2-1.8": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8,
 "RSI48-67+换手比1.2-1.8": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["tr"] is not None and 1.2<=x["tr"]<=1.8,
 "RSI48-67+量比及换手比1.2-1.8": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8,
 "RSI48-66+量比及换手比1.2-1.8": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=66 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8,
 "RSI47-67+量比1.3-1.8+换手比1.2-1.8+MACD柱改善": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=67 and x["vr"] is not None and 1.3<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["macd_rising"],
 "RSI48-67+量比及换手比1.2-1.8+MACD柱改善": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["macd_rising"],
 "RSI48-67+量比及换手比1.2-1.8+KDJ多头": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["k"] is not None and x["d"] is not None and x["k"]>x["d"],
 "精细网格最佳收益候选_RSI47-66+量比1.2-1.8+换手比1.3-1.8": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.3<=x["tr"]<=1.8,
 "精细网格最佳收益候选+MACD柱改善": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.3<=x["tr"]<=1.8 and x["macd_rising"],
 "精细网格低回撤候选_RSI47-67+量比1.2-1.8+换手比1.3-1.8+MACD柱改善": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.3<=x["tr"]<=1.8 and x["macd_rising"],
 # Independent-factor tests: each remains a buy filter only; MA10 confirmation/exits are unchanged.
 "V9+MACD多头(DIF>DEA)": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["macd_bull"],
 "V9+MACD柱为正": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["macd_hist_positive"],
 "V9+RSI连续改善": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["rsi_rising"],
 "V9+KDJ多头": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["kdj_bull"],
 "V9+个股趋势过滤(MA20>MA60且收盘>MA20)": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["trend_bull"],
 "V9+阳线放量": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["bullish_volume"],
 "RSI45-70+MACD多头+量比1.2-1.8": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["macd_bull"],
 "RSI45-70+MACD柱改善+量比1.2-1.8": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["macd_rising"],
 "RSI45-70+KDJ多头+量比1.2-1.8": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["kdj_bull"],
 "RSI45-70+趋势过滤+量比1.2-1.8": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["trend_bull"],
 # Broad market vane (588110) regime gates; these only allow/block MA10-confirmed entries.
 "仅588110牛市环境+MA10": lambda x: x["market_bull"],
 "V9+588110牛市环境": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["market_bull"],
 "V9+588110收盘站上MA60": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["market_above_ma60"],
 "RSI45-70+量比1.2-1.8+588110牛市": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["market_bull"],
 "RSI45-70+量比1.2-1.8+588110站上MA60": lambda x: x["rsi"] is not None and 45<=x["rsi"]<=70 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["market_above_ma60"],

 # Independent contribution tests: isolate each signal instead of assuming the RSI/volume/turnover bundle is additive.
 "仅量比1.2-1.8": lambda x: x["vr"] is not None and 1.2<=x["vr"]<=1.8,
 "仅换手比1.2-1.8": lambda x: x["tr"] is not None and 1.2<=x["tr"]<=1.8,
 "仅RSI47-66": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66,
 "RSI47-66+量比1.2-1.8": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.2<=x["vr"]<=1.8,
 "RSI47-66+换手比1.3-1.8": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["tr"] is not None and 1.3<=x["tr"]<=1.8,
 "RSI47-66+量比单独(排除换手率通过)": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and not (x["tr"] is not None and 1.3<=x["tr"]<=1.8),
 "RSI47-66+换手率单独(排除量比通过)": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["tr"] is not None and 1.3<=x["tr"]<=1.8 and not (x["vr"] is not None and 1.2<=x["vr"]<=1.8),
 "RSI47-66+量比或换手率至少一项通过": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and ((x["vr"] is not None and 1.2<=x["vr"]<=1.8) or (x["tr"] is not None and 1.3<=x["tr"]<=1.8)),
 "RSI47-66+MACD柱为正": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["macd_hist_positive"],
 "RSI47-66+RSI连续改善": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["rsi_rising"],
 "RSI47-66+KDJ多头": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["kdj_bull"],
 "RSI47-66+ATR波动率<=4%": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["atr_pct"] is not None and x["atr_pct"]<=4,
 "RSI47-66+ATR波动率<=6%": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["atr_pct"] is not None and x["atr_pct"]<=6,
 "RSI47-66+ATR波动率<=8%": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["atr_pct"] is not None and x["atr_pct"]<=8,
 "量比1.2-1.8+MACD柱改善": lambda x: x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["macd_rising"],
 "换手比1.3-1.8+MACD柱改善": lambda x: x["tr"] is not None and 1.3<=x["tr"]<=1.8 and x["macd_rising"],
 "RSI47-66+MACD柱改善": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["macd_rising"],
 "RSI47-66+KDJ多头": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["kdj_bull"],
 "RSI47-66+个股趋势过滤": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["trend_bull"],
 "RSI47-66+阳线放量": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["bullish_volume"],
 "量比1.2-1.8+MACD多头": lambda x: x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["macd_bull"],
 "RSI47-66+量比1.2-1.8+MACD柱改善": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["macd_rising"],
 "RSI47-66+换手比1.3-1.8+MACD柱改善": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["tr"] is not None and 1.3<=x["tr"]<=1.8 and x["macd_rising"],
 # New price-action tests: all are filters on confirmed MA10 entries, never standalone triggers.
 "RSI47-66+收盘位置>=0.70": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["clv"] is not None and x["clv"]>=0.70,
 "RSI47-66+收盘位置>=0.80": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["clv"] is not None and x["clv"]>=0.80,
 "RSI47-66+阳线实体>=0.5ATR": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["body_atr"] is not None and x["body_atr"]>=0.5,
 "RSI47-66+MA10乖离0-3%": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=3,
 "RSI47-66+5日涨幅0-8%": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["ret5"] is not None and 0<=x["ret5"]<=8,
 "RSI47-66+收盘位置>=0.70+量比1.2-1.8": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["clv"] is not None and x["clv"]>=0.70 and x["vr"] is not None and 1.2<=x["vr"]<=1.8,
 "RSI47-66+收盘位置>=0.70+换手比1.3-1.8": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["clv"] is not None and x["clv"]>=0.70 and x["tr"] is not None and 1.3<=x["tr"]<=1.8,
 "RSI47-66+阳线实体>=0.5ATR+量比1.2-1.8": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["body_atr"] is not None and x["body_atr"]>=0.5 and x["vr"] is not None and 1.2<=x["vr"]<=1.8,
 "RSI47-66+个股趋势+收盘位置>=0.70": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["trend_bull"] and x["clv"] is not None and x["clv"]>=0.70,

 "RSI47-66+RSI三日连续改善": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["rsi_rising3"],
 "RSI47-66+RSI三日改善幅度>=3": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["rsi_delta3"] is not None and x["rsi_delta3"]>=3,
 "RSI47-66+量比1.0-1.5": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.0<=x["vr"]<=1.5,
 "RSI47-66+量比1.1-1.6": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.1<=x["vr"]<=1.6,
 "RSI47-66+量比1.3-2.0": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.3<=x["vr"]<=2.0,
 "RSI47-66+换手比1.1-1.6": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["tr"] is not None and 1.1<=x["tr"]<=1.6,
 "RSI47-66+换手比1.2-2.0": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["tr"] is not None and 1.2<=x["tr"]<=2.0,
 "RSI47-66+换手比1.3-2.0": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["tr"] is not None and 1.3<=x["tr"]<=2.0,
 "仅量比1.0-1.5": lambda x: x["vr"] is not None and 1.0<=x["vr"]<=1.5,
 "仅量比1.3-2.0": lambda x: x["vr"] is not None and 1.3<=x["vr"]<=2.0,
 "仅换手比1.1-1.6": lambda x: x["tr"] is not None and 1.1<=x["tr"]<=1.6,
 "仅换手比1.3-2.0": lambda x: x["tr"] is not None and 1.3<=x["tr"]<=2.0,
 # Broad-market index tests use validated CSI All Share (000985), falling back to Shanghai Composite (000001).
 "仅中证全指/上证牛市环境+MA10": lambda x: x["broad_market_bull"],
 "V9+中证全指/上证牛市环境": lambda x: x["rsi"] is not None and 48<=x["rsi"]<=67 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["tr"] is not None and 1.2<=x["tr"]<=1.8 and x["broad_market_bull"],
 "RSI47-66+量比1.2-1.8+中证全指/上证牛市": lambda x: x["rsi"] is not None and 47<=x["rsi"]<=66 and x["vr"] is not None and 1.2<=x["vr"]<=1.8 and x["broad_market_bull"],
}

# Dense local grid: 6 RSI bands x 7 volume bands x 7 turnover bands, with/without MACD histogram improvement = 588 variants.
GRID_FILTERS={}
for rlo,rhi in [(47,66),(47,67),(48,66),(48,67),(49,66),(49,67)]:
    for vlo,vhi in [(1.10,1.70),(1.15,1.75),(1.20,1.75),(1.20,1.80),(1.25,1.75),(1.25,1.80),(1.30,1.80)]:
        for tlo,thi in [(1.10,1.70),(1.15,1.75),(1.20,1.75),(1.20,1.80),(1.25,1.75),(1.25,1.80),(1.30,1.80)]:
            base=f"RSI{rlo}-{rhi}+量比{vlo:g}-{vhi:g}+换手比{tlo:g}-{thi:g}"
            def base_filter(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,tlo=tlo,thi=thi):
                return (x["rsi"] is not None and rlo<=x["rsi"]<=rhi and
                    x["vr"] is not None and vlo<=x["vr"]<=vhi and
                    x["tr"] is not None and tlo<=x["tr"]<=thi)
            GRID_FILTERS[base]=base_filter
            GRID_FILTERS[base+"+MACD柱改善"]=lambda x,fn=base_filter: fn(x) and x["macd_rising"]


# Additional one-factor grids isolate volume and turnover from each other.
for rlo,rhi in [(45,70),(47,66),(47,67),(48,67),(49,67),(50,70)]:
    for vlo,vhi in [(1.00,1.50),(1.10,1.60),(1.20,1.80),(1.30,2.00),(1.00,2.00),(1.50,2.50)]:
        base=f"RSI{rlo}-{rhi}+单独量比{vlo:g}-{vhi:g}"
        def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi):
            return x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["vr"] is not None and vlo<=x["vr"]<=vhi
        GRID_FILTERS[base]=fn
        GRID_FILTERS[base+"+MACD柱改善"]=lambda x,fn=fn: fn(x) and x["macd_rising"]
    for tlo,thi in [(1.00,1.50),(1.10,1.60),(1.20,1.80),(1.30,2.00),(1.00,2.00),(1.50,2.50)]:
        base=f"RSI{rlo}-{rhi}+单独换手比{tlo:g}-{thi:g}"
        def fn(x,rlo=rlo,rhi=rhi,tlo=tlo,thi=thi):
            return x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["tr"] is not None and tlo<=x["tr"]<=thi
        GRID_FILTERS[base]=fn
        GRID_FILTERS[base+"+MACD柱改善"]=lambda x,fn=fn: fn(x) and x["macd_rising"]

# Narrower interval sweep around the strongest RSI49-67 single-factor candidates.
for rlo,rhi in [(47,66),(48,67),(49,67),(49,68),(50,68),(50,70),(46,68),(48,70)]:
    for vlo,vhi in [(1.00,1.40),(1.00,1.60),(1.10,1.50),(1.10,1.70),(1.20,1.60),(1.20,2.00)]:
        base=f"RSI{rlo}-{rhi}+量比精细{vlo:g}-{vhi:g}"
        def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi):
            return x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["vr"] is not None and vlo<=x["vr"]<=vhi
        GRID_FILTERS[base]=fn
        GRID_FILTERS[base+"+MACD柱改善"]=lambda x,fn=fn: fn(x) and x["macd_rising"]
    for tlo,thi in [(1.00,1.40),(1.00,1.60),(1.10,1.50),(1.10,1.70),(1.20,1.60),(1.20,2.00)]:
        base=f"RSI{rlo}-{rhi}+换手率精细{tlo:g}-{thi:g}"
        def fn(x,rlo=rlo,rhi=rhi,tlo=tlo,thi=thi):
            return x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["tr"] is not None and tlo<=x["tr"]<=thi
        GRID_FILTERS[base]=fn
        GRID_FILTERS[base+"+MACD柱改善"]=lambda x,fn=fn: fn(x) and x["macd_rising"]


# Follow-up narrow sweep: refine the RSI49-67 signal that led the prior single-factor grid.
# Compare volume-only, turnover-only, and matched two-factor intervals on identical RSI bands.
for rlo,rhi in [(48,67),(49,67),(49,68),(50,68)]:
    for vlo,vhi in [(0.95,1.45),(1.05,1.55),(1.05,1.60),(1.10,1.60),(1.15,1.55),(1.15,1.65),(1.20,1.60),(1.25,1.65),(1.25,1.75),(1.35,1.85),(1.40,2.00)]:
        base=f"RSI{rlo}-{rhi}+精细单独量比{vlo:g}-{vhi:g}"
        def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi):
            return x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["vr"] is not None and vlo<=x["vr"]<=vhi
        GRID_FILTERS[base]=fn
    for tlo,thi in [(0.95,1.45),(1.05,1.55),(1.05,1.60),(1.10,1.60),(1.15,1.55),(1.15,1.65),(1.20,1.60),(1.25,1.65),(1.25,1.75),(1.35,1.85),(1.40,2.00)]:
        base=f"RSI{rlo}-{rhi}+精细单独换手比{tlo:g}-{thi:g}"
        def fn(x,rlo=rlo,rhi=rhi,tlo=tlo,thi=thi):
            return x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["tr"] is not None and tlo<=x["tr"]<=thi
        GRID_FILTERS[base]=fn
    for vlo,vhi in [(1.05,1.55),(1.10,1.60),(1.15,1.65),(1.20,1.60),(1.25,1.65),(1.25,1.75),(1.35,1.85)]:
        for tlo,thi in [(1.05,1.55),(1.10,1.60),(1.15,1.65),(1.20,1.60),(1.25,1.65),(1.25,1.75),(1.35,1.85)]:
            base=f"RSI{rlo}-{rhi}+精细量比{vlo:g}-{vhi:g}+换手比{tlo:g}-{thi:g}"
            def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,tlo=tlo,thi=thi):
                return (x["rsi"] is not None and rlo<=x["rsi"]<=rhi and
                    x["vr"] is not None and vlo<=x["vr"]<=vhi and
                    x["tr"] is not None and tlo<=x["tr"]<=thi)
            GRID_FILTERS[base]=fn


# V13 focused refinement: dense paired volume/turnover intervals around the best
# RSI49-67 result, plus a lower-drawdown RSI47-66 comparison. These remain
# entry filters on confirmed MA10 signals; exit logic and execution timing do not change.
for rlo,rhi in [(47,66),(48,67),(49,67),(49,68)]:
    lows=[1.05,1.10,1.15,1.20,1.25]
    highs=[1.50,1.55,1.60,1.65,1.70]
    for vlo in lows:
        for vhi in highs:
            if vlo>=vhi: continue
            base=f"V13_RSI{rlo}-{rhi}+量比{vlo:.2f}-{vhi:.2f}"
            def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi):
                return x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["vr"] is not None and vlo<=x["vr"]<=vhi
            GRID_FILTERS[base]=fn
    for tlo in lows:
        for thi in highs:
            if tlo>=thi: continue
            base=f"V13_RSI{rlo}-{rhi}+换手比{tlo:.2f}-{thi:.2f}"
            def fn(x,rlo=rlo,rhi=rhi,tlo=tlo,thi=thi):
                return x["rsi"] is not None and rlo<=x["rsi"]<=rhi and x["tr"] is not None and tlo<=x["tr"]<=thi
            GRID_FILTERS[base]=fn
    for vlo in lows:
        for vhi in highs:
            if vlo>=vhi: continue
            for tlo in lows:
                for thi in highs:
                    if tlo>=thi: continue
                    base=f"V13_RSI{rlo}-{rhi}+量比{vlo:.2f}-{vhi:.2f}+换手比{tlo:.2f}-{thi:.2f}"
                    def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,tlo=tlo,thi=thi):
                        return (x["rsi"] is not None and rlo<=x["rsi"]<=rhi and
                            x["vr"] is not None and vlo<=x["vr"]<=vhi and
                            x["tr"] is not None and tlo<=x["tr"]<=thi)
                    GRID_FILTERS[base]=fn


# V14: weighted auxiliary-factor scoring. MA10 remains the only entry/exit trigger.
# Seven interpretable factors are scored only on confirmed MA10 entry events.
# Enumerate 0.2 weight increments summing to 1.0; compare score cutoffs.
WEIGHTED_FILTERS={}
WEIGHTED_CONFIGS=[]
_WEIGHT_FACTORS=("rsi_band","volume_band","turnover_band","macd_rising","kdj_bull","trend_bull","close_position")
def _weight_compositions(total, n, prefix=()):
    if n==1:
        yield prefix+(total,)
    else:
        for v in range(total+1):
            yield from _weight_compositions(total-v,n-1,prefix+(v,))
for units in _weight_compositions(5,len(_WEIGHT_FACTORS)):
    if sum(units)!=5: continue
    weights={k:v/5 for k,v in zip(_WEIGHT_FACTORS,units)}
    if max(weights.values())<0.4: continue
    for cutoff in (0.4,0.6,0.8):
        config={"weights":weights,"cutoff":cutoff}
        label="W14_"+ "_".join(f"{k[:2]}{int(v*10):02d}" for k,v in weights.items())+f"_T{int(cutoff*10):02d}"
        def weighted_filter(x,w=weights,t=cutoff):
            flags={
              "rsi_band":x["rsi"] is not None and 47<=x["rsi"]<=67,
              "volume_band":x["vr"] is not None and 1.05<=x["vr"]<=1.80,
              "turnover_band":x["tr"] is not None and 1.05<=x["tr"]<=1.80,
              "macd_rising":bool(x["macd_rising"]),
              "kdj_bull":bool(x["kdj_bull"]),
              "trend_bull":bool(x["trend_bull"]),
              "close_position":x["clv"] is not None and x["clv"]>=0.65
            }
            score=sum(w[k] for k,v in flags.items() if v)
            return score>=t
        WEIGHTED_FILTERS[label]=weighted_filter
        WEIGHTED_CONFIGS.append({"filter":label,"weights":weights,"cutoff":cutoff})


# V15: joint refinement of the three factors that led V14's return ranking.
# Thresholds and weights are varied together; all remain filters on confirmed MA10 entries.
WEIGHTED15_FILTERS={}
WEIGHTED15_CONFIGS=[]
for rlo,rhi in [(45,70),(47,67),(48,67),(49,68)]:
  for vlo,vhi in [(0.90,1.50),(1.00,1.50),(1.05,1.60),(1.10,1.70),(1.20,1.80)]:
    for clv_min in (0.55,0.60,0.65,0.70,0.75,0.80):
      for rw in (0.1,0.2,0.3,0.4):
        for vw in (0.1,0.2,0.3,0.4):
          cw=round(1.0-rw-vw,1)
          if cw<0.4 or cw>0.8: continue
          weights={"rsi_band":rw,"volume_band":vw,"close_position":cw}
          for cutoff in (0.4,0.5,0.6):
            label=f"W15_R{rlo}-{rhi}_V{vlo:.2f}-{vhi:.2f}_C{clv_min:.2f}_WR{rw:.1f}_WV{vw:.1f}_WC{cw:.1f}_T{cutoff:.1f}"
            def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,clv_min=clv_min,w=weights,t=cutoff):
              flags={
                "rsi_band":x["rsi"] is not None and rlo<=x["rsi"]<=rhi,
                "volume_band":x["vr"] is not None and vlo<=x["vr"]<=vhi,
                "close_position":x["clv"] is not None and x["clv"]>=clv_min
              }
              return sum(w[k] for k,v in flags.items() if v)>=t
            WEIGHTED15_FILTERS[label]=fn
            WEIGHTED15_CONFIGS.append({"filter":label,"weights":weights,"cutoff":cutoff,
              "rsiBand":[rlo,rhi],"volumeBand":[vlo,vhi],"closePositionMin":clv_min})



# V17-V26: ten focused refinement rounds, executed in one batch to avoid repeated manual prompts.
# Each round varies RSI/volume/CLV/MA10-distance thresholds; weights are varied by round.
# All filters remain buy-side qualification only after the unchanged MA10 dual confirmation.
WEIGHTED17_FILTERS={}
WEIGHTED17_CONFIGS=[]
_V17_ROUNDS=[
 {"name":"R1_baseline_neighbourhood","rsi":[(45,70),(47,67),(49,68)],"vol":[(0.90,1.50),(1.10,1.70),(1.20,1.80)],"clv":[0.50,0.60,0.70],"gap":[3.0,5.0,8.0],"w":{"rsi_band":0.10,"volume_band":0.30,"close_position":0.40,"ma10_gap":0.20},"cut":0.40},
 {"name":"R2_RSI_refinement","rsi":[(46,68),(48,67),(50,68)],"vol":[(1.00,1.50),(1.05,1.60),(1.10,1.70)],"clv":[0.50,0.60,0.70],"gap":[2.0,4.0,6.0],"w":{"rsi_band":0.20,"volume_band":0.30,"close_position":0.30,"ma10_gap":0.20},"cut":0.40},
 {"name":"R3_volume_refinement","rsi":[(47,67),(48,67),(49,68)],"vol":[(0.95,1.45),(1.05,1.55),(1.15,1.65)],"clv":[0.50,0.60,0.70],"gap":[3.0,5.0,8.0],"w":{"rsi_band":0.10,"volume_band":0.50,"close_position":0.30,"ma10_gap":0.10},"cut":0.40},
 {"name":"R4_CLV_refinement","rsi":[(45,70),(47,67),(49,68)],"vol":[(1.00,1.60),(1.10,1.70),(1.20,1.80)],"clv":[0.55,0.65,0.75],"gap":[3.0,5.0,8.0],"w":{"rsi_band":0.10,"volume_band":0.20,"close_position":0.60,"ma10_gap":0.10},"cut":0.40},
 {"name":"R5_MA10_gap_refinement","rsi":[(47,67),(48,67),(49,68)],"vol":[(1.00,1.60),(1.10,1.70),(1.20,1.80)],"clv":[0.50,0.60,0.70],"gap":[1.5,2.5,4.0],"w":{"rsi_band":0.10,"volume_band":0.30,"close_position":0.30,"ma10_gap":0.30},"cut":0.40},
 {"name":"R6_balanced_weights","rsi":[(46,69),(48,67),(49,68)],"vol":[(0.95,1.55),(1.05,1.65),(1.15,1.75)],"clv":[0.50,0.60,0.70],"gap":[2.0,4.0,6.0],"w":{"rsi_band":0.25,"volume_band":0.25,"close_position":0.25,"ma10_gap":0.25},"cut":0.50},
 {"name":"R7_volume_CLV_emphasis","rsi":[(45,70),(47,67),(49,68)],"vol":[(1.00,1.50),(1.10,1.60),(1.20,1.70)],"clv":[0.50,0.60,0.70],"gap":[3.0,5.0,8.0],"w":{"rsi_band":0.10,"volume_band":0.40,"close_position":0.40,"ma10_gap":0.10},"cut":0.40},
 {"name":"R8_tighter_quality_gate","rsi":[(47,66),(48,67),(49,67)],"vol":[(1.05,1.55),(1.15,1.65),(1.25,1.75)],"clv":[0.60,0.70,0.80],"gap":[2.0,3.0,5.0],"w":{"rsi_band":0.20,"volume_band":0.30,"close_position":0.40,"ma10_gap":0.10},"cut":0.60},
 {"name":"R9_looser_quality_gate","rsi":[(44,70),(46,69),(48,68)],"vol":[(0.85,1.45),(0.95,1.55),(1.05,1.65)],"clv":[0.45,0.55,0.65],"gap":[4.0,6.0,8.0],"w":{"rsi_band":0.10,"volume_band":0.40,"close_position":0.30,"ma10_gap":0.20},"cut":0.30},
 {"name":"R10_final_local_refinement","rsi":[(47,67),(48,67),(49,68)],"vol":[(1.05,1.60),(1.10,1.65),(1.15,1.70)],"clv":[0.55,0.60,0.65],"gap":[2.5,4.0,5.5],"w":{"rsi_band":0.15,"volume_band":0.35,"close_position":0.35,"ma10_gap":0.15},"cut":0.40},
]
for ri,rd in enumerate(_V17_ROUNDS,1):
  for (rlo,rhi) in rd["rsi"]:
    for (vlo,vhi) in rd["vol"]:
      for clv_min in rd["clv"]:
        for gap_max in rd["gap"]:
          w=rd["w"]; cutoff=rd["cut"]
          label=f"V{16+ri}_{rd['name']}_R{rlo}-{rhi}_V{vlo:.2f}-{vhi:.2f}_C{clv_min:.2f}_G{gap_max:g}"
          def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,clv_min=clv_min,gap_max=gap_max,w=w,t=cutoff):
            flags={
              "rsi_band":x["rsi"] is not None and rlo<=x["rsi"]<=rhi,
              "volume_band":x["vr"] is not None and vlo<=x["vr"]<=vhi,
              "close_position":x["clv"] is not None and x["clv"]>=clv_min,
              "ma10_gap":x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=gap_max
            }
            return sum(w[k] for k,v in flags.items() if v)>=t
          WEIGHTED17_FILTERS[label]=fn
          WEIGHTED17_CONFIGS.append({"round":ri,"roundName":rd["name"],"filter":label,"weights":w,"cutoff":cutoff,
            "rsiBand":[rlo,rhi],"volumeBand":[vlo,vhi],"closePositionMin":clv_min,"ma10GapPct":[0,gap_max]})

# V16: expand weighted scoring with MA10-distance as a fourth confirmation-quality factor.
# This tests whether entries that are too extended above MA10 should receive less weight.
# MA10 remains the sole buy/sell trigger; all filters apply only after two-day confirmation.
WEIGHTED16_FILTERS={}
WEIGHTED16_CONFIGS=[]
_V16_WEIGHT_PRESETS=[
 {"rsi_band":0.1,"volume_band":0.3,"close_position":0.4,"ma10_gap":0.2},
 {"rsi_band":0.1,"volume_band":0.4,"close_position":0.3,"ma10_gap":0.2},
 {"rsi_band":0.2,"volume_band":0.3,"close_position":0.3,"ma10_gap":0.2},
 {"rsi_band":0.1,"volume_band":0.2,"close_position":0.5,"ma10_gap":0.2},
 {"rsi_band":0.2,"volume_band":0.2,"close_position":0.4,"ma10_gap":0.2},
 {"rsi_band":0.1,"volume_band":0.3,"close_position":0.5,"ma10_gap":0.1},
]
for rlo,rhi in [(45,70),(47,67),(48,67),(49,68)]:
  for vlo,vhi in [(0.90,1.50),(1.00,1.60),(1.10,1.70),(1.20,1.80)]:
    for clv_min in (0.55,0.65,0.75):
      for gap_max in (3.0,5.0,8.0):
        for wi,w in enumerate(_V16_WEIGHT_PRESETS):
          for cutoff in (0.4,0.6,0.8):
            label=f"V16_R{rlo}-{rhi}_V{vlo:.2f}-{vhi:.2f}_C{clv_min:.2f}_G0-{gap_max:g}_W{wi}_T{cutoff:.1f}"
            def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,clv_min=clv_min,gap_max=gap_max,w=w,t=cutoff):
              flags={
                "rsi_band":x["rsi"] is not None and rlo<=x["rsi"]<=rhi,
                "volume_band":x["vr"] is not None and vlo<=x["vr"]<=vhi,
                "close_position":x["clv"] is not None and x["clv"]>=clv_min,
                "ma10_gap":x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=gap_max
              }
              return sum(w[k] for k,v in flags.items() if v)>=t
            WEIGHTED16_FILTERS[label]=fn
            WEIGHTED16_CONFIGS.append({"filter":label,"weights":w,"cutoff":cutoff,
              "rsiBand":[rlo,rhi],"volumeBand":[vlo,vhi],"closePositionMin":clv_min,"ma10GapPct":[0,gap_max]})

COMPARISON_FILTERS = {}
def r1_score(x, include_gap=True):
    flags={"rsi_band":x.get("rsi") is not None and 45<=x["rsi"]<=70,"volume_band":x.get("vr") is not None and 1.10<=x["vr"]<=1.70,"close_position":x.get("clv") is not None and x["clv"]>=0.60,"ma10_gap":x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=5}
    weights={"rsi_band":0.10,"volume_band":0.30,"close_position":0.40,"ma10_gap":0.20}
    if not include_gap: weights={"rsi_band":0.10,"volume_band":0.30,"close_position":0.40}
    return sum(weights[k] for k,v in flags.items() if v and k in weights)
def r1_original(x): return r1_score(x,True)>=0.40
def market_guard(x): return x.get("market_above_days",0)>=2 and x.get("market_gap") is not None and abs(x["market_gap"])<=3
def desktop_score(x):
    def band(v,steps):
        if v is None: return None
        for upper,score in steps:
            if v<=upper: return score
        return steps[-1][1]
    r3=x.get("ret3") or 0; r5=x.get("ret5") or 0; r7=x.get("ret7") or 0
    vals={'momentum':max(0,min(100,50+r3*3+r5*2.5+r7*1.8)),'trend':x.get('trend_score'),
      'volume':band(x.get('vr'),[(.5,20),(.8,45),(1.2,70),(2.5,100),(4,65),(float('inf'),30)]),
      'turnover':band(x.get('turnover_raw'),[(.2,20),(.5,40),(1,65),(3,90),(8,100),(15,65),(float('inf'),20)]),
      'liquidity':band(x.get('amount20'),[(1e7,20),(3e7,40),(8e7,60),(2e8,80),(5e8,100),(float('inf'),100)]),
      'kdj':x.get('kdj_score'),'risk':band(x.get('volatility'),[(15,100),(25,85),(35,65),(50,40),(70,20),(float('inf'),5)])}
    weights={'momentum':30,'trend':20,'volume':15,'turnover':10,'liquidity':5,'kdj':10,'risk':10}
    keys=[k for k,v in vals.items() if v is not None]
    return sum(vals[k]*weights[k] for k in keys)/sum(weights[k] for k in keys) if keys else 0
def r864_core(x):
    return x.get('ma10') is not None and x.get('ma20') is not None and x['ma10']>x['ma20'] and (x.get('ret5') or 0)>0 and (x.get('ret20') or 0)>0 and desktop_score(x)>=60
def r1_three_factor_score(x): return r1_score(x,False)>=0.40
COMPARISON_FILTERS={
 'A_r864原版桌面策略':lambda x: r864_core(x) and market_guard(x),
 'B_R1原版策略':r1_original,
 'C_r864市场风控+R1三因子评分':lambda x: r864_core(x) and market_guard(x) and r1_three_factor_score(x),
 'D_R1原版评分+r864市场风向过滤':lambda x: r1_original(x) and market_guard(x)
}
def calc_stats(eq,trades,n):
    if not eq: return {"trades":0,"totalReturnPct":None}
    rets=[eq[i]/eq[i-1]-1 for i in range(1,len(eq)) if eq[i-1]>0]
    peak=1.0; dd=0.0
    for v in eq:
        peak=max(peak,v); dd=min(dd,v/peak-1)
    vol=statistics.pstdev(rets)*math.sqrt(252) if len(rets)>1 else 0
    sharpe=(statistics.mean(rets)*252/vol) if vol>0 else None
    wins=[x for x in trades if x>0]; losses=[x for x in trades if x<0]
    years=max((n-1)/252,1/252)
    final=eq[-1]
    return {
      "totalReturnPct":round((final-1)*100,2),
      "annualizedReturnPct":round(((final**(1/years)-1)*100) if final>0 else -100,2),
      "maxDrawdownPct":round(dd*100,2),
      "sharpe":round(sharpe,3) if sharpe is not None else None,
      "trades":len(trades),"winRatePct":round(len(wins)/len(trades)*100,2) if trades else 0,
      "profitFactor":round(sum(wins)/abs(sum(losses)),3) if losses and wins else (99 if wins and not losses else None)
    }

def build_trade_signals(rows):
    """Build MA10-confirmation execution calendar once per stock, shared by all filters."""
    buy_exec={}; sell_exec=set()
    for i in range(2,len(rows)-1):
        a,b,c,nxt=rows[i-2],rows[i-1],rows[i],rows[i+1]
        if a["ma10"] is None or b["ma10"] is None or c["ma10"] is None: continue
        if a["close"]<=a["ma10"] and b["close"]>b["ma10"] and c["close"]>c["ma10"]:
            buy_exec.setdefault(nxt["date"],[]).append(c)
        if b["close"]<b["ma10"] and c["close"]<c["ma10"]:
            sell_exec.add(nxt["date"])
    return buy_exec,sell_exec

def run_one(rows, filt, code, signals=None):
    buy_exec,sell_exec=signals if signals is not None else build_trade_signals(rows)
    limit_pct=0.195 if str(code).startswith(("300","688")) else 0.095
    cash=1.0; shares=0.0; active=None; eq=[]; trades=[]; skipped=0
    missing_open=0; blocked_limit_up=0; blocked_limit_down=0; pending_exit=False
    for i,row in enumerate(rows):
        day=row["date"]; sold=False
        try: op=float(row["bar"].get("open"))
        except (TypeError,ValueError): op=0.0
        prev_close=rows[i-1]["close"] if i else None
        if active and (day in sell_exec or pending_exit):
            if op<=0 or prev_close is None:
                missing_open+=1; pending_exit=True
            else:
                lower=prev_close*(1-limit_pct)
                high=float(row["bar"].get("high") or row["close"])
                low=float(row["bar"].get("low") or row["close"])
                locked_down=(op<=lower*1.001 and high<=lower*1.001 and low>=lower*0.999)
                if locked_down:
                    blocked_limit_down+=1; pending_exit=True
                else:
                    proceeds=shares*op*(1-SELL_COST)
                    trades.append((proceeds/active["entryCapital"]-1)*100)
                    cash+=proceeds; shares=0.0; active=None; sold=True; pending_exit=False
        if not active and not sold:
            candidates=buy_exec.get(day,[])
            if candidates:
                sig=candidates[0]
                if filt(sig):
                    if op<=0 or prev_close is None:
                        missing_open+=1
                    else:
                        upper=prev_close*(1+limit_pct)
                        high=float(row["bar"].get("high") or row["close"])
                        low=float(row["bar"].get("low") or row["close"])
                        locked_up=(op>=upper*0.999 and low>=upper*0.999 and high<=upper*1.001)
                        if locked_up:
                            blocked_limit_up+=1
                        else:
                            shares=cash/(op*(1+BUY_COST))
                            active={"entryCapital":cash,"entryDate":day,"entryPrice":op}
                            cash=0.0
                else: skipped+=1
        nav=cash+(shares*row["close"]*(1-SELL_COST) if active else 0.0)
        eq.append(nav)
    if active and rows:
        last=rows[-1]
        proceeds=shares*last["close"]*(1-SELL_COST)
        trades.append((proceeds/active["entryCapital"]-1)*100)
    out=calc_stats(eq,trades,len(rows))
    out["filteredSignalsSkipped"]=skipped
    out["missingOpenExecutions"]=missing_open
    out["blockedLimitUpBuys"]=blocked_limit_up
    out["blockedLimitDownSells"]=blocked_limit_down
    return out

def audit_ma10_entry_events(rows):
    events=[]
    for i in range(2,len(rows)-1):
        a,b,c=rows[i-2],rows[i-1],rows[i]
        if a["ma10"] is None or b["ma10"] is None or c["ma10"] is None: continue
        if a["close"]<=a["ma10"] and b["close"]>b["ma10"] and c["close"]>c["ma10"]:
            events.append(c)
    rsi=[x for x in events if x["rsi"] is not None]
    vol=[x for x in rsi if x["vr"] is not None]
    turn=[x for x in rsi if x["tr"] is not None]
    rsi_ok=[x for x in rsi if 48<=x["rsi"]<=67]
    vol_ok=[x for x in rsi_ok if x["vr"] is not None and 1.2<=x["vr"]<=1.8]
    turn_ok=[x for x in rsi_ok if x["tr"] is not None and 1.2<=x["tr"]<=1.8]
    both=[x for x in rsi_ok if x["vr"] is not None and x["tr"] is not None and 1.2<=x["vr"]<=1.8 and 1.2<=x["tr"]<=1.8]
    union=[x for x in rsi_ok if (x["vr"] is not None and 1.2<=x["vr"]<=1.8) or (x["tr"] is not None and 1.2<=x["tr"]<=1.8)]
    return {"ma10ConfirmedEntryEvents":len(events),"rsiAvailableEvents":len(rsi),
        "rsi48_67Events":len(rsi_ok),"volumeAvailableAfterRsiEvents":len(vol),
        "turnoverAvailableAfterRsiEvents":len(turn),"volumeRatioPassEvents":len(vol_ok),
        "turnoverRatioPassEvents":len(turn_ok),"bothPassEvents":len(both),
        "volumeTurnoverJaccardPct":round(len(both)/len(union)*100,2) if union else None,
        "bothPassRateAmongRsiEventsPct":round(len(both)/len(rsi_ok)*100,2) if rsi_ok else None}



# V18: focused R1 refinement. Test all four R1 factors jointly with local threshold
# bundles and interpretable weight presets. The MA10 dual-confirmation and exits remain fixed.
WEIGHTED18_FILTERS={}
WEIGHTED18_CONFIGS=[]
_V18_THRESHOLDS=[
 {"rsi":[45,70],"volume":[1.10,1.70],"clv":0.60,"gap":5.0},
 {"rsi":[47,67],"volume":[1.10,1.70],"clv":0.60,"gap":5.0},
 {"rsi":[47,67],"volume":[1.05,1.65],"clv":0.60,"gap":5.0},
 {"rsi":[47,67],"volume":[1.15,1.75],"clv":0.60,"gap":5.0},
 {"rsi":[47,67],"volume":[1.10,1.70],"clv":0.65,"gap":5.0},
 {"rsi":[47,67],"volume":[1.10,1.70],"clv":0.60,"gap":3.0},
 {"rsi":[48,68],"volume":[1.10,1.70],"clv":0.60,"gap":5.0},
 {"rsi":[45,70],"volume":[1.10,1.70],"clv":0.65,"gap":5.0},
]
_V18_WEIGHT_PRESETS=[
 {"rsi_band":0.10,"volume_band":0.30,"close_position":0.40,"ma10_gap":0.20},
 {"rsi_band":0.10,"volume_band":0.20,"close_position":0.50,"ma10_gap":0.20},
 {"rsi_band":0.10,"volume_band":0.40,"close_position":0.30,"ma10_gap":0.20},
 {"rsi_band":0.20,"volume_band":0.30,"close_position":0.30,"ma10_gap":0.20},
 {"rsi_band":0.15,"volume_band":0.25,"close_position":0.40,"ma10_gap":0.20},
 {"rsi_band":0.10,"volume_band":0.35,"close_position":0.45,"ma10_gap":0.10},
 {"rsi_band":0.20,"volume_band":0.25,"close_position":0.45,"ma10_gap":0.10},
 {"rsi_band":0.10,"volume_band":0.25,"close_position":0.55,"ma10_gap":0.10},
 {"rsi_band":0.20,"volume_band":0.20,"close_position":0.50,"ma10_gap":0.10},
 {"rsi_band":0.10,"volume_band":0.40,"close_position":0.40,"ma10_gap":0.10},
 {"rsi_band":0.20,"volume_band":0.40,"close_position":0.30,"ma10_gap":0.10},
 {"rsi_band":0.15,"volume_band":0.35,"close_position":0.40,"ma10_gap":0.10},
]
for ti,th in enumerate(_V18_THRESHOLDS,1):
  rlo,rhi=th["rsi"]; vlo,vhi=th["volume"]; clv_min=th["clv"]; gap_max=th["gap"]
  for wi,w in enumerate(_V18_WEIGHT_PRESETS,1):
    for cutoff in (0.30,0.40,0.50):
      label=f"V18_T{ti:02d}_W{wi:02d}_R{rlo}-{rhi}_V{vlo:.2f}-{vhi:.2f}_C{clv_min:.2f}_G{gap_max:g}_S{cutoff:.2f}"
      def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,clv_min=clv_min,gap_max=gap_max,w=w,t=cutoff):
        flags={
          "rsi_band":x.get("rsi") is not None and rlo<=x["rsi"]<=rhi,
          "volume_band":x.get("vr") is not None and vlo<=x["vr"]<=vhi,
          "close_position":x.get("clv") is not None and x["clv"]>=clv_min,
          "ma10_gap":x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=gap_max
        }
        return sum(w[k] for k,v in flags.items() if v)>=t
      WEIGHTED18_FILTERS[label]=fn
      WEIGHTED18_CONFIGS.append({"filter":label,"thresholds":th,"weights":w,"scoreCutoff":cutoff})

# Ten-round R1 extension: retain the R1 RSI/CLV/MA10-gap gates and add
# explicit volume-ratio + turnover-ratio bands. Each round tests 5x5 paired bands.
_VOL_BANDS_ROUNDS = [
 [(0.90,1.40),(1.00,1.50),(1.10,1.60),(1.20,1.70),(1.30,1.80)],
 [(0.95,1.45),(1.05,1.55),(1.15,1.65),(1.25,1.75),(1.35,1.85)],
 [(1.00,1.40),(1.00,1.50),(1.10,1.50),(1.10,1.60),(1.20,1.60)],
 [(1.00,1.60),(1.10,1.70),(1.20,1.80),(1.30,1.90),(1.40,2.00)],
 [(0.80,1.30),(0.90,1.40),(1.00,1.50),(1.10,1.60),(1.20,1.70)],
 [(1.05,1.45),(1.05,1.55),(1.15,1.55),(1.15,1.65),(1.25,1.75)],
 [(1.10,1.50),(1.10,1.60),(1.20,1.60),(1.20,1.70),(1.30,1.80)],
 [(0.90,1.50),(1.00,1.60),(1.10,1.70),(1.20,1.80),(1.30,1.90)],
 [(1.00,1.70),(1.10,1.80),(1.20,1.90),(1.30,2.00),(1.40,2.10)],
 [(1.05,1.65),(1.10,1.65),(1.10,1.70),(1.15,1.70),(1.20,1.75)],
]
_TR_BANDS_ROUNDS = [
 [(0.80,1.30),(0.90,1.40),(1.00,1.50),(1.10,1.60),(1.20,1.70)],
 [(0.95,1.45),(1.05,1.55),(1.15,1.65),(1.25,1.75),(1.35,1.85)],
 [(1.00,1.40),(1.00,1.50),(1.10,1.50),(1.10,1.60),(1.20,1.60)],
 [(1.00,1.60),(1.10,1.70),(1.20,1.80),(1.30,1.90),(1.40,2.00)],
 [(0.70,1.20),(0.80,1.30),(0.90,1.40),(1.00,1.50),(1.10,1.60)],
 [(1.05,1.45),(1.05,1.55),(1.15,1.55),(1.15,1.65),(1.25,1.75)],
 [(1.10,1.50),(1.10,1.60),(1.20,1.60),(1.20,1.70),(1.30,1.80)],
 [(0.90,1.50),(1.00,1.60),(1.10,1.70),(1.20,1.80),(1.30,1.90)],
 [(1.00,1.70),(1.10,1.80),(1.20,1.90),(1.30,2.00),(1.40,2.10)],
 [(1.05,1.65),(1.10,1.65),(1.10,1.70),(1.15,1.70),(1.20,1.75)],
]
VOL_TURNOVER_FILTERS={}
VOL_TURNOVER_CONFIGS=[]
for _ri, (_vset,_tset) in enumerate(zip(_VOL_BANDS_ROUNDS,_TR_BANDS_ROUNDS),1):
 for _vi,(_vlo,_vhi) in enumerate(_vset,1):
  for _ti,(_tlo,_thi) in enumerate(_tset,1):
   _label=f"R{_ri:02d}_V{_vlo:.2f}-{_vhi:.2f}_T{_tlo:.2f}-{_thi:.2f}"
   def _r1_vt_filter(x,vlo=_vlo,vhi=_vhi,tlo=_tlo,thi=_thi):
    return (x.get("rsi") is not None and 45<=x["rsi"]<=70 and
      x.get("clv") is not None and x["clv"]>=0.60 and
      x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=5.0 and
      x.get("vr") is not None and vlo<=x["vr"]<=vhi and
      x.get("tr") is not None and tlo<=x["tr"]<=thi)
   VOL_TURNOVER_FILTERS[_label]=_r1_vt_filter
   VOL_TURNOVER_CONFIGS.append({"round":_ri,"filter":_label,"volumeRatio":[_vlo,_vhi],"turnoverRatio":[_tlo,_thi],"rsi":[45,70],"clvMin":0.60,"ma10GapPct":[0,5]})

 
# V19: soft-score optimization. Volume and turnover are graded continuously rather than
# used as mandatory pass/fail gates. The MA10 dual-confirmation remains the sole trigger.
V19_FACTORS=("rsi","volume","turnover","clv","ma10_gap","macd_rising")
V19_ROUNDS=[
 {"name":"balanced","weights":[.20,.20,.20,.20,.10,.10]},
 {"name":"volume_emphasis","weights":[.15,.30,.15,.20,.10,.10]},
 {"name":"turnover_emphasis","weights":[.15,.15,.30,.20,.10,.10]},
 {"name":"price_action_emphasis","weights":[.15,.15,.15,.30,.15,.10]},
 {"name":"momentum_emphasis","weights":[.30,.15,.15,.15,.10,.15]},
 {"name":"balanced_low_turnover","weights":[.20,.20,.10,.20,.15,.15]},
 {"name":"liquidity_confirmation","weights":[.15,.25,.25,.15,.10,.10]},
 {"name":"trend_confirmation","weights":[.15,.15,.15,.15,.20,.20]},
 {"name":"volume_turnover_pair","weights":[.10,.25,.25,.20,.10,.10]},
 {"name":"rsi_price_action","weights":[.25,.15,.15,.25,.10,.10]},
]
V19_FILTERS={}
V19_CONFIGS=[]
def _clip01(v):
    return max(0.0,min(1.0,float(v)))
def _rsi_quality(v):
    if v is None: return None
    # Smooth preference for constructive momentum; avoid hard RSI cutoffs.
    if v<40: return _clip01((v-30)/10)*0.35
    if v<55: return 0.35+(v-40)/15*0.65
    if v<=65: return 1.0
    if v<80: return 1.0-(v-65)/15
    return 0.0
def _activity_quality(v):
    if v is None or v<=0: return None
    # Smoothly reward moderate expansion, penalize both weak and extreme spikes.
    if v<0.6: return _clip01(v/0.6)*0.35
    if v<1.0: return 0.35+(v-0.6)/0.4*0.40
    if v<=1.5: return 0.75+(v-1.0)/0.5*0.25
    if v<=2.0: return 1.0-(v-1.5)/0.5*0.20
    if v<=3.0: return 0.80-(v-2.0)*0.35
    return _clip01(0.45-(v-3.0)*0.20)
def _gap_quality(v):
    if v is None or v<0: return None
    if v<=1.5: return 0.85+0.15*v/1.5
    if v<=3.0: return 1.0-(v-1.5)/1.5*0.25
    if v<=5.0: return 0.75-(v-3.0)/2.0*0.75
    return 0.0
def _v19_score(x,weights):
    components={
      "rsi":_rsi_quality(x.get("rsi")),
      "volume":_activity_quality(x.get("vr")),
      "turnover":_activity_quality(x.get("tr")),
      "clv":_clip01(x["clv"]) if x.get("clv") is not None else None,
      "ma10_gap":_gap_quality(x.get("ma10_gap")),
      "macd_rising":1.0 if x.get("macd_rising") else 0.0
    }
    available=[(weights[k],v) for k,v in components.items() if v is not None and weights[k]>0]
    denom=sum(w for w,_ in available)
    return sum(w*v for w,v in available)/denom if denom else 0.0
for ri,rd in enumerate(V19_ROUNDS,1):
  weights=dict(zip(V19_FACTORS,rd["weights"]))
  for cutoff in (0.50,0.55,0.60,0.65,0.70):
    label=f"V19_R{ri:02d}_{rd['name']}_S{cutoff:.2f}"
    def _v19_filter(x,w=weights,t=cutoff):
      return _v19_score(x,w)>=t
    V19_FILTERS[label]=_v19_filter
    V19_CONFIGS.append({"round":ri,"name":rd["name"],"filter":label,"weights":weights,"scoreCutoff":cutoff})


# V20: ten new focused rounds around the V18 leader. Each round evaluates
# 5 threshold bundles x 5 weight mixes x 3 score cutoffs (750 configurations).
# These are entry-quality filters only; MA10 confirmation/exits and costs stay fixed.
V20_ROUNDS=[
 {"name":"RSI_band_refinement","rsi":[(46,66),(47,66),(47,67),(48,67),(48,68)],"vol":[(1.15,1.75),(1.15,1.75),(1.15,1.75),(1.15,1.75),(1.15,1.75)],"clv":[.60,.60,.60,.60,.60],"gap":[5,5,5,5,5]},
 {"name":"volume_band_refinement","rsi":[(47,67)]*5,"vol":[(1.05,1.65),(1.10,1.70),(1.15,1.75),(1.20,1.80),(1.25,1.85)],"clv":[.60]*5,"gap":[5]*5},
 {"name":"CLV_threshold_refinement","rsi":[(47,67)]*5,"vol":[(1.15,1.75)]*5,"clv":[.55,.58,.60,.62,.65],"gap":[5]*5},
 {"name":"MA10_gap_refinement","rsi":[(47,67)]*5,"vol":[(1.15,1.75)]*5,"clv":[.60]*5,"gap":[3,4,5,6,7]},
 {"name":"RSI_volume_joint","rsi":[(46,66),(47,66),(47,67),(48,67),(49,67)],"vol":[(1.10,1.70),(1.10,1.75),(1.15,1.75),(1.20,1.75),(1.20,1.80)],"clv":[.60]*5,"gap":[5]*5},
 {"name":"volume_CLV_joint","rsi":[(47,67)]*5,"vol":[(1.05,1.65),(1.10,1.70),(1.15,1.75),(1.20,1.80),(1.25,1.85)],"clv":[.55,.58,.60,.62,.65],"gap":[5]*5},
 {"name":"RSI_CLV_joint","rsi":[(46,66),(47,66),(47,67),(48,67),(49,67)],"vol":[(1.15,1.75)]*5,"clv":[.55,.58,.60,.62,.65],"gap":[5]*5},
 {"name":"balanced_broad_search","rsi":[(45,70),(46,68),(47,67),(48,67),(49,68)],"vol":[(1.00,1.60),(1.05,1.65),(1.10,1.70),(1.15,1.75),(1.20,1.80)],"clv":[.55,.58,.60,.62,.65],"gap":[4,4.5,5,5.5,6]},
 {"name":"tight_quality_search","rsi":[(47,66),(47,67),(48,66),(48,67),(49,67)],"vol":[(1.10,1.70),(1.15,1.75),(1.20,1.80),(1.20,1.75),(1.25,1.80)],"clv":[.60,.62,.65,.65,.68],"gap":[3,4,4,5,5]},
 {"name":"final_local_refinement","rsi":[(46,67),(47,67),(47,68),(48,67),(48,68)],"vol":[(1.10,1.70),(1.15,1.70),(1.15,1.75),(1.20,1.75),(1.20,1.80)],"clv":[.58,.60,.60,.62,.65],"gap":[4,4.5,5,5.5,6]},
]
V20_WEIGHT_PRESETS=[
 {"rsi_band":.20,"volume_band":.25,"close_position":.45,"ma10_gap":.10},
 {"rsi_band":.15,"volume_band":.25,"close_position":.50,"ma10_gap":.10},
 {"rsi_band":.20,"volume_band":.20,"close_position":.50,"ma10_gap":.10},
 {"rsi_band":.15,"volume_band":.30,"close_position":.45,"ma10_gap":.10},
 {"rsi_band":.20,"volume_band":.25,"close_position":.40,"ma10_gap":.15},
]
V20_FILTERS={}; V20_CONFIGS=[]
for ri,rd in enumerate(V20_ROUNDS,1):
 for ti in range(5):
  rlo,rhi=rd["rsi"][ti]; vlo,vhi=rd["vol"][ti]; clv_min=rd["clv"][ti]; gap_max=rd["gap"][ti]
  for wi,w in enumerate(V20_WEIGHT_PRESETS,1):
   for cutoff in (.35,.40,.45):
    label=f"V20_R{ri:02d}_T{ti+1:02d}_W{wi:02d}_S{cutoff:.2f}"
    def fn(x,rlo=rlo,rhi=rhi,vlo=vlo,vhi=vhi,clv_min=clv_min,gap_max=gap_max,w=w,t=cutoff):
     flags={"rsi_band":x.get("rsi") is not None and rlo<=x["rsi"]<=rhi,
       "volume_band":x.get("vr") is not None and vlo<=x["vr"]<=vhi,
       "close_position":x.get("clv") is not None and x["clv"]>=clv_min,
       "ma10_gap":x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=gap_max}
     return sum(w[k] for k,v in flags.items() if v)>=t
    V20_FILTERS[label]=fn
    V20_CONFIGS.append({"round":ri,"roundName":rd["name"],"filter":label,
      "thresholds":{"rsi":[rlo,rhi],"volume":[vlo,vhi],"clvMin":clv_min,"ma10GapPct":[0,gap_max]},
      "weights":w,"scoreCutoff":cutoff})




# V23: strict refinement of the V20 four-factor binary-score model.
# No factor-family or scoring-method change: only V20 parameter bands,
# the same four weights, and score cutoffs are refined.
V23_ROUNDS=[
 {"name":"V20_exact_neighborhood","thresholds":[
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.60,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.64,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":4},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":4.5}]},
 {"name":"RSI_lower_edge","thresholds":[
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[47,66],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,66],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[49,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[49,68],"vol":[1.15,1.75],"clv":.62,"gap":5}]},
 {"name":"RSI_upper_edge","thresholds":[
  {"rsi":[48,65],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,66],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,68],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,69],"vol":[1.15,1.75],"clv":.62,"gap":5}]},
 {"name":"volume_lower_edge","thresholds":[
  {"rsi":[48,67],"vol":[1.05,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.10,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.20,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.25,1.75],"clv":.62,"gap":5}]},
 {"name":"volume_upper_edge","thresholds":[
  {"rsi":[48,67],"vol":[1.15,1.60],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.65],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.70],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.80],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.85],"clv":.62,"gap":5}]},
 {"name":"CLV_threshold","thresholds":[
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.58,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.60,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.64,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.66,"gap":5}]},
 {"name":"MA10_gap_threshold","thresholds":[
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":3},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":3.5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":4},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":4.5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5}]},
 {"name":"RSI_volume_joint","thresholds":[
  {"rsi":[47,66],"vol":[1.10,1.70],"clv":.62,"gap":5},
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.20,1.80],"clv":.62,"gap":5},
  {"rsi":[49,67],"vol":[1.15,1.80],"clv":.62,"gap":5},
  {"rsi":[49,68],"vol":[1.20,1.85],"clv":.62,"gap":5}]},
 {"name":"volume_CLV_joint","thresholds":[
  {"rsi":[48,67],"vol":[1.10,1.70],"clv":.58,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.60,"gap":5},
  {"rsi":[48,67],"vol":[1.20,1.80],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.20,1.80],"clv":.64,"gap":5},
  {"rsi":[48,67],"vol":[1.25,1.85],"clv":.66,"gap":5}]},
 {"name":"combined_local_search","thresholds":[
  {"rsi":[47,66],"vol":[1.10,1.70],"clv":.60,"gap":4},
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.62,"gap":4.5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,68],"vol":[1.20,1.80],"clv":.64,"gap":5},
  {"rsi":[49,68],"vol":[1.20,1.85],"clv":.65,"gap":5.5}]},
]
V23_WEIGHT_PRESETS=[
 {"rsi_band":.20,"volume_band":.25,"close_position":.45,"ma10_gap":.10},
 {"rsi_band":.15,"volume_band":.25,"close_position":.50,"ma10_gap":.10},
 {"rsi_band":.20,"volume_band":.20,"close_position":.50,"ma10_gap":.10},
 {"rsi_band":.20,"volume_band":.30,"close_position":.40,"ma10_gap":.10},
 {"rsi_band":.25,"volume_band":.25,"close_position":.40,"ma10_gap":.10},
]
V23_FILTERS={}; V23_CONFIGS=[]
for ri,rd in enumerate(V23_ROUNDS,1):
 for ti,th in enumerate(rd["thresholds"],1):
  for wi,w in enumerate(V23_WEIGHT_PRESETS,1):
   for cutoff in (.35,.40,.45):
    label=f"V23_R{ri:02d}_T{ti:02d}_W{wi:02d}_S{cutoff:.2f}"
    def fn(x,th=th,w=w,t=cutoff):
     flags={"rsi_band":x.get("rsi") is not None and th["rsi"][0]<=x["rsi"]<=th["rsi"][1],
       "volume_band":x.get("vr") is not None and th["vol"][0]<=x["vr"]<=th["vol"][1],
       "close_position":x.get("clv") is not None and x["clv"]>=th["clv"],
       "ma10_gap":x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=th["gap"]}
     return sum(w[k] for k,v in flags.items() if v)>=t
    V23_FILTERS[label]=fn
    V23_CONFIGS.append({"round":ri,"roundName":rd["name"],"filter":label,
      "thresholds":th,"weights":w,"scoreCutoff":cutoff})


# V24: final focused local refinement around the V20/V23 leaders.
# Preserves V20's exact four binary flags and scoring rule; no new factors.
V24_ROUNDS=[
 {"name":"V20_V23_intersection","thresholds":[
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.80],"clv":.62,"gap":5},
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[47,67],"vol":[1.15,1.80],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.10,1.80],"clv":.62,"gap":5}]},
 {"name":"RSI_micro_band","thresholds":[
  {"rsi":[47,66],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,66],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,68],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[49,67],"vol":[1.15,1.75],"clv":.62,"gap":5}]},
 {"name":"volume_micro_band","thresholds":[
  {"rsi":[48,67],"vol":[1.05,1.70],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.10,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.80],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.20,1.80],"clv":.62,"gap":5}]},
 {"name":"CLV_micro_band","thresholds":[
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.58,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.60,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.64,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.66,"gap":5}]},
 {"name":"gap_micro_band","thresholds":[
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":3.5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":4},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":4.5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5.5}]},
 {"name":"CLV_weight_balance","thresholds":[
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.60,"gap":5},
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.64,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.80],"clv":.60,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.80],"clv":.64,"gap":5}]},
 {"name":"balanced_neighborhood","thresholds":[
  {"rsi":[47,66],"vol":[1.10,1.70],"clv":.60,"gap":4.5},
  {"rsi":[47,67],"vol":[1.10,1.75],"clv":.62,"gap":4.5},
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,68],"vol":[1.15,1.80],"clv":.64,"gap":5},
  {"rsi":[49,68],"vol":[1.20,1.85],"clv":.64,"gap":5.5}]},
 {"name":"weight_redistribution","thresholds":[
  {"rsi":[48,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.62,"gap":5},
  {"rsi":[48,67],"vol":[1.15,1.80],"clv":.62,"gap":5},
  {"rsi":[47,67],"vol":[1.10,1.80],"clv":.60,"gap":5},
  {"rsi":[48,68],"vol":[1.15,1.80],"clv":.64,"gap":4.5}]},
 {"name":"risk_quality_candidates","thresholds":[
  {"rsi":[47,66],"vol":[1.15,1.75],"clv":.64,"gap":4},
  {"rsi":[47,67],"vol":[1.20,1.80],"clv":.64,"gap":4.5},
  {"rsi":[48,67],"vol":[1.20,1.80],"clv":.66,"gap":4.5},
  {"rsi":[48,68],"vol":[1.15,1.80],"clv":.64,"gap":4},
  {"rsi":[49,68],"vol":[1.20,1.85],"clv":.66,"gap":4.5}]},
 {"name":"final_consensus_local","thresholds":[
  {"rsi":[47,67],"vol":[1.15,1.80],"clv":.62,"gap":4.5},
  {"rsi":[48,67],"vol":[1.15,1.80],"clv":.62,"gap":4.5},
  {"rsi":[48,67],"vol":[1.10,1.80],"clv":.62,"gap":5},
  {"rsi":[47,67],"vol":[1.15,1.75],"clv":.64,"gap":5},
  {"rsi":[48,68],"vol":[1.15,1.80],"clv":.62,"gap":5}]},
]
V24_WEIGHT_PRESETS=[
 {"rsi_band":.20,"volume_band":.25,"close_position":.45,"ma10_gap":.10},
 {"rsi_band":.15,"volume_band":.25,"close_position":.50,"ma10_gap":.10},
 {"rsi_band":.20,"volume_band":.20,"close_position":.50,"ma10_gap":.10},
 {"rsi_band":.20,"volume_band":.30,"close_position":.40,"ma10_gap":.10},
 {"rsi_band":.25,"volume_band":.25,"close_position":.40,"ma10_gap":.10},
]
V24_FILTERS={}; V24_CONFIGS=[]
for ri,rd in enumerate(V24_ROUNDS,1):
 for ti,th in enumerate(rd["thresholds"],1):
  for wi,w in enumerate(V24_WEIGHT_PRESETS,1):
   for cutoff in (.35,.40,.45):
    label=f"V24_R{ri:02d}_T{ti:02d}_W{wi:02d}_S{cutoff:.2f}"
    def fn(x,th=th,w=w,t=cutoff):
     flags={"rsi_band":x.get("rsi") is not None and th["rsi"][0]<=x["rsi"]<=th["rsi"][1],
       "volume_band":x.get("vr") is not None and th["vol"][0]<=x["vr"]<=th["vol"][1],
       "close_position":x.get("clv") is not None and x["clv"]>=th["clv"],
       "ma10_gap":x.get("ma10_gap") is not None and 0<=x["ma10_gap"]<=th["gap"]}
     return sum(w[k] for k,v in flags.items() if v)>=t
    V24_FILTERS[label]=fn
    V24_CONFIGS.append({"round":ri,"roundName":rd["name"],"filter":label,"thresholds":th,"weights":w,"scoreCutoff":cutoff})



# V22: narrow parameter refinement around V20. Hard bands are entry filters only;
# weighted auxiliary scores rank/qualify already MA10-confirmed buy signals.
V22_ROUNDS=[
 {"name":"V20_baseline_neighborhood","rsi":[47,66],"volume":[1.15,1.75],"clv":0.60,"gap":5.0,"focus":["clv","volume"]},
 {"name":"RSI_band_tighter","rsi":[48,67],"volume":[1.10,1.70],"clv":0.60,"gap":5.0,"focus":["rsi","clv"]},
 {"name":"RSI_band_shift_up","rsi":[49,67],"volume":[1.15,1.75],"clv":0.62,"gap":5.0,"focus":["rsi","volume"]},
 {"name":"volume_band_wider","rsi":[47,67],"volume":[1.20,1.80],"clv":0.62,"gap":5.0,"focus":["volume","turnover"]},
 {"name":"CLV_stricter","rsi":[48,66],"volume":[1.20,1.80],"clv":0.65,"gap":5.0,"focus":["clv","macd_rising"]},
 {"name":"MA10_gap_tighter","rsi":[47,66],"volume":[1.10,1.80],"clv":0.62,"gap":4.0,"focus":["ma10_gap","clv"]},
 {"name":"volume_upper_expansion","rsi":[48,67],"volume":[1.15,1.85],"clv":0.60,"gap":4.0,"focus":["volume","clv"]},
 {"name":"RSI_upper_expansion","rsi":[49,68],"volume":[1.10,1.75],"clv":0.62,"gap":6.0,"focus":["rsi","turnover"]},
 {"name":"low_gap_high_activity","rsi":[47,67],"volume":[1.25,1.80],"clv":0.60,"gap":3.0,"focus":["ma10_gap","volume"]},
 {"name":"quality_confirmation","rsi":[48,67],"volume":[1.15,1.75],"clv":0.65,"gap":4.0,"focus":["clv","macd_rising","kdj_bull"]},
]
V22_FILTERS={}; V22_CONFIGS=[]
V22_EMPHASIS=[0.25,0.30,0.35,0.40]
for ri,rd in enumerate(V22_ROUNDS,1):
 factors=["rsi","volume","turnover","clv","ma10_gap","macd_rising","kdj_bull","trend_bull"]
 focus=rd["focus"]; rest=[k for k in factors if k not in focus]
 for wi,emphasis in enumerate(V22_EMPHASIS,1):
  weights={k:emphasis/len(focus) for k in focus}
  weights.update({k:(1.0-emphasis)/len(rest) for k in rest})
  for cutoff in (0.45,0.50,0.55):
   label=f"V22_R{ri:02d}_W{wi:02d}_S{cutoff:.2f}"
   def fn(x,rd=rd,w=weights,t=cutoff):
    r=x.get("rsi"); vr=x.get("vr"); clv=x.get("clv"); gap=x.get("ma10_gap")
    return (r is not None and rd["rsi"][0]<=r<=rd["rsi"][1]
      and vr is not None and rd["volume"][0]<=vr<=rd["volume"][1]
      and clv is not None and clv>=rd["clv"]
      and gap is not None and 0<=gap<=rd["gap"]
      and _v21_score(x,w)>=t)
   V22_FILTERS[label]=fn
   V22_CONFIGS.append({"round":ri,"roundName":rd["name"],"filter":label,
    "parameterBands":{"rsi":rd["rsi"],"volumeRatio":rd["volume"],"clvMin":rd["clv"],"ma10GapPct":[0,rd["gap"]]},
    "factors":factors,"focusFactors":focus,"weights":weights,"focusWeight":emphasis,"scoreCutoff":cutoff})

# V21: factor-contribution and interaction study around the V20 leader.
# Ten factor families x five emphasis levels x three score cutoffs = 150 configs.
# Auxiliary factors only score confirmed MA10 entries; exits, timing and costs stay fixed.
V21_ROUNDS=[
 {"name":"V20_core_four","factors":["rsi","volume","clv","ma10_gap"],"focus":["clv"]},
 {"name":"add_turnover_only","factors":["rsi","volume","turnover","clv","ma10_gap"],"focus":["turnover"]},
 {"name":"add_MACD_only","factors":["rsi","volume","clv","ma10_gap","macd_rising"],"focus":["macd_rising"]},
 {"name":"add_KDJ_only","factors":["rsi","volume","clv","ma10_gap","kdj_bull"],"focus":["kdj_bull"]},
 {"name":"add_stock_trend_only","factors":["rsi","volume","clv","ma10_gap","trend_bull"],"focus":["trend_bull"]},
 {"name":"volume_turnover_pair","factors":["rsi","volume","turnover","clv","ma10_gap"],"focus":["volume","turnover"]},
 {"name":"MACD_KDJ_pair","factors":["rsi","volume","clv","ma10_gap","macd_rising","kdj_bull"],"focus":["macd_rising","kdj_bull"]},
 {"name":"trend_price_action_pair","factors":["rsi","volume","clv","ma10_gap","trend_bull"],"focus":["trend_bull","clv"]},
 {"name":"momentum_combo","factors":["rsi","volume","turnover","clv","ma10_gap","macd_rising","kdj_bull"],"focus":["rsi","macd_rising","kdj_bull"]},
 {"name":"all_eight_factors","factors":["rsi","volume","turnover","clv","ma10_gap","macd_rising","kdj_bull","trend_bull"],"focus":["turnover","macd_rising","kdj_bull","trend_bull"]},
]
V21_FILTERS={}; V21_CONFIGS=[]
V21_EMPHASIS=[.25,.30,.35,.40,.45]
_V21_SCORE_KEYS={"rsi":"rsi","volume":"volume","turnover":"turnover","clv":"clv","ma10_gap":"ma10_gap","macd_rising":"macd_rising","kdj_bull":"kdj_bull","trend_bull":"trend_bull"}
def _v21_score(x,weights):
 components={
  "rsi":_rsi_quality(x.get("rsi")),
  "volume":_activity_quality(x.get("vr")),
  "turnover":_activity_quality(x.get("tr")),
  "clv":_clip01(x["clv"]) if x.get("clv") is not None else None,
  "ma10_gap":_gap_quality(x.get("ma10_gap")),
  "macd_rising":1.0 if x.get("macd_rising") else 0.0,
  "kdj_bull":1.0 if x.get("kdj_bull") else 0.0,
  "trend_bull":1.0 if x.get("trend_bull") else 0.0,
 }
 available=[(weights[k],v) for k,v in components.items() if k in weights and v is not None and weights[k]>0]
 denom=sum(w for w,_ in available)
 return sum(w*v for w,v in available)/denom if denom else 0.0
for ri,rd in enumerate(V21_ROUNDS,1):
 factors=rd["factors"]; focus=rd["focus"]; remainder=[k for k in factors if k not in focus]
 for wi,emphasis in enumerate(V21_EMPHASIS,1):
  weights={}
  focus_weight=emphasis/len(focus)
  rest_weight=(1.0-emphasis)/len(remainder) if remainder else 0.0
  for k in focus: weights[k]=focus_weight
  for k in remainder: weights[k]=rest_weight
  for cutoff in (.45,.50,.55):
   label=f"V21_R{ri:02d}_W{wi:02d}_S{cutoff:.2f}"
   def fn(x,w=weights,t=cutoff): return _v21_score(x,w)>=t
   V21_FILTERS[label]=fn
   V21_CONFIGS.append({"round":ri,"roundName":rd["name"],"filter":label,"factors":factors,"focusFactors":focus,"weights":weights,"focusWeight":emphasis,"scoreCutoff":cutoff})

def main():
    pool_text=(ROOT/"stock-pool-data.json").read_text(encoding="utf-8")
    # Tolerate the legacy literal backslash-n suffix written by the enrichment job.
    if pool_text.endswith("\\n"):
        pool_text=pool_text[:-2]
    raw=json.loads(pool_text)
    source={str(x.get("code")):x for x in (raw.get("items") or [])}
    result=[]; missing=[]; audit=[]; vol_turnover_records={k:[] for k in VOL_TURNOVER_FILTERS}; grid_records={k:[] for k in GRID_FILTERS}; weighted_records={k:[] for k in WEIGHTED_FILTERS}; weighted15_records={k:[] for k in WEIGHTED15_FILTERS}; weighted16_records={k:[] for k in WEIGHTED16_FILTERS}; weighted17_records={k:[] for k in WEIGHTED17_FILTERS}; weighted18_records={k:[] for k in WEIGHTED18_FILTERS}; v19_records={k:[] for k in V19_FILTERS}; v20_records={k:[] for k in V20_FILTERS}; v21_records={k:[] for k in V21_FILTERS}; v22_records={k:[] for k in V22_FILTERS}; v23_records={k:[] for k in V23_FILTERS}; v24_records={k:[] for k in V24_FILTERS}; entry_event_audits=[]
    vane=raw.get("marketVane") or []
    # Independent broad-market reference; never substitute the 588110 series for this diagnostic.
    expected_dates=sorted({engine.normalize_market_date(b.get("date")) for item in source.values() for b in (item.get("history") or [])})
    broad_code,broad_bars,broad_source=engine.fetch_broad_market_index(expected_dates)
    broad_close=[float(x["close"]) for x in broad_bars]
    broad_state={}
    for bi,bb in enumerate(broad_bars):
        m20=sum(broad_close[bi-19:bi+1])/20 if bi>=19 else None
        m60=sum(broad_close[bi-59:bi+1])/60 if bi>=59 else None
        m20_prev=sum(broad_close[bi-24:bi-4])/20 if bi>=24 else None
        day=engine.normalize_market_date(bb.get("date"))
        broad_state[day]={"bull":m20 is not None and m60 is not None and m20_prev is not None and broad_close[bi]>m60 and m20>m60 and m20>m20_prev,
                          "above_ma60":m60 is not None and broad_close[bi]>m60}
    vane_close=[float(x["close"]) for x in vane]
    vane_state={}
    for vi,vb in enumerate(vane):
        m20=sum(vane_close[vi-19:vi+1])/20 if vi>=19 else None
        m60=sum(vane_close[vi-59:vi+1])/60 if vi>=59 else None
        day=engine.normalize_market_date(vb.get("date"))
        vane_state[day]={"bull":m20 is not None and m60 is not None and vane_close[vi]>m20>m60,
                         "above_ma60":m60 is not None and vane_close[vi]>m60}
    vane_above_days={}
    for vi,vb in enumerate(vane):
        if vi<9: continue
        count=0
        for vj in range(vi,8,-1):
            m10=sum(vane_close[vj-9:vj+1])/10
            if vane_close[vj]>m10: count+=1
            else: break
        vane_above_days[engine.normalize_market_date(vb.get("date"))]=count
    for code,name in WATCHLIST:
        item=source.get(code)
        if not item:
            missing.append({"code":code,"name":name,"reason":"数据池中没有该代码"})
            continue
        bars=sorted(item.get("history") or [],key=lambda x:engine.normalize_market_date(x.get("date")))
        reasons=[]
        if item.get("adjustment")!="前复权": reasons.append("非前复权")
        if item.get("dataStatus"): reasons.append("数据源标记异常/缓存降级")
        if len(bars)<60: reasons.append("历史K线少于60根")
        if len(bars)<260: reasons.append("历史K线少于260根，属于短样本")
        dates=[engine.normalize_market_date(x.get("date")) for x in bars]
        bad_ohlc=[]
        for bi,bar in enumerate(bars):
            try:
                op=float(bar["open"]); hi=float(bar["high"]); lo=float(bar["low"]); cl=float(bar["close"])
                if min(op,hi,lo,cl)<=0 or hi<max(op,cl) or lo>min(op,cl) or hi<lo:
                    bad_ohlc.append(bi)
            except (KeyError,TypeError,ValueError):
                bad_ohlc.append(bi)
        if bad_ohlc: reasons.append(f"OHLC缺失或不一致({len(bad_ohlc)}根)")
        if len(set(dates))!=len(dates) or dates!=sorted(dates): reasons.append("日期重复或未排序")
        if not bars:
            audit.append({"code":code,"name":name,"bars":0,"status":"EXCLUDED","reasons":reasons or ["无历史数据"]})
            continue
        try:
            rows0,valid_turn,total_turn=ind.build_features(bars)
            rows=[]
            closes=[float(x["close"]) for x in bars]
            # Turnover ratio = today's observed turnover rate / mean of the
            # preceding 20 trading days. Use only the actual turnover field;
            # never infer it from volume or amount.
            turnover_values=[]
            for bar in bars:
                try:
                    tv=float(bar.get("turnover") or 0)
                    turnover_values.append(tv if tv>0 else None)
                except (TypeError,ValueError):
                    turnover_values.append(None)
            for i,f in enumerate(rows0):
                ma10=sum(closes[i-9:i+1])/10 if i>=9 else None
                ma20=sum(closes[i-19:i+1])/20 if i>=19 else None
                ma60=sum(closes[i-59:i+1])/60 if i>=59 else None
                prev=f.get("prev") or {}
                hist=f.get("hist")
                dif=f.get("dif"); dea=f.get("dea")
                k=f.get("k"); d=f.get("d")
                op=float(f["bar"].get("open") or f["close"])
                hi=float(f["bar"].get("high") or f["close"])
                lo=float(f["bar"].get("low") or f["close"])
                atr=f.get("atr14")
                prev_close=closes[i-1] if i else None
                clv=(f["close"]-lo)/(hi-lo) if hi>lo else 0.5
                body_atr=(f["close"]-op)/atr if atr and atr>0 else None
                ma10_gap=(f["close"]/ma10-1)*100 if ma10 else None
                ret5=(f["close"]/closes[i-5]-1)*100 if i>=5 and closes[i-5]>0 else None
                ret3=(f["close"]/closes[i-3]-1)*100 if i>=3 and closes[i-3]>0 else None
                ret7=(f["close"]/closes[i-7]-1)*100 if i>=7 and closes[i-7]>0 else None
                ret20=(f["close"]/closes[i-20]-1)*100 if i>=20 and closes[i-20]>0 else None
                ma5=sum(closes[i-4:i+1])/5 if i>=4 else None
                amount_vals=[float(bars[j].get("amount") or 0) for j in range(max(0,i-19),i+1) if float(bars[j].get("amount") or 0)>0]
                amount20=sum(amount_vals)/len(amount_vals) if amount_vals else None
                daily_returns=[closes[j]/closes[j-1]-1 for j in range(max(1,i-20),i+1) if closes[j-1]>0]
                volatility=statistics.pstdev(daily_returns)*math.sqrt(250)*100 if len(daily_returns)>1 else None
                vi=next((q for q,vb in enumerate(vane) if engine.normalize_market_date(vb.get("date"))==f["date"]),None)
                market_gap=(vane_close[vi]/(sum(vane_close[max(0,vi-9):vi+1])/min(10,vi+1))-1)*100 if vi is not None and vi>=9 else None
                trend_score=sum([f["close"]>ma5 if ma5 else False,ma5>ma10 if ma5 and ma10 else False,ma10>ma20 if ma10 and ma20 else False,ma20>ma60 if ma20 and ma60 else False,f["close"]>ma10 if ma10 else False])*20
                kdj_score=max(0,min(100,(55 if k>d else 30)+(25 if k<25 and k>d else 0)+(20 if 20<=3*k-2*d<=90 else -20 if 3*k-2*d>100 else -15 if 3*k-2*d<0 else 0))) if k is not None and d is not None else None
                vr=f.get("volume_ratio20")
                prior_turnover=[v for v in turnover_values[max(0,i-20):i] if v is not None]
                current_turnover=turnover_values[i] if i<len(turnover_values) else None
                turnover_ratio=(current_turnover/(sum(prior_turnover)/len(prior_turnover))) if current_turnover is not None and len(prior_turnover)==20 and sum(prior_turnover)>0 else None
                rows.append({"date":f["date"],"bar":f["bar"],"close":f["close"],"ma10":ma10,"ma20":ma20,"ma60":ma60,
                    "rsi":f.get("rsi14"),"vr":vr,"tr":turnover_ratio,
                    "macd_rising":hist is not None and prev.get("hist") is not None and hist>prev["hist"],
                    "macd_bull":dif is not None and dea is not None and dif>dea,
                    "macd_hist_positive":hist is not None and hist>0,
                    "rsi_rising":f.get("rsi14") is not None and prev.get("rsi14") is not None and f["rsi14"]>prev["rsi14"],
                    "rsi_delta3":f.get("rsi14")-rows0[i-3].get("rsi14") if i>=3 and f.get("rsi14") is not None and rows0[i-3].get("rsi14") is not None else None,
                    "rsi_rising3":i>=3 and all(rows0[j].get("rsi14") is not None and rows0[j-1].get("rsi14") is not None and rows0[j].get("rsi14")>rows0[j-1].get("rsi14") for j in range(i-2,i+1)),
                    "kdj_bull":k is not None and d is not None and k>d,
                    "trend_bull":ma20 is not None and ma60 is not None and f["close"]>ma20 and ma20>ma60,
                    "bullish_volume":vr is not None and vr>=1.2 and f["close"]>op,
                    "clv":clv,"body_atr":body_atr,"atr_pct":(atr/f["close"]*100) if atr and f["close"]>0 else None,"ma10_gap":ma10_gap,"ret5":ret5,"ret3":ret3,"ret7":ret7,"ret20":ret20,"ma5":ma5,"amount20":amount20,"volatility":volatility,"market_gap":market_gap,"market_above_days":vane_above_days.get(f["date"],0),"trend_score":trend_score,"turnover_raw":float(f["bar"].get("turnover") or 0) or None,"kdj_score":kdj_score,
                    "broad_market_bull":broad_state.get(f["date"],{}).get("bull",False),
                    "broad_market_above_ma60":broad_state.get(f["date"],{}).get("above_ma60",False),
                    "market_bull":vane_state.get(f["date"],{}).get("bull",False),
                    "market_above_ma60":vane_state.get(f["date"],{}).get("above_ma60",False),
                    "k":k,"d":d})
            entry_event_audits.append({"code":code,"name":name,**audit_ma10_entry_events(rows)})
            latest=dates[-1] if dates else None
            if latest!=engine.normalize_market_date(raw.get("asOf")): reasons.append("非统一最新交易日")
            if reasons:
                status="LIMITED_HISTORY" if len(bars)<260 and not any(x in reasons for x in ("非前复权","数据源标记异常/缓存降级","日期重复或未排序","OHLC缺失或不一致")) else "EXCLUDED"
            else: status="ELIGIBLE"
            signals=build_trade_signals(rows)
            runs={k:run_one(rows,fn,code,signals) for k,fn in FILTERS.items()}
            for vt_name,vt_fn in VOL_TURNOVER_FILTERS.items():
                vol_turnover_records[vt_name].append((len(bars),run_one(rows,vt_fn,code,signals)))
            comparison_runs={k:run_one(rows,fn,code,signals) for k,fn in COMPARISON_FILTERS.items()}
            for grid_name,grid_fn in GRID_FILTERS.items():
                grid_records[grid_name].append((len(bars),run_one(rows,grid_fn,code,signals)))
            for weighted_name,weighted_fn in WEIGHTED_FILTERS.items():
                weighted_records[weighted_name].append((len(bars),run_one(rows,weighted_fn,code,signals)))
            for weighted_name,weighted_fn in WEIGHTED15_FILTERS.items():
                weighted15_records[weighted_name].append((len(bars),run_one(rows,weighted_fn,code,signals)))
            for weighted_name,weighted_fn in WEIGHTED16_FILTERS.items():
                weighted16_records[weighted_name].append((len(bars),run_one(rows,weighted_fn,code,signals)))
            for weighted_name,weighted_fn in WEIGHTED17_FILTERS.items():
                weighted17_records[weighted_name].append((len(bars),run_one(rows,weighted_fn,code,signals)))
            for weighted_name,weighted_fn in WEIGHTED18_FILTERS.items():
                weighted18_records[weighted_name].append((len(bars),run_one(rows,weighted_fn,code,signals)))
            for v19_name,v19_fn in V19_FILTERS.items():
                v19_records[v19_name].append((len(bars),run_one(rows,v19_fn,code,signals)))
            for v20_name,v20_fn in V20_FILTERS.items():
                v20_records[v20_name].append((len(bars),run_one(rows,v20_fn,code,signals)))
            for v21_name,v21_fn in V21_FILTERS.items():
                v21_records[v21_name].append((len(bars),run_one(rows,v21_fn,code,signals)))
            for v22_name,v22_fn in V22_FILTERS.items():
                v22_records[v22_name].append((len(bars),run_one(rows,v22_fn,code,signals)))
            for v23_name,v23_fn in V23_FILTERS.items():
                v23_records[v23_name].append((len(bars),run_one(rows,v23_fn,code,signals)))
            for v24_name,v24_fn in V24_FILTERS.items():
                v24_records[v24_name].append((len(bars),run_one(rows,v24_fn,code,signals)))
            result.append({"code":code,"name":name,"bars":len(bars),"start":dates[0],"end":latest,
                "turnoverCoveragePct":round(valid_turn/total_turn*100,2) if total_turn else 0,
                "status":status,"qualityNotes":reasons,"results":runs,"comparisonResults":comparison_runs})
            audit.append({"code":code,"name":name,"bars":len(bars),"status":status,"reasons":reasons})
        except Exception as exc:
            audit.append({"code":code,"name":name,"bars":len(bars),"status":"ERROR","reasons":[str(exc)],"traceback":traceback.format_exc()})
    comparison_summaries={}
    for key in COMPARISON_FILTERS:
        vals=[x["comparisonResults"][key] for x in result if key in x.get("comparisonResults",{}) and x.get("bars",0)>=260]
        totals=[v["totalReturnPct"] for v in vals if v.get("totalReturnPct") is not None]
        dds=[v["maxDrawdownPct"] for v in vals if v.get("maxDrawdownPct") is not None]
        sh=[v["sharpe"] for v in vals if v.get("sharpe") is not None]
        comparison_summaries[key]={"stocksTested":len(vals),"positiveStocks":sum(v>0 for v in totals),
          "medianTotalReturnPct":round(statistics.median(totals),2) if totals else None,
          "meanTotalReturnPct":round(statistics.mean(totals),2) if totals else None,
          "medianAnnualizedReturnPct":round(statistics.median([v["annualizedReturnPct"] for v in vals]),2) if vals else None,
          "medianMaxDrawdownPct":round(statistics.median(dds),2) if dds else None,
          "medianSharpe":round(statistics.median(sh),3) if sh else None,"totalTrades":sum(v["trades"] for v in vals)}
    summaries={}
    for key in FILTERS:
        vals=[x["results"][key] for x in result if key in x["results"]]
        totals=[v["totalReturnPct"] for v in vals if v.get("totalReturnPct") is not None]
        dds=[v["maxDrawdownPct"] for v in vals if v.get("maxDrawdownPct") is not None]
        sharpes=[v["sharpe"] for v in vals if v.get("sharpe") is not None]
        summaries[key]={
          "stocksTested":len(vals),"positiveStocks":sum(1 for x in totals if x>0),
          "medianTotalReturnPct":round(statistics.median(totals),2) if totals else None,
          "meanTotalReturnPct":round(statistics.mean(totals),2) if totals else None,
          "medianAnnualizedReturnPct":round(statistics.median([v["annualizedReturnPct"] for v in vals]),2) if vals else None,
          "medianMaxDrawdownPct":round(statistics.median(dds),2) if dds else None,
          "medianSharpe":round(statistics.median(sharpes),3) if sharpes else None,
          "totalTrades":sum(v["trades"] for v in vals)
        }
    def summarize_grid(records):
        def one_set(pairs):
            vals=[m for _,m in pairs]
            totals=[v["totalReturnPct"] for v in vals if v.get("totalReturnPct") is not None]
            dds=[v["maxDrawdownPct"] for v in vals if v.get("maxDrawdownPct") is not None]
            sh=[v["sharpe"] for v in vals if v.get("sharpe") is not None]
            annualized=[v["annualizedReturnPct"] for v in vals if v.get("annualizedReturnPct") is not None]
            return {"stocksTested":len(vals),"positiveStocks":sum(v>0 for v in totals),
                "medianTotalReturnPct":round(statistics.median(totals),2) if totals else None,
                "meanTotalReturnPct":round(statistics.mean(totals),2) if totals else None,
                "medianAnnualizedReturnPct":round(statistics.median(annualized),2) if annualized else None,
                "medianMaxDrawdownPct":round(statistics.median(dds),2) if dds else None,
                "medianSharpe":round(statistics.median(sh),3) if sh else None,
                "totalTrades":sum(v["trades"] for v in vals)}
        full=[pair for pair in records if pair[0]>=260]
        return {"allRequested":one_set(records),"fullHistoryOnly":one_set(full)}
    grid_summaries={name:summarize_grid(records) for name,records in grid_records.items()}
    weighted_summaries={name:summarize_grid(records) for name,records in weighted_records.items()}
    weighted15_summaries={name:summarize_grid(records) for name,records in weighted15_records.items()}
    weighted16_summaries={name:summarize_grid(records) for name,records in weighted16_records.items()}
    weighted17_summaries={name:summarize_grid(records) for name,records in weighted17_records.items()}
    weighted18_summaries={name:summarize_grid(records) for name,records in weighted18_records.items()}
    v19_summaries={name:summarize_grid(records) for name,records in v19_records.items()}
    v20_summaries={name:summarize_grid(records) for name,records in v20_records.items()}
    v21_summaries={name:summarize_grid(records) for name,records in v21_records.items()}
    v22_summaries={name:summarize_grid(records) for name,records in v22_records.items()}
    v23_summaries={name:summarize_grid(records) for name,records in v23_records.items()}
    v24_summaries={name:summarize_grid(records) for name,records in v24_records.items()}
    v22_rank=sorted([{**next(c for c in V22_CONFIGS if c['filter']==name),**value['fullHistoryOnly']} for name,value in v22_summaries.items()],key=lambda x:(x['medianTotalReturnPct'] if x['medianTotalReturnPct'] is not None else -999,x['medianSharpe'] if x['medianSharpe'] is not None else -999,x['medianMaxDrawdownPct'] if x['medianMaxDrawdownPct'] is not None else -999),reverse=True)
    v23_rank=sorted([{**next(c for c in V23_CONFIGS if c['filter']==name),**value['fullHistoryOnly']} for name,value in v23_summaries.items()],key=lambda x:(x['medianTotalReturnPct'] if x['medianTotalReturnPct'] is not None else -999,x['medianSharpe'] if x['medianSharpe'] is not None else -999,x['medianMaxDrawdownPct'] if x['medianMaxDrawdownPct'] is not None else -999),reverse=True)
    v23_sharpe_rank=sorted(v23_rank,key=lambda x:(x['medianSharpe'] if x['medianSharpe'] is not None else -999,x['medianMaxDrawdownPct'] if x['medianMaxDrawdownPct'] is not None else -999,x['medianTotalReturnPct'] if x['medianTotalReturnPct'] is not None else -999),reverse=True)
    v24_rank=sorted([{**next(c for c in V24_CONFIGS if c['filter']==name),**value['fullHistoryOnly']} for name,value in v24_summaries.items()],key=lambda x:(x['medianTotalReturnPct'] if x['medianTotalReturnPct'] is not None else -999,x['medianSharpe'] if x['medianSharpe'] is not None else -999,x['medianMaxDrawdownPct'] if x['medianMaxDrawdownPct'] is not None else -999),reverse=True)
    v24_sharpe_rank=sorted(v24_rank,key=lambda x:(x['medianSharpe'] if x['medianSharpe'] is not None else -999,x['medianMaxDrawdownPct'] if x['medianMaxDrawdownPct'] is not None else -999,x['medianTotalReturnPct'] if x['medianTotalReturnPct'] is not None else -999),reverse=True)
    v24_round_results=[]
    for ri,rd in enumerate(V24_ROUNDS,1):
        candidates=[x for x in v24_rank if x['round']==ri]
        v24_round_results.append({'round':ri,'name':rd['name'],'configurationsTested':len(candidates),'top5ByReturn':candidates[:5]})
    v23_round_results=[]
    for ri,rd in enumerate(V23_ROUNDS,1):
        candidates=[x for x in v23_rank if x['round']==ri]
        v23_round_results.append({'round':ri,'name':rd['name'],'configurationsTested':len(candidates),'top5ByReturn':candidates[:5]})
    v22_sharpe_rank=sorted(v22_rank,key=lambda x:(x['medianSharpe'] if x['medianSharpe'] is not None else -999,x['medianMaxDrawdownPct'] if x['medianMaxDrawdownPct'] is not None else -999,x['medianTotalReturnPct'] if x['medianTotalReturnPct'] is not None else -999),reverse=True)
    v22_round_results=[]
    for ri,rd in enumerate(V22_ROUNDS,1):
        candidates=[x for x in v22_rank if x['round']==ri]
        v22_round_results.append({'round':ri,'name':rd['name'],'configurationsTested':len(candidates),'top5ByReturn':candidates[:5]})
    v21_rank=sorted([{**next(c for c in V21_CONFIGS if c['filter']==name),**value['fullHistoryOnly']} for name,value in v21_summaries.items()],key=lambda x:(x['medianSharpe'] if x['medianSharpe'] is not None else -999,x['medianMaxDrawdownPct'] if x['medianMaxDrawdownPct'] is not None else -999,x['medianTotalReturnPct'] if x['medianTotalReturnPct'] is not None else -999),reverse=True)
    v21_return_rank=sorted(v21_rank,key=lambda x:(x['medianTotalReturnPct'] if x['medianTotalReturnPct'] is not None else -999,x['medianSharpe'] if x['medianSharpe'] is not None else -999),reverse=True)
    v21_round_results=[]
    for ri,rd in enumerate(V21_ROUNDS,1):
        candidates=[x for x in v21_rank if x['round']==ri]
        v21_round_results.append({'round':ri,'name':rd['name'],'configurationsTested':len(candidates),'top5BySharpe':candidates[:5]})
    v20_rank=sorted([{"round":next(c["round"] for c in V20_CONFIGS if c["filter"]==name),**next(c for c in V20_CONFIGS if c["filter"]==name),**value["fullHistoryOnly"]} for name,value in v20_summaries.items()],key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    v20_round_results=[]
    for ri,rd in enumerate(V20_ROUNDS,1):
        candidates=[x for x in v20_rank if x["round"]==ri]
        v20_round_results.append({"round":ri,"name":rd["name"],"configurationsTested":len(candidates),"bestByMedianReturn":candidates[0] if candidates else None,"top5":candidates[:5]})
    weighted_rank=sorted([{"filter":name,"weights":next(c["weights"] for c in WEIGHTED_CONFIGS if c["filter"]==name),
        "cutoff":next(c["cutoff"] for c in WEIGHTED_CONFIGS if c["filter"]==name),**value["fullHistoryOnly"]}
        for name,value in weighted_summaries.items()],
        key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,
                      x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    weighted_risk_rank=[x for x in weighted_rank if x["medianTotalReturnPct"] is not None and x["medianMaxDrawdownPct"] is not None and x["medianSharpe"] is not None and x["medianMaxDrawdownPct"]>=-25 and x["medianSharpe"]>=0.25][:30]

    weighted15_rank=sorted([{"filter":name,
        **next(c for c in WEIGHTED15_CONFIGS if c["filter"]==name),
        **value["fullHistoryOnly"]}
        for name,value in weighted15_summaries.items()],
        key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,
                      x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    weighted16_rank=sorted([{"filter":name,
        **next(c for c in WEIGHTED16_CONFIGS if c["filter"]==name),
        **value["fullHistoryOnly"]}
        for name,value in weighted16_summaries.items()],
        key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,
                      x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    weighted17_rank=sorted([{"round":next(c["round"] for c in WEIGHTED17_CONFIGS if c["filter"]==name),
        **next(c for c in WEIGHTED17_CONFIGS if c["filter"]==name),**value["fullHistoryOnly"]}
        for name,value in weighted17_summaries.items()],
        key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,
                      x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    weighted18_rank=sorted([{"filter":name,**next(c for c in WEIGHTED18_CONFIGS if c["filter"]==name),**value["fullHistoryOnly"]}
        for name,value in weighted18_summaries.items()],
        key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,
                      x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    v19_rank=sorted([{"round":next(c["round"] for c in V19_CONFIGS if c["filter"]==name),
        **next(c for c in V19_CONFIGS if c["filter"]==name),**value["fullHistoryOnly"]}
        for name,value in v19_summaries.items()],
        key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,
                      x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    v19_round_results=[]
    for ri,rd in enumerate(V19_ROUNDS,1):
        candidates=[x for x in v19_rank if x["round"]==ri]
        v19_round_results.append({"round":ri,"name":rd["name"],"configurationsTested":len(candidates),
          "bestByMedianReturn":candidates[0] if candidates else None,
          "top5":candidates[:5]})
    weighted17_round_results=[]
    for ri,rd in enumerate(_V17_ROUNDS,1):
        candidates=[x for x in weighted17_rank if x["round"]==ri]
        best=candidates[0] if candidates else None
        baseline=summaries["MA10双日基准"]
        weighted17_round_results.append({"round":ri,"name":rd["name"],"configurationsTested":len(candidates),
          "bestByMedianReturn":best,
          "deltaVsPureMA10":{"medianTotalReturnPct":round(best["medianTotalReturnPct"]-baseline["medianTotalReturnPct"],2) if best and best.get("medianTotalReturnPct") is not None else None,
            "medianAnnualizedReturnPct":round(best["medianAnnualizedReturnPct"]-baseline["medianAnnualizedReturnPct"],2) if best and best.get("medianAnnualizedReturnPct") is not None else None,
            "medianMaxDrawdownPct":round(best["medianMaxDrawdownPct"]-baseline["medianMaxDrawdownPct"],2) if best and best.get("medianMaxDrawdownPct") is not None else None},
          "top5":candidates[:5]})
    weighted17_overall_near=[x for x in weighted17_rank if weighted17_rank and
        x["medianTotalReturnPct"]>=weighted17_rank[0]["medianTotalReturnPct"]-3.0]
    weighted16_leader=weighted16_rank[0] if weighted16_rank else None
    weighted16_near_leaders=[x for x in weighted16_rank
      if weighted16_leader and x["medianTotalReturnPct"]>=weighted16_leader["medianTotalReturnPct"]-3.0]

    # Parameter-neighbourhood diagnostics: how many near-top variants remain close to the leader.
    weighted15_leader=weighted15_rank[0] if weighted15_rank else None
    weighted15_near_leaders=[x for x in weighted15_rank
      if weighted15_leader and x["medianTotalReturnPct"]>=weighted15_leader["medianTotalReturnPct"]-3.0]


    grid_return=sorted([{"filter":name,**value["fullHistoryOnly"]} for name,value in grid_summaries.items()],
        key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,
                      x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    grid_sharpe=sorted([{"filter":name,**value["fullHistoryOnly"]} for name,value in grid_summaries.items()],
        key=lambda x:(x["medianSharpe"] if x["medianSharpe"] is not None else -999,
                      x["medianMaxDrawdownPct"] if x["medianMaxDrawdownPct"] is not None else -999),reverse=True)
    grid_risk_controlled=sorted([{"filter":name,**value["fullHistoryOnly"]} for name,value in grid_summaries.items() if value["fullHistoryOnly"]["medianTotalReturnPct"] is not None and value["fullHistoryOnly"]["medianMaxDrawdownPct"] is not None and value["fullHistoryOnly"]["medianSharpe"] is not None and value["fullHistoryOnly"]["medianMaxDrawdownPct"]>=-16 and value["fullHistoryOnly"]["medianTotalReturnPct"]>=5 and value["fullHistoryOnly"]["medianSharpe"]>=0.28],key=lambda x:(x["medianTotalReturnPct"],x["medianSharpe"]),reverse=True)[:20]
    full_history=[x for x in result if x["bars"]>=260 and x["status"]=="ELIGIBLE"]
    full_summaries={}
    for key in FILTERS:
        vals=[x["results"][key] for x in full_history]
        totals=[v["totalReturnPct"] for v in vals if v.get("totalReturnPct") is not None]
        dds=[v["maxDrawdownPct"] for v in vals if v.get("maxDrawdownPct") is not None]
        sharpes=[v["sharpe"] for v in vals if v.get("sharpe") is not None]
        full_summaries[key]={"stocksTested":len(vals),"positiveStocks":sum(v>0 for v in totals),
            "medianTotalReturnPct":round(statistics.median(totals),2) if totals else None,
            "meanTotalReturnPct":round(statistics.mean(totals),2) if totals else None,
            "medianMaxDrawdownPct":round(statistics.median(dds),2) if dds else None,
            "medianSharpe":round(statistics.median(sharpes),3) if sharpes else None,
            "totalTrades":sum(v["trades"] for v in vals)}
        sector_summaries={}
    for sector,codes in SECTOR_GROUPS.items():
        sector_rows=[x for x in full_history if x["code"] in codes]
        sector_summaries[sector]={"stockCount":len(sector_rows),"filters":{}}
        for key in ["MA10双日基准","RSI48-67+量比及换手比1.2-1.8",
                    "精细网格最佳收益候选_RSI47-66+量比1.2-1.8+换手比1.3-1.8",
                    "精细网格最佳收益候选+MACD柱改善",
                    "V9+个股趋势过滤(MA20>MA60且收盘>MA20)"]:
            vals=[x["results"][key] for x in sector_rows]
            rets=[v["totalReturnPct"] for v in vals if v.get("totalReturnPct") is not None]
            dds=[v["maxDrawdownPct"] for v in vals if v.get("maxDrawdownPct") is not None]
            sector_summaries[sector]["filters"][key]={
                "positiveStocks":sum(v>0 for v in rets),"stockCount":len(rets),
                "medianReturnPct":round(statistics.median(rets),2) if rets else None,
                "meanReturnPct":round(statistics.mean(rets),2) if rets else None,
                "medianDrawdownPct":round(statistics.median(dds),2) if dds else None,
                "totalTrades":sum(v["trades"] for v in vals)}
    def combine_event_audits(records):
        keys=["ma10ConfirmedEntryEvents","rsiAvailableEvents","rsi48_67Events",
              "volumeAvailableAfterRsiEvents","turnoverAvailableAfterRsiEvents",
              "volumeRatioPassEvents","turnoverRatioPassEvents","bothPassEvents"]
        out={k:sum(x[k] for x in records) for k in keys}
        union_total=0
        # Calculate exact aggregate Jaccard from event sets separately per stock in the audit function.
        # The mean stock-level Jaccard is reported because event identities differ by ticker.
        j=[x["volumeTurnoverJaccardPct"] for x in records if x["volumeTurnoverJaccardPct"] is not None]
        out["meanStockLevelVolumeTurnoverJaccardPct"]=round(statistics.mean(j),2) if j else None
        out["stocksWithEvents"]=sum(x["ma10ConfirmedEntryEvents"]>0 for x in records)
        return out
    entry_event_summary=combine_event_audits(entry_event_audits)
    vol_turnover_summaries={name:summarize_grid(records) for name,records in vol_turnover_records.items()}
    vol_turnover_rank=sorted([{"filter":name,**next(c for c in VOL_TURNOVER_CONFIGS if c["filter"]==name),**value["fullHistoryOnly"]} for name,value in vol_turnover_summaries.items()],key=lambda x:(x["medianTotalReturnPct"] if x["medianTotalReturnPct"] is not None else -999,x["medianSharpe"] if x["medianSharpe"] is not None else -999),reverse=True)
    vol_turnover_round_results=[]
    for ri in range(1,11):
        candidates=[x for x in vol_turnover_rank if x["round"]==ri]
        vol_turnover_round_results.append({"round":ri,"configurationsTested":len(candidates),"top5":candidates[:5],"bestByMedianReturn":candidates[0] if candidates else None})
    report={
      "version":"selected-41-ma10.38.0","generatedAt":dt.datetime.now(dt.timezone.utc).isoformat(),
      "dataAsOf":raw.get("asOf"),"requestedCount":len(WATCHLIST),"testedCount":len(result),
      "missing":missing,"dataQualityAudit":audit,
      "method":{"core":"MA10 only: prior close at/below MA10, then two consecutive closes above MA10; buy next session open. Sell after two consecutive closes below MA10; sell next session open.",
        "filters":"Auxiliary indicators only filter confirmed MA10 buy signals; no auxiliary indicator independently triggers an entry or exit.",
        "candidate":"RSI 48-67 + volume ratio 1.2-1.8 + turnover ratio 1.2-1.8; based on broad-universe V9 candidate, not yet promoted as final.",
        "costs":{"buy":BUY_COST,"sell":SELL_COST,"commissionEachSide":0.00025,"transferEachSide":0.00001,"stampDutySell":0.0005,"slippageEachSide":0.001},
        "execution":"Next-session open only; missing open prices are not replaced with close. The simulator checks locked limit-up buys and carries a sell signal forward when the next session is locked at limit-down, using approximate 19.5% ChiNext/STAR and 9.5% main-board thresholds. ST/new-listing special limits and corporate-action-adjusted price-limit boundaries are not fully modeled. Each stock is a separate standalone backtest, not a combined portfolio.",
        "data":"Forward-adjusted daily OHLCV and turnover from repository stock-pool-data.json; actual turnover ratio requires adequate valid daily turnover observations. 588110 marketVane tests are kept separate from broad-market tests. Broad-market reference is validated CSI All Share (000985), falling back to Shanghai Composite (000001), aligned to stock dates; bull regime requires close>MA60, MA20>MA60, and MA20 above its 5-session-prior MA20.",
        "limitations":["The 41 names are a user-selected current watchlist, not a point-in-time historical universe; survivorship bias remains.","No historical delisted/ST constituents are added.","Limit-up/down queues, suspensions, market impact and minimum RMB 5 commission are not fully modeled.","Short histories are retained and flagged; they are not silently treated as full-length comparisons.","Returns are historical simulations, not forecasts or guarantees."]},
      "broadMarketReference":{"code":broad_code,"source":broad_source,"bars":len(broad_bars),"firstDate":broad_bars[0].get("date") if broad_bars else None,"lastDate":broad_bars[-1].get("date") if broad_bars else None},
      "filters":list(FILTERS),"comparisonVersion":"r864-r1-four-way.7","comparisonMethod":"All variants use the same MA10 dual-confirmation and next-open simulator with identical normal costs. r864 scoring is reconstructed from the committed desktop index.html and is not the unavailable original full source. Fixed comparison feature mapping: MA20 and MA60 are explicitly passed into r864_core. All MA10-gap feature gates use defensive optional access, including V16/V17/V18 weighted-grid callbacks, to prevent an incomplete feature record from aborting a stock run. Historical market guard remains approximated by 588110 two-day bullish regime plus <=3% distance from its MA10. The app's personal-holdings stop condition cannot be reproduced in this stock-universe test; exit simulation is common MA10 dual-confirmation for all four variants.","comparisonSummary":comparison_summaries,"executionDiagnostics":{"missingOpenExecutions":sum(x["results"]["MA10双日基准"]["missingOpenExecutions"] for x in result),"blockedLimitUpBuys":sum(x["results"]["MA10双日基准"]["blockedLimitUpBuys"] for x in result),"blockedLimitDownSells":sum(x["results"]["MA10双日基准"]["blockedLimitDownSells"] for x in result)},"gridDesign":{"combinedFilters":588,"additionalSingleFactorGridFilters":144,"additionalNarrowIntervalGridFilters":192,"additionalFocusedRSI49_67GridFilters":284,"additionalBalancedRefinementFilters":len(GRID_FILTERS)-1208,"totalGridFilters":len(GRID_FILTERS),"purpose":"dense paired refinement of RSI49-67 high-return and RSI47-66 lower-drawdown volume/turnover bands; unchanged MA10-confirmed signals"},"independentFactorTests":[k for k in FILTERS if k.startswith(("仅量比","仅换手比","仅RSI","RSI47-66+","量比1.2-1.8+","换手比1.3-1.8+"))],"summaryByFilter":summaries,"summaryByFilterFullHistoryOnly":full_summaries,"fullHistoryStockCount":len(full_history),"sectorSummariesFullHistoryOnly":sector_summaries,"ma10EntryEventAuditByStock":entry_event_audits,"ma10EntryEventAuditSummary":entry_event_summary,"weightedParameterResearch":{"configurationsTested":len(WEIGHTED15_FILTERS),"weightStep":0.1,"factors":["rsi_band","volume_band","close_position"],"rankingByMedianReturnFullHistory":weighted15_rank[:40],"nearLeaderWithin3Pct":len(weighted15_near_leaders),"topNearLeaders":weighted15_near_leaders[:20],"summaryByFilter":weighted15_summaries},"weightedFourFactorResearch":{"configurationsTested":len(WEIGHTED16_FILTERS),"factors":["rsi_band","volume_band","close_position","ma10_gap"],"weightPresets":_V16_WEIGHT_PRESETS,"rankingByMedianReturnFullHistory":weighted16_rank[:40],"nearLeaderWithin3Pct":len(weighted16_near_leaders),"topNearLeaders":weighted16_near_leaders[:20],"summaryByFilter":weighted16_summaries},"r1FocusedOptimization":{"configurationsTested":len(WEIGHTED18_FILTERS),"factors":["rsi_band","volume_band","close_position","ma10_gap"],"thresholdBundles":_V18_THRESHOLDS,"weightPresets":_V18_WEIGHT_PRESETS,"scoreCutoffs":[0.30,0.40,0.50],"rankingByMedianReturnFullHistory":weighted18_rank[:60],"topNearLeaders":[x for x in weighted18_rank if weighted18_rank and weighted18_rank[0].get("medianTotalReturnPct") is not None and x.get("medianTotalReturnPct") is not None and x["medianTotalReturnPct"]>=weighted18_rank[0]["medianTotalReturnPct"]-3.0][:30],"summaryByFilter":weighted18_summaries},"v23V20FourFactorRefinement":{"roundsTested":len(V23_ROUNDS),"configurationsTested":len(V23_FILTERS),"design":"Ten neighborhoods with five threshold bundles each, five weight presets and three cutoffs; preserves V20's original four binary factors and scoring algorithm; only filters already MA10-confirmed entries.","roundResults":v23_round_results,"top50ByReturn":v23_rank[:50],"top50BySharpe":v23_sharpe_rank[:50],"summaryByFilter":v23_summaries,"roundDesign":V23_ROUNDS,"weightPresets":V23_WEIGHT_PRESETS},"v24FinalV20LocalRefinement":{"roundsTested":len(V24_ROUNDS),"configurationsTested":len(V24_FILTERS),"design":"Final 10-round local grid around V20/V23; same V20 four binary factors, same execution and transaction costs; 750 configs.","roundResults":v24_round_results,"top50ByReturn":v24_rank[:50],"top50BySharpe":v24_sharpe_rank[:50],"summaryByFilter":v24_summaries,"roundDesign":V24_ROUNDS,"weightPresets":V24_WEIGHT_PRESETS},
      "v22FineParameterRefinement":{"roundsTested":len(V22_ROUNDS),"configurationsTested":len(V22_FILTERS),"design":"Ten parameter neighborhoods around V20; RSI, volume ratio, CLV minimum and MA10-gap bands varied independently; four auxiliary-factor weight emphases and three score cutoffs per neighborhood. Hard parameter bands and weighted factors only filter confirmed MA10 entries.","roundResults":v22_round_results,"top50ByReturn":v22_rank[:50],"top50BySharpe":v22_sharpe_rank[:50],"summaryByFilter":v22_summaries,"roundDesign":V22_ROUNDS},
      "v21FactorContributionStudy":{"roundsTested":len(V21_ROUNDS),"configurationsTested":len(V21_FILTERS),"factors":["RSI","量比","换手率比","CLV","MA10乖离","MACD柱改善","KDJ多头","个股趋势"],"scoreMethod":"Continuous 0-1 factor scores; available factors are weight-normalized. Ten factor-family comparisons, five emphasis levels and three score cutoffs. MA10 remains the only trade trigger.","roundResults":v21_round_results,"top50BySharpe":v21_rank[:50],"top50ByReturn":v21_return_rank[:50],"summaryByFilter":v21_summaries,"design":V21_ROUNDS},
       "v20V18FocusedTenRoundOptimization":{"roundsTested":len(V20_ROUNDS),"configurationsTested":len(V20_FILTERS),"design":V20_ROUNDS,"weightPresets":V20_WEIGHT_PRESETS,"scoreCutoffs":[0.35,0.40,0.45],"roundResults":v20_round_results,"overallTop50":v20_rank[:50],"summaryByFilter":v20_summaries},
       "r1SoftScoreTenRoundOptimization":{"roundsTested":len(V19_ROUNDS),"configurationsTested":len(V19_FILTERS),"factors":list(V19_FACTORS),"scoreMethod":"Continuous 0-1 component scores for RSI, volume ratio, turnover ratio, CLV, MA10 gap and MACD histogram improvement; available components are weight-normalized; no mandatory volume/turnover pass gates; MA10 remains sole trigger.","roundResults":v19_round_results,"overallTop30":v19_rank[:30],"summaryByFilter":v19_summaries,"design":V19_ROUNDS},
       "r1VolumeTurnoverTenRoundOptimization":{"roundsTested":10,"configurationsTested":len(VOL_TURNOVER_FILTERS),"roundResults":vol_turnover_round_results,"overallTop30":vol_turnover_rank[:30],"summaryByFilter":vol_turnover_summaries,"design":{"base":"R1 RSI45-70 + CLV>=0.60 + MA10 gap 0-5%; volume ratio and turnover ratio both required as entry filters","grid":"10 rounds x 25 paired interval combinations","execution":"unchanged MA10 dual-confirmation; next-session open; existing normal transaction costs"}},
      "tenRoundOptimization":{"roundsTested":len(_V17_ROUNDS),"configurationsTested":len(WEIGHTED17_FILTERS),"roundResults":weighted17_round_results,"overallTop20":weighted17_rank[:20],"nearLeaderWithin3Pct":len(weighted17_overall_near),"topNearLeaders":weighted17_overall_near[:30],"summaryByFilter":weighted17_summaries,"design":_V17_ROUNDS},"weightedScoreResearch":{"factors":list(_WEIGHT_FACTORS),"configurationsTested":len(WEIGHTED_FILTERS),"weightStep":0.2,"scoreCutoffs":[0.4,0.6,0.8],"rankingByMedianReturnFullHistory":weighted_rank[:30],"riskAwareRankingFullHistory":weighted_risk_rank,"configurations":WEIGHTED_CONFIGS,"summaryByFilter":weighted_summaries},
      "fineGrid":{"filtersTested":len(GRID_FILTERS),"summaryByFilter":grid_summaries,"rankingByMedianReturnFullHistory":grid_return[:20],"rankingByMedianSharpeFullHistory":grid_sharpe[:20],"rankingByRiskControlledFullHistory":grid_risk_controlled},"stocks":result,
      "status":"RESEARCH_ONLY"
    }
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"version":report["version"],"dataAsOf":report["dataAsOf"],"requested":len(WATCHLIST),
      "tested":len(result),"missing":missing,"summaries":summaries},ensure_ascii=False),flush=True)
if __name__=="__main__": main()
