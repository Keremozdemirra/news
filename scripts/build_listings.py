#!/usr/bin/env python3
"""Rewrite the US rows of aidaily/listings.json from the two symbol directories NASDAQ Trader publishes.

Each row below was checked by hand: the company's name as the desk writes it, its symbol, and how the directory's own
security name begins. A symbol that is gone or now belongs to another name stops the run. Nothing is matched by likeness.
Rows for other exchanges are written by hand in the file, each with that listing's own source, and are kept."""
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aidaily import entities as E  # noqa: E402

SOURCE = "https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs"
US = {
    "Accenture": ("ACN", "Accenture plc"),
    "Adobe": ("ADBE", "Adobe Inc."),
    "Affirm": ("AFRM", "Affirm Holdings, Inc."),
    "Alibaba": ("BABA", "Alibaba Group Holding Limited"),
    "Allstate": ("ALL", "Allstate Corporation (The)"),
    "Alphabet": ("GOOGL", "Alphabet Inc."),
    "Altria": ("MO", "Altria Group, Inc."),
    "Amazon": ("AMZN", "Amazon.com, Inc."),
    "AMD": ("AMD", "Advanced Micro Devices, Inc."),
    "American Airlines": ("AAL", "American Airlines Group, Inc."),
    "American Express": ("AXP", "American Express Company"),
    "Anthropic": ("ANT", "Anthropic, PBC"),
    "Apple": ("AAPL", "Apple Inc."),
    "Applied Materials": ("AMAT", "Applied Materials, Inc."),
    "Arista Networks": ("ANET", "Arista Networks, Inc."),
    "Arm": ("ARM", "Arm Holdings plc"),
    "Array Technologies": ("ARRY", "Array Technologies, Inc."),
    "ASML": ("ASML", "ASML Holding N.V."),
    "AstraZeneca": ("AZN", "AstraZeneca PLC Ordinary Shares"),
    "AT&T": ("T", "AT&T Inc."),
    "Baidu": ("BIDU", "Baidu, Inc."),
    "Bank of America": ("BAC", "Bank of America Corporation"),
    "Bank of Montreal": ("BMO", "Bank Of Montreal"),
    "Berkshire Hathaway": ("BRK.B", "Berkshire Hathaway Inc. New"),
    "BHP": ("BHP", "BHP Group Limited"),
    "BlackRock": ("BLK", "BlackRock, Inc."),
    "Block": ("XYZ", "Block, Inc."),
    "Boeing": ("BA", "Boeing Company (The)"),
    "BP": ("BP", "BP p.l.c."),
    "Broadcom": ("AVGO", "Broadcom Inc."),
    "Capital One": ("COF", "Capital One Financial Corporation"),
    "Cerebras": ("CBRS", "Cerebras Systems Inc."),
    "Charter Communications": ("CHTR", "Charter Communications, Inc."),
    "Chevron": ("CVX", "Chevron Corporation"),
    "Chipotle": ("CMG", "Chipotle Mexican Grill, Inc."),
    "Cisco": ("CSCO", "Cisco Systems, Inc."),
    "Citigroup": ("C", "Citigroup, Inc."),
    "Cloudflare": ("NET", "Cloudflare, Inc."),
    "Coca-Cola": ("KO", "Coca-Cola Company (The)"),
    "Coinbase": ("COIN", "Coinbase Global, Inc."),
    "CoreWeave": ("CRWV", "CoreWeave, Inc."),
    "Costco": ("COST", "Costco Wholesale Corporation"),
    "CRH": ("CRH", "CRH PLC Ordinary Shares"),
    "CrowdStrike": ("CRWD", "CrowdStrike Holdings, Inc."),
    "Dell": ("DELL", "Dell Technologies Inc."),
    "Delta Air Lines": ("DAL", "Delta Air Lines, Inc."),
    "Disney": ("DIS", "Walt Disney Company (The)"),
    "DraftKings": ("DKNG", "DraftKings Inc."),
    "Eli Lilly": ("LLY", "Eli Lilly and Company"),
    "Exxon": ("XOM", "ExxonMobil Holdings Corporation"),
    "Ferrari": ("RACE", "Ferrari N.V. Common Shares"),
    "Flowers Foods": ("FLO", "Flowers Foods, Inc."),
    "Ford": ("F", "Ford Motor Company"),
    "Gap": ("GAP", "Gap, Inc. (The)"),
    "GE Vernova": ("GEV", "GE Vernova Inc."),
    "General Motors": ("GM", "General Motors Company"),
    "Gold Fields": ("GFI", "Gold Fields Limited"),
    "Goldman Sachs": ("GS", "Goldman Sachs Group, Inc. (The)"),
    "Home Depot": ("HD", "Home Depot, Inc. (The)"),
    "HSBC": ("HSBC", "HSBC Holdings, plc."),
    "IBM": ("IBM", "International Business Machines Corporation"),
    "Icahn Enterprises": ("IEP", "Icahn Enterprises L.P."),
    "Infosys": ("INFY", "Infosys Limited"),
    "Intel": ("INTC", "Intel Corporation"),
    "JFrog": ("FROG", "JFrog Ltd."),
    "Johnson & Johnson": ("JNJ", "Johnson & Johnson"),
    "JPMorgan": ("JPM", "JP Morgan Chase & Co."),
    "Kodak": ("KODK", "Eastman Kodak Company Common New"),
    "L3Harris Technologies": ("LHX", "L3Harris Technologies, Inc."),
    "Lam Research": ("LRCX", "Lam Research Corporation"),
    "Lennar": ("LEN", "Lennar Corporation"),
    "Lionsgate": ("LION", "Lionsgate Studios Corp Common Shares"),
    "Lockheed Martin": ("LMT", "Lockheed Martin Corporation"),
    "Lowe's": ("LOW", "Lowe's Companies, Inc."),
    "Lululemon": ("LULU", "lululemon athletica inc."),
    "Marsh": ("MRSH", "Marsh"),
    "Mastercard": ("MA", "Mastercard Incorporated"),
    "McDonald's": ("MCD", "McDonald's Corporation"),
    "Meta": ("META", "Meta Platforms, Inc."),
    "MetLife": ("MET", "MetLife, Inc."),
    "Microchip Technology": ("MCHP", "Microchip Technology Incorporated"),
    "Micron": ("MU", "Micron Technology, Inc."),
    "Microsoft": ("MSFT", "Microsoft Corporation"),
    "Moderna": ("MRNA", "Moderna, Inc."),
    "Morgan Stanley": ("MS", "Morgan Stanley"),
    "Netflix": ("NFLX", "Netflix, Inc."),
    "Nike": ("NKE", "Nike, Inc."),
    "Northrop Grumman": ("NOC", "Northrop Grumman Corporation"),
    "Novo Nordisk": ("NVO", "Novo Nordisk A/S"),
    "Nvidia": ("NVDA", "NVIDIA Corporation"),
    "Okta": ("OKTA", "Okta, Inc."),
    "Oracle": ("ORCL", "Oracle Corporation"),
    "Palantir": ("PLTR", "Palantir Technologies Inc."),
    "Palo Alto Networks": ("PANW", "Palo Alto Networks, Inc."),
    "PayPal": ("PYPL", "PayPal Holdings, Inc."),
    "PDD Holdings": ("PDD", "PDD Holdings Inc."),
    "PepsiCo": ("PEP", "PepsiCo, Inc."),
    "Pfizer": ("PFE", "Pfizer, Inc."),
    "Pinterest": ("PINS", "Pinterest, Inc."),
    "Principal Financial Group": ("PFG", "Principal Financial Group Inc"),
    "Qualcomm": ("QCOM", "QUALCOMM Incorporated"),
    "Reddit": ("RDDT", "Reddit, Inc."),
    "Rivian": ("RIVN", "Rivian Automotive, Inc."),
    "Robinhood": ("HOOD", "Robinhood Markets, Inc."),
    "Roblox": ("RBLX", "Roblox Corporation"),
    "RTX": ("RTX", "RTX Corporation"),
    "Ryanair": ("RYAAY", "Ryanair Holdings plc"),
    "S&P Global": ("SPGI", "S&P Global Inc."),
    "Salesforce": ("CRM", "Salesforce, Inc."),
    "SAP": ("SAP", "SAP  SE ADS"),
    "Shell": ("SHEL", "Shell PLC"),
    "Shopify": ("SHOP", "Shopify Inc."),
    "SK Hynix": ("SKHY", "SK hynix Inc."),
    "SK Telecom": ("SKM", "SK Telecom Co., Ltd."),
    "Snap": ("SNAP", "Snap Inc."),
    "Snowflake": ("SNOW", "Snowflake Inc."),
    "Sony": ("SONY", "Sony Group Corporation"),
    "SpaceX": ("SPCX", "Space Exploration Technologies Corp."),
    "Spotify": ("SPOT", "Spotify Technology S.A. Ordinary Shares"),
    "Starbucks": ("SBUX", "Starbucks Corporation"),
    "Stellantis": ("STLA", "Stellantis N.V. Common Shares"),
    "STMicroelectronics": ("STM", "STMicroelectronics N.V."),
    "Summit Therapeutics": ("SMMT", "Summit Therapeutics Inc."),
    "Super Micro Computer": ("SMCI", "Super Micro Computer, Inc."),
    "Target": ("TGT", "Target Corporation"),
    "Tesla": ("TSLA", "Tesla, Inc."),
    "Texas Instruments": ("TXN", "Texas Instruments Incorporated"),
    "Toyota": ("TM", "Toyota Motor Corporation"),
    "Trump Media & Technology Group": ("DJT", "Trump Media & Technology Group Corp."),
    "TSMC": ("TSM", "Taiwan Semiconductor Manufacturing Company Ltd."),
    "Uber": ("UBER", "Uber Technologies, Inc."),
    "UBS": ("UBS", "UBS Group AG Registered Ordinary Shares"),
    "United Airlines": ("UAL", "United Airlines Holdings, Inc."),
    "UnitedHealth Group": ("UNH", "UnitedHealth Group Incorporated"),
    "Verizon": ("VZ", "Verizon Communications Inc."),
    "Versant": ("VSNT", "Versant Media Group, Inc."),
    "Visa": ("V", "Visa Inc."),
    "Vodafone": ("VOD", "Vodafone Group Plc"),
    "Walmart": ("WMT", "Walmart Inc."),
    "Wells Fargo": ("WFC", "Wells Fargo & Company"),
    "Xerox": ("XRX", "Xerox Holdings Corporation"),
    "Xpeng": ("XPEV", "XPeng Inc. American depositary shares, each representing two"),
    "Bitmine": ("BMNR", "BitMine Immersion Technologies, Inc."),
    "Celestica": ("CLS", "Celestica, Inc."),
    "GRAIL": ("GRAL", "GRAIL, Inc."),
    "Macy's": ("M", "Macy's Inc"),
    "Manchester United": ("MANU", "Manchester United Ltd."),
    "Mobility Global": ("MBGL", "Mobility Global Inc."),
    "Skydance": ("SKYD", "Skydance Corporation"),
    "Telesat": ("TSAT", "Telesat Corporation"),
}
ALSO = {  # other ways the desk writes the same listed company
    "Alphabet": ["Google"],
    "Bank of America": ["BofA"],
    "Citigroup": ["Citi"],
    "Exxon": ["ExxonMobil"],
    "JPMorgan": ["J.P. Morgan", "JPMorgan Chase"],
    "Palantir": ["Palantir Technologies"],
    "Uber": ["Uber Technologies"],
}


def build(directory, doc, read):
    by_symbol = {s: (ex, name) for (ex, s), name in directory.items()}
    out, wrong = {}, []
    for company, (symbol, begins) in US.items():
        ex, name = by_symbol.get(symbol, ("", ""))
        if not name.startswith(begins):
            wrong.append(f"{company} {symbol}: the directory has {name!r}, expected {begins!r}")
            continue
        out[company] = {"exchange": ex, "symbol": symbol, "source": SOURCE, "listed_as": name}
    if wrong:
        raise SystemExit("\n".join(wrong))
    out.update({n: r for n, r in doc["companies"].items() if r["exchange"] not in E.DIRECTORIES})
    for company, names in ALSO.items():
        out[company]["also"] = names
    return {**doc, "read": read, "companies": dict(sorted(out.items(), key=lambda x: x[0].casefold()))}


if __name__ == "__main__":
    E.CACHE.mkdir(parents=True, exist_ok=True)
    directory = E.us_directory()
    if not directory:
        raise SystemExit("the symbol directories could not be read")
    doc = build(directory, json.loads(E.LISTINGS.read_text()), date.today().isoformat())
    E.LISTINGS.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print(len(doc["companies"]), "companies")
