# Ejercicios

Antes de empezar, levanta el laboratorio (`docker compose up -d --build`) y espera unos 10 minutos.

Las consultas de este archivo se escriben en **Grafana → Explore** (http://localhost:3000/explore) o en **Prometheus** (http://localhost:9090). En Explore, cambia el modo a **Code** para pegar la consulta.

Para no repetir una consulta larga, en varios ejercicios se usa este atajo:

```promql
# R = tiempo de respuesta de cada servidor (último valor de los últimos 15 minutos)
last_over_time(sap_calm_hm_dialog_response_time{measure="value"}[15m])
```

Donde veas `R`, pega esa consulta completa.

---

## 1. Recorrer el flujo de los datos

Sigue un dato desde su origen hasta el dashboard.

1. **Fuente.** Abre en el navegador:
   `http://localhost:8080/api/calm-metrics/v1/metrics?provider=hm&format=text&metrics=measure:value&serviceId=0a1b2c3d-1111-4aaa-8bbb-000000000001`
   Busca la línea `hm_dialog_response_time` del servidor `app-c`. Identifica el **nombre**, las **etiquetas**, el **valor** y la **marca de tiempo**.
2. **Recolector.** Abre http://localhost:12345, entra a `prometheus.scrape.sap_salud` y revisa que las 4 consultas estén en *up*.
3. **Almacén.** En http://localhost:9090 ejecuta:
   ```promql
   sap_calm_hm_dialog_response_time{host="app-c"}
   ```
   ¿Qué cambió en el nombre de la métrica? ¿Qué etiquetas nuevas aparecieron? (Pista: revisa la sección `prometheus.relabel` de `alloy/config.alloy`).
4. **Visualización.** Ubica el mismo dato en el dashboard.

**Pregunta:** ¿cuántas series de tiempo hay en total? Prueba `count({__name__=~"sap_calm_.+"})`.

---

## 2. Estadística descriptiva con PromQL

Calcula, sobre los 6 servidores, las medidas del tiempo de respuesta (usa la consulta `R` de arriba):

| Medida | Consulta |
|---|---|
| Media | `avg(R)` |
| Mediana | `quantile(0.5, R)` |
| Desviación estándar | `stddev(R)` |
| Mínimo y máximo | `min(R)` y `max(R)` |

**Preguntas:**
- ¿Por qué la **media** es mucho mayor que la **mediana**? ¿Cuál describe mejor a un servidor “típico”?
- Si mañana te preguntan “¿cuánto tarda SAP en responder?”, ¿qué número darías y por qué?

---

## 3. Detectar la anomalía

### 3.1 Con z-score

```promql
(R - scalar(avg(R))) / scalar(stddev(R))
```

¿Qué servidor tiene un z-score mayor a 2?

### 3.2 Con la regla de Tukey (rango intercuartílico)

Un valor es atípico si es mayor que `Q3 + 1.5 × IQR`, donde `IQR = Q3 − Q1`:

```promql
R > scalar(quantile(0.75, R)) + 1.5 * (scalar(quantile(0.75, R)) - scalar(quantile(0.25, R)))
```

**Preguntas:**
- ¿Las dos técnicas detectan el mismo servidor?
- El z-score usa la media y la desviación estándar, que el propio valor atípico infla. ¿Por qué Tukey es más robusta?
- En la industria casi siempre basta con **comparar contra el grupo** (o contra el mismo servidor la semana pasada). ¿Qué ventaja tiene eso frente a un umbral fijo?

---

## 4. El problema del retraso

1. En Explore, compara estas dos consultas en la misma gráfica (última hora):
   ```promql
   sap_calm_hm_dialog_response_time{measure="value"}
   ```
   ```promql
   last_over_time(sap_calm_hm_dialog_response_time{measure="value"}[15m])
   ```
   ¿Por qué la primera se corta antes de llegar al momento actual? Ahora ejecuta solo la primera en **Prometheus** (http://localhost:9090, pestaña *Table*): ¿qué valor actual te da? Así se vería un panel de “valor actual” en el dashboard: vacío.
2. Abre `mock-sap/escenario.json`, cambia `"retraso_minutos": 5` por `0` y guarda. Espera 10 minutos. ¿Qué pasa con la primera consulta?
3. Regresa el valor a `5`.

**Pregunta:** en la materia, a los datos faltantes se les imputa un valor (por ejemplo, la mediana). Aquí se usa el último valor conocido. ¿Cuándo tiene sentido cada enfoque?

---

## 5. El problema de los nombres con guion

1. Abre `alloy/config.alloy` y, en la consulta `s4d_valor`, **borra** la línea `"__param_serviceId" = ...`.
2. Reinicia Alloy: `docker compose restart alloy`.
3. Espera un minuto y revisa:
   - el dashboard, sección **6. Estado de la integración**: la consulta `s4d_valor` sale en **FALLA**;
   - http://localhost:12345, `prometheus.scrape.sap_salud`: ¿qué error muestra?
4. Abre la URL de la API **sin** `serviceId` y busca las líneas con guion.
5. Vuelve a poner la línea que borraste y reinicia Alloy. Los datos de salud tardan unos 10 minutos en volver (cada reinicio de Alloy se salta los datos con fecha anterior a su arranque).

**Pregunta:** ¿por qué una sola línea mal formada hace que se pierda **toda** la consulta y no solo esa línea?

---

## 6. Datos inconsistentes: normalizar en el recolector

1. Ejecuta:
   ```promql
   count by (host) ({__name__=~"sap_calm_hm_(dialog_response_time|workprocess_dialog_busy)"})
   ```
   ¿Cuántos valores distintos de `host` hay? ¿Por qué el doble de servidores?
2. En `alloy/config.alloy`, quita las `//` de la regla `lowercase` (ejercicio 5 del archivo) y reinicia Alloy.
3. Espera 15 minutos. En Explore, grafica la última hora de:
   ```promql
   sap_calm_hm_workprocess_dialog_busy{measure="value"}
   ```
   Verás que las series en MAYÚSCULAS se cortan y continúan en minúsculas, con el mismo nombre que en las demás métricas.

**Pregunta:** ¿por qué conviene corregir el dato **en el flujo** (Alloy) y no en cada consulta del dashboard?

---

## 7. Provocar incidentes

Edita `mock-sap/escenario.json`, guarda y observa el dashboard (se actualiza cada minuto). Haz un cambio a la vez:

| Cambio | ¿Qué debería pasar? |
|---|---|
| `"/interfase": 99.5` | El disco pasa de amarillo a rojo |
| `"certificado_dias": 10` | El certificado se pone en rojo, en el resumen y en la tabla de alertas |
| `"hana_servicios_caidos": ["xsengine"]` | Servicios HANA arriba: 3 de 4 |
| `"servidor_lento": "app-e"` y `"factor_lentitud": 12` | Otro servidor se dispara en la gráfica de tiempos de respuesta |
| `"SOCIOS_NEGOCIO": 60` | Desaparece una pieza en rojo |

Al terminar, regresa los valores originales (o usa `git checkout mock-sap/escenario.json`).

**Pregunta:** imagina que eres quien opera el sistema. ¿Qué sección del dashboard viste primero en cada caso? ¿Te ayudó a saber **dónde** estaba el problema?

---

## 8. Reto: tu propio panel

Agrega al dashboard un panel nuevo. Ideas:

- **Work processes ocupados por servidor** (`sap_calm_hm_workprocess_dialog_busy`).
- **Uso de CPU por servidor** (`sap_calm_hm_cpu_utilization`).
- **Servidores atípicos según Tukey** (la consulta del ejercicio 3.2) en un panel tipo *Stat* o *Table*.

Pasos: en el dashboard, **Edit → Add → Visualization**, elige la fuente *Prometheus*, escribe la consulta, elige el tipo de gráfica y guarda.

Antes de crearlo, responde: **¿qué pregunta responde tu panel y quién lo va a usar?**
