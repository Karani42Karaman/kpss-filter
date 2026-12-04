import os
import re
import sqlite3
import unicodedata
import pandas as pd
import pdfplumber
import streamlit as st

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "kpss.db")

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
    cur.execute("PRAGMA table_info(kadrolar)")
    existing_cols = {row[1] for row in cur.fetchall()}
    if "sbb_no" not in existing_cols:
        cur.execute("ALTER TABLE kadrolar ADD COLUMN sbb_no TEXT")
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


def parse_and_save_pdf(uploaded_file):
    conn = get_conn()
    cur = conn.cursor()
    inserted_count = 0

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
                        (kaynak_dosya, kadro_kodu, sbb_no, kurum_adi, istihdam, unvan,
                         il, ilce, teskilat, hizmet_sinifi, derece, adet, nitelik_kodlari, ham_satir)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            uploaded_file.name,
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


def load_data():
    conn = get_conn()
    df = pd.read_sql_query("SELECT * FROM kadrolar ORDER BY kadro_kodu ASC", conn)
    conn.close()
    return df


def clear_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM kadrolar")
    conn.commit()
    conn.close()


init_db()
st.title("KPSS Tercih Kılavuzu Filtreleme")

with st.sidebar:
    st.header("1. PDF Yükle & DB'ye Kaydet")
    uploaded_pdfs = st.file_uploader(
        "ÖSYM Tablo PDF dosyalarını seçin", type=["pdf"], accept_multiple_files=True
    )

    if st.button("PDF'leri Veritabanına Aktar", type="primary", use_container_width=True):
        if uploaded_pdfs:
            total = 0
            with st.spinner("PDF işleniyor ve veritabanına yazılıyor..."):
                for pdf_file in uploaded_pdfs:
                    total += parse_and_save_pdf(pdf_file)
            st.success(f"{total} kadro kaydı `./data/kpss.db` içine kaydedildi.")
            st.rerun()
        else:
            st.warning("Önce PDF dosyası seç.")

    st.divider()
    show_raw = st.checkbox("Ham satır (`ham_satir`) sütununu göster", value=False)
    if st.button("Veritabanını Temizle", use_container_width=True):
        clear_db()
        st.warning("Veritabanı temizlendi.")
        st.rerun()

df = load_data()

if df.empty:
    st.info("Veritabanı boş. Sol menüden PDF yükleyip 'PDF'leri Veritabanına Aktar'a bas.")
    st.stop()

all_codes = sorted(
    {
        code.strip()
        for row in df["nitelik_kodlari"].dropna()
        for code in row.split(",")
        if code.strip()
    }
)

st.subheader("2. Çoklu Nitelik & Detay Filtreleme")

c1, c2, c3 = st.columns([2, 1, 2])
with c1:
    selected_codes = st.multiselect(
        "Nitelik Kodları (Çoklu Seçim)",
        options=all_codes,
        default=[c for c in ["4531", "4001"] if c in all_codes],
    )
with c2:
    match_mode = st.radio("Mantık", ["VEYA (Herhangi biri)", "VE (Hepsi birden)"])
with c3:
    excluded_codes = st.multiselect("Hariç Tutulacak Nitelik Kodları", options=all_codes)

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

m1, m2, m3 = st.columns(3)
m1.metric("DB'deki Toplam Satır", len(df))
m2.metric("Filtrelenen Satır", len(filtered_df))
m3.metric("Filtrelenen Kontenjan", int(filtered_df["adet"].sum()))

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

st.dataframe(filtered_df[cols], use_container_width=True, hide_index=True)

st.download_button(
    "Filtrelenenleri CSV İndir",
    filtered_df[cols].to_csv(index=False).encode("utf-8-sig"),
    file_name="kpss_filtrelenmis.csv",
    mime="text/csv",
)