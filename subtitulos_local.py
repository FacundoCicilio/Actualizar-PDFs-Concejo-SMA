# Baja los subtítulos automáticos de los videos nuevos del Concejo desde una conexión hogareña (YouTube bloquea a Actions).
# Todo queda en data/concejo-subtitulos/, que está en .gitignore: no sube ni publica nada. Solo usa la librería estándar.
#   python subtitulos_local.py               # revisa los últimos 15 videos y procesa los que faltan
#   python subtitulos_local.py --aviso       # además abre una ventana si algo falla (para la tarea programada)
import argparse
import datetime as dt
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CHANNEL_ID = "UCaJbax3QkHRsO4BHKPcxfEw"
SUBIDAS = f"https://www.youtube.com/playlist?list=UU{CHANNEL_ID[2:]}"  # incluye los vivos, no solo la pestaña Videos
SALIDA = Path(__file__).parent / "data" / "concejo-subtitulos"
ESPERA_DIAS = 2  # YouTube puede tardar en generar los subtítulos: recién después se avisa que faltan
NOTA = ("Subtítulos automáticos de YouTube: pueden tener errores, sobre todo en nombres y números. "
        "Sirven para encontrar el momento; antes de citar, escuchar el video y ver el documento oficial.")

TIEMPO = re.compile(r"^(\d+):(\d\d):(\d\d)\.\d+ -->")
NUM = r"(?:\d+|mil|mill[oó]n(?:es)?|gui[oó]n)"
SERIE = rf"\b{NUM}\b(?:[\s.,C-]*\b{NUM}\b)*"
# Hasta 22 caracteres entre la sigla y el número ("CUIT de Tal es 30..."), y la corrección hablada ("eh, perdón, 30...").
IDENTIFICADOR = re.compile(
    rf"\b(DNI|D\.N\.I|CUIT|CUIL|identidad|matr[ií]cula)\b"
    rf"\D{{0,22}}?{SERIE}(?:\D{{0,12}}perd[oó]n\D{{0,5}}{SERIE})?", re.I)
VOTACION = re.compile(r"\b(aprobad[oa]s?|rechazad[oa]s?|unanimidad|por la negativa|abstenci[oó]n|"
                      r"giro a comisi[oó]n|(?:pasa|pase|vuelve) a comisi[oó]n)\b", re.I)
NORMA = re.compile(r"\b(?:(?:ordenanza|dictamen)\s+(?:n[uú]mero\s+|n[°º.]*\s*)?\d[\d.]{2,}(?:\s*/\s*\d{2,4})?)", re.I)


def hms(s):
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def link(video_id, s):
    return f"https://youtube.com/watch?v={video_id}&t={max(0, int(s) - 5)}s"


def tachar(texto):
    """Reemplaza DNI, CUIT/CUIL y matrículas. Conserva los saltos de línea: cada línea tiene su tiempo."""
    return IDENTIFICADOR.sub(lambda m: " ".join(m[1].split()) + " [omitido]" + "\n" * m[0].count("\n"), texto)


def leer_vtt(texto):
    """[(segundos, línea)]. YouTube repite cada línea en el cuadro siguiente: se descartan las repetidas seguidas."""
    out, t = [], None
    for linea in texto.splitlines():
        m = TIEMPO.match(linea)
        if m:
            t = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
            continue
        x = html.unescape(re.sub(r"<[^>]+>", "", linea)).strip()
        if t is not None and x and not (out and out[-1][1] == x):
            out.append((t, x))
    return out


def frases(lineas, maximo=30):
    """Tacha identificadores sobre el texto completo (se cortan entre líneas) y agrupa las líneas en frases."""
    if not lineas:
        return []
    textos = tachar("\n".join(x for _, x in lineas)).split("\n")
    assert len(textos) == len(lineas)
    out, inicio, actual = [], None, []
    for (t, _), x in zip(lineas, textos):
        if actual and t - inicio > maximo:
            out.append((inicio, " ".join(actual)))
            actual = []
        if not x.strip():
            continue
        if not actual:
            inicio = t
        actual.append(x.strip())
        if x.rstrip().endswith((".", "?", "!")):
            out.append((inicio, " ".join(actual)))
            actual = []
    if actual:
        out.append((inicio, " ".join(actual)))
    return out


def resumen(video_id, titulo, fecha, segs):
    lineas = [f"# {titulo}", "", f"{fecha} · https://youtube.com/watch?v={video_id}", "", f"_{NOTA}_", "",
              "## Votaciones", ""]
    n = len(lineas)
    for i, (t, x) in enumerate(segs):
        if VOTACION.search(x):
            previo = " ".join(y for _, y in segs[max(0, i - 4):i])[-300:]
            lineas.append(f"- [{hms(t)}]({link(video_id, t)}) {('…' + previo + ' ') if previo else ''}**{x}**")
    if len(lineas) == n:
        lineas.append("Sin menciones.")
    normas = {}
    for t, x in segs:
        for m in NORMA.finditer(x):
            normas.setdefault(re.sub(r"\s+", " ", m[0].lower()).rstrip("."), []).append(t)
    lineas += ["", "## Ordenanzas y dictámenes mencionados", ""]
    lineas += [f"- {k}: " + ", ".join(f"[{hms(t)}]({link(video_id, t)})" for t in ts) for k, ts in normas.items()]
    if not normas:
        lineas.append("Sin menciones.")
    return "\n".join(lineas) + "\n"


def ytdlp(*args):
    exe = shutil.which("yt-dlp")
    if not exe:
        raise RuntimeError("No encuentro yt-dlp. Instalalo con: winget install yt-dlp.yt-dlp")
    return subprocess.run([exe, "--ignore-config", "--no-warnings", "--encoding", "utf-8", *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=600,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def ultimos(n):
    r = ytdlp("--flat-playlist", "--playlist-items", f"1-{n}", "--print", "%(id)s|%(title)s", SUBIDAS)
    videos = [linea.split("|", 1) for linea in r.stdout.splitlines() if re.match(r"[\w-]{11}\|", linea)]
    if not videos:
        raise RuntimeError(f"YouTube no devolvió la lista de videos. {r.stderr.strip()[-300:]}")
    return videos


def bajar(video_id):
    """(estado del vivo, fecha AAAAMMDD, texto vtt o None)."""
    with tempfile.TemporaryDirectory() as tmp:  # el original tiene los DNI: se borra al terminar
        r = ytdlp("--skip-download", "--no-simulate", "--ignore-no-formats-error", "--write-auto-subs", "--sub-langs",
                  "es-orig", "--sub-format", "vtt", "--print", "%(live_status)s|%(upload_date)s",
                  "-o", f"{tmp}/video.%(ext)s", f"https://www.youtube.com/watch?v={video_id}")
        datos = next((x for x in r.stdout.splitlines() if re.match(r"\w+\|\w+$", x)), None)
        archivo = next(Path(tmp).glob("*.vtt"), None)
        if not datos or (r.returncode and not archivo):
            raise RuntimeError(r.stderr.strip()[-300:] or "yt-dlp falló sin mensaje.")
        return (*datos.split("|"), archivo.read_text(encoding="utf-8") if archivo else None)


def procesar(video_id, titulo, salida):
    """(estado, detalle). El .md se escribe último: si existe, el video está terminado."""
    vivo, fecha, vtt = bajar(video_id)
    if vivo in ("is_live", "is_upcoming"):
        return "espera", "todavía en vivo o programado"
    segs = frases(leer_vtt(vtt)) if vtt else []
    if not segs:
        dias = (dt.date.today() - dt.datetime.strptime(fecha, "%Y%m%d").date()).days if fecha.isdigit() else ESPERA_DIAS
        if dias < ESPERA_DIAS:
            return "espera", "subtítulos todavía no generados"
        return "falta", "sin subtítulos en español: transcribir con Whisper"
    base = salida / f"{fecha}_{video_id}"
    base.with_suffix(".txt").write_text("".join(f"[{hms(t)}] {x}\n" for t, x in segs), encoding="utf-8")
    base.with_suffix(".md").write_text(resumen(video_id, titulo, fecha, segs), encoding="utf-8")
    return "listo", f"{len(segs)} frases, hasta {hms(segs[-1][0])}"


def ventana(texto):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, texto, "Observatorio Actas SMA", 0x40)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ultimos", type=int, default=15)
    ap.add_argument("--salida", type=Path, default=SALIDA)
    ap.add_argument("--aviso", action="store_true", help="abre una ventana si hay algo para revisar")
    args = ap.parse_args()
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    args.salida.mkdir(parents=True, exist_ok=True)
    avisados_path = args.salida / "_avisados.json"
    avisados = json.loads(avisados_path.read_text(encoding="utf-8")) if avisados_path.exists() else []
    problemas = []
    try:
        pendientes = [(v, t) for v, t in ultimos(args.ultimos) if not list(args.salida.glob(f"*_{v}.md"))]
        print(f"{len(pendientes)} videos para procesar.")
        for i, (v, titulo) in enumerate(pendientes):
            if i:
                time.sleep(5)
            try:
                estado, detalle = procesar(v, titulo, args.salida)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                estado, detalle = "error", str(e)
            print(f"[{estado}] {titulo[:60]} ({v}): {detalle}")
            if estado == "error" or (estado == "falta" and v not in avisados):
                problemas.append(f"{titulo[:60]}: {detalle}")
            if estado == "falta" and v not in avisados:
                avisados.append(v)  # un aviso por video, no uno por día
    except (RuntimeError, subprocess.TimeoutExpired) as e:
        problemas.append(str(e))
        print(e)
    if args.aviso:
        avisados_path.write_text(json.dumps(avisados), encoding="utf-8")
        if problemas:
            ventana("Para revisar:\n\n" + "\n\n".join(problemas[:5]))
    return 1 if problemas else 0


if __name__ == "__main__":
    raise SystemExit(main())
