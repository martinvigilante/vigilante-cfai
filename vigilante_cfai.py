#!/usr/bin/env python3
"""Vigila CMA Formation (Cap Métiers Nouvelle-Aquitaine): CFAI Aquitaine en BÈGLES.

Solo avisa cuando aparece CFAI Aquitaine + Bègles (en el nombre del organismo o en la dirección
de la sesión). Otras sedes de CFAI (Bruges, Reignac...) quedan en silencio.
Dos señales:
 1) SESIONES en las fichas: cada sesión de CFAI se identifica por Numéro Carif + fechas.
 2) TARJETAS en las búsquedas: organismo tipo «CFAI AQUITAINE- BEGLES» (el título solo da prioridad).

Uso:
    python vigilante_cfai.py --test     # prueba la notificación
    python vigilante_cfai.py            # una revisión (GitHub Actions cada 15 min)
Requisitos: pip install requests playwright && playwright install chromium
"""
import os, sys, re, json, hashlib, datetime, pathlib, requests
from collections import Counter
from urllib.parse import urlparse, unquote
from playwright.sync_api import sync_playwright

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "CAMBIA-ESTO-por-un-nombre-largo-y-secreto")
HASTA = datetime.date(2027, 3, 20)
STATE = pathlib.Path(__file__).with_name("estado_cfai.json")

DOMINIO = "www.cmaformation-na.fr"
MAX_PAGINAS = 6   # páginas de resultados extra que se siguen por ejecución, POR cada búsqueda
MAX_FICHAS = 12   # fichas que se abren por ejecución (primero las SAI, luego otras de CFAI)
AVISAR_OTRAS_SEDES = False  # True = aviso de prioridad normal por sesiones nuevas de CFAI fuera de Bègles

SEMILLAS = [
    "https://www.cmaformation-na.fr/formations/search?quoi=&ou=B%C3%A8gles&numero_departement=33",
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel&ou=B%C3%A8gles&numero_departement=33",
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel&numero_departement=33",
    "https://www.cmaformation-na.fr/formations/search?quoi=Soudeur+assembleur+industriel",
    "https://www.cmaformation-na.fr/formations/search?quoi=soudure+&ou=&numero_departement=33",
]
# Pega aquí la URL completa de una ficha SAI (la que muestra «Sessions de formation») si la tienes.
FICHAS_FIJAS = [
]

FALLOS_PARA_AVISAR = 3   # ejecuciones seguidas sin poder leer el sitio antes de avisar de la caída
RESULTADOS = re.compile(r"\d+\s+formations?\s+trouv", re.I)   # «47 formations trouvées»: señal de que la lista cargó bien

RESPONSABLE = re.compile(r"CFAI[\s-]+AQUITAINE", re.I)
BEGLES = re.compile(r"b[eèé]gles", re.I)
SAI = re.compile(r"sou(?:deur|dure)[\s-]+assembleur(?:[\s,-]+sou(?:deuse|dure)[\s-]+assembleuse)?[\s,-]+industriel|\bS\.?A\.?I\.?\b", re.I)
SOLDADURA = re.compile(r"sou(?:d|c)|weld|chaudron|tuyaut|m[ée]tallur", re.I)
ALTERNANCE = re.compile(r"alternance|apprentissage|contrat\s+de\s+professionnalisation|contrat\s+pro\b", re.I)
NO_TITULO = re.compile(r"^(organismes?|type|filtrer|r[ée]initialiser|oui|non|voir sur la carte|niveau .*|dipl[oô]mes.*|.*formations? trouv[ée]es?)$", re.I)
CARIF = re.compile(r"Num[ée]ro Carif\s*:?\s*(\d+)", re.I)
FECHAS = re.compile(r"Du\s+\d{1,2}/\d{1,2}/\d{4}\s+au\s+\d{1,2}/\d{1,2}/\d{4}", re.I)
CORTE = re.compile(r"@|Itin[ée]raire|^Contact\b|^\d{2}[.\s]\d{2}[.\s]\d{2}|Sessions de formation", re.I)


def avisar(titulo, texto, prioridad="default"):
    requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=texto.encode("utf-8"),
                  headers={"Title": titulo, "Priority": prioridad, "Tags": "rotating_light"}, timeout=20)


def leer(pg, url):
    pg.goto(url, wait_until="networkidle", timeout=60000)
    pg.wait_for_timeout(3000)  # el contenido carga por JS
    txt = pg.inner_text("body")
    enlaces = pg.eval_on_selector_all("a[href]", "els => els.map(e => [e.href, (e.innerText || '').trim()])")
    return txt, enlaces


def huella(bloque):
    t = re.sub(r"\s+", " ", bloque).strip().lower()[:400]
    return hashlib.sha1(t.encode("utf-8")).hexdigest()[:12]


def tarjetas_cfai(txt):
    """Tarjetas de la lista cuyo organismo es CFAI Aquitaine: 'título | organismo'."""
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


def sesiones_cfai(txt):
    """Sesiones de CFAI Aquitaine en una ficha: lista de (clave, descripción, es_begles)."""
    lineas = [l.strip() for l in txt.splitlines() if l.strip()]
    res = []
    for k, l in enumerate(lineas):
        if not re.search(r"Dates de la session", l, re.I):
            continue
        fechas = ""
        for x in lineas[k:k + 3]:
            m = FECHAS.search(x)
            if m:
                fechas = m.group(0)
                break
        atras = []                                   # organismo, sellos y Carif (antes de «Dates»)
        for x in reversed(lineas[max(0, k - 10):k]):
            if CORTE.search(x):
                break
            atras.append(x)
        atras.reverse()
        if not RESPONSABLE.search(" ".join(atras)):
            continue
        adelante = []                                # dirección y contacto (después de «Dates»)
        for x in lineas[k:k + 30]:
            if adelante and (CARIF.search(x) or re.search(r"QUALIOPI", x, re.I)):
                adelante = adelante[:-1]             # esa última línea era el organismo de la sesión siguiente
                break
            adelante.append(x)
            if "@" in x:
                break
        carif = next((CARIF.search(x).group(1) for x in atras if CARIF.search(x)), "")
        org = next((CARIF.sub("", x).strip() for x in atras if RESPONSABLE.search(x)), "CFAI AQUITAINE")
        begles = bool(BEGLES.search(" ".join(atras + adelante)))
        clave = f"{carif or org}|{fechas}"
        res.append((clave, f"{org} - Carif {carif or '?'} - {fechas or 'fechas?'}", begles))
    return res


def main():
    if "--test" in sys.argv:
        avisar("Prueba CFAI", "Si ves esto, las notificaciones funcionan.", "high")
        return
    if datetime.date.today() > HASTA:
        return
    estado = json.loads(STATE.read_text()) if STATE.exists() else {}
    prev_tarjetas = estado.get("conteos", {})
    prev_sesiones = estado.get("sesiones")  # None = primera ejecución con esta función
    ahora = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    actual, donde = {}, {}   # tarjetas Bègles: huella -> nº máximo de veces / (texto, url)
    sesiones = {}            # clave -> (descripción, url, es_begles)
    sanas, errores = 0, []   # búsquedas que cargaron bien / errores de carga

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pendientes = list(SEMILLAS) + list(FICHAS_FIJAS)
        fichas, vistas = set(FICHAS_FIJAS), set()
        origen = {u: u for u in SEMILLAS}   # a qué búsqueda pertenece cada página de resultados
        paginas = Counter()
        while pendientes:
            url = pendientes.pop(0)
            if url in vistas:
                continue
            vistas.add(url)
            try:
                txt, enlaces = leer(pg, url)
            except Exception as e:
                print("Error", url, e)
                errores.append(f"{url[-60:]}: {str(e)[:80]}")
                continue
            if url in SEMILLAS and RESULTADOS.search(txt):
                sanas += 1

            for clave, desc, bg in sesiones_cfai(txt):      # sesiones (si es una ficha)
                if clave not in sesiones or (bg and not sesiones[clave][2]):
                    sesiones[clave] = (desc, url, bg)
            if url in fichas:
                continue

            for bloque, n in Counter(tarjetas_cfai(txt)).items():   # tarjetas (si es una lista)
                if not BEGLES.search(bloque):
                    continue
                h = huella(bloque)
                actual[h] = max(actual.get(h, 0), n)
                donde.setdefault(h, (bloque, url))

            sai_l, cfai_l = [], []
            for href, texto in enlaces:
                if urlparse(href).netloc != DOMINIO or href in vistas or href in pendientes:
                    continue
                if "page=" in href:
                    semilla = origen.get(url, url)
                    if paginas[semilla] < MAX_PAGINAS:
                        pendientes.append(href); origen[href] = semilla; paginas[semilla] += 1
                elif SAI.search(texto) or SAI.search(unquote(href)):
                    sai_l.append(href)
                elif RESPONSABLE.search(texto):
                    cfai_l.append(href)
            for href in sai_l + cfai_l:
                if href not in fichas and href not in pendientes and len(fichas) < MAX_FICHAS + len(FICHAS_FIJAS):
                    pendientes.append(href); fichas.add(href)
        b.close()

    # ---- Salud del sitio: ninguna búsqueda cargó con resultados ----
    salud = estado.get("salud", {"seguidos": 0, "avisado": False})
    if sanas == 0:
        salud["seguidos"] += 1
        if salud["seguidos"] >= FALLOS_PARA_AVISAR and not salud["avisado"]:
            detalle = "\n".join(f"- {e}" for e in errores[:3]) or "- las paginas cargan pero sin lista de resultados (sitio caido o cambiado)"
            avisar("CFAI VIGILANTE: NO PUEDO LEER EL SITIO",
                   f"{ahora}\nLlevo {salud['seguidos']} revisiones seguidas sin leer la lista de formaciones. "
                   f"Mientras tanto NO estoy vigilando nada.\n\n{detalle}", "high")
            salud["avisado"] = True
    else:
        if salud.get("avisado"):
            avisar("CFAI VIGILANTE: sitio recuperado", f"{ahora}\nVuelvo a leer el sitio con normalidad.", "default")
        salud = {"seguidos": 0, "avisado": False}

    # ---- Señal 1: sesiones en las fichas ----
    conocidas = prev_sesiones or {}
    nuevas = [(d, u, bg) for c, (d, u, bg) in sesiones.items() if c not in conocidas]
    nuevas_begles = [x for x in nuevas if x[2]]
    if nuevas_begles:
        cuerpo = "\n".join(f"- {d}" for d, _, _ in nuevas_begles[:4])
        avisar("CFAI AQUITAINE BEGLES: NUEVA SESION", f"Detectado {ahora}\n{nuevas_begles[0][1]}\n\n{cuerpo}\n\nAbre la ficha y confirma plazas, fecha de inicio y como candidatar.", "urgent")
    if prev_sesiones is None and sesiones:   # línea base informativa (primera ejecución)
        cuerpo = "\n".join(f"- {d}{' [BEGLES]' if bg else ''}" for d, _, bg in sesiones.values())
        avisar("CFAI AQUITAINE: sesiones actuales (linea base)", f"Detectado {ahora}\n\n{cuerpo}\n\nSolo se te avisara de las que sean en Begles.", "default")
    elif AVISAR_OTRAS_SEDES and prev_sesiones is not None:
        otras = [x for x in nuevas if not x[2]]
        if otras:
            avisar("CFAI AQUITAINE (otra sede): nueva sesion", f"Detectado {ahora}\n\n" + "\n".join(f"- {d}" for d, _, _ in otras[:4]), "default")

    # ---- Señal 2: tarjetas Bègles nuevas en las búsquedas ----
    grupos = {"sai": [], "sold": [], "otro": [], "alt": []}
    for h, n in actual.items():
        if n > prev_tarjetas.get(h, 0):
            bloque, url = donde[h]
            titulo = bloque.split(" | ")[0]
            clave = "alt" if ALTERNANCE.search(titulo) else "sai" if SAI.search(titulo) else "sold" if SOLDADURA.search(titulo) else "otro"
            grupos[clave].append((bloque, url))

    def enviar(lista, titulo, prioridad):
        if lista:
            cuerpo = "\n".join(f"- {b_[:160]}" for b_, _ in lista[:4])
            avisar(titulo, f"Detectado {ahora}\n{lista[0][1]}\n\n{cuerpo}", prioridad)

    enviar(grupos["sai"], "CFAI AQUITAINE BEGLES: tarjeta SAI nueva", "urgent")
    enviar(grupos["sold"], "CFAI AQUITAINE BEGLES: formacion de soldadura (otro titulo)", "high")
    enviar(grupos["otro"], "CFAI AQUITAINE BEGLES: nueva formacion en la busqueda", "default")
    enviar(grupos["alt"], "CFAI AQUITAINE BEGLES: ALTERNANCIA (probablemente no es la tuya)", "default")

    conteos = dict(prev_tarjetas); conteos.update(actual)
    todas = dict(conocidas) if isinstance(conocidas, dict) else {c: 1 for c in conocidas}
    todas.update({c: 1 for c in sesiones})
    STATE.write_text(json.dumps({"conteos": conteos, "sesiones": todas, "salud": salud}))


if __name__ == "__main__":
    main()
