"""
Simulador de la API de métricas de SAP Cloud ALM (CALM_METRICS).

Responde en el mismo formato de texto que la API real (format=text, compatible
con Prometheus/OpenMetrics), pero con datos 100 % inventados.

Endpoint:
    GET /api/calm-metrics/v1/metrics?provider=hm&metrics=measure:value&serviceId=...

Proveedores (provider) que simula:
    hm    Health Monitoring: salud de los sistemas (cada 5 minutos)
    rum   Real User Monitoring: peticiones y tiempos de respuesta por canal (por hora)
    idoc  Interfaces IDoc: mensajes por tipo y estado (por hora)
    exm   Exception Monitoring: excepciones por categoría (por hora)

Los valores se leen de escenario.json en cada petición: si cambias ese archivo,
el siguiente scrape ya trae los valores nuevos (no hace falta reiniciar).

Solo usa la biblioteca estándar de Python.
"""

import hashlib
import json
import math
import os
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PUERTO = int(os.environ.get("PUERTO", "8080"))
RUTA_ESCENARIO = os.environ.get(
    "ESCENARIO", os.path.join(os.path.dirname(os.path.abspath(__file__)), "escenario.json")
)
# Si se define, la API exige el encabezado "Authorization: Bearer <token>",
# como la real (que usa OAuth2). Vacío = sin autenticación.
TOKEN = os.environ.get("MOCK_TOKEN", "")

# Sistemas que "reportan" a Cloud ALM. Los serviceId son inventados.
SISTEMAS = {
    "S4D": {"serviceId": "0a1b2c3d-1111-4aaa-8bbb-000000000001", "serviceType": "SAP_S4HANA_OP"},
    "HDB": {"serviceId": "0a1b2c3d-2222-4aaa-8bbb-000000000002", "serviceType": "SAP_HANA_DB"},
    # Métricas internas de Cloud ALM: sus nombres traen guion, igual que en la
    # API real. Si no filtras por serviceId, llegan mezcladas y rompen el scrape.
    "CALM": {"serviceId": "0a1b2c3d-3333-4aaa-8bbb-000000000003", "serviceType": "SAP_CLOUD_ALM"},
}

# Umbrales "de SAP" para el semáforo: (aviso, crítico).
# alto=True: el problema es que el valor suba; alto=False: que baje.
UMBRALES = {
    "dialog_response_time": (2000, 4000, True),
    "os_memory_usage": (85, 95, True),
    "short_dumps": (100, 200, True),
    "filesystem_usage": (95, 99, True),
    "number_range_usage": (95, 100, True),
    "certificate_days_to_expiry": (30, 14, False),
    "hana_memory_usage": (85, 95, True),
}


def leer_escenario():
    with open(RUTA_ESCENARIO, encoding="utf-8") as f:
        return json.load(f)


def ruido(clave, t, amplitud):
    """Ruido determinista: el mismo intervalo siempre da el mismo valor."""
    h = hashlib.sha256(f"{clave}|{t}".encode()).digest()
    u = int.from_bytes(h[:8], "big") / 2**64  # 0..1
    return (u * 2 - 1) * amplitud


def inicio_intervalo(segundos, ahora, retraso):
    """Inicio del intervalo que se entrega, restando el retraso simulado."""
    return int((ahora - retraso) // segundos * segundos)


def estado(metrica, valor):
    aviso, critico, alto = UMBRALES[metrica]
    if alto:
        return "critical" if valor >= critico else "warning" if valor >= aviso else "ok"
    return "critical" if valor <= critico else "warning" if valor <= aviso else "ok"


# ---------------------------------------------------------------- hm (salud)

def series_hm(esc, t):
    """Lista de (sistema, nombre_metrica, etiquetas, valor)."""
    s = []
    servidores = esc["servidores"]
    lento = esc.get("servidor_lento", "")
    factor = float(esc.get("factor_lentitud", 1))
    hora_dia = datetime.fromtimestamp(t, timezone.utc).hour + 1

    for srv in servidores:
        es_lento = srv == lento
        base = 700 * (factor if es_lento else 1)
        s.append(("S4D", "dialog_response_time", {"host": srv},
                  round(base + ruido(srv + "rt", t, base * 0.08), 1)))
        s.append(("S4D", "cpu_utilization", {"host": srv},
                  round(2 + ruido(srv + "cpu", t, 1), 2)))
        s.append(("S4D", "os_memory_usage", {"host": srv},
                  round((91 if es_lento else 58) + ruido(srv + "mem", t, 2), 1)))
        tasa = 10 if es_lento else 1.5
        s.append(("S4D", "short_dumps", {"host": srv},
                  float(int(tasa * hora_dia + abs(ruido(srv + "sd", t // 3600, 2))))))
        # Inconsistencia real: esta métrica trae el servidor en MAYÚSCULAS.
        s.append(("S4D", "workprocess_dialog_busy", {"host": srv.upper()},
                  float(round(4.5 + ruido(srv + "wp", t, 1.5)))))

    for ruta, uso in esc["discos"].items():
        s.append(("S4D", "filesystem_usage", {"path": ruta},
                  round(float(uso) + ruido(ruta, t, 0.1), 1)))
    for objeto, uso in esc["rangos_numeracion"].items():
        s.append(("S4D", "number_range_usage", {"object": objeto}, float(uso)))
    s.append(("S4D", "certificate_days_to_expiry",
              {"certificate": esc.get("certificado", "*.tienda-demo.mx")},
              float(esc["certificado_dias"])))

    s.append(("HDB", "hana_memory_usage", {},
              round(float(esc["hana_memoria"]) + ruido("hana", t, 1.5), 1)))
    for servicio in ["indexserver", "nameserver", "xsengine", "preprocessor"]:
        arriba = servicio not in esc.get("hana_servicios_caidos", [])
        s.append(("HDB", "hana_service_running", {"service": servicio}, 1.0 if arriba else 0.0))

    # Métricas de Cloud ALM con guion en el nombre (no válidas en Prometheus).
    s.append(("CALM", "db-size", {}, 1250.0))
    s.append(("CALM", "api-outbound-volume", {}, 845.0))
    return s


def respuesta_hm(esc, medidas, filtro_id, t, con_tiempo):
    lineas = []
    for sistema, metrica, etiquetas, valor in series_hm(esc, t):
        info = SISTEMAS[sistema]
        if filtro_id and info["serviceId"] != filtro_id:
            continue
        for medida in medidas:
            if medida == "value":
                v = valor
            elif medida in ("okStatus", "warningStatus", "criticalStatus"):
                if metrica not in UMBRALES:
                    continue
                v = 1.0 if estado(metrica, valor) == medida.replace("Status", "") else 0.0
            else:
                continue
            todas = {
                "measure": medida,
                "metricName": metrica,
                "serviceId": info["serviceId"],
                "serviceName": sistema,
                "serviceType": info["serviceType"],
                **etiquetas,
            }
            lineas.append(formatear(f"hm_{metrica}", todas, v, t if con_tiempo else None))
    return lineas


# ------------------------------------------------------ rum, idoc, exm (hora)

def respuesta_horaria(provider, esc, medidas, t, con_tiempo):
    lineas = []
    base = {"serviceId": SISTEMAS["S4D"]["serviceId"], "serviceName": "S4D",
            "serviceType": SISTEMAS["S4D"]["serviceType"]}
    if provider == "rum":
        for canal, (peticiones, ms) in esc["rum"].items():
            for medida in medidas:
                if medida == "counter":
                    v = float(int(peticiones * (1 + ruido(canal, t, 0.1))))
                elif medida == "responseTime":
                    v = round(ms * (1 + ruido(canal + "ms", t, 0.1)), 1)
                else:
                    continue
                lineas.append(formatear(f"rum_{medida}", {**base, "requestType": canal}, v,
                                        t if con_tiempo else None))
    elif provider == "idoc":
        for idoc in esc["idocs"]:
            etiquetas = {**base, "messageType": idoc["tipo"], "direction": idoc["direccion"],
                         "status": idoc["estado"]}
            lineas.append(formatear("idoc_counter", etiquetas, float(idoc["cantidad"]),
                                    t if con_tiempo else None))
    elif provider == "exm":
        for categoria, cantidad in esc["excepciones"].items():
            lineas.append(formatear("exm_counter", {**base, "category": categoria},
                                    float(cantidad), t if con_tiempo else None))
    return lineas


# ------------------------------------------------------------------ formato

def escapar(v):
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def formatear(nombre, etiquetas, valor, t):
    texto = ",".join(f'{k}="{escapar(v)}"' for k, v in etiquetas.items())
    linea = f"{nombre}{{{texto}}} {valor}"
    if t is not None:
        linea += f" {t * 1000}"
    return linea


def con_cabeceras(lineas):
    """Agrega # TYPE una vez por métrica, como la API real."""
    salida, vistos = [], set()
    # Agrupa las líneas de cada métrica (orden estable por nombre).
    lineas = sorted(lineas, key=lambda l: l.split("{", 1)[0])
    for linea in lineas:
        nombre = linea.split("{", 1)[0]
        if nombre not in vistos:
            vistos.add(nombre)
            salida.append(f"# TYPE {nombre} gauge")
        salida.append(linea)
    salida.append("# EOF")
    return "\n".join(salida) + "\n"


# -------------------------------------------------------------- servidor web

class Manejador(BaseHTTPRequestHandler):
    def enviar(self, codigo, cuerpo, tipo="text/plain; charset=utf-8"):
        datos = cuerpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/health"):
            return self.enviar(200, "Simulador de SAP Cloud ALM funcionando. "
                                    "Prueba /api/calm-metrics/v1/metrics?provider=hm"
                                    "&metrics=measure:value&serviceId="
                                    + SISTEMAS["S4D"]["serviceId"] + "\n")
        if url.path != "/api/calm-metrics/v1/metrics":
            return self.enviar(404, "Ruta no encontrada\n")
        if TOKEN and self.headers.get("Authorization", "") != f"Bearer {TOKEN}":
            return self.enviar(401, "No autorizado\n")

        p = {k: v[-1] for k, v in parse_qs(url.query).items()}
        provider = p.get("provider", "")
        if provider not in ("hm", "rum", "idoc", "exm"):
            return self.enviar(400, "Falta provider o no está soportado (hm, rum, idoc, exm)\n")
        if p.get("format", "text") != "text":
            return self.enviar(400, "Este simulador solo entrega format=text\n")
        medidas = [m.split(";")[0].replace("measure:", "").strip()
                   for m in p.get("metrics", "measure:value").split(",") if m.strip()]
        con_tiempo = p.get("preserveTimeStamp", "true").lower() != "false"

        try:
            esc = leer_escenario()
        except (OSError, ValueError) as e:
            return self.enviar(500, f"No se pudo leer escenario.json: {e}\n")

        ahora = time.time()
        if provider == "hm":
            retraso = float(esc.get("retraso_minutos", 0)) * 60
            t = inicio_intervalo(300, ahora, retraso)
            lineas = respuesta_hm(esc, medidas, p.get("serviceId", ""), t, con_tiempo)
        else:
            if p.get("resolution", "H") != "H":
                return self.enviar(400, f"{provider} solo tiene datos por hora: usa resolution=H\n")
            t = inicio_intervalo(3600, ahora, 3600)
            lineas = respuesta_horaria(provider, esc, medidas, t, con_tiempo)

        cuerpo = con_cabeceras(lineas)
        self.send_response(200)
        datos = cuerpo.encode("utf-8")
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("x-total-count", str(len(lineas)))
        self.end_headers()
        self.wfile.write(datos)

    def log_message(self, formato, *args):
        print(f"[mock-sap] {self.address_string()} {formato % args}", flush=True)


if __name__ == "__main__":
    print(f"[mock-sap] escuchando en el puerto {PUERTO}, escenario: {RUTA_ESCENARIO}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PUERTO), Manejador).serve_forever()
