#!/usr/bin/env python3
"""Vigila CMA Formation (Cap Métiers Nouvelle-Aquitaine) por formaciones de CFAI Aquitaine.
Dispara el organismo, no el título: cualquier tarjeta nueva de CFAI Aquitaine en las búsquedas
genera aviso. El título solo decide la prioridad (SAI exacto > soldadura > otro tema).
Una tarjeta = línea de título + línea de organismo justo debajo. Si una tarjeta idéntica
aparece más veces que en la revisión anterior, también avisa (nueva sesión con el mismo texto).
Uso:
    python vigilante_cfai.py --test     # prueba la notificación
    python vigilante_cfai.py            # una revisión (GitHub Actions cada 15 min)
Requisitos: pip install requests playwright && playwright install chromium
"""
import os, sys, re, json, hashlib, datetime, pathlib, requests
from collections import Counter
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "CAMBIA-ESTO-por-un-nombre-largo-y-secreto")
HASTA = datetime.date(2027, 3, 20)
STATE = pathlib.Path(__file__).with_name("estado_cfai.json")

DOMINIO = "www.cmaformation-na.fr"
MAX_PAGINAS = 5  # páginas de resultados extra que se siguen por ejecución

SEMILLAS = [
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel&ou=B%C3%A8gles&numero_departement=33",
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel&numero_departement=33",
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel",
]

RESPONSABLE = re.compile(r"CFAI[\s-]+AQUITAINE", re.I)
SAI = re.compile(r"sou(?:deur|dure)[\s-]+assembleur(?:[\s,-]+sou(?:deuse|dure)[\s-]+assembleuse)?[\s,-]+industriel|\bS\.?A\.?I\.?\b", re.I)
SOLDADURA = re.compile(r"sou(?:d|c)|weld|chaudron|tuyaut|m[ée]tallur", re.I)
ALTERNANCE = re.compile(r"alternance|apprentissage|contrat\s+de\s+professionnalisation|contrat\s+pro\b", re.I)
ABIERTA = re.compile(r"postuler|candidater|s'inscrire|inscription ouverte|places? disponibles?", re.I)
# Textos del panel de filtros que nunca son un título de formación
NO_TITULO = re.compile(r"^(organismes?|type|filtrer|r[ée]initialiser|oui|non|voir sur la carte|niveau .*|dipl[oô]mes.*|.*formations? trouv[ée]es?)$", re.I)


def avisar(titulo, texto, prioridad="default"):
    requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=texto.encode("utf-8"),
                  headers={"Title": titulo, "Priority": prioridad, "Tags": "rotating_light"}, timeout=20)


def leer(pg, url):
    pg.goto(url, wait_until="networkidle", timeout=60000)
    pg.wait_for_timeout(3000)  # la lista carga por JS
    txt = pg.inner_text("body")
    enlaces = pg.eval_on_selector_all("a[href]", "els => els.map(e => [e.href, (e.innerText || '').trim()])")
    return txt, enlaces


def huella(bloque):
    t = re.sub(r"\s+", " ", bloque).strip().lower()[:400]
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:12]


def tarjetas_cfai(txt):
    """Tarjetas cuyo organismo es CFAI Aquitaine: 'título | organismo' (título = línea anterior)."""
    lineas = [l.strip() for l in txt.splitlines() if l.strip()]
    res = []
    for j, l in enumerate(lineas):
        if j == 0 or not RESPONSABLE.search(l):
            continue
        titulo = lineas[j - 1]
        if RESPONSABLE.search(titulo) or NO_TITULO.match(titulo):
            continue
        res.append(f"{titulo} | {l}")
    return res


def main():
    if "--test" in sys.argv:
        avisar("Prueba CFAI", "Si ves esto, las notificaciones funcionan.", "high")
        return
    if datetime.date.today() > HASTA:
        return
    estado = json.loads(STATE.read_text()) if STATE.exists() else {}
    previos = estado.get("conteos", {})
    ahora = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    actual, donde = {}, {}  # huella -> nº de veces (máximo entre páginas) / texto / url

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pendientes, vistas, listados = list(SEMILLAS), set(), set(SEMILLAS)
        paginas = 0
        while pendientes:
            url = pendientes.pop(0)
            if url in vistas:
                continue
            vistas.add(url)
            try:
                txt, enlaces = leer(pg, url)
            except Exception as e:
                print("Error", url, e)
                continue
            for bloque, n in Counter(tarjetas_cfai(txt)).items():
                h = huella(bloque)
                actual[h] = max(actual.get(h, 0), n)
                donde.setdefault(h, (bloque, url))
            for href, _ in enlaces:
                if (urlparse(href).netloc == DOMINIO and "page=" in href and href not in vistas
                        and href not in pendientes and paginas < MAX_PAGINAS):
                    pendientes.append(href); listados.add(href); paginas += 1
        b.close()

    nuevos = [donde[h] for h, n in actual.items() if n > previos.get(h, 0)]
    grupos = {"sai": [], "sold": [], "otro": [], "alt": []}
    for bloque, url in nuevos:
        titulo = bloque.split(" | ")[0]
        if ALTERNANCE.search(titulo):
            grupos["alt"].append((bloque, url))
        elif SAI.search(titulo):
            grupos["sai"].append((bloque, url))
        elif SOLDADURA.search(titulo):
            grupos["sold"].append((bloque, url))
        else:
            grupos["otro"].append((bloque, url))

    def enviar(lista, titulo, prioridad, pie=""):
        if lista:
            cuerpo = "\n".join(f"- {b_[:160]}" for b_, _ in lista[:4])
            avisar(titulo, f"Detectado {ahora}\n{lista[0][1]}\n\n{cuerpo}{pie}", prioridad)

    pie = "\n\nAbre la ficha: formacion continua financiada por la Region, plazas y fecha."
    abierta = any(ABIERTA.search(b_) for b_, _ in grupos["sai"])
    enviar(grupos["sai"], "CFAI AQUITAINE: POSIBLE SESION SAI" + (" - CANDIDATURA?" if abierta else ""), "urgent", pie)
    enviar(grupos["sold"], "CFAI AQUITAINE: formacion de soldadura (otro titulo)", "high", pie)
    enviar(grupos["otro"], "CFAI AQUITAINE: nueva formacion en la busqueda", "default")
    enviar(grupos["alt"], "CFAI AQUITAINE: ALTERNANCIA (probablemente no es la tuya)", "default")

    conteos = dict(previos)   # lo no visto hoy se conserva (por si una página falla)
    conteos.update(actual)
    STATE.write_text(json.dumps({"conteos": conteos}))


if __name__ == "__main__":
    main()
