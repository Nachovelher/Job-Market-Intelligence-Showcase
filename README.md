# 📊 Job Market Intelligence & NLP Engine — Architecture & Technical Showcase

[![CI](https://img.shields.io/badge/CI-passing%20(Python%203.11%20%7C%203.12%20%7C%20Ruff)-brightgreen.svg)](.github/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![Portals](https://img.shields.io/badge/connectors-7%20Job%20Portals%20(JSON--LD%20%7C%20SSR%20%7C%20TLS)-informational.svg)](#1-ingesta-multi-portal-resiliente-samplesspanish_portalspy)
[![Hubs](https://img.shields.io/badge/hubs-Barcelona%20%7C%20Madrid-007ec6.svg)](samples/cities.py)
[![Tests](https://img.shields.io/badge/tests-30%20showcase%20%7C%20119%20full%20repo-brightgreen.svg)](tests/)
[![Ruff](https://img.shields.io/badge/lint-ruff-261230.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Side Project](https://img.shields.io/badge/project-data%20engineering%20%26%20NLP-8a2be2.svg)](#)

> [!IMPORTANT]
> **📌 Nota sobre Arquitectura y Muestras de Código (*Code Samples*)**
>
> **Job Market Intelligence** es un **pipeline ELT multi-ciudad de ingeniería de datos, extracción web multi-portal, resolución de entidades y análisis NLP del mercado laboral tecnológico (Barcelona y Madrid)**. El repositorio completo de orquestación (`Nachovelher/Job-Market-Intelligence`, ~4.300 LOC Python y **119 tests unitarios**) se mantiene en privado al contener configuraciones personales, copias de seguridad de perfil y reglas de notificación.
>
> Este repositorio público actúa como **escaparate técnico y de arquitectura** e incluye:
> - El estudio empírico multi-ciudad generado por el pipeline sobre **247 ofertas deduplicadas** (`146` Barcelona · `101` Madrid) en [`docs/MARKET_PULSE_BARCELONA.md`](docs/MARKET_PULSE_BARCELONA.md).
> - **11 módulos reales de producción en [`samples/`](samples/)** (extraídos directamente del pipeline):
>   - [`samples/cities.py`](samples/cities.py) — Taxonomía multi-ciudad (`Barcelona`, `Madrid`), descarte automático de otras provincias españolas (*Almería, Toledo, Zaragoza…*) e inferencia de sede desde el cuerpo de la JD.
>   - [`samples/job_keys.py`](samples/job_keys.py) — Claves canónicas inter-portal (`canonical_job_key`, `dedupe_job_key`), normalización de títulos/URLs, matching corporativo sin falsos positivos por prefijos genéricos (`same_company`) y huella de cuerpo (`body_fingerprint`).
>   - [`samples/jd_store.py`](samples/jd_store.py) — Persistencia segura de JDs en Markdown con tolerancia a UTF-8 BOM, escritura atómica (`.tmp` $\rightarrow$ `replace`) y frontmatter YAML con bandas salariales.
>   - [`samples/spanish_portals.py`](samples/spanish_portals.py) — Conectores resilientes (`Session` con reintentos + impersonación TLS `curl_cffi`) para Randstad, Robert Walters, Manfred y Tecnoempleo (JSON-LD `Schema.org/JobPosting`, SSR Next.js `__NEXT_DATA__` y normalización HTML $\rightarrow$ Markdown).
>   - [`samples/jd_matcher.py`](samples/jd_matcher.py) — Motor NLP calibrado: extracción de años de experiencia resistente a descripciones de antigüedad de empresa, idiomas obligatorios en título y cuerpo, **TF-IDF real** sobre corpus de JDs, ajuste por familia de rol y penalización acotada de *hard gaps*.
>   - [`samples/evaluated_index.py`](samples/evaluated_index.py) & [`samples/pipeline_reconcile.py`](samples/pipeline_reconcile.py) — Índice de ofertas ya evaluadas (`reports/` + tracker) y reconciliación determinista de `pipeline.md` para evitar reencolar o reevaluar vacantes.
>   - [`samples/agency_queue.py`](samples/agency_queue.py) & [`samples/pipeline_md.py`](samples/pipeline_md.py) — Cola interactiva de confirmación/descarte para ofertas de agencias de selección o «cliente final» confidencial (`[x]` / `[-]`).
>   - [`samples/freshness.py`](samples/freshness.py) — Ventana dinámica de búsqueda según la última ingesta (`hours_old`..`max_hours_old`) y caducidad automática de la cola (`max_pending_age_days`).
>   - [`samples/market_pulse.py`](samples/market_pulse.py) — Analítica agregada multi-ciudad con deduplicación, limpieza de URLs de contacto, modalidades, extracción de bandas salariales en EUR y ventana `--days`.
> - **Suite de 30 tests unitarios en [`tests/`](tests/) + linter `ruff`** ejecutados automáticamente en GitHub Actions (Python 3.11 y 3.12).

---

## 🎯 Propósito e Ingeniería del Sistema

Los portales de empleo modernos publican la misma vacante replicada en múltiples agregadores (LinkedIn, Indeed, Glassdoor, Randstad, Robert Walters, Manfred, Tecnoempleo) con formatos heterogéneos, ofertas de agencias sin revelar el empleador final, ubicaciones de otras provincias mezcladas en la búsqueda o vacantes re-publicadas semanas después con distinta URL.

Este proyecto resuelve el problema mediante un **pipeline ELT modular en Python** que:
1. **Extrae y normaliza** descripciones completas de puesto (*Job Descriptions*) desde **7 portales internacionales y españoles** mediante sesiones con reintentos, convirtiendo el HTML crudo en documentos Markdown con *frontmatter* YAML escritos de forma atómica (`jd_store.py`).
2. **Resuelve duplicados por clave canónica, URL normalizada y huella de texto (`job_keys.py` + `cities.py`)** respetando la partición geográfica (**Barcelona** vs. **Madrid**), descartando ubicaciones explícitas de otras provincias españolas y reconciliando el estado contra lo ya evaluado (`evaluated_index.py`, `pipeline_reconcile.py`).
3. **Gestiona frescura y agencias (`freshness.py` + `agency_queue.py`)** ajustando dinámicamente la ventana de búsqueda hasta la última ingesta, caducando vacantes obsoletas de la cola y apartando vacantes de agencia / «cliente final» hasta confirmación explícita.
4. **Filtra y puntúa semánticamente en local (0–100%)** mediante `jd_matcher.py` con **TF-IDF real**, guardarraíles calibrados de experiencia (distinguiendo *"empresa con 12 años de experiencia"* de requisitos de candidato), detección de idiomas en título y cuerpo, ajuste por familia de rol y penalización de *hard gaps*.
5. **Genera inteligencia de mercado comparativa (*Multi-City Market Pulse*)** cuantificando la cuota real de mercado por tecnología, modalidad, idiomas y bandas salariales en **Barcelona y Madrid**.

---

## 🏗️ Arquitectura del Pipeline

```mermaid
flowchart LR
    subgraph Ingesta["1. Ingesta Multi-Portal (ELT Extract)"]
        JS["JobSpy Engine<br/>(LinkedIn, Indeed, Glassdoor)"]
        SP["Conectores España<br/>(Randstad, Robert Walters,<br/>Manfred, Tecnoempleo)"]
        FR["Freshness Window<br/>(freshness.py)"]
    end

    subgraph Transform["2. Persistencia, Dedupe y Reconciliación"]
        ST["JD Store Atómico<br/>(jd_store.py + UTF-8 BOM)"]
        ER["Entity Resolution & Cities<br/>(job_keys.py + cities.py)"]
        RC["Evaluated Index & Agency Queue<br/>(evaluated_index.py + agency_queue.py)"]
    end

    subgraph NLP["3. Motor NLP & Scoring Local"]
        GR["Guardarraíles Calibrados<br/>(Años Exp. & Idiomas Título/Cuerpo)"]
        TF["Scoring Híbrido<br/>(Taxonomía + TF-IDF + Hard Gaps)"]
    end

    subgraph Output["4. Analítica & Orquestación"]
        MP["Market Pulse Multi-Ciudad<br/>(BCN vs MAD · Salarios · --days)"]
        OR["Cola Priorizada LLM<br/>+ Alertas Deduplicadas"]
    end

    FR --> JS
    FR --> SP
    JS --> ST
    SP --> ST
    ST --> ER
    ER --> RC
    RC --> GR
    GR --> TF
    TF --> MP
    TF --> OR
```

---

## 🔧 Pilares Técnicos

### 1. Ingesta Multi-Portal Resiliente ([`samples/spanish_portals.py`](samples/spanish_portals.py))
* **Sesiones HTTP con reintentos y *backoff*:** Evita caídas transitorias por *rate-limiting* o cortes de red en conectores especializados.
* **Extracción `Schema.org/JobPosting` tolerante a fallos (Randstad y Tecnoempleo):** Localiza bloques `<script type="application/ld+json">`, sanea caracteres de control no escapados (`json.loads(..., strict=False)`) y reconstruye descripción, responsabilidades y ubicación.
* **Hidratación SSR Next.js y Sitemap (Manfred):** Filtra `sitemap-offers.xml` y extrae `__NEXT_DATA__` $\rightarrow$ `props.pageProps.offer` (banda salarial, modalidad remota y estado activo).
* **Rescate asíncrono sin navegador (`fetch_linkedin_guest_jd`):** Consulta `/jobs-guest/jobs/api/jobPosting/{id}` con impersonación TLS de Chrome (`curl_cffi`) para recuperar JDs truncadas sin Playwright/Selenium.

### 2. Resolución de Entidades, Taxonomía Geográfica y Reconciliación ([`samples/job_keys.py`](samples/job_keys.py), [`samples/cities.py`](samples/cities.py), [`samples/evaluated_index.py`](samples/evaluated_index.py))
* **Deduplicación multicapa:** Combina URL normalizada (`normalize_url`), clave canónica limpia de etiquetas de modalidad/ciudad (`dedupe_job_key`), matching corporativo inmune a prefijos genéricos (`same_company("Banco Santander", "Banco Sabadell") == False`) y **huella normalizada del cuerpo (`body_fingerprint`)** para detectar ofertas re-publicadas bajo otra URL.
* **Filtro estricto de provincias externas (`detect_external_spanish_city`):** Descarta vacantes de otras provincias españolas (p. ej. Zaragoza, Valencia, Toledo) en vez de asignarlas por *fallback* a Barcelona o Madrid.
* **Reconciliación idempotente (`pipeline_reconcile.py`):** Cruza `reports/` y `applications.md` para mover automáticamente ofertas ya evaluadas de `Pending` a `Processed` con escritura atómica (`jd_store.atomic_write`).

### 3. Clasificación NLP Calibrada y TF-IDF Real ([`samples/jd_matcher.py`](samples/jd_matcher.py))
* **Extractor multilingüe de seniority resistente a falsos positivos (`extract_min_experience_years`):** Soporta rangos (*"Entre 3 - 4 años"*, *"Min 3 years"*, *"5+ years"*), usa el límite inferior del rango, evita desbordamientos regex con espacios masivos e ignora antigüedades de la empresa (*"empresa líder con más de 12 años de experiencia"*).
* **TF-IDF real sobre el corpus de JDs (`build_idf` + `_tfidf_cosine_similarity`):** Pondera términos raros de dominio frente a vocabulario genérico, combinado con patrones estrictos de dominio (sin falsos positivos como *"modelos en producción"* o *"stock options"*), ajuste por familia de rol (`title_family`) y penalización acotada de *hard gaps*.

---

## 📈 Caso de Estudio Real: *Barcelona & Madrid Tech & Data Market Pulse* (`N = 247`)

El informe comparativo completo generado sobre **247 ofertas técnicas deduplicadas** (`146` en Barcelona y `101` en Madrid) está disponible en [`docs/MARKET_PULSE_BARCELONA.md`](docs/MARKET_PULSE_BARCELONA.md):

| Top 10 Tecnologías Demandadas | Barcelona (`N = 146`) | Madrid (`N = 101`) |
| :--- | :---: | :---: |
| **1. SQL (`T-SQL`, `PL/SQL`, `PostgreSQL`, `SQL Server`)** | 61.6% | **63.4%** |
| **2. Python (`pandas`, `numpy`, `scikit-learn`)** | **51.4%** | 50.5% |
| **3. Power BI (`DAX`, `Power Query`)** | 42.5% | **51.5%** |
| **4. ETL / Data Warehousing** | 25.3% | **26.7%** |
| **5. LLMs / GenAI / Agentes** | **29.5%** | 19.8% |
| **6. AWS (`S3`, `Redshift`, `Athena`, `Glue`)** | **21.9%** | 21.8% |
| **7. Git / CI/CD / Docker** | **25.3%** | 17.8% |
| **8. Excel Avanzado (`Pivot`, `VBA`)** | 13.0% | **29.7%** |
| **9. Azure / Data Factory** | **23.3%** | 18.8% |
| **10. Master Data / Data Governance** | 19.9% | **21.8%** |

---

## 🧪 Ejecución de la Suite de Tests y Linter

```bash
pip install -r requirements.txt ruff
ruff check .
python -m unittest discover -s tests -v
```

## 📄 Licencia

Distribuido bajo la licencia **MIT**. Consulta el archivo [`LICENSE`](LICENSE) para más detalles.
