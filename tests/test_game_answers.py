"""No valid answer may be unknown: the Topfloor answer lists and the Tickerflip word list, tried with awkward names.

A name on the left must be recognised and mean the entry whose label contains the text on the right. The made-up
names at the end of each list must stay unknown. The same guesses are then run through js/match.js under node, when
node is installed, so the player's device and this file agree.
"""
import json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOP = ROOT / "games" / "topfloor"
sys.path.insert(0, str(TOP))
import names  # noqa: E402

KNOWN = {
    "bank": {"Bayerische Bank": "BayernLB", "BayernLB": "BayernLB", "bayern lb": "BayernLB", "Bayerische Landesbank": "BayernLB",
             "Société Générale": "Société Générale", "societe generale": "Société Générale", "SocGen": "Société Générale",
             "Deutsche Bank AG": "Deutsche Bank", "Deutshce Bank": "Deutsche Bank", "HSBC Holdings plc": "HSBC", "JP Morgan": "JPMorgan",
             "J.P. Morgan & Co": "JPMorgan", "Ziraat Bankası": "Ziraat", "Is Bankasi": "İşbank", "LBBW": "Baden-Württemberg",
             "Landesbank Baden-Wuerttemberg": "Baden-Württemberg", "Lehman Brothers": "Lehman", "Crédit Agricole": "Agricole", "Commerzbank": "Commerzbank"},
    "central-bank": {"Fed": "Federal Reserve", "ECB": "European Central Bank", "Bundesbank": "German Federal Bank", "TCMB": "Turkey",
                     "Türkiye Cumhuriyet Merkez Bankası": "Turkey", "BoJ": "Japan", "Banque de France": "France", "Riksbank": "Riksbank"},
    "carmaker": {"Tesla": "Tesla", "Tesla, Inc.": "Tesla", "BMW": "BMW", "Bayerische Motoren Werke": "BMW", "VW": "Volkswagen", "Mercedes": "Mercedes",
                 "Škoda": "Škoda", "Skoda Auto": "Škoda", "Citroen": "Citroën", "Rolls Royce": "Rolls-Royce", "Togg": "Togg", "Ferrari": "Ferrari", "Tofas": "Tofaş"},
    "airline": {"THY": "Turkish Airlines", "Türk Hava Yolları": "Turkish Airlines", "Luftansa": "Lufthansa", "LH": "Lufthansa", "easy jet": "easyJet",
                "British Airways": "British Airways", "Pan Am": "Pan Am", "KLM": "KLM", "Qantas": "Qantas", "Pegasus": "Pegasus"},
    "exchange": {"NYSE": "New York Stock Exchange", "BIST": "Borsa Istanbul", "Borsa İstanbul": "Borsa Istanbul", "Frankfurter Wertpapierbörse": "Frankfurt",
                 "Deutsche Boerse": "Deutsche Börse", "LSE": "London Stock Exchange", "Nasdaq": "Nasdaq"},
    "currency": {"TL": "Turkish lira", "Türk lirası": "Turkish lira", "USD": "United States dollar", "dollar": "dollar", "EUR": "euro", "D-Mark": "Deutsche Mark",
                 "zloty": "złoty", "pound": "pound", "yen": "yen", "Swiss franc": "Swiss franc"},
    "crypto": {"BTC": "Bitcoin", "ether": "Ethereum", "doge": "Dogecoin", "USDT": "Tether", "Solana": "Solana"},
    "supermarket": {"Kaufland": "Kaufland", "Şok": "Şok", "Sok": "Şok", "BİM": "BIM", "Aldi Süd": "Aldi", "ALDI Sued": "Aldi", "Walmart": "Walmart",
                    "Sainsburys": "Sainsbury", "Migros": "Migros", "Rewe": "REWE", "Carrefour": "Carrefour", "Costco": "Costco"},
    "index": {"S&P 500": "S&P 500", "S and P 500": "S&P 500", "SP500": "S&P 500", "Dow Jones": "Dow Jones", "nikkei": "Nikkei", "FTSE 100": "FTSE 100",
              "BIST 100": "BIST 100", "Euro Stoxx 50": "STOXX 50", "DAX": "DAX"},
    "fast-food": {"McDonalds": "McDonald's", "mc donalds": "McDonald's", "Kentucky Fried Chicken": "KFC", "Dominos Pizza": "Domino's", "Wendy's": "Wendy's",
                  "In-N-Out": "In-N-Out", "Burger King": "Burger King"},
    "publisher": {"EA": "Electronic Arts", "Activision Blizzard": "Activision Blizzard", "Take-Two": "Take-Two", "Take Two Interactive": "Take-Two",
                  "SEGA": "Sega", "Bandai Namco": "Bandai Namco", "Nintendo": "Nintendo", "Ubisoft": "Ubisoft"},
    "brewery": {"Efes": "Efes", "Anadolu Efes": "Efes", "Tuborg": "Tuborg", "Hofbräu München": "Hofbräuhaus", "Hofbrau": "Hofbräuhaus", "Becks": "Beck's",
                "Augustiner-Bräu": "Augustiner", "Heineken": "Heineken", "Pilsner Urquell": "Pils", "Guinness": "Guinness"},
    # the categories added on 29 Nov: big names Wikidata files under an industry, and regional ones
    "insurer": {"Allianz": "Allianz", "AXA": "AXA", "Zurich": "Zurich", "Munich Re": "Munich", "Generali": "Generali", "Lloyd's": "Lloyd", "Ergo": "ERGO", "HUK-Coburg": "HUK", "Aviva": "Aviva", "Mapfre": "MAPFRE", "Anadolu Sigorta": "Anadolu"},
    "airport": {"Heathrow": "Heathrow", "JFK": "Kennedy", "Schiphol": "Schiphol", "Frankfurt Airport": "Frankfurt", "Istanbul Airport": "Istanbul", "Changi": "Changi", "CDG": "Charles de Gaulle", "Sabiha Gökçen": "Sabiha", "Munich Airport": "Munich", "LAX": "Los Angeles", "Tegel": "Tegel"},
    "newspaper": {"New York Times": "New York Times", "The Guardian": "Guardian", "Le Monde": "Monde", "FAZ": "Frankfurter Allgemeine", "Hürriyet": "Hürriyet", "El País": "País", "Financial Times": "Financial Times", "Süddeutsche Zeitung": "ddeutsche", "Bild": "Bild", "Handelsblatt": "Handelsblatt", "Corriere della Sera": "Corriere", "Sabah": "Sabah"},
    "telecom": {"Vodafone": "Vodafone", "Deutsche Telekom": "Telekom", "Turkcell": "Turkcell", "Orange": "Orange", "AT&T": "AT&T", "Telefónica": "Telef", "Türk Telekom": "Telekom", "Swisscom": "Swisscom", "O2": "O2", "T-Mobile": "T-Mobile", "KPN": "KPN"},
    "hotel": {"Hilton": "Hilton", "Marriott": "Marriott", "Ibis": "ibis", "Holiday Inn": "Holiday Inn", "Accor": "Accor", "Motel One": "Motel One", "Hyatt": "Hyatt", "Novotel": "Novotel", "Radisson": "Radisson", "NH Hotels": "NH"},
    "railway": {"Deutsche Bahn": "Deutsche Bahn", "DB": "Deutsche Bahn", "SNCF": "chemins de fer", "Amtrak": "Amtrak", "TCDD": "T", "Renfe": "Renfe", "ÖBB": "Austrian", "SBB": "Swiss", "Trenitalia": "Trenitalia", "Eurostar": "Eurostar", "Flixtrain": "Flix"},
    "retailer": {"IKEA": "IKEA", "Walmart": "Walmart", "MediaMarkt": "Media", "Zara": "Zara", "H&M": "H&M", "Decathlon": "Decathlon", "dm": "dm", "Rossmann": "Rossmann", "Saturn": "Saturn", "Galeria Kaufhof": "Kaufhof", "El Corte Inglés": "Corte", "Boots": "Boots"},
    "fashion": {"Gucci": "Gucci", "Chanel": "Chanel", "Prada": "Prada", "Louis Vuitton": "Vuitton", "Hugo Boss": "Boss", "Dior": "Dior", "Armani": "Armani", "Balenciaga": "Balenciaga", "Jil Sander": "Jil Sander", "Escada": "Escada", "Mavi": "Mavi"},
    "pharma": {"Pfizer": "Pfizer", "Bayer": "Bayer", "Novartis": "Novartis", "Roche": "Roche", "Sanofi": "Sanofi", "AstraZeneca": "AstraZeneca", "Boehringer": "Boehringer", "Merck": "Merck", "Novo Nordisk": "Novo", "Stada": "STADA", "Abdi İbrahim": "Abdi"},
    "oil": {"Shell": "Shell", "BP": "BP", "Exxon": "Exxon", "Aramco": "Aramco", "TotalEnergies": "Total", "Chevron": "Chevron", "OMV": "OMV", "Repsol": "Repsol", "Equinor": "Equinor", "Eni": "Eni", "Tüpraş": "pra", "Petrobras": "Petrobras"},
    "shipping": {"Maersk": "Maersk", "MSC": "Mediterranean", "Hapag-Lloyd": "Hapag", "Cunard": "Cunard", "COSCO": "COSCO", "CMA CGM": "CMA", "Hurtigruten": "Hurtigruten", "AIDA": "AIDA", "TUI Cruises": "TUI", "Stena Line": "Stena"},
    "motorcycle": {"Harley-Davidson": "Harley", "Harley": "Harley", "Ducati": "Ducati", "Yamaha": "Yamaha", "KTM": "KTM", "Triumph": "Triumph", "Kawasaki": "Kawasaki", "Aprilia": "Aprilia", "Moto Guzzi": "Guzzi", "Royal Enfield": "Enfield", "Husqvarna": "Husqvarna"},
    "record-label": {"Motown": "Motown", "Sony Music": "Sony", "Universal Music": "Universal", "Def Jam": "Def Jam", "EMI": "EMI", "Sub Pop": "Sub Pop", "Deutsche Grammophon": "Grammophon", "Warner Music": "Warner", "Atlantic": "Atlantic", "Blue Note": "Blue Note", "Ninja Tune": "Ninja"},
    "film-studio": {"Warner Bros": "Warner", "Paramount": "Paramount", "Pixar": "Pixar", "Universal Pictures": "Universal", "MGM": "Metro", "Disney": "Disney", "Studio Ghibli": "Ghibli", "Babelsberg": "Babelsberg", "A24": "A24", "Gaumont": "Gaumont", "Lionsgate": "Lions"},
    "tv-network": {"BBC": "BBC", "HBO": "HBO", "CNN": "CNN", "ZDF": "ZDF", "TRT": "Turkish Radio", "NBC": "NBC", "ARD": "ARD", "RTL": "RTL", "Arte": "Arte", "ProSieben": "ProSieben", "Al Jazeera": "Jazeera", "Sky": "Sky Group"},
    "book-publisher": {"Penguin": "Penguin", "HarperCollins": "HarperCollins", "Suhrkamp": "Suhrkamp", "Gallimard": "Gallimard", "Springer": "Springer", "Oxford University Press": "Oxford", "Rowohlt": "Rowohlt", "Hachette": "Hachette", "Random House": "Random House", "Reclam": "Reclam", "Can Yayınları": "Can"},
    "energy": {"E.ON": "E.ON", "RWE": "RWE", "EDF": "lectricit", "Enel": "Enel", "Iberdrola": "Iberdrola", "Vattenfall": "Vattenfall", "EnBW": "EnBW", "Engie": "Engie", "Ørsted": "rsted", "Uniper": "Uniper", "Fortum": "Fortum"},
    "news-agency": {"Reuters": "Reuters", "AP": "Associated Press", "AFP": "France-Presse", "dpa": "Press", "Anadolu Ajansı": "Anadolu", "Bloomberg": "Bloomberg", "TASS": "TASS", "Xinhua": "Xinhua", "EFE": "EFE", "ANSA": "Stampa", "Kyodo": "Kyodo"},
    "software": {"Microsoft": "Microsoft", "SAP": "SAP", "Oracle": "Oracle", "Adobe": "Adobe", "Atlassian": "Atlassian", "Salesforce": "Salesforce", "TeamViewer": "TeamViewer", "Autodesk": "Autodesk", "JetBrains": "JetBrains", "Spotify": "Spotify", "Logo Yazılım": "Logo"},
}
UNKNOWN = {"bank": ["xyzzy bank", "pizza", "qq"], "carmaker": ["spoon motors"], "airline": ["banana air"], "supermarket": ["banana mart"],
           "currency": ["flurbo"], "brewery": ["zzyzx brewing"], "exchange": ["narnia stock exchange"], "central-bank": ["Bank of Narnia"]}

# A kind of thing is not a name: the industry and product routes bring these in, extras.json "drop" takes them out.
KINDS = {"supermarket": ["supermarket", "hypermarket"], "bank": ["investment bank", "banking services"], "brewery": ["brewery", "brewing", "homebrewing"],
         "carmaker": ["automobile manufacturer", "automotive industry", "kit car"], "publisher": ["video game publisher", "video game developer"],
         "fast-food": ["fast casual restaurant"], "crypto": ["decentralized finance"]}
for _pid, _c in KINDS.items():
    UNKNOWN.setdefault(_pid, []).extend(_c)


# Reported 27 Nov: these one-word guesses were each read as some obscure entry and paid the top tier. A category noun,
# a little word, a legal form or an everyday word names nothing.
FILLER = {"insurer": ["insurance", "insurer", "the"], "fashion": ["fashion"], "hotel": ["bar", "hotel", "hotels"], "airport": ["airport", "international"],
          "newspaper": ["newspaper", "news"], "oil": ["oil", "petroleum", "gas"], "energy": ["energy", "power"], "software": ["software"],
          "telecom": ["telecom", "mobile"], "retailer": ["store", "shop", "retail"], "film-studio": ["studio", "film"], "tv-network": ["television", "tv"],
          "carmaker": ["car", "cars", "motor", "the", "new", "first", "national", "top", "best"], "airline": ["airline", "airlines", "air", "the", "inc", "one", "sky"],
          "publisher": ["new", "banana", "game", "games", "great"], "supermarket": ["group", "market", "store", "food", "the market"],
          "fast-food": ["pizza", "burger", "chicken"], "crypto": ["coin", "token"], "bank": ["bank", "the bank", "first", "city"],
          "brewery": ["beer", "king"], "exchange": ["stock exchange", "exchange", "national"], "currency": ["gold", "top", "coin"]}
# ... and these are names all the same: a well-known entry's whole name, or the best known ones without the category word.
PLAIN_NAMES = {"publisher": {"King": "King"}, "airline": {"United": "United Airlines", "American Airlines": "American Airlines", "Jet Airways": "Jet Airways"},
               "carmaker": {"General Motors": "General Motors"}, "fast-food": {"Burger King": "Burger King", "Max": "Max Hamburgers"},
               "currency": {"dollar": "dollar"},
               "supermarket": {"Lucky Stores": "Lucky Stores", "Grand Union": "Grand Union", "Fresh & Easy": "Fresh & Easy"}, "bank": {"First National Bank": "First National Bank"}}
for _pid, _c in PLAIN_NAMES.items():
    KNOWN.setdefault(_pid, {}).update(_c)


def entries(pid):
    return json.loads((TOP / "assets" / "data" / "lists" / f"{pid}.json").read_text())["entries"]


# Regional chains and brands a player from Turkey, Germany or anywhere else gives first, in the spellings a phone
# keyboard produces: upper case with dotted and dotless i, with and without the accents. Each must be on file.
REGIONAL = {
    "fast-food": ["KÖFTECİ YUSUF", "KÖFTECI YUSUF", "köfteci yusuf", "Kofteci Yusuf", "Simit Sarayı", "SİMİT SARAYI", "simit sarayi", "Tavuk Dünyası",
                  "TAVUK DUNYASI", "Baydöner", "Usta Dönerci", "Komagene", "Oses Çiğköfte", "HD İskender", "HD ISKENDER", "Nordsee", "Kochlöffel",
                  "Kochloeffel", "Hans im Glück", "Peter Pane", "Dean & David", "Backwerk", "Jollibee", "Nando's", "Nandos", "Chick-fil-A", "In-N-Out",
                  "Tim Hortons", "Pollo Campero", "Shake Shack", "Telepizza", "Greggs", "Pret a Manger", "Starbucks", "Costa Coffee", "Hesburger"],
    "supermarket": ["Migros", "BİM", "BIM", "A101", "Şok", "ŞOK", "Sok", "CarrefourSA", "Hakmar", "Onur Market", "Mopaş", "Rewe", "Edeka", "Netto", "Penny",
                    "Aldi Süd", "Aldi Sued", "Lidl", "Kaufland", "tegut", "Alnatura", "Denn's", "Spar", "Billa", "Mercadona", "Monoprix", "Albert Heijn",
                    "Tesco", "Sainsbury's", "Kroger", "Trader Joe's", "Biedronka", "Żabka", "Zabka", "Pyaterochka", "Coles", "Pick n Pay"],
    "brewery": ["Efes", "Tuborg", "Bomonti", "Gara Guzu", "Paulaner", "Augustiner", "Hofbräu", "Hofbraeu", "Löwenbräu", "Lowenbrau", "Krombacher",
                "Bitburger", "Beck's", "Becks", "Astra", "Störtebeker", "Corona", "Stella Artois", "Leffe", "Estrella Damm", "Mahou", "Singha", "Chang",
                "Tyskie", "Żywiec", "Zywiec", "Gaffel", "Andechs", "Guinness", "Heineken", "Asahi", "Tsingtao", "BrewDog", "Sierra Nevada"],
    "crypto": ["Bitcoin", "BTC", "Ethereum", "ETH", "XRP", "Ripple", "Solana", "SOL", "Dogecoin", "DOGE", "Cardano", "Polkadot", "Avalanche", "AVAX",
               "Chainlink", "Stellar", "Tether", "USDT", "USDC", "Toncoin", "Shiba Inu", "Arbitrum", "Aptos", "Sui", "Hedera", "Chiliz", "Pepe"],
    "index": ["BIST 100", "XU100", "BIST 30", "DAX", "MDAX", "S&P 500", "SP500", "Dow Jones", "Nasdaq 100", "FTSE 100", "CAC 40", "Euro Stoxx 50",
              "Nikkei 225", "Hang Seng", "Sensex", "Nifty 50", "IBEX 35", "SMI", "ATX", "Kospi", "VIX", "MOEX", "TSX"],
    "publisher": ["EA", "Electronic Arts", "Ubisoft", "Take-Two", "Rockstar", "Nintendo", "Sega", "Capcom", "Square Enix", "Bandai Namco", "THQ Nordic",
                  "Paradox", "Devolver Digital", "Peak Games", "Dream Games", "TaleWorlds", "Crytek", "Good Job Games", "Spyke", "Supercell", "CD Projekt"],
    "bank": ["Ziraat Bankası", "ZİRAAT BANKASI", "ZIRAAT BANKASI", "İş Bankası", "IS BANKASI", "Garanti BBVA", "Akbank", "Yapı Kredi", "YAPI KREDİ",
             "Halkbank", "Vakıfbank", "VAKIFBANK", "Denizbank", "Kuveyt Türk", "Ziraat Katılım", "Sparkasse", "Commerzbank", "DKB", "N26", "Sparda-Bank",
             "Volksbank", "Raiffeisen", "Wise", "Revolut", "Monzo", "Nubank", "Santander", "UBS", "BNP Paribas"],
    "carmaker": ["Togg", "TOGG", "Tofaş", "TOFAŞ", "Tofas", "Otokar", "Karsan", "Temsa", "Anadol", "Devrim", "Trabant", "Opel", "Porsche", "Škoda", "Skoda",
                 "Citroën", "Citroen", "BYD", "Dacia", "Cupra", "Koenigsegg", "Rimac", "Borgward", "Wiesmann", "Mahindra", "Rolls Royce"],
    "airline": ["THY", "Türk Hava Yolları", "TÜRK HAVA YOLLARI", "Turk Hava Yollari", "Pegasus", "SunExpress", "AJet", "Corendon", "Eurowings", "Condor",
                "Ryanair", "easyJet", "Wizz Air", "Aegean", "flydubai", "IndiGo", "LATAM", "airBaltic", "AZAL"],
    "currency": ["TL", "Türk lirası", "TÜRK LİRASI", "Turk lirasi", "lira", "euro", "dolar", "dollar", "sterlin", "yen", "zloty", "forint", "hryvnia",
                 "Deutsche Mark", "D-Mark", "guilder", "kuruş", "rupee", "won", "manat"],
    "central-bank": ["TCMB", "Merkez Bankası", "MERKEZ BANKASI", "ECB", "EZB", "Fed", "Bundesbank", "BoE", "BoJ", "SNB", "PBoC", "Riksbank", "BIS"],
    "exchange": ["BIST", "Borsa İstanbul", "BORSA İSTANBUL", "Borsa Istanbul", "NYSE", "Nasdaq", "LSE", "Deutsche Börse", "Deutsche Boerse", "Xetra",
                 "Euronext", "HKEX", "Cboe", "ICE", "Wiener Börse", "Börse Stuttgart", "Tadawul"],
}


class TopfloorAnswers(unittest.TestCase):
    def test_regional_chains_and_turkish_keyboard_spellings_are_on_file(self):
        missing = [f"{pid}: {g}" for pid, cases in REGIONAL.items() for g in cases if names.find(entries(pid), pid, g) is None]
        self.assertEqual(missing, [], "real answers that were not recognised")

    def test_turkish_letters_fold_the_same_whatever_the_case(self):
        for a, b in [("KÖFTECİ YUSUF", "kofteci yusuf"), ("KÖFTECI YUSUF", "köfteci yusuf"), ("IŞIK", "ışık"), ("İŞ BANKASI", "is bankasi"), ("ÇAĞDAŞ", "cagdas"), ("ŞOK", "sok"), ("ÜLKER", "ulker")]:
            self.assertEqual(names.norm(a), names.norm(b), (a, b))

    def test_a_firm_with_two_countries_belongs_to_the_one_its_head_office_is_in(self):
        """Cold play, 1 Dec 2026: Johnson & Johnson was refused as a pharmaceutical company from the United States
        (Wikidata gives it the US and the UK, and the smaller id won); Macmillan was no book publisher at all."""
        from build_lists import one_country
        self.assertEqual(one_country({0: {"Q30", "Q145"}, 2: {"Q30"}}), "Q30")
        self.assertEqual(one_country({0: {"Q145"}, 2: {"Q30"}}), "Q145", "its own country comes before its head office's")
        self.assertEqual(one_country({1: {"Q183"}, 2: {"Q30"}}), "Q183")
        self.assertEqual(one_country({0: {"Q30", "Q145"}}), "Q145", "nothing to choose by: the same one every build")
        import build_data
        pharma = build_data.load_list("pharma")
        self.assertIsNotNone(names.find(build_data.cut(pharma, "US"), "pharma", "Johnson & Johnson"))
        self.assertIsNotNone(names.find(entries("book-publisher"), "book-publisher", "Macmillan"))

    def test_every_prompt_has_a_list_and_it_is_not_thin(self):
        from build_lists import POOL
        for pid, _, _ in POOL:
            self.assertGreaterEqual(len(entries(pid)), 150, pid)
            self.assertIn(pid, KNOWN, f"{pid} has no tricky names in this test")

    def test_awkward_spellings_of_real_answers_are_recognised(self):
        for pid, cases in KNOWN.items():
            e = entries(pid)
            for guess, want in cases.items():
                i = names.find(e, pid, guess)
                self.assertIsNotNone(i, f"{pid}: {guess!r} is a real answer and was not recognised")
                self.assertIn(want.lower(), e[i][0].lower(), f"{pid}: {guess!r} was read as {e[i][0]!r}")

    def test_made_up_answers_stay_unknown(self):
        for pid, cases in UNKNOWN.items():
            e = entries(pid)
            for guess in cases:
                self.assertIsNone(names.find(e, pid, guess), f"{pid}: {guess!r}")

    def test_category_words_little_words_and_fragments_name_nothing(self):
        for pid, cases in FILLER.items():
            e = entries(pid)
            for guess in cases:
                i = names.find(e, pid, guess)
                self.assertIsNone(i, f"{pid}: {guess!r} was read as {e[i][0] if i is not None else None!r}")

    def test_a_little_known_entry_has_no_dictionary_word_that_is_not_in_its_name(self):
        words = {"banana", "ten", "ass", "hat", "team", "paper", "portal", "orbit", "plan", "cook", "flag", "food", "use", "pea"}
        for pid in FILLER:
            for e in entries(pid):
                self.assertEqual(names.stray(e, pid, words), [], f"{pid}: {e[0]!r}")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_both_sides_hold_the_same_word_lists(self):
        js = "import { KIND, COMMON } from '%s/js/match.js'; console.log(JSON.stringify([[...KIND].sort(), [...COMMON].sort()]));" % TOP
        r = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual(json.loads(r.stdout), [sorted(names.KIND), sorted(names.COMMON)])

    def test_folding(self):
        self.assertEqual(names.variants("Müller & Söhne GmbH"), ["mullersohnegmbh", "mullersohne", "muellersoehnegmbh", "muellersoehne"])
        self.assertEqual(names.variants("Bayern LB"), names.variants("BayernLB"))
        self.assertEqual(names.variants("McDonald’s"), names.variants("mcdonalds"))
        self.assertEqual(names.core("bayerische landesbank", "bank"), names.core("bayerische bank", "bank"))
        self.assertTrue(names.dl1("lufthansa", "luftansa") and names.dl1("deutsche", "deutshce") and not names.dl1("abcd", "abxy"))

    def test_a_typo_is_forgiven_only_on_a_long_name(self):
        e = entries("crypto")
        self.assertIsNotNone(names.find(e, "crypto", "Etherium"))
        self.assertIsNone(names.find(e, "crypto", "xtc"))          # three letters: one letter off BTC is another word

    def test_todays_puzzle_points_at_lists_that_exist(self):
        d = json.loads((TOP / "assets" / "data" / "today.json").read_text())
        self.assertEqual(len(d["prompts"]), 7)
        self.assertEqual(sorted(d["match"]["legal"]), sorted(names.LEGAL))
        for p in d["prompts"]:
            self.assertTrue("entries" in p or (TOP / p["list"]).exists(), p["id"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_players_device_agrees(self):
        cases = [[pid, g] for pid, c in KNOWN.items() for g in c] + [[pid, g] for pid, c in UNKNOWN.items() for g in c] + [[pid, g] for pid, c in REGIONAL.items() for g in c] + [[pid, g] for pid, c in FILLER.items() for g in c]
        js = """
import { readFileSync } from 'node:fs';
import { matcher } from '%s/js/match.js';
const rules = JSON.parse(readFileSync('%s/assets/data/today.json')).match, gen = %s, out = [], ms = {};
for (const [pid, g] of %s) {
  const e = JSON.parse(readFileSync(`%s/assets/data/lists/${pid}.json`)).entries;
  ms[pid] ??= matcher(e, gen[pid].split(' ').filter(Boolean), rules);
  const i = ms[pid](g); out.push(i === null ? null : e[i][0]);
}
console.log(JSON.stringify(out));""" % (TOP, TOP, json.dumps(names.GENERIC), json.dumps(cases), TOP)
        r = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        got = json.loads(r.stdout)
        for (pid, g), label in zip(cases, got):
            i = names.find(entries(pid), pid, g)
            self.assertEqual(label, None if i is None else entries(pid)[i][0], f"{pid}: {g!r} differs between names.py and match.js")


class TickerflipWords(unittest.TestCase):
    def test_a_ticker_in_either_shape_does_not_stop_the_build(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("tk_build", ROOT / "games" / "tickerflip" / "build_data.py")
        tk = importlib.util.module_from_spec(spec); spec.loader.exec_module(tk)
        self.assertEqual(tk.ticker_of({"exchange": "NYSE", "symbol": " TGT "}), "TGT")
        self.assertEqual(tk.ticker_of("NVDA"), "NVDA")
        for odd in (None, {}, {"exchange": "NYSE"}, 7, ["TGT"]):
            self.assertEqual(tk.ticker_of(odd), "")

    def test_plain_business_words_and_company_names_are_valid_guesses(self):
        d = ROOT / "games" / "tickerflip" / "assets" / "data"
        words = set((d / "words.txt").read_text().split()) | set((d / "words-more.txt").read_text().split())
        for w in "revenue shares stocks tariff merger equity fintech crypto nvidia tesla openai iphone layoffs buyback startup profit yields bonds google amazon toyota boeing airbus".split():
            self.assertIn(w, words, w)
        self.assertNotIn("zzzzz", words)


if __name__ == "__main__":
    unittest.main()


class TickerflipKeyboard(unittest.TestCase):
    """Kerem, 27 Nov: Enter is not to sit at the bottom left. It is the rightmost key of the bottom row."""
    def test_enter_is_the_last_key_of_the_bottom_row(self):
        src = (ROOT / "games" / "tickerflip" / "js" / "tickerflip.js").read_text()
        start = src.index("function buildKeyboard()")
        body = src[start:src.index("\nfunction ", start + 10)]
        back, letters, enter = body.index('mkKey("Backspace"'), body.index("for (const ch of letters)"), body.index('mkKey("Enter"')
        self.assertLess(back, letters)
        self.assertLess(letters, enter)
