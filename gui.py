import math
import tkinter as tk
from tkinter import messagebox, ttk

import cable
from client import Client
from router import Router
from routing_algorithms import (
    compare_algorithms,
    update_all_routing_tables,
)


CABLE_STYLE = {
    "WAN_SERIAL": {"color": "#dc2626", "dash": (7, 4), "label": "Seri WAN"},
    "COPPER": {"color": "#111827", "dash": None, "label": "Bakır (Copper)"},
    "DATACENTER": {"color": "#0891b2", "dash": None, "label": "Veri Merkezi"},
    "FIBER_MULTIMODE": {"color": "#ea580c", "dash": None, "label": "Fiber (Multi-Mode)"},
    "FIBER_SINGLEMODE": {"color": "#ca8a04", "dash": None, "label": "Fiber (Single-Mode)"},
}


def get_cable_category(cable_type: str) -> str:
    for category, items in cable.CABLE_TYPES.items():
        if cable_type in items:
            return category
    return "COPPER"


class PacketTracerStyleGUI:
    """
    Cisco Packet Tracer gorunumlu, etkileşimli Ag Yonlendirme ve
    En Kisa Yol Algoritmalari (Dijkstra, Bellman-Ford, Floyd-Warshall) Arayuzu.
    """

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("NetSim - En Kısa Yol Algoritmaları ve Ağ Yönlendirme Simülatörü")
        self.root.geometry("1420x800")
        self.root.minsize(1200, 680)
        self.root.configure(bg="#e2e8f0")

        self.routers = []
        self.router_map = {}
        self.clients = {}
        self.positions = {}       # router_name -> [x, y]
        self.pc_offsets = {}      # router_name -> (dx, dy)
        self.link_records = []    # [{"r1": name, "r2": name, "if1": iface, "if2": iface}]

        self.link_subnet_counter = 1
        self.lan_subnet_counter = 1

        # Etkileşim Modu: "SELECT", "CONNECT", "DELETE_LINK"
        self.tool_mode = tk.StringVar(value="SELECT")
        self.pending_connect_src = None
        self.dragging_node = None
        self.selected_router_name = None

        self.highlighted_path = []
        self.active_algorithm = tk.StringVar(value="DIJKSTRA")
        self.src_var = tk.StringVar()
        self.dst_var = tk.StringVar()
        self.inspect_router_var = tk.StringVar()
        self.payload_var = tk.StringVar(value="Merhaba Hedef Ag!")

        # Kablo Seçimi
        self.category_var = tk.StringVar(value="FIBER_MULTIMODE")
        self.cable_var = tk.StringVar()
        self.distance_var = tk.StringVar(value="100")
        self.cable_hint_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="Hazır: Bir Router'a tıklayarak tablosunu görebilir veya sürükleyebilirsiniz.")

        self.packet_logs = []

        self._configure_styles()
        self._build_layout()
        self._load_sample_topology()

    def _configure_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("TFrame", background="#f1f5f9")
        style.configure("Toolbar.TFrame", background="#1e293b")
        style.configure("TLabel", background="#f1f5f9", foreground="#1e293b", font=("Segoe UI", 9))
        style.configure("Title.TLabel", background="#1e293b", foreground="#ffffff", font=("Segoe UI", 11, "bold"))
        style.configure("SubTitle.TLabel", background="#f1f5f9", foreground="#0369a1", font=("Segoe UI", 9, "bold"))
        style.configure("TLabelframe", background="#f1f5f9", foreground="#0f172a")
        style.configure("TLabelframe.Label", background="#f1f5f9", foreground="#0369a1", font=("Segoe UI", 9, "bold"))

        style.configure("Primary.TButton", background="#0284c7", foreground="#ffffff", font=("Segoe UI", 9, "bold"), padding=(10, 5))
        style.map("Primary.TButton", background=[("active", "#0369a1")])

        style.configure("Success.TButton", background="#16a34a", foreground="#ffffff", font=("Segoe UI", 9, "bold"), padding=(10, 5))
        style.map("Success.TButton", background=[("active", "#15803d")])

        style.configure("Tool.TButton", background="#334155", foreground="#f8fafc", font=("Segoe UI", 9), padding=(9, 5))
        style.map("Tool.TButton", background=[("active", "#475569")])

        style.configure("ActiveTool.TButton", background="#0284c7", foreground="#ffffff", font=("Segoe UI", 9, "bold"), padding=(9, 5))
        style.map("ActiveTool.TButton", background=[("active", "#0369a1")])

        style.configure("TNotebook", background="#e2e8f0")
        style.configure("TNotebook.Tab", background="#cbd5e1", foreground="#1e293b", padding=(11, 5), font=("Segoe UI", 9, "bold"))
        style.map("TNotebook.Tab", background=[("selected", "#ffffff")], foreground=[("selected", "#0284c7")])

        style.configure(
            "Treeview",
            background="#ffffff",
            foreground="#0f172a",
            fieldbackground="#ffffff",
            rowheight=24,
            font=("Consolas", 9),
        )
        style.configure("Treeview.Heading", background="#e2e8f0", foreground="#0f172a", font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", "#bae6fd")], foreground=[("selected", "#0f172a")])

    def _build_layout(self):
        # 1. ÜST ARAÇ ÇUBUĞU (Cisco Packet Tracer Toolbar)
        toolbar = ttk.Frame(self.root, style="Toolbar.TFrame", padding=(12, 7))
        toolbar.pack(fill=tk.X)

        ttk.Label(toolbar, text="NetSim  |  Router Yönlendirme Simülatörü", style="Title.TLabel").pack(
            side=tk.LEFT, padx=(0, 18)
        )

        self.btn_select = ttk.Button(
            toolbar, text="🖱 Seç / Taşı", style="ActiveTool.TButton", command=lambda: self._set_mode("SELECT")
        )
        self.btn_select.pack(side=tk.LEFT, padx=3)

        self.btn_connect = ttk.Button(
            toolbar, text="⚡ Kablo Çek", style="Tool.TButton", command=lambda: self._set_mode("CONNECT")
        )
        self.btn_connect.pack(side=tk.LEFT, padx=3)

        self.btn_delete = ttk.Button(
            toolbar, text="✂ Kablo Kes", style="Tool.TButton", command=lambda: self._set_mode("DELETE_LINK")
        )
        self.btn_delete.pack(side=tk.LEFT, padx=3)

        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=10)

        ttk.Button(toolbar, text="+ Router Ekle", style="Tool.TButton", command=self._add_new_router).pack(
            side=tk.LEFT, padx=3
        )
        ttk.Button(toolbar, text="↺ Örnek Ağı Yükle", style="Tool.TButton", command=self._load_sample_topology).pack(
            side=tk.LEFT, padx=3
        )

        # 2. ALT DURUM ÇUBUĞU (Body'den önce BOTTOM pack edilir ki asla kesilmesin)
        status_bar = tk.Label(
            self.root,
            textvariable=self.status_var,
            bg="#1e293b",
            fg="#e2e8f0",
            anchor="w",
            padx=12,
            pady=5,
            font=("Segoe UI", 9),
        )
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        # 3. ANA ALAN (Sol: Beyaz Çalışma Tuvali + Alt Kablo Çubuğu | Sağ: Kontrol ve Analiz)
        body = tk.PanedWindow(self.root, orient=tk.HORIZONTAL, bg="#cbd5e1", sashwidth=5, bd=0)
        body.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        left_side = ttk.Frame(body)
        body.add(left_side, minsize=720)

        # Beyaz Packet Tracer Tuvali
        canvas_border = tk.Frame(left_side, bg="#94a3b8", bd=1)
        canvas_border.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(canvas_border, bg="#ffffff", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<ButtonPress-1>", self._on_canvas_click)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.canvas.bind("<Configure>", lambda _e: self._draw_workspace())

        # Alt Kablo Seçim Çubuğu (Packet Tracer alt cihaz/kablo rafı)
        cable_dock = ttk.LabelFrame(left_side, text=" Kablo Rafı ('Kablo Çek' modunda haritada iki Router'a sırayla tıklayın) ", padding=8)
        cable_dock.pack(fill=tk.X, pady=(8, 0))

        ttk.Label(cable_dock, text="Kategori:").pack(side=tk.LEFT, padx=(0, 4))
        self.cat_combo = ttk.Combobox(
            cable_dock,
            textvariable=self.category_var,
            values=list(cable.CABLE_TYPES.keys()),
            state="readonly",
            width=18,
        )
        self.cat_combo.pack(side=tk.LEFT, padx=(0, 10))
        self.cat_combo.bind("<<ComboboxSelected>>", self._on_category_change)

        ttk.Label(cable_dock, text="Kablo Türü:").pack(side=tk.LEFT, padx=(0, 4))
        self.cable_combo = ttk.Combobox(cable_dock, textvariable=self.cable_var, state="readonly", width=16)
        self.cable_combo.pack(side=tk.LEFT, padx=(0, 10))
        self.cable_combo.bind("<<ComboboxSelected>>", self._update_cable_hint)

        ttk.Label(cable_dock, text="Mesafe (m):").pack(side=tk.LEFT, padx=(0, 4))
        ttk.Entry(cable_dock, textvariable=self.distance_var, width=8).pack(side=tk.LEFT, padx=(0, 10))

        ttk.Label(cable_dock, textvariable=self.cable_hint_var, foreground="#0369a1", font=("Segoe UI", 9, "bold")).pack(
            side=tk.LEFT, padx=(4, 0)
        )

        self._on_category_change()

        # SAĞ PANEL
        right_side = ttk.Frame(body)
        body.add(right_side, minsize=520)

        self._build_right_panel(right_side)

    def _build_right_panel(self, parent):
        # Üst Kontrol Kartı: Kaynak -> Hedef + Algoritma + Butonlar
        top_box = ttk.LabelFrame(parent, text=" Rota Hesaplama ve Paket Gönderimi ", padding=10)
        top_box.pack(fill=tk.X, pady=(0, 8))

        grid = ttk.Frame(top_box)
        grid.pack(fill=tk.X)

        ttk.Label(grid, text="Kaynak Router:").grid(row=0, column=0, sticky="w", padx=4, pady=3)
        self.src_combo = ttk.Combobox(grid, textvariable=self.src_var, state="readonly", width=10)
        self.src_combo.grid(row=0, column=1, padx=4, pady=3, sticky="w")

        ttk.Label(grid, text="Hedef Router:").grid(row=0, column=2, sticky="w", padx=4, pady=3)
        self.dst_combo = ttk.Combobox(grid, textvariable=self.dst_var, state="readonly", width=10)
        self.dst_combo.grid(row=0, column=3, padx=4, pady=3, sticky="w")

        ttk.Label(grid, text="Aktif Algoritma:").grid(row=1, column=0, sticky="w", padx=4, pady=3)
        self.algo_combo = ttk.Combobox(
            grid,
            textvariable=self.active_algorithm,
            values=["DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL"],
            state="readonly",
            width=18,
        )
        self.algo_combo.grid(row=1, column=1, columnspan=3, padx=4, pady=3, sticky="ew")

        btns = ttk.Frame(top_box)
        btns.pack(fill=tk.X, pady=(8, 0))

        ttk.Button(
            btns,
            text="En Kısa Yolu Hesapla & Karşılaştır",
            style="Primary.TButton",
            command=self.calculate_and_compare,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))

        ttk.Button(
            btns,
            text="✉ Paket Gönder",
            style="Success.TButton",
            command=self.simulate_packet_delivery,
        ).pack(side=tk.LEFT, padx=(5, 0))

        # Sekmeli Analiz Alanı
        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        # SEKME 1: Performans Karşılaştırması
        tab_perf = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab_perf, text=" Karşılaştırma & Grafik ")

        self.result_banner = tk.Label(
            tab_perf,
            text="Kaynak ve hedef seçip hesaplama yapın.",
            bg="#ecfdf5",
            fg="#065f46",
            font=("Segoe UI", 10, "bold"),
            justify=tk.LEFT,
            anchor="w",
            padx=10,
            pady=8,
            relief=tk.SOLID,
            bd=1,
            wraplength=460,
        )
        self.result_banner.pack(fill=tk.X, pady=(0, 8))

        tree_frame = ttk.Frame(tab_perf)
        tree_frame.pack(fill=tk.X, pady=(0, 8))

        cols = ("algo", "path", "cost", "hops", "time")
        self.comp_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", height=4)
        self.comp_tree.heading("algo", text="Algoritma")
        self.comp_tree.heading("path", text="Güzergâh")
        self.comp_tree.heading("cost", text="Maliyet")
        self.comp_tree.heading("hops", text="Hop")
        self.comp_tree.heading("time", text="Süre (ms)")

        self.comp_tree.column("algo", width=108, minwidth=95, stretch=False, anchor="w")
        self.comp_tree.column("path", width=230, minwidth=180, stretch=True, anchor="w")
        self.comp_tree.column("cost", width=62, minwidth=55, stretch=False, anchor="center")
        self.comp_tree.column("hops", width=42, minwidth=38, stretch=False, anchor="center")
        self.comp_tree.column("time", width=76, minwidth=68, stretch=False, anchor="e")

        comp_xscroll = ttk.Scrollbar(tree_frame, orient=tk.HORIZONTAL, command=self.comp_tree.xview)
        self.comp_tree.configure(xscrollcommand=comp_xscroll.set)
        self.comp_tree.pack(fill=tk.X)
        comp_xscroll.pack(fill=tk.X)

        ttk.Label(tab_perf, text="Çalışma Süresi Karşılaştırması (ms):", style="SubTitle.TLabel").pack(anchor="w", pady=(0, 4))
        self.chart_canvas = tk.Canvas(tab_perf, bg="#ffffff", height=160, highlightbackground="#cbd5e1", highlightthickness=1)
        self.chart_canvas.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(tab_perf, text="Özet Bulgular:", style="SubTitle.TLabel").pack(anchor="w", pady=(2, 4))
        self.analysis_text = tk.Text(
            tab_perf,
            bg="#ffffff",
            fg="#1e293b",
            font=("Consolas", 9),
            height=8,
            relief=tk.SOLID,
            bd=1,
            padx=8,
            pady=6,
            wrap=tk.WORD,
        )
        self.analysis_text.pack(fill=tk.BOTH, expand=True)

        # SEKME 2: Seçili Router Routing Table
        tab_rt = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab_rt, text=" Routing Table ")

        rt_bar = ttk.Frame(tab_rt)
        rt_bar.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(rt_bar, text="Router Seç (veya haritada tıkla):", style="SubTitle.TLabel").pack(side=tk.LEFT, padx=(0, 8))
        self.inspect_combo = ttk.Combobox(rt_bar, textvariable=self.inspect_router_var, state="readonly", width=10)
        self.inspect_combo.pack(side=tk.LEFT)
        self.inspect_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_routing_table_view())

        rt_cols = ("net", "mask", "iface", "nexthop", "metric", "proto")
        self.rt_tree = ttk.Treeview(tab_rt, columns=rt_cols, show="headings", height=16)
        self.rt_tree.heading("net", text="Hedef Ağ")
        self.rt_tree.heading("mask", text="Maske")
        self.rt_tree.heading("iface", text="Port")
        self.rt_tree.heading("nexthop", text="Next-Hop")
        self.rt_tree.heading("metric", text="Maliyet")
        self.rt_tree.heading("proto", text="Protokol")

        self.rt_tree.column("net", width=95, anchor="w")
        self.rt_tree.column("mask", width=100, anchor="w")
        self.rt_tree.column("iface", width=55, anchor="center")
        self.rt_tree.column("nexthop", width=95, anchor="center")
        self.rt_tree.column("metric", width=60, anchor="center")
        self.rt_tree.column("proto", width=95, anchor="center")
        self.rt_tree.pack(fill=tk.BOTH, expand=True)

        # SEKME 3: Canlı Paket Simülasyonu (Packet Tracer Simulation Panel)
        tab_sim = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(tab_sim, text=" Paket Günlüğü (ARP/IP) ")

        sim_top = ttk.Frame(tab_sim)
        sim_top.pack(fill=tk.X, pady=(0, 6))
        ttk.Label(sim_top, text="Mesaj:").pack(side=tk.LEFT, padx=(0, 6))
        ttk.Entry(sim_top, textvariable=self.payload_var, width=26).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(sim_top, text="✉ Gönder", style="Success.TButton", command=self.simulate_packet_delivery).pack(side=tk.LEFT)

        self.sim_log = tk.Text(
            tab_sim,
            bg="#0f172a",
            fg="#86efac",
            font=("Consolas", 9),
            relief=tk.SOLID,
            bd=1,
            padx=8,
            pady=8,
            wrap=tk.WORD,
        )
        self.sim_log.pack(fill=tk.BOTH, expand=True)

    # --- Araç Modu Yönetimi ---
    def _set_mode(self, mode: str):
        self.tool_mode.set(mode)
        self.pending_connect_src = None

        self.btn_select.configure(style="ActiveTool.TButton" if mode == "SELECT" else "Tool.TButton")
        self.btn_connect.configure(style="ActiveTool.TButton" if mode == "CONNECT" else "Tool.TButton")
        self.btn_delete.configure(style="ActiveTool.TButton" if mode == "DELETE_LINK" else "Tool.TButton")

        if mode == "SELECT":
            self.canvas.configure(cursor="arrow")
            self.status_var.set("Seç / Taşı Modu: Router'ları sürükleyebilir veya tıklayıp yönlendirme tablosunu inceleyebilirsiniz.")
        elif mode == "CONNECT":
            self.canvas.configure(cursor="crosshair")
            self.status_var.set("Kablo Çek Modu: Alttan kablo/mesafe seçin, sonra haritada bağlamak istediğiniz 1. ve 2. Router'a tıklayın.")
        elif mode == "DELETE_LINK":
            self.canvas.configure(cursor="X_cursor")
            self.status_var.set("Kablo Kes Modu: Koparmak istediğiniz kablonun (veya etiketinin) üzerine tıklayın.")
        self._draw_workspace()

    def _on_category_change(self, _event=None):
        cat = self.category_var.get()
        cables = list(cable.CABLE_TYPES.get(cat, {}).keys())
        self.cable_combo["values"] = cables
        if cables:
            self.cable_var.set(cables[0])
            self._update_cable_hint()

    def _update_cable_hint(self, _event=None):
        ctype = self.cable_var.get()
        speed = cable.get_cable_speed(ctype)
        max_d = cable.get_cable_max_distance(ctype)
        if speed is not None and max_d is not None:
            self.cable_hint_var.set(f"Hız: {speed} Mbps  |  Maks. Mesafe: {max_d} m")

    # --- Topoloji & Cihaz Yönetimi ---
    def _create_router_with_pc(self, name: str, x: float, y: float, pc_offset=(0, 82)) -> Router:
        router = Router(name, port_count=10)
        pc = Client(f"PC_{name}")

        lan_id = self.lan_subnet_counter
        self.lan_subnet_counter += 1

        pc.connect_to(router, auto_dhcp=False, cable_type="CAT6", distance=10)
        router.configure_interface("eth0", f"10.{lan_id}.0.1", "255.255.255.0")
        pc.configure_static(f"10.{lan_id}.0.10", "255.255.255.0", f"10.{lan_id}.0.1")

        router.add_packet_observer(self._on_packet_event)
        pc.add_packet_observer(self._on_packet_event)

        self.routers.append(router)
        self.router_map[name] = router
        self.clients[name] = pc
        self.positions[name] = [x, y]
        self.pc_offsets[name] = pc_offset
        return router

    def _connect_routers(self, name_a: str, name_b: str, cable_type: str, distance: float):
        if name_a == name_b:
            raise ValueError("Aynı Router kendisine bağlanamaz.")

        for rec in self.link_records:
            if {rec["r1"], rec["r2"]} == {name_a, name_b}:
                raise ValueError(f"{name_a} ile {name_b} arasında zaten bir kablo var. Önce 'Kablo Kes' ile koparın.")

        # Kablo ve maksimum mesafe doğrulaması (cable.py)
        cable.calculate_cable_cost(cable_type, distance)

        r_a = self.router_map[name_a]
        r_b = self.router_map[name_b]

        free_a = next((i for i in r_a.network_interfaces["ETHERNET"] if not i.link_up), None)
        free_b = next((i for i in r_b.network_interfaces["ETHERNET"] if not i.link_up), None)
        if free_a is None or free_b is None:
            raise ValueError("Router'lardan birinde boş Ethernet portu kalmadı.")

        r_a.connect_to(r_b, interface_type="ETHERNET", auto_dhcp=False, cable_type=cable_type, distance=distance)

        sub_id = self.link_subnet_counter
        self.link_subnet_counter += 1
        oct2 = 16 + (sub_id // 250)
        oct3 = sub_id % 250

        r_a.configure_interface(free_a.name, f"172.{oct2}.{oct3}.1", "255.255.255.252")
        r_b.configure_interface(free_b.name, f"172.{oct2}.{oct3}.2", "255.255.255.252")

        self.link_records.append({"r1": name_a, "r2": name_b, "if1": free_a, "if2": free_b})

    def _disconnect_link_record(self, rec: dict):
        r_a = self.router_map[rec["r1"]]
        r_b = self.router_map[rec["r2"]]
        if1, if2 = rec["if1"], rec["if2"]

        r_a.disconnect_from(r_b)
        for router, iface in ((r_a, if1), (r_b, if2)):
            iface.ip_address = None
            iface.subnet_mask = None
            for entry in list(router.routing_table):
                if entry.interface_name == iface.name and entry.protocol == "CONNECTED":
                    router.routing_table.remove(entry)

        self.link_records.remove(rec)

    def _load_sample_topology(self):
        self.routers.clear()
        self.router_map.clear()
        self.clients.clear()
        self.positions.clear()
        self.pc_offsets.clear()
        self.link_records.clear()
        self.highlighted_path.clear()
        self.pending_connect_src = None
        self.link_subnet_counter = 1
        self.lan_subnet_counter = 1

        layout = [
            ("R1", 130, 290, (0, 92)),
            ("R2", 315, 130, (0, -86)),
            ("R3", 315, 450, (0, 88)),
            ("R4", 545, 130, (0, -86)),
            ("R5", 545, 450, (0, 88)),
            ("R6", 730, 290, (0, 92)),
        ]
        for name, x, y, offset in layout:
            self._create_router_with_pc(name, x, y, pc_offset=offset)

        links = [
            ("R1", "R2", "FIBER_OM3", 120),
            ("R1", "R3", "CAT5E", 80),
            ("R2", "R3", "CAT6A", 40),
            ("R2", "R4", "CAT5", 90),
            ("R3", "R5", "FIBER_OM4", 180),
            ("R2", "R5", "FIBER_OS1", 300),
            ("R4", "R6", "CAT6", 60),
            ("R5", "R6", "AOC_OPTIC", 50),
            ("R1", "R6", "SERIAL_V35", 800),
        ]
        for a, b, ctype, dist in links:
            self._connect_routers(a, b, ctype, dist)

        self._refresh_selectors()
        self.src_var.set("R1")
        self.dst_var.set("R6")
        self.inspect_router_var.set("R1")
        self.selected_router_name = "R1"

        self.calculate_and_compare()

    def _refresh_selectors(self):
        names = [r.name for r in self.routers]
        for combo in (self.src_combo, self.dst_combo, self.inspect_combo):
            combo["values"] = names

    def _add_new_router(self):
        idx = len(self.routers) + 1
        name = f"R{idx}"
        while name in self.router_map:
            idx += 1
            name = f"R{idx}"

        w = max(self.canvas.winfo_width(), 720)
        h = max(self.canvas.winfo_height(), 520)
        angle = (idx * 0.85) % (2 * math.pi)
        x = w / 2 + math.cos(angle) * 140
        y = h / 2 + math.sin(angle) * 120

        self._create_router_with_pc(name, x, y, pc_offset=(0, 84))
        self._refresh_selectors()
        self.status_var.set(f"{name} ve yerel bilgisayarı (PC_{name}) eklendi. 'Kablo Çek' moduyla diğer Router'lara bağlayabilirsiniz.")
        self._draw_workspace()

    # --- Hesaplama ve Karşılaştırma ---
    def calculate_and_compare(self):
        src = self.src_var.get()
        dst = self.dst_var.get()
        algo = self.active_algorithm.get()
        if not src or not dst or src not in self.router_map or dst not in self.router_map:
            return

        table_ms = update_all_routing_tables(self.routers, algorithm=algo)
        results = compare_algorithms(self.routers, src, dst)
        chosen = results.get(algo, results["DIJKSTRA"])
        self.highlighted_path = chosen["path"]

        if self.highlighted_path:
            route_str = "  ➜  ".join(self.highlighted_path)
            hops = max(len(self.highlighted_path) - 1, 0)
            self.result_banner.configure(
                text=f"En Kısa Güzergâh ({algo}):  {route_str}\nToplam Maliyet: {chosen['cost']}   |   Atlama: {hops} Hop",
                bg="#ecfdf5",
                fg="#065f46",
            )
        else:
            self.result_banner.configure(
                text=f"{src} ile {dst} arasında açık bir bağlantı yolu bulunamadı!",
                bg="#fef2f2",
                fg="#991b1b",
            )

        for item in self.comp_tree.get_children():
            self.comp_tree.delete(item)

        for name in ("DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL"):
            info = results[name]
            p_str = " → ".join(info["path"]) if info["path"] else "Ulaşılamaz"
            c_str = f"{info['cost']}" if info["cost"] != float("inf") else "Sonsuz"
            h_str = str(max(len(info["path"]) - 1, 0)) if info["path"] else "-"
            self.comp_tree.insert("", tk.END, values=(name, p_str, c_str, h_str, f"{info['time_ms']:.4f}"))

        self._draw_bar_chart(results)
        self._write_findings(src, dst, results, algo, table_ms)
        self._refresh_routing_table_view()
        self._draw_workspace()

    def _draw_bar_chart(self, results: dict):
        self.chart_canvas.delete("all")
        w = max(self.chart_canvas.winfo_width(), 430)
        times = [max(results[k]["time_ms"], 0.0001) for k in ("DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL")]
        max_t = max(times)

        colors = {"DIJKSTRA": "#16a34a", "BELLMAN_FORD": "#f59e0b", "FLOYD_WARSHALL": "#7c3aed"}
        y = 22
        for key in ("DIJKSTRA", "BELLMAN_FORD", "FLOYD_WARSHALL"):
            val = results[key]["time_ms"]
            ratio = max(val, 0.0001) / max_t
            bar_w = max(int((w - 220) * ratio), 8)
            self.chart_canvas.create_text(12, y + 12, text=key, anchor="w", fill="#1e293b", font=("Consolas", 9, "bold"))
            self.chart_canvas.create_rectangle(132, y, 132 + bar_w, y + 24, fill=colors[key], outline="")
            self.chart_canvas.create_text(140 + bar_w, y + 12, text=f"{val:.4f} ms", anchor="w", fill="#334155", font=("Consolas", 9))
            y += 45

    def _write_findings(self, src, dst, results, active_algo, table_ms):
        self.analysis_text.delete("1.0", tk.END)
        fastest = min(results.keys(), key=lambda k: results[k]["time_ms"])
        same_cost = results["DIJKSTRA"]["cost"] == results["BELLMAN_FORD"]["cost"] == results["FLOYD_WARSHALL"]["cost"]

        lines = [
            f"• Seçilen Çift : {src} -> {dst}",
            f"• Tutarlılık   : {'Tüm algoritmalar aynı optimal maliyeti buldu (' + str(results['DIJKSTRA']['cost']) + ').' if same_cost else 'Farklı maliyet!'}",
            f"• En Hızlı     : {fastest} ({results[fastest]['time_ms']:.4f} ms)",
            f"• Tüm Tablolar : {len(self.routers)} Router ({active_algo}) -> {table_ms:.4f} ms",
            "",
            "Karmaşıklık Notu:",
            "  Dijkstra       -> O(V²)   (Tek kaynak, en ucuzu seçerek ilerler)",
            "  Bellman-Ford   -> O(V·E)  (Tek kaynak, V-1 tur tüm kenarları tarar)",
            "  Floyd-Warshall -> O(V³)   (Tüm çiftler arası 3 iç içe döngü)",
        ]
        self.analysis_text.insert(tk.END, "\n".join(lines))

    def _refresh_routing_table_view(self):
        for item in self.rt_tree.get_children():
            self.rt_tree.delete(item)
        router = self.router_map.get(self.inspect_router_var.get())
        if router is None:
            return
        for entry in router.routing_table:
            nh = entry.next_hop if entry.next_hop is not None else "Doğrudan"
            self.rt_tree.insert(
                "", tk.END, values=(entry.network, entry.subnet_mask, entry.interface_name, nh, entry.metric, entry.protocol)
            )

    # --- Gerçek Paket İletim Simülasyonu ve Zarf Animasyonu ---
    def _on_packet_event(self, device, interface, event_type, detail, _frame=None):
        if_name = interface.name if interface is not None else "-"
        self.packet_logs.append(f"[{device.name}:{if_name}] ({event_type}) {detail}")

    def simulate_packet_delivery(self):
        self.calculate_and_compare()
        src = self.src_var.get()
        dst = self.dst_var.get()
        if src == dst:
            messagebox.showinfo("Bilgi", "Lütfen kaynak ve hedef için iki farklı Router seçin.")
            return

        src_pc = self.clients[src]
        dst_pc = self.clients[dst]
        dst_ip = dst_pc.get_interface("eth0").ip_address
        payload = self.payload_var.get() or "Test Verisi"

        self.packet_logs.clear()
        dst_pc.received_packets.clear()

        src_pc.send_unicast(dst_ip, payload)
        all_devices = list(self.routers) + list(self.clients.values())

        ticks = 0
        for _ in range(60):
            processed = sum(d.on_update() for d in all_devices)
            ticks += 1
            if processed == 0:
                break

        self.sim_log.delete("1.0", tk.END)
        self.sim_log.insert(
            tk.END,
            f"=== PAKET İLETİMİ: {src_pc.name} -> {dst_pc.name} ({dst_ip}) ===\n"
            f"Algoritma: {self.active_algorithm.get()} | Süre: {ticks} Simülasyon Turu\n"
            + "-" * 60
            + "\n",
        )
        for line in self.packet_logs:
            self.sim_log.insert(tk.END, line + "\n")

        if dst_pc.received_packets:
            pkt = dst_pc.received_packets[-1]
            hops = 64 - pkt.ttl
            self.sim_log.insert(
                tk.END,
                f"\n✔ TESLİM EDİLDİ! (Kalan TTL={pkt.ttl}, Geçilen Router={hops} Hop, Mesaj='{pkt.payload}')\n",
            )
            self.status_var.set(f"Paket {src_pc.name} -> {dst_pc.name} hedefine {hops} Router üzerinden başarıyla ulaştı!")
            self._animate_envelope(src, dst, self.highlighted_path)
        else:
            self.sim_log.insert(tk.END, "\n✘ PAKET ULAŞAMADI (Rota bulunamadı veya kablo kopuk).\n")
            self.status_var.set("Paket hedefe ulaşamadı!")

        self.notebook.select(2)

    def _animate_envelope(self, src_name: str, dst_name: str, path: list):
        if len(path) < 2:
            return

        # PC_Kaynak -> R_src -> ... -> R_dst -> PC_Hedef koordinatları
        sx, sy = self.positions[src_name]
        sdx, sdy = self.pc_offsets[src_name]
        ex, ey = self.positions[dst_name]
        edx, edy = self.pc_offsets[dst_name]

        nodes_xy = [(sx + sdx, sy + sdy)]
        for rname in path:
            nodes_xy.append(tuple(self.positions[rname]))
        nodes_xy.append((ex + edx, ey + edy))

        waypoints = []
        for idx in range(len(nodes_xy) - 1):
            x1, y1 = nodes_xy[idx]
            x2, y2 = nodes_xy[idx + 1]
            steps = 14
            for s in range(steps):
                t = s / steps
                waypoints.append((x1 + (x2 - x1) * t, y1 + (y2 - y1) * t))
        waypoints.append(nodes_xy[-1])

        # Packet Tracer sarı zarf (PDU) ikonu
        env_rect = self.canvas.create_rectangle(0, 0, 0, 0, fill="#fde047", outline="#a16207", width=2)
        env_flap = self.canvas.create_line(0, 0, 0, 0, 0, 0, fill="#a16207", width=1.5)

        def step_anim(i=0):
            if i >= len(waypoints):
                self.canvas.delete(env_rect)
                self.canvas.delete(env_flap)
                return
            x, y = waypoints[i]
            self.canvas.coords(env_rect, x - 12, y - 8, x + 12, y + 8)
            self.canvas.coords(env_flap, x - 12, y - 8, x, y + 1, x + 12, y - 8)
            self.root.after(22, lambda: step_anim(i + 1))

        step_anim()

    # --- Cisco Packet Tracer Tarzı Harita Çizimi ---
    def _draw_grid(self):
        w = max(self.canvas.winfo_width(), 800)
        h = max(self.canvas.winfo_height(), 600)
        step = 32
        for x in range(0, w, step):
            self.canvas.create_line(x, 0, x, h, fill="#f1f5f9")
        for y in range(0, h, step):
            self.canvas.create_line(0, y, w, y, fill="#f1f5f9")

    def _draw_router_icon(self, x: float, y: float, name: str, role: str):
        """Klasik Cisco Packet Tracer mavi silindirik Router ikonu."""
        if role == "SRC":
            top_c, body_c, border_c = "#0284c7", "#0369a1", "#0c4a6e"
        elif role == "DST":
            top_c, body_c, border_c = "#16a34a", "#15803d", "#14532d"
        elif role == "SELECTED":
            top_c, body_c, border_c = "#2563eb", "#1d4ed8", "#f59e0b"
        elif role == "PATH":
            top_c, body_c, border_c = "#0d9488", "#0f766e", "#134e4a"
        else:
            top_c, body_c, border_c = "#38bdf8", "#0284c7", "#0369a1"

        rx, ry = 26, 11
        h_body = 16

        # Alt silindir gövdesi
        self.canvas.create_oval(x - rx, y + h_body - ry, x + rx, y + h_body + ry, fill=body_c, outline=border_c, width=2)
        self.canvas.create_rectangle(x - rx, y, x + rx, y + h_body, fill=body_c, outline="")
        self.canvas.create_line(x - rx, y, x - rx, y + h_body, fill=border_c, width=2)
        self.canvas.create_line(x + rx, y, x + rx, y + h_body, fill=border_c, width=2)

        # Üst kapak
        self.canvas.create_oval(x - rx, y - ry, x + rx, y + ry, fill=top_c, outline=border_c, width=2)

        # Klasik 4 yönlü beyaz Router okları
        self.canvas.create_line(x - 12, y, x + 12, y, fill="#ffffff", width=1.8, arrow=tk.BOTH, arrowshape=(5, 6, 3))
        self.canvas.create_line(x, y - 6, x, y + 6, fill="#ffffff", width=1.8, arrow=tk.BOTH, arrowshape=(4, 5, 2.5))

        # İsim etiketi (silindirin altında)
        self.canvas.create_text(x, y + h_body + ry + 11, text=name, fill="#0f172a", font=("Segoe UI", 10, "bold"))

    def _draw_pc_icon(self, x: float, y: float, pc_name: str, ip_addr: str):
        """Klasik Packet Tracer Masaüstü PC (Monitör + Stand) ikonu."""
        # Monitör çerçevesi ve ekranı
        self.canvas.create_rectangle(x - 16, y - 13, x + 16, y + 8, fill="#334155", outline="#0f172a", width=1.5)
        self.canvas.create_rectangle(x - 13, y - 10, x + 13, y + 5, fill="#bae6fd", outline="")
        # Ayak
        self.canvas.create_rectangle(x - 4, y + 8, x + 4, y + 13, fill="#475569", outline="")
        self.canvas.create_rectangle(x - 11, y + 13, x + 11, y + 16, fill="#334155", outline="")
        # Etiket
        self.canvas.create_text(x, y + 25, text=f"{pc_name} ({ip_addr})", fill="#475569", font=("Consolas", 8))

    def _draw_link_led(self, x1: float, y1: float, x2: float, y2: float, dist_from_start: float = 34):
        """Packet Tracer kablo ucu yeşil link ışığı."""
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1:
            return
        ux, uy = dx / length, dy / length
        lx, ly = x1 + ux * dist_from_start, y1 + uy * dist_from_start
        self.canvas.create_oval(lx - 4, ly - 4, lx + 4, ly + 4, fill="#22c55e", outline="#14532d", width=1)

    def _draw_workspace(self):
        self.canvas.delete("all")
        self._draw_grid()

        # Üst Sol Lejant
        lx = 14
        for cat, st in CABLE_STYLE.items():
            self.canvas.create_line(lx, 16, lx + 20, 16, fill=st["color"], width=2.5, dash=st["dash"])
            self.canvas.create_text(lx + 24, 16, text=st["label"], anchor="w", fill="#334155", font=("Segoe UI", 8))
            lx += 132

        path_edges = set()
        for idx in range(len(self.highlighted_path) - 1):
            path_edges.add(frozenset((self.highlighted_path[idx], self.highlighted_path[idx + 1])))

        # 1. PC <-> Router yerel ağ kabloları
        for r in self.routers:
            name = r.name
            rx, ry = self.positions[name]
            dx, dy = self.pc_offsets[name]
            px, py = rx + dx, ry + dy
            self.canvas.create_line(rx, ry + 8, px, py, fill="#64748b", width=1.8)
            self._draw_link_led(rx, ry + 8, px, py, dist_from_start=32)

        # 2. Router <-> Router ana omurga kabloları
        for rec in self.link_records:
            a, b = rec["r1"], rec["r2"]
            iface = rec["if1"]
            if not iface.oper_up or iface.peer is None:
                continue

            x1, y1 = self.positions[a]
            x2, y2 = self.positions[b]
            is_path = frozenset((a, b)) in path_edges

            cat = get_cable_category(iface.cable_type or "CAT6")
            st = CABLE_STYLE.get(cat, CABLE_STYLE["COPPER"])

            if is_path:
                self.canvas.create_line(x1, y1 + 8, x2, y2 + 8, fill="#86efac", width=10)
                self.canvas.create_line(x1, y1 + 8, x2, y2 + 8, fill="#16a34a", width=4)
            else:
                self.canvas.create_line(x1, y1 + 8, x2, y2 + 8, fill=st["color"], width=2.4, dash=st["dash"])

            # Kablonun iki ucuna Packet Tracer yeşil LED ışığı
            self._draw_link_led(x1, y1 + 8, x2, y2 + 8, 34)
            self._draw_link_led(x2, y2 + 8, x1, y1 + 8, 34)

            # Ortada kablo etiketi
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2 + 8
            lbl = f"{iface.cable_type} ({int(iface.distance)}m)\nMaliyet: {iface.cost}"
            bg = "#dcfce7" if is_path else "#ffffff"
            bd = "#16a34a" if is_path else "#94a3b8"
            fg = "#14532d" if is_path else "#0f172a"

            self.canvas.create_rectangle(mx - 62, my - 17, mx + 62, my + 17, fill=bg, outline=bd, width=1.2)
            self.canvas.create_text(mx, my, text=lbl, fill=fg, font=("Consolas", 8, "bold"), justify=tk.CENTER)

        # 3. PC ve Router İkonlarını Çiz
        src = self.src_var.get()
        dst = self.dst_var.get()
        for r in self.routers:
            name = r.name
            rx, ry = self.positions[name]
            dx, dy = self.pc_offsets[name]
            pc = self.clients[name]
            pc_ip = pc.get_interface("eth0").ip_address
            self._draw_pc_icon(rx + dx, ry + dy, pc.name, pc_ip)

            if name == self.pending_connect_src:
                role = "SELECTED"
            elif name == src:
                role = "SRC"
            elif name == dst:
                role = "DST"
            elif name in self.highlighted_path:
                role = "PATH"
            else:
                role = "NORMAL"

            self._draw_router_icon(rx, ry, name, role)

    # --- Fare Etkileşimleri (Seç/Taşı, Kablo Çek, Kablo Kes) ---
    def _find_router_at(self, x: float, y: float):
        for name, (rx, ry) in self.positions.items():
            if math.hypot(x - rx, y - (ry + 6)) <= 32:
                return name
        return None

    def _point_to_segment_distance(self, px, py, x1, y1, x2, y2) -> float:
        dx, dy = x2 - x1, y2 - y1
        if dx == 0 and dy == 0:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
        proj_x, proj_y = x1 + t * dx, y1 + t * dy
        return math.hypot(px - proj_x, py - proj_y)

    def _find_link_at(self, x: float, y: float):
        for rec in self.link_records:
            x1, y1 = self.positions[rec["r1"]]
            x2, y2 = self.positions[rec["r2"]]
            # Ortadaki etiket kutusu veya kablo çizgisi yakınına tıklandı mı?
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2 + 8
            if abs(x - mx) <= 64 and abs(y - my) <= 20:
                return rec
            if self._point_to_segment_distance(x, y, x1, y1 + 8, x2, y2 + 8) <= 10:
                return rec
        return None

    def _on_canvas_click(self, event):
        mode = self.tool_mode.get()

        if mode == "SELECT":
            hit = self._find_router_at(event.x, event.y)
            if hit:
                self.dragging_node = hit
                self.selected_router_name = hit
                self.inspect_router_var.set(hit)
                self._refresh_routing_table_view()
                self.status_var.set(f"{hit} seçildi (sağdaki 'Routing Table' sekmesinden tablosunu görebilirsiniz).")

        elif mode == "CONNECT":
            hit = self._find_router_at(event.x, event.y)
            if not hit:
                return
            if self.pending_connect_src is None:
                self.pending_connect_src = hit
                self.status_var.set(f"1. Router seçildi ({hit}). Şimdi bağlamak istediğiniz 2. Router'a tıklayın...")
                self._draw_workspace()
            else:
                src_r = self.pending_connect_src
                self.pending_connect_src = None
                ctype = self.cable_var.get()
                try:
                    dist = float(self.distance_var.get())
                    self._connect_routers(src_r, hit, ctype, dist)
                except ValueError as exc:
                    messagebox.showerror("Kablo / Mesafe Hatası", str(exc))
                    self._draw_workspace()
                    return
                self.status_var.set(f"{src_r} ── {hit} arasına {ctype} ({int(dist)}m) kablo bağlandı ve yollar güncellendi!")
                self.calculate_and_compare()

        elif mode == "DELETE_LINK":
            rec = self._find_link_at(event.x, event.y)
            if rec is not None:
                a, b = rec["r1"], rec["r2"]
                self._disconnect_link_record(rec)
                self.status_var.set(f"{a} ── {b} kablosu kesildi! Alternatif en kısa yol yeniden hesaplandı.")
                self.calculate_and_compare()

    def _on_canvas_drag(self, event):
        if self.tool_mode.get() == "SELECT" and self.dragging_node is not None:
            w = max(self.canvas.winfo_width(), 300)
            h = max(self.canvas.winfo_height(), 300)
            nx = min(max(event.x, 45), w - 45)
            ny = min(max(event.y, 45), h - 45)
            self.positions[self.dragging_node] = [nx, ny]
            self._draw_workspace()

    def _on_canvas_release(self, _event):
        self.dragging_node = None


def launch_gui():
    root = tk.Tk()
    PacketTracerStyleGUI(root)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()
