# Network Routing Algorithm Simulation and Performance Analysis (Disco Packet Tracer)

OSI katmanlarını temel alan, ağ cihazlarını, temel ağ protokollerini (**ARP, DHCP, DNS, IGMP**) ve en kısa yol yönlendirme algoritmalarını (**Dijkstra, Bellman-Ford, Floyd-Warshall**) bir araya getiren etkileşimli ağ simülasyonu ve performans analiz projesi.

---

## Ekran Görüntüleri

### 1. Karma Ağ Topolojisi ve Cihaz Denetçisi
![Disco Packet Tracer Topoloji ve Cihaz Özellikleri](docs/screenshots/01_topology_overview.png)

### 2. Yönlendirme Algoritmaları ve Performans Karşılaştırması
![Dijkstra, Bellman-Ford ve Floyd-Warshall Karşılaştırması](docs/screenshots/02_algorithms_comparison.png)

### 3. Canlı Paket İletimi, DHCP / DNS / ARP ve Tick Günlüğü
![Canlı Paket Simülasyonu ve Tick Günlüğü](docs/screenshots/03_packet_simulation_log.png)

---

## Özellikler

### OSI Katmanları ve Ağ Cihazları
- **Katman 1 (Physical):**
  - **`Hub`** (`hub.py`): Gelen her çerçeveyi geldiği port dışındaki tüm aktif portlara tekrarlar (`flood`).
  - **Kablo Modeli** (`cable.py`): `WAN_SERIAL`, `COPPER`, `DATACENTER`, `FIBER_MULTIMODE` ve `FIBER_SINGLEMODE` kategorilerinde hız (Mbps), maksimum mesafe (m) ve maliyet (`calculate_cable_cost`) hesaplaması.
- **Katman 2 (Data Link):**
  - **`NetworkFrame`** (`network_frame.py`): `UNICAST`, `MULTICAST` ve `BROADCAST` çerçeve sınıflandırması.
  - **`Switch`** (`switch.py`): Kaynak MAC öğrenme (`mac_table`), seçici unicast iletimi, eski port yenileme ve `IGMP` (`JOIN` / `LEAVE`) tabanlı multicast port filtreleme.
  - **`RemoteAccessPoint`** (`remote_access_point.py`): Kablosuz (`WLAN`) istemciler ile kablolu (`ETHERNET`) omurga arasında L2 köprüleme.
- **Katman 3 (Network):**
  - **`Router`** (`router.py`): `RouterEntry` ve `routing_table` ile en uzun önek / en düşük maliyet eşleşmesi (`lookup_route`), TTL kontrolü, broadcast domain izolasyonu ve doğrudan bağlı alt ağ yönetimi.
  - **`ARP`** (`arp.py`): Dinamik IP-MAC çözümleme ve ARP yanıtı gelene kadar paket kuyruklama.
- **Uygulama / Servis Protokolleri:**
  - **`DHCP`** (`dhcp.py`): DORA (`Discover`, `Offer`, `Request`, `Ack` / `Nak`) akışı; hem bağımsız `DHCPServer` hem de `Router` arayüzü üzerinden DHCP servisi.
  - **`DNS`** (`dns.py`): Alan adı çözümleme (`Query` / `Response`, `NXDOMAIN` ve istemci DNS önbelleği); hem bağımsız `DNSServer` hem de `Router` DNS servisi.

### Yönlendirme Algoritmaları ve Performans Analizi (`routing_algorithms.py`)
- **Dijkstra** — $O(V^2)$ (Tek kaynak en kısa yol)
- **Bellman-Ford** — $O(V \cdot E)$ (Kenar gevşetme tabanlı tek kaynak)
- **Floyd-Warshall** — $O(V^3)$ (Tüm düğüm çiftleri arası en kısa yol)
- Tek çift ve tüm ağ çalışma sürelerinin milisaniye bazında ölçülmesi, adım adım yol maliyeti kırılımı ve kopan/kapatılan portlarda (`port.oper_up` & `port.peer.oper_up`) yedek yoldan otomatik yeniden yönlendirme.

### Etkileşimli Arayüz: Disco Packet Tracer (`gui.py`)
- **Sürüklenebilir & Yakınlaştırılabilir Tuval:** Fare tekerleği ile zoom, sağ tık/sürükle ile harita kaydırma, `Tam Ekran` ve haritaya sığdırma.
- **Tam Topoloji Düzenleme:** Tüm cihaz türlerini (`Router`, `Switch`, `Hub`, `AP`, `Client`, `DHCP`, `DNS`) ekleme, silme, kablo türü ve mesafe seçerek bağlama/koparma, tekil port açma/kapatma ve cihaz gücü kontrolü.
- **Ayrık Adımlı Simülasyon (`simulator.py`):** İki fazlı (`Snapshot -> Deliver`) tick motoru ile `Başlat`, `1 Adım` ve `Sıfırla` kontrolleri; protokol türüne göre renkli animasyonlu paket takibi ve filtrelenebilir canlı simülasyon günlüğü.

---

## Proje Yapısı

| Dosya | Açıklama |
| :--- | :--- |
| `gui.py` | **Disco Packet Tracer** ana Tkinter arayüzü |
| `simulator.py` | Ayrık adımlı (`NetworkSimulator`) simülasyon motoru |
| `network_device.py` | Tüm ağ cihazlarının temel sınıfı (`NetworkDevice`) |
| `network_interface.py` | `EthernetInterface` ve `WLANInterface` temel arayüz sınıfı |
| `network_frame.py` | Layer 2 `NetworkFrame`, Layer 3 `IPPacket` ve IP yardımcıları |
| `router.py` | Layer 3 `Router`, `RouterEntry`, DHCP/DNS servis desteği |
| `switch.py` / `hub.py` / `remote_access_point.py` | Layer 1/2 ağ cihazları |
| `client.py` | Kablolu/kablosuz uç istemci (`Client`) |
| `arp.py` / `dhcp.py` / `dns.py` | ARP, DHCP ve DNS protokol implementasyonları |
| `cable.py` | Kablo kategorileri, hız/mesafe limitleri ve maliyet formülü |
| `routing_algorithms.py` | Dijkstra, Bellman-Ford ve Floyd-Warshall algoritmaları |
| `test_protocols.py` / `test_simulation.py` | Birim ve uçtan uca entegrasyon testleri |

---

## Kurulum ve Çalıştırma

### Gereksinimler
- Python 3.10+ (Tkinter dahili)

### Arayüzü Başlatma
```bash
python gui.py
```

### Testleri Çalıştırma
```bash
python -m unittest discover -v
```
Projede yer alan **27** birim ve uçtan uca protokol/simülasyon testi (`test_protocols.py` ve `test_simulation.py`) bu komutla çalıştırılabilir.

---

## Geliştiriciler

Bu proje iki kişi tarafından geliştirilmiştir:
- **Umut Gül** — OSI katman mimarisi, ağ cihazları (`Hub`, `Switch`, `RemoteAccessPoint`, `Client`), `ARP` / `DHCP` / `DNS` / `IGMP` protokolleri, ayrık adımlı `NetworkSimulator`, görselleştirme ve test altyapısı.
- **Furkan Çolak** — Kablo maliyet modeli (`cable.py`), `Router` yönlendirme tablosu (`RouterEntry`), en kısa yol algoritmaları (`Dijkstra`, `Bellman-Ford`, `Floyd-Warshall`), performans karşılaştırma modülü ve Packet Tracer tarzı GUI temeli.
