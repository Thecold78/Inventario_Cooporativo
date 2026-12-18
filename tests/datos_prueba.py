"""Genera bajadas FICTICIAS con el mismo formato que las reales (para las pruebas).

Uso:  python tests/datos_prueba.py <carpeta_destino>
"""
import csv, random, sys
from datetime import datetime, timedelta
from pathlib import Path
import openpyxl

random.seed(7)
hoy = datetime.now().replace(second=0, microsecond=0)
RAW = None


CABECERAS = {
    "Vcenter": ["VM", "Powerstate", "PowerOn", "Template", "SRM Placeholder", "DNS Name", "Primary IP Address", "Cluster", "Host",
                "Datacenter", "OS according to the VMware Tools", "SMBIOS UUID", "Annotation", "Job BKP"],
    "Active_Directory": ["Name", "Description", "OperatingSystem", "OperatingSystemVersion", "LastLogonDate", "Enabled", "OU"],
    "SentinelOne": ["Endpoint Name", "Site", "Group", "Domain", "Serial Number", "Last Active", "Device Type", "Model Name",
                    "OS", "OS Version", "Last Reported IP", "Agent Version", "Management Connectivity", "Network Status",
                    "Update Status", "Is Uninstalled", "Decommissioned at", "Agent UUID", "Last Logged In User"],
    "PatchManager": ["Nombre del equipo", "Nombre del dominio", "Sistema operativo", "Estado del agente",
                     "Hora del último contacto", "Versión del agente", "Oficina remota", "Dirección IP"],
    "nagios": ["sitealias", "host_state", "host", "host_icons", "num_services_ok", "num_services_warn",
               "num_services_unknown", "num_services_crit", "num_services_pending"],
}


def cab(nombre):
    return CABECERAS[nombre]


def escribir(nombre, enc, filas, bom=False):
    with open(RAW / nombre, "w", encoding="utf-8-sig" if bom else "utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(enc)
        for f in filas:
            w.writerow([f.get(c, "") for c in enc])


ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
def f_es(d): return f"{ES[d.month-1]}. {d.day:02d}, {d.year} {d.strftime('%I:%M')} {'a. m.' if d.hour < 12 else 'p. m.'}"
def f_en(d): return d.strftime("%b %d, %Y %I:%M:%S %p")
def f_ad(d): return f"{d.day}/{d.month}/{d.year} {d.hour}:{d.minute:02d}"
def hace(dias): return hoy - timedelta(days=dias, minutes=random.randint(0, 900))
def uuid(): return "42" + "".join(random.choice("0123456789abcdef") for _ in range(30))
def fmt_uuid(u): return f"{u[:8]}-{u[8:12]}-{u[12:16]}-{u[16:20]}-{u[20:]}"
def s1_serial(u): return "VMware-" + " ".join(u[i:i+2] for i in range(0, 16, 2)) + "-" + " ".join(u[i:i+2] for i in range(16, 32, 2))

def generar(raw):
    global RAW
    RAW = Path(raw)
    RAW.mkdir(parents=True, exist_ok=True)
    random.seed(7)
    _rnd_po = random.Random(1)
    # Servidores virtuales
    srv = []
    for i in range(1, 71):
        linux = i % 5 == 0
        srv.append({"n": f"SRVDEMO{i:02d}", "linux": linux, "uuid": uuid(),
                    "so": "Red Hat Enterprise Linux 8 (64-bit)" if linux else random.choice(["Windows Server 2019 Standard", "Windows Server 2022 Standard"]),
                    "ip": f"192.168.50.{i}"})
    fisicos = [{"n": f"FISDEMO{i}", "so": "Windows Server 2016 Standard", "ip": f"192.168.60.{i}"} for i in range(1, 6)]
    pcs = [{"n": f"DEMO{i:05d}X-{random.choice(['U', 'NV'])}", "serie": f"DEMO{i:05d}X",
            "so": random.choice(["Windows 11 Pro", "Windows 10 Pro"]), "ip": f"10.10.{i // 200}.{i % 200 + 10}"} for i in range(1, 181)]

    # vCenter
    enc = cab("Vcenter")
    filas = []
    for s in srv:
        ps = "poweredOn" if random.random() > .05 else "poweredOff"
        po = hoy - timedelta(days=_rnd_po.randint(1, 400))   # RNG aparte: no altera el resto de los datos
        filas.append({"VM": s["n"], "Powerstate": ps, "PowerOn": po.strftime("%Y/%m/%d %H:%M:%S"), "Template": "False",
                      "SRM Placeholder": "False", "DNS Name": "" if s["n"] == "SRVDEMO07" else s["n"].lower() + ".demo.local",
                      "Primary IP Address": s["ip"], "Cluster": "CLUSTER_DEMO", "Host": "esx01.demo.local", "Datacenter": "DC_DEMO",
                      "OS according to the VMware Tools": s["so"], "SMBIOS UUID": fmt_uuid(s["uuid"]), "Annotation": "Servidor de prueba",
                      "Job BKP": "JOB_DEMO" if random.random() > .2 else ""})
    filas.append({"VM": "PLANTILLA_W2022", "Template": "True", "SRM Placeholder": "False", "Powerstate": "poweredOff"})
    filas.append({"VM": "srvdemo02_Old", "Powerstate": "poweredOff", "PowerOn": "2026/01/10 10:00:00", "Template": "False", "SRM Placeholder": "False",
                  "DNS Name": "srvdemo02.demo.local", "Cluster": "CLUSTER_DEMO",
                  "OS according to the VMware Tools": "Windows Server 2019 Standard",
                  "SMBIOS UUID": "4211aaaa-bbbb-cccc-dddd-eeeeffff0002"})
    filas.append({"VM": "PREPRODDEMO", "Powerstate": "poweredOn", "PowerOn": "2026/11/01 10:00:00", "Template": "False",
                  "SRM Placeholder": "False", "DNS Name": "srvdemo03.demo.local", "Cluster": "CLUSTER_DEMO",
                  "OS according to the VMware Tools": "Windows Server 2019 Standard",
                  "SMBIOS UUID": "4211aaaa-bbbb-cccc-dddd-eeeeffff0003"})
    filas.append({"VM": "VCSADEMO", "Powerstate": "poweredOn", "Template": "False", "SRM Placeholder": "False",   # appliance
                  "DNS Name": "vcsademo.demo.local", "Primary IP Address": "192.168.50.200", "Cluster": "CLUSTER_DEMO",
                  "OS according to the VMware Tools": "VMware Photon OS (64-bit)",
                  "SMBIOS UUID": "4211aaaa-bbbb-cccc-dddd-eeeeffff0001"})
    escribir("Vcenter - copia.csv", enc, filas, bom=True)

    # Active Directory (sólo Windows)
    enc = cab("Active_Directory")
    filas = []
    for s in [s for s in srv if not s["linux"]] + fisicos:
        filas.append({"Name": s["n"], "OperatingSystem": s["so"], "OperatingSystemVersion": "10.0 (20348)",
                      "LastLogonDate": f_ad(hace(random.randint(0, 6))), "Enabled": "True", "OU": "OU=Servidores,DC=demo,DC=local"})
    for p in pcs:
        viejo = random.random() < .08
        filas.append({"Name": p["n"], "OperatingSystem": p["so"], "OperatingSystemVersion": "10.0 (26100)",
                      "LastLogonDate": f_ad(hace(random.randint(120, 400) if viejo else random.randint(0, 20))),
                      "Enabled": "False" if random.random() < .04 else "True",
                      "OU": f"OU={random.choice(['PC_Demo', 'PC_Notebook_Demo'])},DC=demo,DC=local"})
    filas.append({"Name": "STOCKDEMO01", "OperatingSystem": "Windows 11 Pro", "LastLogonDate": f_ad(hace(2)),   # en stock
                  "Enabled": "True", "OU": "OU=Sin_Asignar,OU=PC_Demo,DC=demo,DC=local"})
    filas.append({"Name": "STOCKDEMO02", "OperatingSystem": "Windows 11 Pro", "LastLogonDate": "",
                  "Enabled": "True", "OU": "OU=Sin_Asignar,OU=PC_Demo,DC=demo,DC=local"})
    filas.append({"Name": "LNXDEMO01", "OperatingSystem": "", "LastLogonDate": "", "Enabled": "True",   # Linux unido a AD, sin SO
                  "OU": "OU=Linux,OU=Server_Sucursales,DC=demo,DC=local"})
    viejo = pcs[19]["serie"] + "-F"   # equipo físico reinstalado: el nombre viejo sigue en AD y Patch
    filas.append({"Name": viejo, "OperatingSystem": "Windows 10 Pro", "LastLogonDate": f_ad(hoy - timedelta(days=200)),
                  "Enabled": "True", "OU": "OU=PC_Demo,DC=demo,DC=local"})
    escribir("Active_Directory - copia.csv", enc, filas, bom=True)

    # SentinelOne
    enc = cab("SentinelOne")
    filas = []
    def s1row(nombre, so, ip, tipo, serie, dias, dominio="DEMO"):
        return {"Endpoint Name": nombre, "Site": "Default site", "Group": "Server_Gr" if tipo == "server" else "Pc_Gr",
                "Domain": dominio, "Serial Number": serie, "Last Active": f_en(hace(dias)), "Device Type": tipo,
                "Model Name": "VMware, Inc. - VMware7,1" if serie.startswith("VMware") else "Equipo de prueba",
                "OS": "Windows", "OS Version": so, "Last Reported IP": ip, "Agent Version": "25.2.6.442",
                "Management Connectivity": "Online", "Network Status": "Connected", "Update Status": "Up to date",
                "Is Uninstalled": "No", "Decommissioned at": "N/A", "Agent UUID": uuid(),
                "Last Logged In User": "DEMO\\usuario." + nombre.lower()[-3:]}
    for s in srv:
        if random.random() < .9:
            nombre = s["n"].lower() if s["n"] != "SRVDEMO12" else "srvdemo12-nuevo"   # renombrado: cruza por UUID
            filas.append(s1row(nombre, s["so"], s["ip"], "server", s1_serial(s["uuid"]), random.randint(0, 3)))
    for p in pcs:
        if random.random() < .93:
            filas.append(s1row(p["n"], p["so"], p["ip"], random.choice(["laptop", "desktop"]), p["serie"], random.randint(0, 45)))
    filas.append(s1row(pcs[3]["n"], pcs[3]["so"], pcs[3]["ip"], "desktop", pcs[3]["serie"], 60))      # duplicado
    filas.append(s1row("DEMO00009X-OLD", pcs[8]["so"], pcs[8]["ip"], "desktop", pcs[8]["serie"], 90))   # misma serie, otro nombre
    filas.append(s1row("PC-INVITADO-01", "Windows 11 Pro", "10.10.9.9", "laptop", "INV0001", 2, "WORKGROUP"))  # fuera de inventario
    filas.append(s1row("STOCKDEMO01", "Windows 11 Pro", "10.10.9.50", "desktop", "STK0001", 1))   # en OU sin asignar pero en uso
    filas.append(s1row("STOCKDEMO02", "Windows 11 Pro", "10.10.9.51", "desktop", "STK0002", 40))  # en stock de verdad
    for i in range(1, 11):   # equipos de otro dominio (fuera de dominio)
        filas.append(s1row(f"FACDEMO{i:02d}", "Windows 10 Pro", f"10.20.0.{i}", "desktop", f"FAC{i:04d}", 1, "FACTURACION"))
    escribir("SentinelOne - copia.csv", enc, filas)

    # Patch Manager
    enc = cab("PatchManager")
    filas = []
    for s in [s for s in srv if not s["linux"]] + fisicos + pcs:
        if random.random() < .88:
            filas.append({"Nombre del equipo": s["n"], "Nombre del dominio": "DEMO", "Sistema operativo": s["so"],
                          "Estado del agente": "Instalado satisfactoriamente" if random.random() > .04 else "No se pudo instalar",
                          "Hora del último contacto": f_es(hace(random.randint(0, 40))), "Versión del agente": "11.4",
                          "Oficina remota": "Oficina_Demo", "Dirección IP": s["ip"]})
    filas.append(dict(filas[5]))  # duplicado
    filas.append({"Nombre del equipo": pcs[19]["serie"] + "-F", "Nombre del dominio": "DEMO", "Sistema operativo": "Windows 10 Pro",
                  "Estado del agente": "Instalado satisfactoriamente", "Hora del último contacto": f_es(hoy - timedelta(days=150)),
                  "Oficina remota": "Oficina_Demo", "Dirección IP": "10.10.0.99"})
    for i in range(1, 6):   # otro dominio, sólo 5 de 10 con parches
        filas.append({"Nombre del equipo": f"FACDEMO{i:02d}", "Nombre del dominio": "FACTURACION", "Sistema operativo": "Windows 10 Pro",
                      "Estado del agente": "Instalado satisfactoriamente", "Hora del último contacto": f_es(hace(1)),
                      "Oficina remota": "Oficina_Fact", "Dirección IP": f"10.20.0.{i}"})
    escribir("PatchManager - copia.csv", enc, filas)

    # Nagios (sólo servidores + equipos de red)
    enc = cab("nagios")
    filas = []
    for s in srv + fisicos:
        if random.random() < .8:
            filas.append({"sitealias": "Local site demo", "host_state": "UP" if random.random() > .06 else "DOWN",
                          "host": s["n"].lower() + ".demo.local", "num_services_ok": random.randint(1, 12),
                          "num_services_warn": 0, "num_services_unknown": 0, "num_services_crit": random.choice([0, 0, 0, 1]), "num_services_pending": 0})
    for i in range(2):   # el mismo host repetido (una fila por alerta)
        filas.append({"sitealias": "Local site demo", "host_state": "UP", "host": "srvdemo01.demo.local",
                      "num_services_ok": 5, "num_services_crit": 2})
    filas.append({"sitealias": "Local site demo", "host_state": "UP", "host": "vcsademo.demo.local", "num_services_ok": 4})
    for sw in ["swcore01", "swcore02", "fwdemo01"]:
        filas.append({"sitealias": "Local site demo", "host_state": "UP", "host": sw + ".demo.local", "num_services_ok": 3})
    escribir("nagios - copia.csv", enc, filas)

    # Veeam - reporte Protected VMs (mismo armado: hojas, secciones, encabezados repetidos)
    wb = openpyxl.Workbook()
    ws1 = wb.active; ws1.title = "Sheet1"
    ws1["B3"] = "Protected VMs"; ws1["B5"] = "Description"; ws1["B8"] = "Reporte de prueba"; ws1["B12"] = "Scope:"; ws1["C12"] = "Virtual Infrastructure"
    ws2 = wb.create_sheet("Sheet2"); ws3 = wb.create_sheet("Sheet3")
    ws2["B3"] = "Details   "; ws2["B6"] = "Protected VMs (VMware)"
    ws3["B3"] = "Unprotected VMs (VMware)"
    r2, r3 = 7, 4
    random.shuffle(srv)
    prot, desact, nobk = srv[:52], srv[52:58], srv[58:63]   # el resto no figura en Veeam
    for status, grupo in (("Success", prot[:46]), ("Failed", prot[46:])):
        ws2.cell(r2, 2, "Location: demo-vc.demo.local>esx01.demo.local"); r2 += 1
        for i, h in enumerate(["VM Name", "Protection Type", "Job Name", "Available Restore Points", "Oldest Restore Point", "Latest Restore Point"]):
            ws2.cell(r2, 2 + i, h)
        r2 += 1; ws2.cell(r2, 2, f"Status: {status}"); r2 += 2
        for s in grupo:
            for tipo in ("Backup", "Backup copy"):
                for i, v in enumerate([s["n"], tipo, f"JOB_DEMO_{tipo.replace(' ', '_')}", 11, hace(10), hace(0)]):
                    ws2.cell(r2, 2 + i, v)
                r2 += 1
    ws3.cell(r3, 2, "Location: demo-vc.demo.local>esx01.demo.local"); r3 += 2
    for i, h in enumerate(["VM Name", "", "VM Creation Date", "Creator", "VM Size (GB)", "Available Restore Points", "Latest Restore Point"]):
        if h: ws3.cell(r3, 2 + i, h)
    r3 += 1
    for motivo, grupo in (("Last backup more than 24 hours ago", desact), ("No Backup", nobk)):
        ws3.cell(r3, 2, f"Unprotected Time: {motivo}"); r3 += 2
        for s in grupo:
            vals = [s["n"], None, "Not defined", "Not defined", 100, 2 if motivo.startswith("Last") else "-", hace(3) if motivo.startswith("Last") else "-"]
            for i, v in enumerate(vals):
                if v is not None: ws3.cell(r3, 2 + i, v)
            r3 += 1
    wb.save(RAW / "Protected_VMs.xlsx")
    return sorted(p.name for p in RAW.iterdir())


def _cabecera_reporte(ws, titulo, periodo, aviso=None):
    if aviso:
        ws["B2"] = aviso
    ws["B3"] = titulo; ws["B5"] = "Description"; ws["B6"] = "Reporte de prueba"; ws["B8"] = "Report Parameters"
    ws["B9"] = "Scope:"; ws["C9"] = "Backup Infrastructure"; ws["B10"] = "Interval:"; ws["C10"] = periodo; ws["B12"] = "Summary"


def generar_historia(raw, vms, vm_falla, proxy, vacio=False):
    """Reportes de historia de Veeam ONE ficticios, con el armado real: hoja 1 con parámetros y resumen,
    hoja 2 con 'Details' (Workload Protection / Agent); Job History agrupado por servidor y job con encabezados repetidos."""
    raw = Path(raw)
    raw.mkdir(parents=True, exist_ok=True)
    periodo = f"Past 30 days ({(hoy - timedelta(days=30)):%m/%d/%Y} - {hoy:%m/%d/%Y})"
    aviso = "The report data might be outdated for the following backup servers: demo-backup.\nReview the triggered alarms to narrow down the issue." if vacio else None
    dias = range(9, -1, -1)
    # Workload Protection History
    wb = openpyxl.Workbook(); ws1 = wb.active; _cabecera_reporte(ws1, "Workload Protection History", periodo, aviso)
    ws2 = wb.create_sheet(); ws2["B2"] = "Details"
    if vacio:
        ws2["B3"] = "No data available"
    else:
        enc = ["Object Name", "Platform", "Job Name", "Job Type", "Backup Server", "Start Time", "Finish Time", "Duration",
               "Backup Status", "Failure Reason", "Data Transferred, GB", "Actual Total Backup Size, GB", "# of Restore Points"]
        for i, h in enumerate(enc):
            ws2.cell(4, 2 + i, h)
        r = 5
        for d in dias:
            for vm in vms:
                ini = (hoy - timedelta(days=d)).replace(hour=1, minute=30, second=0, microsecond=0)
                falla = vm == vm_falla and d <= 3
                vals = [vm, "VMware", "JOB_DEMO_Backup", "Backup", "demo-backup", ini, ini + timedelta(minutes=20), "00:20:00",
                        "Failed" if falla else "Success", "Error de prueba: snapshot" if falla else None, 1.5, 40.2, 11]
                for i, v in enumerate(vals):
                    if v is not None: ws2.cell(r, 2 + i, v)
                r += 1
    wb.save(raw / "Workload_Protection_History.xlsx")
    # Job History (agrupado: servidor, job, encabezado repetido, filas)
    wb = openpyxl.Workbook(); ws = wb.active; _cabecera_reporte(ws, "Job History", periodo, aviso)
    ws["B14"] = "Details"; r = 16
    if not vacio:
        for job in ("JOB_DEMO_Backup", "JOB_DEMO_Backup_copy"):
            ws.cell(r, 2, "demo-backup"); r += 1
            ws.cell(r, 2, job); r += 1
            for i, h in enumerate(["Backup Server", "Job Name", "Job Type", "Status", "Objects Processed", "Backup Type",
                                   "Start Time", "Duration", "Transferred (GB)", "Total Backup Size (GB)"]):
                ws.cell(r, 2 + i, h)
            r += 1
            for d in dias:
                ini = (hoy - timedelta(days=d)).replace(hour=1, minute=0, second=0, microsecond=0)
                st = "Warning" if job.endswith("copy") and d == 0 else "Success"
                for i, v in enumerate(["demo-backup", job, "Backup", st, len(vms), "Incremental", ini, "00:45:00", 12.5, 820.0]):
                    ws.cell(r, 2 + i, v)
                r += 1
    wb.save(raw / "Job_History.xlsx")
    # Agent Backup Job and Policy History
    wb = openpyxl.Workbook(); ws1 = wb.active; _cabecera_reporte(ws1, "Agent Backup Job and Policy History", periodo, aviso)
    ws2 = wb.create_sheet(); ws2["B2"] = "Details"
    if vacio:
        ws2["B3"] = "No data available"
    else:
        for i, h in enumerate(["Job/Policy Name", "Computer", "Status", "Start Time", "End Time", "Transferred (GB)"]):
            ws2.cell(4, 2 + i, h)
        r = 5
        for d in dias:
            ini = (hoy - timedelta(days=d)).replace(hour=2, minute=0, second=0, microsecond=0)
            for i, v in enumerate(["AGENT_DEMO_B", proxy, "Success", ini, ini + timedelta(minutes=10), 3.1]):
                ws2.cell(r, 2 + i, v)
            r += 1
    wb.save(raw / "Agent_Backup_Job_and_Policy_History.xlsx")
    # Job History de Microsoft 365: se ignora
    wb = openpyxl.Workbook(); ws = wb.active; _cabecera_reporte(ws, "Job History (Veeam Backup for Microsoft 365)", periodo)
    wb.save(raw / "Job_History_M365.xlsx")


if __name__ == "__main__":
    generar(sys.argv[1])
