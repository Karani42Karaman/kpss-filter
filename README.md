# KPSS Tercih Filtreleme

**ÖSYM tercih kılavuzlarını filtreleyin, size uygun kadroları keşfedin ve tercihlerinizi daha bilinçli yapın.**

KPSS Tercih Filtreleme, ÖSYM'nin yayımladığı tercih kılavuzlarını PDF formatında işleyerek adayların nitelik kodlarına, eğitim düzeylerine, kurumlara ve diğer tercih kriterlerine göre kadro aramasını sağlayan Python tabanlı bir web uygulamasıdır.

ÖSYM tercih tablolarındaki binlerce satırı tek tek incelemek yerine, ihtiyaç duyduğunuz kriterleri seçerek size uygun kadrolara daha hızlı ulaşabilirsiniz.

## Özellikler

### ÖSYM verilerini içe aktarma

- ÖSYM'nin 2026/2 tercih dönemine ait ortaöğretim, ön lisans ve lisans kadro tablolarını ile nitelik kodu açıklamalarını otomatik olarak indirme.
- 2026/1 tercih dönemine ait ortaöğretim ve lisans tablolarını eski dönem desteği olarak saklama.
- PDF dosyalarını `pdfplumber` ile işleyerek kadro ve nitelik bilgilerini çıkarma.
- ÖSYM PDF dosyalarını manuel olarak yükleyebilme.
- Ortaöğretim, ön lisans ve lisans kadrolarını eğitim düzeyine göre ayrı yönetme.
- Verileri SQLite veritabanında saklama.

### Gelişmiş kadro filtreleme

| Filtre | Açıklama |
|---|---|
| Nitelik kodları | Birden fazla nitelik koduna göre arama |
| VE / VEYA | Seçilen kodların tamamını veya herhangi birini içeren kadroları bulma |
| Hariç tutulan kodlar | Belirli nitelik kodlarına sahip kadroları sonuçlardan çıkarma |
| Kurum | Kurum adına göre arama |
| İl ve ilçe | Coğrafi konuma göre kadro filtreleme |
| Unvan ve kadro kodu | Belirli unvan veya kadro kodunu arama |
| Serbest arama | Ham kadro satırlarında metin arama |
| Ek filtreler | İstihdam şekli, teşkilat, hizmet sınıfı ve derece |
| Kontenjan | Belirlenen minimum kontenjan değerine göre filtreleme |

### Sonuçları analiz etme

Filtreleme sonucunda elde edilen kadrolar üzerinden:

- Toplam kadro ve kontenjan sayısını görüntüleme.
- Farklı il ve kurum sayılarını inceleme.
- İllere, kurumlara ve unvanlara göre kontenjan dağılımını görselleştirme.
- Nitelik kodlarının kadro ve kontenjan dağılımlarını analiz etme.
- Filtrelenmiş kadroları CSV formatında dışa aktarma.

## Teknolojiler

| Teknoloji | Kullanım amacı |
|---|---|
| Python 3.11 | Uygulama geliştirme |
| Streamlit | Web arayüzü ve etkileşimli filtreleme |
| Pandas | Veri işleme, filtreleme ve analiz |
| SQLite | Kadro ve nitelik verilerinin saklanması |
| pdfplumber | ÖSYM PDF tablolarını işleme |
| Docker | Uygulamayı konteyner ortamında çalıştırma |
| Docker Compose | Uygulama ve kalıcı veri dizinini yönetme |

## Mimari

Uygulama, PDF tabanlı veri içe aktarma ve veri analizi süreçlerini tek bir Streamlit uygulaması içerisinde birleştirir.

```text
ÖSYM Tercih Kılavuzları (PDF)
              │
              ▼
       PDF Veri İşleme
          pdfplumber
              │
              ▼
        SQLite Veritabanı
        ┌───────────────┐
        │ Kadrolar      │
        │ Nitelik Kodları│
        └───────────────┘
              │
              ▼
       Pandas Veri İşleme
              │
              ▼
        Streamlit Arayüzü
        ┌───────────────┐
        │ Kadro Filtreleme│
        │ İstatistikler  │
        │ CSV Dışa Aktarma│
        └───────────────┘
```

### Veritabanı yapısı

Uygulama SQLite üzerinde iki temel tablo kullanır:

**`kadrolar`**

Kadro kodu, kurum, istihdam şekli, unvan, il, ilçe, teşkilat, hizmet sınıfı, derece, kontenjan, nitelik kodları ve kaynak dosya bilgilerini saklar.

**`nitelik_aciklamalari`**

Nitelik kodlarını, açıklamalarını ve açıklamanın alındığı kaynak dosyayı saklar.

Kadro kodu benzersiz olarak tanımlanmıştır. Aynı kadro yeniden içe aktarıldığında mevcut kayıt güncellenebilir.

## Proje yapısı

```text
kpss-filter/
│
├── app.py
│   └── Streamlit uygulaması, PDF işleme,
│       veritabanı işlemleri ve filtreleme
│
├── data/
│   └── kpss.db
│       └── SQLite veritabanı
│
├── requirements.txt
│   └── Python bağımlılıkları
│
├── Dockerfile
│   └── Uygulamanın Docker imajı
│
└── docker-compose.yml
    └── Uygulama ve kalıcı veri yapılandırması
```

## Kurulum

### Gereksinimler

- Python 3.11 veya üzeri
- Git
- Docker ve Docker Compose (Docker üzerinden çalıştırmak için)

### 1. Repoyu klonlayın

```bash
git clone https://github.com/Karani42Karaman/kpss-filter.git
cd kpss-filter
```

### 2. Sanal ortam oluşturun

Windows:

```powershell
python -m venv .venv
.venv\Scripts\activate
```

Linux / macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Bağımlılıkları yükleyin

```bash
pip install -r requirements.txt
```

### 4. Uygulamayı çalıştırın

```bash
streamlit run app.py
```

Tarayıcınızdan aşağıdaki adrese erişin:

[http://localhost:8501](http://localhost:8501)

## Docker ile çalıştırma

Docker kullanarak uygulamayı bağımlılıklarıyla birlikte izole bir ortamda çalıştırabilirsiniz.

```bash
docker compose up --build -d
```

Uygulama:

[http://localhost:8501](http://localhost:8501)

Logları görüntülemek için:

```bash
docker compose logs -f
```

Uygulamayı durdurmak için:

```bash
docker compose down
```

Veritabanı `./data` dizininde tutulduğu için konteyner yeniden oluşturulduğunda verilerin korunması sağlanır.

## Kullanım

1. Uygulamayı açın.
2. Eğitim düzeyinizi seçin: Lisans veya Ortaöğretim.
3. Sol menüden ÖSYM tercih verilerini indirin veya PDF dosyalarını manuel olarak yükleyin.
4. İlgilendiğiniz nitelik kodlarını seçin.
5. VEYA / VE seçeneğiyle kod eşleşme mantığını belirleyin.
6. İstemediğiniz nitelik kodlarını hariç tutun.
7. Kurum, il, ilçe, unvan ve diğer filtreleri uygulayın.
8. Sonuçları inceleyin, sıralayın ve CSV olarak indirin.

**VEYA:** Seçilen nitelik kodlarından en az birini içeren kadroları getirir.

**VE:** Seçilen nitelik kodlarının tamamını içeren kadroları getirir.

## Veri kaynakları

Uygulama, ÖSYM tarafından yayımlanan KPSS tercih kılavuzlarını ve nitelik kodu açıklamalarını kullanır.

- [ÖSYM](https://www.osym.gov.tr/)
- [ÖSYM KPSS Tercih Dokümanları](https://dokuman.osym.gov.tr/pdfdokuman/2026/KPSS/TERCIH1/)

Otomatik veri indirme özelliği mevcut kodda 2026/1 tercih dönemine ait dosya adlarına göre yapılandırılmıştır.

ÖSYM'nin yeni tercih dönemlerinde yayımladığı dosyalar için veri kaynağı yapılandırmasının güncellenmesi gerekebilir.

## Mevcut kapsam ve geliştirme notları

- Mevcut uygulama lisans ve ortaöğretim eğitim düzeylerini destekler.
- ÖSYM'nin PDF tablolarının yapısına bağlı olarak veri çıkarma işlemi değişiklik gerektirebilir.
- Nitelik kodu açıklamaları ilgili PDF dosyalarından içe aktarılır.
- Veri saklama SQLite üzerinden gerçekleştirilir.
- Uygulama tek bir Streamlit servisi olarak çalışır.
- Otomatik veri güncelleme, ÖSYM dosyalarının erişilebilir olmasına bağlıdır.

## Gelecek geliştirmeler

- Ön lisans tercih desteği.
- Yeni KPSS tercih dönemleri için dinamik veri kaynağı yönetimi.
- Adayın eğitim ve nitelik bilgilerine göre otomatik kadro eşleştirme.
- Tercih listesi oluşturma ve kaydetme.
- Kadro detayları ve özel koşulların daha kapsamlı gösterimi.
- Filtreleme ve veri işleme testlerinin artırılması.

## Lisans

Bu proje açık kaynak olarak GitHub üzerinde yayımlanmıştır.

Projenin kullanım, dağıtım ve katkı koşulları için depoda bulunan lisans dosyasını inceleyin.

---

**Geliştirici:** [Karani Karaman](https://github.com/Karani42Karaman)

**Repository:** [Karani42Karaman/kpss-filter](https://github.com/Karani42Karaman/kpss-filter)
