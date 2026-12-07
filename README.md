# Laboratorio de observabilidad: monitoreo de SAP con Grafana

Laboratorio para aprender **observabilidad** con un caso real de la industria: llevar el monitoreo de sistemas SAP a Grafana **a través de una API**, sin instalar nada en los servidores.

Todo corre en tu computadora con Docker. La API de SAP está **simulada** y todos los datos son **ficticios**.

> Material de apoyo de la conferencia *“Observabilidad con Grafana: de los datos de un sistema a la toma de decisiones”*, materia **Análisis y Exploración de Datos (INC-2505)**.

---

## ¿Qué vas a construir?

```mermaid
flowchart LR
    A["mock-sap<br/>(simula la API de<br/>SAP Cloud ALM)"] -->|"Alloy consulta<br/>la API cada minuto"| B["Grafana Alloy<br/>(recolector)"]
    B -->|"remote write"| C["Prometheus<br/>(guarda las series<br/>de tiempo)"]
    C -->|"PromQL"| D["Grafana<br/>(dashboard)"]
```

| Pieza | Qué hace | En la vida real |
|---|---|---|
| **mock-sap** | Responde como la API de métricas de SAP Cloud ALM, con datos inventados | La API real de SAP Cloud ALM, con autenticación OAuth2 |
| **Grafana Alloy** | Consulta la API, ajusta las etiquetas y manda los datos | Corre dentro de un clúster de Kubernetes (GKE) |
| **Prometheus** | Guarda las métricas con su histórico | Grafana Cloud u otro almacén administrado |
| **Grafana** | Muestra el dashboard | El Grafana de la empresa |

El flujo es el mismo que en producción, pero en pequeño.

---

## Requisitos

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows o macOS) o Docker Engine con Compose (Linux).
- Unos 2 GB de RAM libres.
- Git, para clonar el repositorio (o descarga el ZIP desde GitHub).

## Inicio rápido

```bash
git clone https://github.com/Salva845/observabilidad-sap-lab.git
cd observabilidad-sap-lab
docker compose up -d --build
```

Espera **unos 10 minutos** a que lleguen los primeros datos de salud (los de usuarios y excepciones llegan antes) y abre:

| Herramienta | Dirección | Para qué |
|---|---|---|
| **Grafana** | http://localhost:3000 | El dashboard y Explore. Entras sin usuario; para administrar, usuario `admin` y contraseña `admin` |
| **Prometheus** | http://localhost:9090 | Probar consultas PromQL directo |
| **Alloy** | http://localhost:12345 | Ver si cada consulta a la API funciona |
| **API simulada** | http://localhost:8080 | Ver los datos “crudos” que entrega SAP |

El dashboard **“SAP Cloud ALM - Salud (laboratorio)”** se abre como página de inicio de Grafana.

Para apagar todo:

```bash
docker compose down        # apaga los contenedores
docker compose down -v     # además borra los datos guardados
```

---

## Estructura

```
observabilidad-sap-lab/
├── docker-compose.yml          # Levanta las 4 piezas
├── mock-sap/
│   ├── servidor.py             # Simulador de la API (Python, sin dependencias)
│   ├── escenario.json          # Los valores del sistema simulado: ¡edítalo!
│   └── Dockerfile
├── alloy/
│   └── config.alloy            # Qué consultar a la API y a dónde mandarlo
├── prometheus/
│   └── prometheus.yml
├── grafana/
│   ├── provisioning/           # Fuente de datos y carga automática del dashboard
│   └── dashboards/
│       └── sap-salud.json      # El dashboard
└── EJERCICIOS.md               # Prácticas guiadas
```

---

## ¿Qué simula?

Un sistema **SAP S/4HANA** ficticio (`S4D`) con seis servidores de aplicación (`app-a` a `app-f`) y su base de datos **SAP HANA** (`HDB`). La API entrega:

| Proveedor (`provider`) | Qué es | Cada cuánto |
|---|---|---|
| `hm` | **Health Monitoring**: tiempos de respuesta, memoria, discos, rangos de numeración, certificados, base de datos, y el **semáforo** de SAP (verde, amarillo, rojo) | 5 minutos |
| `rum` | **Real User Monitoring**: peticiones y tiempo de respuesta por canal (RFC, SAP GUI, Fiori, Web Dynpro) | Por hora |
| `idoc` | **Interfaces IDoc**: mensajes por tipo, dirección y estado | Por hora |
| `exm` | **Excepciones** por categoría | Por hora |

Pruébala en el navegador:

```
http://localhost:8080/api/calm-metrics/v1/metrics?provider=hm&format=text&metrics=measure:value&serviceId=0a1b2c3d-1111-4aaa-8bbb-000000000001
```

### Los mismos problemas que la API real

El simulador reproduce a propósito tres problemas que aparecieron en el proyecto real:

1. **Retraso de los datos.** SAP entrega cada dato con 5 a 10 minutos de retraso. Si consultas la métrica tal cual, la gráfica no llega al momento actual y los paneles de “valor actual” salen vacíos. El dashboard usa `last_over_time(...[15m])` para tomar el último valor recibido.
2. **Nombres no válidos.** Sin el filtro `serviceId`, la API mezcla métricas internas de Cloud ALM con guion en el nombre (`hm_db-size`), que Prometheus no acepta: **se pierde toda la consulta**, no solo esa línea.
3. **Datos inconsistentes.** La métrica de *work processes* trae el servidor en MAYÚSCULAS (`APP-C`) y las demás en minúsculas (`app-c`).

### Cambiar el escenario en vivo

Edita `mock-sap/escenario.json` y guarda. En el siguiente minuto el dashboard muestra los valores nuevos, sin reiniciar nada.

| Campo | Qué controla |
|---|---|
| `servidor_lento` y `factor_lentitud` | Qué servidor responde lento y cuántas veces más que los demás |
| `retraso_minutos` | Retraso simulado de los datos de salud (`0` = sin retraso) |
| `discos` | Porcentaje de uso de cada disco |
| `rangos_numeracion` | Porcentaje usado de cada rango de numeración |
| `certificado_dias` | Días para que venza el certificado |
| `hana_memoria`, `hana_servicios_caidos` | Memoria de HANA y servicios caídos (por ejemplo `["xsengine"]`) |
| `rum`, `idocs`, `excepciones` | Datos por hora de usuarios, interfaces y excepciones |

> Si el JSON queda mal escrito (una coma de más, por ejemplo), la API responde error y en el dashboard las consultas salen en **FALLA**. Corrígelo y vuelve en un minuto.

---

## Ejercicios

En [EJERCICIOS.md](EJERCICIOS.md) hay prácticas guiadas, de lo básico a lo avanzado:

1. Recorrer el flujo de los datos
2. Estadística descriptiva con PromQL (media, mediana, desviación estándar)
3. Detectar la anomalía con z-score y con la regla de Tukey
4. El problema del retraso
5. El problema de los nombres con guion
6. Datos inconsistentes: normalizar en el recolector
7. Provocar incidentes y verlos en el dashboard
8. Reto: tu propio panel

---

## De este laboratorio a producción

| En el laboratorio | En producción |
|---|---|
| `mock-sap:8080`, sin autenticación | `https://<region>.alm.cloud.sap`, con OAuth2 (*service key* de SAP BTP) |
| Alloy en un contenedor | Alloy en Kubernetes, con la configuración en un repositorio y las credenciales en *Secrets* |
| Prometheus local | Grafana Cloud u otro almacén |
| Datos inventados | Cientos o miles de series reales |

En `alloy/config.alloy` está comentado el bloque `oauth2` que se usa con la API real.

---

## Problemas comunes

| Síntoma | Qué revisar |
|---|---|
| El dashboard sale vacío | Las métricas de salud tardan **unos 10 minutos** en aparecer después de levantar (o reiniciar) Alloy: Alloy no reenvía datos con fecha anterior a su arranque, y SAP los entrega con 5 a 10 minutos de retraso. Mientras tanto, revisa http://localhost:12345: las 7 consultas deben estar en *up* |
| `port is already allocated` | Otro programa usa el puerto 3000, 8080, 9090 o 12345. Ciérralo o cambia el puerto en `docker-compose.yml` |
| Cambié `config.alloy` y no pasa nada | Reinicia Alloy: `docker compose restart alloy` |
| Avisos `out of order` o `duplicate sample` en los logs de Alloy | Es normal: SAP repite el mismo dato en varias consultas seguidas. Los datos no se pierden |
| Los paneles de usuarios e IDocs tardan | Se consultan cada 5 minutos porque SAP los entrega por hora |

Ver los logs de un servicio: `docker compose logs -f alloy` (o `mock-sap`, `prometheus`, `grafana`).

---

## Aviso

Los nombres de sistemas, servidores, certificados y todos los valores son inventados. No corresponden a ninguna empresa.

Autor: Manuel Salvador Soberanis Gutiérrez.
