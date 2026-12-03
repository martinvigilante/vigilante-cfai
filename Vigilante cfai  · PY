#!/usr/bin/env python3
"""Vigila la formación «Soudeur assembleur industriel» (CFAI Aquitaine) en CMA Formation.
Lee varias búsquedas, sigue la paginación y abre las fichas relacionadas.
Avisa por ntfy (push al móvil). Uso:
    python vigilante_cfai.py --test     # prueba la notificación
    python vigilante_cfai.py            # una revisión (cron / GitHub Actions cada 10 min)
Requisitos: pip install requests playwright && playwright install chromium
"""
import os, sys, re, json, hashlib, datetime, pathlib, requests
from urllib.parse import urlparse, unquote
from playwright.sync_api import sync_playwright

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "CAMBIA-ESTO-por-un-nombre-largo-y-secreto")
HASTA = datetime.date(2027, 3, 20)
STATE = pathlib.Path(__file__).with_name("estado_cfai.json")

DOMINIO = "www.cmaformation-na.fr"
MAX_PAGINAS = 5     # páginas de resultados extra que se siguen por ejecución
MAX_DETALLES = 15   # fichas que se abren por ejecución

# Búsquedas de partida (abre cada una en el navegador una vez para comprobar que cargan bien)
SEMILLAS = [
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel&ou=B%C3%A8gles&numero_departement=33",
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel&numero_departement=33",
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel",
]

FORMACION = re.compile(r"sou(?:deur|dure)[\s-]+assembleur[\s-]+industriel|\bS\.?A\.?I\.?\b", re.I)
RESPONSABLE = re.compile(r"CFAI[\s-]+AQUITAINE", re.I)
ALTERNANCE = re.compile(r"alternance|apprentissage|contrat\s+de\s+professionnalisation|contrat\s+pro\b", re.I)
ABIERTA = re.compile(r"postuler|candidater|s'inscrire|inscription ouverte|places? disponibles?", re.I)


def avisar(titulo, texto, prioridad="default"):
    requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=texto.encode("utf-8"),
                  headers={"Title": titulo, "Priority": prioridad, "Tags": "rotating_light"}, timeout=20)


def leer(pg, url):
    pg.goto(url, wait_until="networkidle", timeout=60000)
    pg.wait_for_timeout(3000)  # la lista carga por JS
    txt = pg.inner_text("body")
    enlaces = pg.eval_on_selector_all(
        "a[href]", "els => els.map(e => [e.href, (e.innerText || '').trim()])")
    return txt, enlaces


def huella(bloque):
    """Identifica un bloque por su texto normalizado (sin mayúsculas ni espacios de más)."""
    t = re.sub(r"\s+", " ", bloque).strip().lower()[:400]
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:12]


def coincidencias(txt, es_listado):
    if es_listado:  # en un listado hay muchas formaciones: exigir ambas cosas en el mismo bloque
        return [m for m in re.split(r"\n{2,}", txt)
                if FORMACION.search(m) and RESPONSABLE.search(m)]
    # en una ficha concreta basta con que la página lo mencione
    return [txt[:600]] if FORMACION.search(txt) and RESPONSABLE.search(txt) else []


def main():
    if "--test" in sys.argv:
        avisar("Prueba CFAI", "Si ves esto, las notificaciones funcionan.", "high")
        return
    if datetime.date.today() > HASTA:
        return
    estado = json.loads(STATE.read_text()) if STATE.exists() else {}
    ahora = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pendientes, vistas, listados = list(SEMILLAS), set(), set(SEMILLAS)
        paginas = detalles = 0
        while pendientes:
            url = pendientes.pop(0)
            if url in vistas:
                continue
            vistas.add(url)
            es_listado = url in listados
            try:
                txt, enlaces = leer(pg, url)
            except Exception as e:
                print("Error", url, e)
                continue

            coincide = coincidencias(txt, es_listado)
            vistos = set(estado.setdefault(url, {}).get("huellas", []))
            nuevos = [m for m in coincide if huella(m) not in vistos]
            if nuevos:  # avisa solo de bloques que no habían avisado antes
                continuas = [m for m in nuevos if not ALTERNANCE.search(m)]
                alternancia = [m for m in nuevos if ALTERNANCE.search(m)]
                if continuas:
                    abierta = any(ABIERTA.search(m) for m in continuas)
                    avisar("CFAI AQUITAINE: POSIBLE SESION SAI" + (" - CANDIDATURA?" if abierta else ""),
                           f"Detectado {ahora} ({len(continuas)} nuevo/s)\n{url}\n\n{continuas[0][:300]}\n\nVerifica a mano: plazas, fecha y boton de candidatura.",
                           "urgent")
                if alternancia:
                    avisar("CFAI AQUITAINE: SAI en ALTERNANCIA (probablemente no es la tuya)",
                           f"Detectado {ahora}\n{url}\n\n{alternancia[0][:300]}",
                           "default")
                estado[url]["huellas"] = sorted(vistos | {huella(m) for m in nuevos})

            if not es_listado:
                continue  # solo se siguen enlaces desde listados
            for href, texto in enlaces:
                if urlparse(href).netloc != DOMINIO or href in vistas or href in pendientes:
                    continue
                if "page=" in href and paginas < MAX_PAGINAS:      # paginación
                    pendientes.append(href); listados.add(href); paginas += 1
                elif (FORMACION.search(texto) or FORMACION.search(unquote(href))) and detalles < MAX_DETALLES:
                    pendientes.append(href); detalles += 1          # ficha de la formación
        b.close()
    STATE.write_text(json.dumps(estado))


if __name__ == "__main__":
    main()
