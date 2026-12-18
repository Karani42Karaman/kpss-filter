from io import BytesIO
import os
import re
import sqlite3
import unicodedata
from urllib.error import URLError
from urllib.request import urlopen
import pandas as pd
import pdfplumber
import streamlit as st

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "kpss.db")
OFFICIAL_2026_1_BASE = "https://dokuman.osym.gov.tr/pdfdokuman/2026/KPSS/TERCIH1/"
OFFICIAL_2026_2_DOCUMENTS = {
    "ortaogretim": {
        "table": "https://dokuman.osym.gov.tr/web/2026/12/tablo-1ortaogretim-mezunlarinin-tercihleri-arasinda-gosterebilecegi-kadro-ve-pozisyonlar-wc0ydr-16151005.pdf",
        "qualification": "https://dokuman.osym.gov.tr/web/2026/12/ortaogretim-mezunlari-cin-nitelik-kodlari-0a88qq-16151653.pdf",
    },
    "onlisans": {
        "table": "https://dokuman.osym.gov.tr/web/2026/12/tablo-2on-lisans-mezunlarinin-tercihleri-arasinda-gosterebilecegi-kadro-ve-pozisyonlar-mbv6da-16151005.pdf",
        "qualification": "https://dokuman.osym.gov.tr/web/2026/12/on-lisans-mezunlari-cin-nitelik-kodlari-18mp6i-16152004.pdf",
    },
    "lisans": {
        "table": "https://dokuman.osym.gov.tr/web/2026/12/tablo-3-lisans-mezunlarinin-tercihleri-arasinda-gosterebilecegi-kadro-ve-pozisyonlar-9h81io-16151244.pdf",
        "qualification": "https://dokuman.osym.gov.tr/web/2026/12/lisans-mezunlari-cin-nitelik-kodlari-yas7q7-16152004.pdf",
    },
    "special_conditions": "https://dokuman.osym.gov.tr/web/2026/12/ozel-kosullar-5mwc6p-16151653.pdf",
}

st.set_page_config(page_title="KPSS Tercih Kılavuzu Filtreleme", layout="wide")


def get_conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    return sqlite3.connect(DB_PATH, check_same_thread=False)


def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS kadrolar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kaynak_dosya TEXT,
            egitim_duzeyi TEXT,
            kadro_kodu TEXT UNIQUE,
            sbb_no TEXT,
            kurum_adi TEXT,
            istihdam TEXT,
            unvan TEXT,
            il TEXT,
            ilce TEXT,
            teskilat TEXT,
            hizmet_sinifi TEXT,
            derece TEXT,
            adet INTEGER,
            nitelik_kodlari TEXT,
            ham_satir TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS nitelik_aciklamalari (
            kod TEXT PRIMARY KEY,
            aciklama TEXT NOT NULL,
            kaynak_dosya TEXT
        )
    """)
    cur.execute("PRAGMA table_info(kadrolar)")
    existing_cols = {row[1] for row in cur.fetchall()}
    if "sbb_no" not in existing_cols:
        cur.execute("ALTER TABLE kadrolar ADD COLUMN sbb_no TEXT")
    if "egitim_duzeyi" not in existing_cols:
        cur.execute("ALTER TABLE kadrolar ADD COLUMN egitim_duzeyi TEXT")

    legacy_rows = cur.execute(
        """
        SELECT id, kaynak_dosya, nitelik_kodlari
        FROM kadrolar
        WHERE egitim_duzeyi IS NULL OR TRIM(egitim_duzeyi) = ''
        """
    ).fetchall()
    for row_id, source_name, qualification_codes in legacy_rows:
        normalized_source = normalize_header(source_name or "")
        if "ORTAOGRETIM" in normalized_source:
            level = "ortaogretim"
        elif "ONLISANS" in normalized_source:
            level = "onlisans"
        elif "LISANS" in normalized_source:
            level = "lisans"
        else:
            prefixes = {
                code[:4]
                for code in re.findall(r"\b\d{4}\b", qualification_codes or "")
                if code.startswith(("1", "2", "3", "4"))
            }
            level = {
                "1020": "ortaogretim",
                "2020": "onlisans",
                "3020": "lisans",
                "4": "lisans",
            }.get(next(iter(prefixes))) if len(prefixes) == 1 else None
        if level:
            cur.execute(
                "UPDATE kadrolar SET egitim_duzeyi = ? WHERE id = ?",
                (level, row_id),
            )
    conn.commit()
    conn.close()


def clean_cell(val):
    if not val:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def normalize_header(val):
    normalized = unicodedata.normalize("NFKD", clean_cell(val).upper())
    return "".join(char for char in normalized if not unicodedata.combining(char))


def extract_nit_codes(nit_cells, kadro_kodu="", sbb_no=""):
    joined = " ".join([clean_cell(c) for c in nit_cells if c])
    codes = re.findall(r"\b\d{4}\b", joined)
    seen = set()
    result = []
    for c in codes:
        if c not in seen and c != kadro_kodu[:4] and c != sbb_no:
            seen.add(c)
            result.append(c)
    return result


def parse_and_save_code_descriptions(pdf_sources):
    descriptions = {}
    for source_name, pdf_file in pdf_sources:
        pdf_file.seek(0)
        with pdfplumber.open(pdf_file) as pdf:
            for page in pdf.pages:
                for table in page.extract_tables() or []:
                    for row in table:
                        if len(row) < 2:
                            continue
                        code = clean_cell(row[0])
                        description = clean_cell(row[1])
                        if re.fullmatch(r"\d{4}", code) and description:
                            descriptions[code] = (description, source_name)

    if not descriptions:
        raise ValueError(
            "PDF'lerde kod ve açıklama içeren tablo bulunamadı. "
            "ÖSYM'nin metin içeren nitelik kodu veya özel koşul PDF'lerini seç."
        )

    conn = get_conn()
    try:
        conn.executemany(
            """
            INSERT OR REPLACE INTO nitelik_aciklamalari (kod, aciklama, kaynak_dosya)
            VALUES (?, ?, ?)
            """,
            [
                (code, description, source)
                for code, (description, source) in descriptions.items()
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return len(descriptions)


def fetch_official_2026_1(education_level):
    source_files = {
        "ortaogretim": (
            "tablo1_t1d03072026.pdf",
            "ortaogretim-nitelik_t1d03072026.pdf",
        ),
        "lisans": (
            "tablo3_t1d03072026.pdf",
            "lisans-nitelik_t1d03072026.pdf",
        ),
    }
    table_pdf, qualification_pdf = source_files[education_level]
    filenames = [
        table_pdf,
        qualification_pdf,
        "ozelkosullar_t1d03072026.pdf",
    ]
    pdf_sources = []
    for filename in filenames:
        with urlopen(OFFICIAL_2026_1_BASE + filename, timeout=30) as response:
            pdf_sources.append((filename, BytesIO(response.read())))
    positions = parse_and_save_pdf(
        pdf_sources[0][1],
        education_level,
        source_name=f"ÖSYM KPSS 2026/1 {table_pdf}",
    )
    descriptions = parse_and_save_code_descriptions(pdf_sources[1:])
    return positions, descriptions


def fetch_official_2026_2(education_level):
    documents = OFFICIAL_2026_2_DOCUMENTS
    pdf_urls = [
        (f"KPSS 2026/2 {documents[education_level]['table'].rsplit('/', 1)[-1]}",
         documents[education_level]["table"]),
        (f"KPSS 2026/2 {documents[education_level]['qualification'].rsplit('/', 1)[-1]}",
         documents[education_level]["qualification"]),
        ("KPSS 2026/2 ozel-kosullar.pdf", documents["special_conditions"]),
    ]
    pdf_sources = []
    for source_name, url in pdf_urls:
        with urlopen(url, timeout=30) as response:
            pdf_sources.append((source_name, BytesIO(response.read())))

    positions = parse_and_save_pdf(
        pdf_sources[0][1],
        education_level,
        source_name=f"ÖSYM KPSS 2026/2 TABLO-{education_level}",
    )
    descriptions = parse_and_save_code_descriptions(pdf_sources[1:])
    return positions, descriptions


def parse_and_save_pdf(uploaded_file, education_level, source_name=None):
    conn = get_conn()
    cur = conn.cursor()
    inserted_count = 0

    uploaded_file.seek(0)
    with pdfplumber.open(uploaded_file) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables() or []
            for table in tables:
                header_map = {}
                nit_start_idx = None

                for row in table:
                    if not row:
                        continue
                    cells = [clean_cell(c) for c in row]
                    if not any(cells):
                        continue

                    normalized_cells = [normalize_header(cell) for cell in cells]
                    joined_upper = " ".join(normalized_cells)
                    if "OSYM KODU" in joined_upper or "KADRO-UNVANI" in joined_upper:
                        header_map = {}
                        nit_start_idx = None
                        for idx, cu in enumerate(normalized_cells):
                            if "OSYM" in cu:
                                header_map["kadro_kodu"] = idx
                            elif "SBB" in cu:
                                header_map["sbb_no"] = idx
                            elif "KURUM" in cu:
                                header_map["kurum_adi"] = idx
                            elif "ISTIHDAM" in cu:
                                header_map["istihdam"] = idx
                            elif "UNVAN" in cu:
                                header_map["unvan"] = idx
                            elif cu == "IL":
                                header_map["il"] = idx
                            elif "ILCE" in cu:
                                header_map["ilce"] = idx
                            elif "TESKILAT" in cu:
                                header_map["teskilat"] = idx
                            elif "HIZMET" in cu:
                                header_map["hizmet_sinifi"] = idx
                            elif "DERECE" in cu:
                                header_map["derece"] = idx
                            elif "ADET" in cu:
                                header_map["adet"] = idx
                            elif cu.startswith("NIT") or "NITELIK" in cu:
                                if nit_start_idx is None:
                                    nit_start_idx = idx
                        continue

                    kadro_idx = header_map.get("kadro_kodu", 0)
                    kadro_kodu = ""
                    if kadro_idx < len(cells):
                        m = re.search(r"\b(\d{9})\b", cells[kadro_idx])
                        if m:
                            kadro_kodu = m.group(1)
                    if not kadro_kodu:
                        for c in cells:
                            m = re.search(r"\b(\d{9})\b", c)
                            if m:
                                kadro_kodu = m.group(1)
                                break
                    if not kadro_kodu:
                        continue

                    def get_col(key, fallback_idx=None):
                        if key in header_map and header_map[key] < len(cells):
                            return cells[header_map[key]]
                        if fallback_idx is not None and fallback_idx < len(cells):
                            return cells[fallback_idx]
                        return ""

                    sbb_no = get_col("sbb_no", 1)
                    kurum_adi = get_col("kurum_adi", 2)
                    istihdam = get_col("istihdam", 3)
                    unvan = get_col("unvan", 4)
                    il = get_col("il", 5)
                    ilce = get_col("ilce", 6)
                    teskilat = get_col("teskilat", 7)
                    hizmet_sinifi = get_col("hizmet_sinifi", 8)
                    derece = get_col("derece", 9)
                    adet_raw = get_col("adet", 10)

                    adet_match = re.search(r"\b(\d+)\b", adet_raw)
                    adet = int(adet_match.group(1)) if adet_match else 1

                    if nit_start_idx is not None and nit_start_idx < len(cells):
                        nit_cells = cells[nit_start_idx:]
                    else:
                        nit_cells = cells[11:]

                    nit_codes = extract_nit_codes(nit_cells, kadro_kodu=kadro_kodu, sbb_no=sbb_no)
                    nit_str = ", ".join(nit_codes)
                    ham_satir = " | ".join([c for c in cells if c])

                    cur.execute(
                        """
                        INSERT OR REPLACE INTO kadrolar
                        (kaynak_dosya, egitim_duzeyi, kadro_kodu, sbb_no, kurum_adi, istihdam, unvan,
                         il, ilce, teskilat, hizmet_sinifi, derece, adet, nitelik_kodlari, ham_satir)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            source_name or uploaded_file.name,
                            education_level,
                            kadro_kodu,
                            sbb_no,
                            kurum_adi,
                            istihdam,
                            unvan,
                            il,
                            ilce,
                            teskilat,
                            hizmet_sinifi,
                            derece,
                            adet,
                            nit_str,
                            ham_satir,
                        ),
                    )
                    inserted_count += 1

    conn.commit()
    conn.close()
    return inserted_count


def load_data(education_level):
    conn = get_conn()
    df = pd.read_sql_query(
        "SELECT * FROM kadrolar WHERE egitim_duzeyi = ? ORDER BY kadro_kodu ASC",
        conn,
        params=(education_level,),
    )
    conn.close()
    return df


def load_code_descriptions():
    conn = get_conn()
    descriptions = pd.read_sql_query(
        "SELECT kod, aciklama FROM nitelik_aciklamalari", conn
    )
    conn.close()
    return dict(zip(descriptions["kod"], descriptions["aciklama"]))


def get_filter_options(series):
    return sorted({value.strip() for value in series.dropna().astype(str) if value.strip()})


def get_category_stats(data, column, limit=10):
    stats = data[[column, "kadro_kodu", "adet"]].copy()
    stats[column] = stats[column].fillna("").astype(str).str.strip()
    stats["adet"] = pd.to_numeric(stats["adet"], errors="coerce").fillna(0)
    stats = stats[stats[column] != ""]
    return (
        stats.groupby(column, as_index=False)
        .agg(kadro_sayisi=("kadro_kodu", "nunique"), kontenjan=("adet", "sum"))
        .sort_values(["kontenjan", "kadro_sayisi"], ascending=False)
        .head(limit)
    )


def get_qualification_stats(data, limit=15):
    stats = data[["kadro_kodu", "adet", "nitelik_kodlari"]].copy()
    stats["adet"] = pd.to_numeric(stats["adet"], errors="coerce").fillna(0)
    stats["nitelik_kodu"] = stats["nitelik_kodlari"].fillna("").astype(str).str.split(",")
    stats = stats.explode("nitelik_kodu")
    stats["nitelik_kodu"] = stats["nitelik_kodu"].astype(str).str.strip()
    stats = stats[stats["nitelik_kodu"] != ""]
    return (
        stats.groupby("nitelik_kodu", as_index=False)
        .agg(kadro_sayisi=("kadro_kodu", "nunique"), kontenjan=("adet", "sum"))
        .sort_values(["kontenjan", "kadro_sayisi"], ascending=False)
        .head(limit)
    )


def clear_db(education_level):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM kadrolar WHERE egitim_duzeyi = ?", (education_level,))
    conn.commit()
    conn.close()


init_db()
st.title("KPSS Tercih Kılavuzu Filtreleme")
education_choice = st.selectbox(
    "Hangi eğitim düzeyi için tercih arıyorsun?",
    ["Seçim yapın", "Ortaöğretim", "Ön Lisans", "Lisans"],
)
if education_choice == "Seçim yapın":
    st.info("Devam etmek için bir eğitim düzeyi seç.")
    st.stop()

education_levels = {
    "Ortaöğretim": "ortaogretim",
    "Ön Lisans": "onlisans",
    "Lisans": "lisans",
}
education_level = education_levels[education_choice]

with st.sidebar:
    period_choice = st.radio(
        "Tercih dönemi",
        ["KPSS 2026/2", "KPSS 2026/1"],
        help="2026/2 için resmî bugün yayımlanan ön lisans tablosu da desteklenir.",
    )
    st.header(f"{education_choice} tercihleri")
    if st.button(
        f"{education_choice} verilerini ÖSYM'den getir",
        type="primary",
        use_container_width=True,
    ):
        try:
            with st.spinner("ÖSYM tablosu ve kod açıklamaları indiriliyor..."):
                if period_choice == "KPSS 2026/2":
                    imported_positions, imported_codes = fetch_official_2026_2(
                        education_level
                    )
                else:
                    if education_level == "onlisans":
                        raise ValueError(
                            "KPSS 2026/1 otomatik kaynağı yalnızca Ortaöğretim ve Lisans tablosunu destekler."
                        )
                    imported_positions, imported_codes = fetch_official_2026_1(
                        education_level
                    )
        except (URLError, TimeoutError, ValueError) as exc:
            st.error(f"ÖSYM verileri alınamadı: {exc}")
        else:
            st.success(
                f"{imported_positions} kadro ve {imported_codes} kod açıklaması yüklendi."
            )

    st.divider()
    with st.expander("PDF'leri elle yükle (isteğe bağlı)"):
        uploaded_pdfs = st.file_uploader(
            "Kadro tablosu PDF'lerini seç",
            type=["pdf"],
            accept_multiple_files=True,
            key=f"positions_{education_level}",
        )
        if st.button("Seçilen PDF'leri aktar", key=f"import_positions_{education_level}"):
            if uploaded_pdfs:
                total = sum(
                    parse_and_save_pdf(pdf_file, education_level)
                    for pdf_file in uploaded_pdfs
                )
                st.success(f"{total} kadro kaydı aktarıldı.")
            else:
                st.warning("Önce kadro tablosu PDF'si seç.")

        code_definition_pdfs = st.file_uploader(
            "Nitelik kodu ve özel koşul PDF'lerini seç",
            type=["pdf"],
            accept_multiple_files=True,
            key=f"code_definitions_{education_level}",
        )
        if st.button("Kod açıklamalarını aktar", key=f"import_codes_{education_level}"):
            if code_definition_pdfs:
                try:
                    imported_codes = parse_and_save_code_descriptions(
                        [(pdf_file.name, pdf_file) for pdf_file in code_definition_pdfs]
                    )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.success(f"{imported_codes} kod açıklaması aktarıldı.")
            else:
                st.warning("Önce kod açıklama PDF'lerini seç.")

    show_raw = st.checkbox("Ham satır (`ham_satir`) sütununu göster", value=False)
    if st.button(
        f"{education_choice} kayıtlarını temizle",
        use_container_width=True,
    ):
        clear_db(education_level)
        st.warning(f"{education_choice} kayıtları temizlendi.")
        st.rerun()

df = load_data(education_level)
code_descriptions = load_code_descriptions()

if df.empty:
    st.info(
        f"{education_choice} kayıtları henüz yok. Sol menüden "
        f"'{education_choice} verilerini ÖSYM'den getir' düğmesine bas."
    )
    st.stop()

all_codes = sorted(
    {
        code.strip()
        for row in df["nitelik_kodlari"].dropna()
        for code in row.split(",")
        if code.strip()
    }
)
unmapped_codes = sorted(set(all_codes) - set(code_descriptions))
if unmapped_codes:
    st.info(
        f"{len(unmapped_codes)} kodun açıklaması henüz yüklenmedi. "
        f"Sol menüden '{education_choice} verilerini ÖSYM'den getir' düğmesine bas."
    )
qualification_stats = get_qualification_stats(df, limit=len(all_codes))
qualification_counts = qualification_stats.set_index("nitelik_kodu").to_dict("index")


def format_code_option(code):
    counts = qualification_counts.get(code, {})
    description = code_descriptions.get(code, "Açıklama yüklenmedi")
    if len(description) > 90:
        description = f"{description[:87]}..."
    return (
        f"{code} — {description} "
        f"({counts.get('kadro_sayisi', 0)} kadro)"
    )

st.subheader("2. Çoklu Nitelik & Detay Filtreleme")

c1, c2, c3 = st.columns([2, 1, 2])
with c1:
    selected_codes = st.multiselect(
        "Nitelik Kodları (Çoklu Seçim)",
        options=all_codes,
        default=[c for c in ["4531", "4001"] if c in all_codes],
        format_func=format_code_option,
    )
with c2:
    match_mode = st.radio(
        "Seçilen kodlar",
        ["VEYA (Herhangi biri)", "VE (Hepsi birden)"],
        help="VEYA: kadro seçtiğin kodlardan en az birini ister. VE: seçtiğin kodların tamamı gerekir.",
    )
with c3:
    excluded_codes = st.multiselect(
        "Hariç Tutulacak Nitelik Kodları",
        options=all_codes,
        format_func=format_code_option,
    )

c4, c5, c6, c7, c8 = st.columns(5)
with c4:
    kurum_q = st.text_input("Kurum Ara", placeholder="TCDD, DHMİ...")
with c5:
    il_q = st.text_input("İl Ara", placeholder="Ankara, Konya...")
with c6:
    ilce_q = st.text_input("İlçe Ara", placeholder="Merkez, Kadıköy...")
with c7:
    unvan_q = st.text_input("Unvan / Kadro Kodu", placeholder="Mühendis, 30101...")
with c8:
    free_q = st.text_input("Serbest Arama", placeholder="7257, sözleşmeli...")

with st.expander("Ek filtreler", expanded=False):
    filter_columns = st.columns(4)
    with filter_columns[0]:
        selected_istihdam = st.multiselect(
            "İstihdam şekli", get_filter_options(df["istihdam"])
        )
    with filter_columns[1]:
        selected_teskilat = st.multiselect(
            "Teşkilat", get_filter_options(df["teskilat"])
        )
    with filter_columns[2]:
        selected_hizmet = st.multiselect(
            "Hizmet sınıfı", get_filter_options(df["hizmet_sinifi"])
        )
    with filter_columns[3]:
        selected_derece = st.multiselect(
            "Derece", get_filter_options(df["derece"])
        )
    max_quota = max(0, int(pd.to_numeric(df["adet"], errors="coerce").fillna(0).max()))
    minimum_quota = st.number_input(
        "En az kontenjan",
        min_value=0,
        max_value=max_quota,
        value=0,
        help="0 seçiliyse kontenjan alt sınırı uygulanmaz.",
    )

filtered_df = df.copy()

if selected_codes:
    def has_selected(s):
        row_set = {x.strip() for x in str(s).split(",") if x.strip()}
        if match_mode.startswith("VEYA"):
            return bool(row_set.intersection(selected_codes))
        return set(selected_codes).issubset(row_set)

    filtered_df = filtered_df[filtered_df["nitelik_kodlari"].apply(has_selected)]

if excluded_codes:
    def has_no_excluded(s):
        row_set = {x.strip() for x in str(s).split(",") if x.strip()}
        return not bool(row_set.intersection(excluded_codes))

    filtered_df = filtered_df[filtered_df["nitelik_kodlari"].apply(has_no_excluded)]

if kurum_q:
    filtered_df = filtered_df[
        filtered_df["kurum_adi"].str.contains(kurum_q, case=False, na=False, regex=False)
    ]
if il_q:
    filtered_df = filtered_df[
        filtered_df["il"].str.contains(il_q, case=False, na=False, regex=False)
    ]
if ilce_q:
    filtered_df = filtered_df[
        filtered_df["ilce"].str.contains(ilce_q, case=False, na=False, regex=False)
    ]
if unvan_q:
    filtered_df = filtered_df[
        filtered_df["unvan"].str.contains(unvan_q, case=False, na=False, regex=False)
        | filtered_df["kadro_kodu"].str.contains(unvan_q, case=False, na=False, regex=False)
    ]
if free_q:
    filtered_df = filtered_df[
        filtered_df["ham_satir"].str.contains(free_q, case=False, na=False, regex=False)
    ]

if selected_istihdam:
    filtered_df = filtered_df[filtered_df["istihdam"].isin(selected_istihdam)]
if selected_teskilat:
    filtered_df = filtered_df[filtered_df["teskilat"].isin(selected_teskilat)]
if selected_hizmet:
    filtered_df = filtered_df[filtered_df["hizmet_sinifi"].isin(selected_hizmet)]
if selected_derece:
    filtered_df = filtered_df[filtered_df["derece"].isin(selected_derece)]
filtered_df = filtered_df[
    pd.to_numeric(filtered_df["adet"], errors="coerce").fillna(0) >= minimum_quota
]

sort_choice = st.selectbox(
    "Sonuçları sırala",
    ["Kontenjanı yüksek olanlar", "İl (A-Z)", "Kurum (A-Z)", "Kadro kodu"],
)
sort_columns = {
    "Kontenjanı yüksek olanlar": ("adet", False),
    "İl (A-Z)": ("il", True),
    "Kurum (A-Z)": ("kurum_adi", True),
    "Kadro kodu": ("kadro_kodu", True),
}
sort_column, sort_ascending = sort_columns[sort_choice]
filtered_df = filtered_df.sort_values(sort_column, ascending=sort_ascending)

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("DB'deki Toplam Satır", len(df))
m2.metric("Filtrelenen Satır", len(filtered_df))
m3.metric("Filtrelenen Kontenjan", int(filtered_df["adet"].sum()))
m4.metric("Farklı İl", len(get_filter_options(filtered_df["il"])))
m5.metric("Farklı Kurum", len(get_filter_options(filtered_df["kurum_adi"])))

with st.expander("Filtre sonuçlarının özeti", expanded=False):
    st.caption(
        "Dağılımlar seçili filtrelere göre hesaplanır. Kod açıklamaları, yüklediğin "
        "ÖSYM nitelik/özel koşul PDF'lerinden alınır."
    )
    city_tab, institution_tab, title_tab, code_tab = st.tabs(
        ["İllere göre", "Kurumlara göre", "Unvanlara göre", "Nitelik kodlarına göre"]
    )

    for tab, column, label in [
        (city_tab, "il", "İl"),
        (institution_tab, "kurum_adi", "Kurum"),
        (title_tab, "unvan", "Unvan"),
    ]:
        with tab:
            category_stats = get_category_stats(filtered_df, column)
            if category_stats.empty:
                st.info("Bu filtrelerle gösterilecek kayıt bulunamadı.")
            else:
                st.bar_chart(category_stats.set_index(column)[["kontenjan"]])
                st.dataframe(
                    category_stats.rename(
                        columns={
                            column: label,
                            "kadro_sayisi": "Kadro sayısı",
                            "kontenjan": "Kontenjan",
                        }
                    ),
                    use_container_width=True,
                    hide_index=True,
                )

    with code_tab:
        code_stats = get_qualification_stats(filtered_df)
        if code_stats.empty:
            st.info("Bu filtrelerle gösterilecek nitelik kodu bulunamadı.")
        else:
            code_stats["aciklama"] = (
                code_stats["nitelik_kodu"]
                .map(code_descriptions)
                .fillna("Açıklama yüklenmedi")
            )
            st.bar_chart(code_stats.set_index("nitelik_kodu")[["kontenjan"]])
            st.dataframe(
                code_stats[
                    ["nitelik_kodu", "aciklama", "kadro_sayisi", "kontenjan"]
                ].rename(
                    columns={
                        "nitelik_kodu": "Nitelik kodu",
                        "aciklama": "Açıklama",
                        "kadro_sayisi": "Kadro sayısı",
                        "kontenjan": "Kontenjan",
                    }
                ),
                use_container_width=True,
                hide_index=True,
            )

cols = [
    "kadro_kodu",
    "sbb_no",
    "kurum_adi",
    "istihdam",
    "unvan",
    "il",
    "ilce",
    "teskilat",
    "hizmet_sinifi",
    "derece",
    "adet",
    "nitelik_kodlari",
]
if show_raw:
    cols.append("ham_satir")
cols.append("kaynak_dosya")

st.subheader("Filtrelenmiş kadrolar")
st.dataframe(filtered_df[cols], use_container_width=True, hide_index=True)

st.download_button(
    "Filtrelenenleri CSV İndir",
    filtered_df[cols].to_csv(index=False).encode("utf-8-sig"),
    file_name="kpss_filtrelenmis.csv",
    mime="text/csv",
)