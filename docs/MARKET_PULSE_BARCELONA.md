# 📊 Barcelona & Madrid Tech & Data Market Pulse — Empirical Study (N = 247 JDs)

**Fecha de captura:** `2026-11-14`
**Regiones analizadas:** Área Metropolitana de **Barcelona** (`146` JDs) y Comunidad de **Madrid** (`101` JDs)
**Portales agregados:** LinkedIn, Indeed, Glassdoor, Randstad, Robert Walters, Manfred y Tecnoempleo
**Muestra tras deduplicación inter-portal, por URL y huella de cuerpo (`dedupe_job_key` + `body_fingerprint`):** **`247`** descripciones completas de puesto (*Job Descriptions*) en roles de *Data Analyst, Business Intelligence, Analytics Engineering, Supply Chain Analytics & Applied AI*.

---

## 1. Comparativa de Cuota de Mercado: Barcelona vs. Madrid

| Skill / Herramienta | Barcelona (`N = 146`) | Madrid (`N = 101`) |
| :--- | :---: | :---: |
| **SQL** (`T-SQL`, `PL/SQL`, `PostgreSQL`, `SQL Server`) | 61.6% (`90`) | **63.4%** (`64`) |
| **Python** (`pandas`, `numpy`, `scikit-learn`) | **51.4%** (`75`) | 50.5% (`51`) |
| **Power BI** (`DAX`, `Power Query`) | 42.5% (`62`) | **51.5%** (`52`) |
| **ETL / Data Warehousing** | 25.3% (`37`) | **26.7%** (`27`) |
| **LLMs / GenAI / Agentes** | **29.5%** (`43`) | 19.8% (`20`) |
| **AWS** (`S3`, `Redshift`, `Athena`, `Glue`) | **21.9%** (`32`) | 21.8% (`22`) |
| **Git / CI/CD / Docker** | **25.3%** (`37`) | 17.8% (`18`) |
| **Excel Avanzado** (`Pivot`, `VBA`) | 13.0% (`19`) | **29.7%** (`30`) |
| **Azure / Data Factory** | **23.3%** (`34`) | 18.8% (`19`) |
| **Master Data / Data Governance** | 19.9% (`29`) | **21.8%** (`22`) |
| **GCP / BigQuery** | **19.2%** (`28`) | 18.8% (`19`) |
| **Databricks / Apache Spark** | 15.8% (`23`) | **21.8%** (`22`) |
| **Supply Chain / Logística / Compras** | 14.4% (`21`) | **16.8%** (`17`) |
| **ERP (`SAP`, `Ekon`, `Navision`, `Dynamics 365`)** | 10.3% (`15`) | **16.8%** (`17`) |
| **Tableau** | 11.0% (`16`) | **11.9%** (`12`) |
| **Snowflake** | **13.0%** (`19`) | 7.9% (`8`) |
| **dbt** | **11.0%** (`16`) | 6.9% (`7`) |
| **Looker / Looker Studio** | 6.8% (`10`) | **7.9%** (`8`) |
| **Microsoft Fabric** | 6.2% (`9`) | **7.9%** (`8`) |
| **Automatización (`Power Automate`, `n8n`, `RPA`)** | **6.2%** (`9`) | 5.9% (`6`) |
| **Qlik (`Sense` / `View`)** | 3.4% (`5`) | **5.0%** (`5`) |

---

## 2. Hallazgos Clave del Ecosistema de Datos en España (BCN vs. MAD)

1. **El binomio fundacional (`SQL` + `Python`):** Más del **61%** de las vacantes en ambos hubs exigen SQL y más del **50%** piden Python como stack troncal de análisis y transformación.
2. **Hegemonía absoluta de `Power BI` en BI:** Power BI alcanza el **42.5%** en Barcelona y el **51.5%** en Madrid, cuadruplicando la presencia de Tableau (~11–12%) y septuplicando la de Looker (~7–8%).
3. **Divergencia sectorial entre hubs:**
   * **Barcelona** lidera en adopción de **LLMs / GenAI / Agentes (29.5% vs. 19.8%)**, ingeniería de software (**Git / CI/CD: 25.3% vs. 17.8%**), **Snowflake (13.0% vs. 7.9%)** y **dbt (11.0% vs. 6.9%)**, reflejando el peso de hubs digitales y *scale-ups* internacionales.
   * **Madrid** concentra mayor demanda de **Power BI (51.5%)**, **Excel Avanzado (29.7% vs. 13.0%)**, **Databricks / Spark (21.8% vs. 15.8%)** y ecosistemas corporativos **ERP / Supply Chain (16.8%)**.
4. **Exigencia de idiomas y modalidad:** El inglés aparece como requisito en el **67.8%** de las ofertas en Barcelona frente al **55.4%** en Madrid; el formato **híbrido** es la modalidad explícita dominante en ambos hubs (~31–35%).

---

## 3. Modalidad de Trabajo, Idiomas y Origen por Portal

### Barcelona (`N = 146`)
| Modalidad | Ofertas | % | Idioma | Ofertas | % |
| :--- | :---: | :---: | :--- | :---: | :---: |
| No especificado | 77 | 52.7% | Inglés | 99 | 67.8% |
| Híbrido | 51 | 34.9% | Español | 27 | 18.5% |
| Presencial | 18 | 12.3% | Catalán | 8 | 5.5% |
| | | | Alemán / Francés | 7 | 4.8% |

### Madrid (`N = 101`)
| Modalidad | Ofertas | % | Idioma | Ofertas | % |
| :--- | :---: | :---: | :--- | :---: | :---: |
| No especificado | 63 | 62.4% | Inglés | 56 | 55.4% |
| Híbrido | 31 | 30.7% | Español | 17 | 16.8% |
| Presencial | 6 | 5.9% | Francés | 8 | 7.9% |
| 100% Remoto | 1 | 1.0% | Alemán | 5 | 5.0% |
