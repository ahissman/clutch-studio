"""Baixar um vídeo de link (YouTube, Twitch, Kick… tudo que o yt-dlp aceita) para editar à mão.

POR QUE existe (pedido do usuário, 2026-12-05): ao escolher "✏️ Eu edito no editor" com um LINK,
o editor só abria arquivo do PC. Agora o app baixa sozinho (até 1080p, mp4) para
<pastaBase>/Baixados/, com barra de progresso e Cancelar, e abre o editor quando termina.
  - não baixa duas vezes: o nome do arquivo é <site>_<id>[_<ini>-<fim>].mp4 — se já existe, reaproveita;
  - "só um pedaço": --download-sections (lives longas não viram 20 GB);
  - cancelar mata o yt-dlp e apaga os pedaços .part.
Só stdlib (yt-dlp por subprocess, progresso lido do stdout com --progress-template).
"""
import os
import re
import subprocess
import threading
import time
import uuid

from . import proc, video

_jobs = {}
_trava = threading.Lock()
RE_PROG = re.compile(r"^PROG (\S+) (\S+) (\S+) (\S+)")
RE_NOME = re.compile(r"[^A-Za-z0-9_-]+")


def _seg(txt):
    """'1:02:03' / '12:30' / '95' → segundos (None se vazio)."""
    txt = str(txt or "").strip()
    if not txt:
        return None
    partes = txt.split(":")
    if len(partes) > 3 or not all(p.strip().replace(".", "", 1).isdigit() for p in partes):
        raise ValueError(f"tempo inválido: {txt} (use 12:30 ou 1:02:03)")
    total = 0.0
    for p in partes:
        total = total * 60 + float(p)
    return total


def _hms(s):
    s = int(s)
    return f"{s // 3600:02d}{s % 3600 // 60:02d}{s % 60:02d}"


def pasta(cfg):
    p = os.path.join(cfg["avancado"]["pastaBase"], "Baixados")
    os.makedirs(p, exist_ok=True)
    return p


def iniciar(cfg, url, inicio="", fim=""):
    url = str(url or "").strip()
    if not re.match(r"^https?://", url):
        raise ValueError("cole um link que comece com http:// ou https://")
    ini, fi = _seg(inicio), _seg(fim)
    if (ini is None) != (fi is None):
        raise ValueError("para baixar só um pedaço, preencha o começo E o fim")
    if ini is not None and fi <= ini:
        raise ValueError("o fim do pedaço precisa vir depois do começo")
    base = video._ytdlp_base(cfg)   # yt-dlp + cookies + deno (mesmo jeito do corte automático)
    jid = uuid.uuid4().hex[:10]
    job = {"id": jid, "status": "rodando", "fase": "lendo o link…", "pct": 0.0, "baixadoMB": 0.0,
           "totalMB": 0.0, "eta": None, "arquivo": "", "erro": "", "titulo": "", "_proc": None,
           "_cancelado": False}
    with _trava:
        _jobs[jid] = job
    threading.Thread(target=_rodar, args=(cfg, base, url, ini, fi, job), daemon=True).start()
    return jid


def _popen(args):
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=proc.FLAGS_SEM_JANELA, text=True, encoding="utf-8", errors="replace",
                            bufsize=1)


def _rodar(cfg, base, url, ini, fi, job):
    destino_pasta = pasta(cfg)
    log = os.path.join(destino_pasta, "_baixar.log")
    try:
        # 1) quem é o vídeo (site, id, título, duração) → nome fixo = não baixa duas vezes
        p = _popen(base + ["--skip-download", "--print", "%(extractor_key)s\t%(id)s\t%(title)s\t%(duration)s", url])
        job["_proc"] = p
        saida, _ = p.communicate(timeout=180)
        if job["_cancelado"]:
            raise InterruptedError
        linha = next((l for l in saida.splitlines() if l.count("\t") == 3), "")
        if p.returncode != 0 or not linha:
            raise RuntimeError(_erro_legivel(saida))
        site, vid, titulo, dur = linha.split("\t")
        job["titulo"] = titulo
        try:
            dur = float(dur)
        except ValueError:
            dur = 0.0
        if ini is not None and dur and ini >= dur:
            raise RuntimeError("o começo do pedaço passa do fim do vídeo")
        nome = RE_NOME.sub("", f"{site}_{vid}")[:80] or "video"
        if ini is not None:
            nome += f"_{_hms(ini)}-{_hms(fi)}"
        final = os.path.join(destino_pasta, nome + ".mp4")
        if os.path.isfile(final) and os.path.getsize(final) > 0:
            job.update(status="pronto", fase="já estava baixado", pct=100.0, arquivo=final)
            return
        # 2) baixar (até 1080p, mp4)
        args = base + [
            "--newline", "--continue",
            # H.264 primeiro: abre em qualquer player e o ffmpeg/NVDEC pula para qualquer ponto rápido
            "-f", "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080][ext=mp4]+ba[ext=m4a]/"
                  "bv*[height<=1080]+ba/b[height<=1080]/b",
            "--merge-output-format", "mp4",
            "--progress-template", "download:PROG %(progress.downloaded_bytes)s %(progress.total_bytes)s "
                                   "%(progress.total_bytes_estimate)s %(progress.eta)s",
            "-o", os.path.join(destino_pasta, nome + ".%(ext)s"), url]
        if ini is not None:
            args[-1:-1] = ["--download-sections", f"*{ini:.0f}-{fi:.0f}"]
        etapa = 0
        ultimo_pct = 0.0
        job["fase"] = "baixando…"
        p = _popen(args)
        job["_proc"] = p
        with open(log, "a", encoding="utf-8") as flog:
            flog.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {url}\n")
            for l in p.stdout:
                m = RE_PROG.match(l.strip())
                if not m:
                    flog.write(l)
                    if "Merging" in l or "Merger" in l:
                        job["fase"] = "juntando vídeo e som…"
                    continue
                feito = _num(m.group(1))
                total = _num(m.group(2)) or _num(m.group(3))
                pct = 100.0 * feito / total if total else 0.0
                if pct + 5 < ultimo_pct:      # recomeçou do zero = segundo arquivo (o som)
                    etapa += 1
                ultimo_pct = pct
                job.update(fase="baixando o som…" if etapa else "baixando o vídeo…", pct=round(pct, 1),
                           baixadoMB=round(feito / 1048576, 1), totalMB=round(total / 1048576, 1),
                           eta=int(_num(m.group(4))) if _num(m.group(4)) else None)
        p.wait()
        if job["_cancelado"]:
            raise InterruptedError
        if p.returncode != 0 or not os.path.isfile(final):
            raise RuntimeError(_erro_legivel(_cauda(log)))
        job.update(status="pronto", fase="pronto", pct=100.0, arquivo=final)
    except InterruptedError:
        _limpar_pedacos(destino_pasta, job)
        job.update(status="cancelado", fase="cancelado")
    except subprocess.TimeoutExpired:
        job.update(status="erro", erro="o site demorou demais para responder — tente de novo")
    except Exception as e:  # noqa: BLE001 — erro vira mensagem na tela, nunca derruba o servidor
        job.update(status="erro", erro=str(e)[:300])
    finally:
        job["_proc"] = None


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _cauda(log, n=4000):
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            return f.read()[-n:]
    except OSError:
        return ""


def _erro_legivel(txt):
    linhas = [l for l in str(txt or "").splitlines() if "ERROR" in l] or str(txt or "").strip().splitlines()[-1:]
    bruto = (linhas[-1] if linhas else "o yt-dlp não conseguiu ler o link").replace("ERROR:", "").strip()
    dicas = [("Sign in to confirm", "o site pediu login — atualize o cookies.txt (Ajustes)"),
             ("Private video", "o vídeo é privado"),
             ("video is unavailable", "esse vídeo não existe ou foi apagado — confira o link"),
             ("Video unavailable", "esse vídeo não existe ou foi apagado — confira o link"),
             ("members-only", "vídeo só para membros — precisa do cookies.txt de quem é membro"),
             ("Unsupported URL", "esse site não é aceito pelo yt-dlp"),
             ("HTTP Error 403", "o site bloqueou o download — atualize o yt-dlp (Ajustes → Atualizações)")]
    for chave, dica in dicas:
        if chave.lower() in bruto.lower():
            return f"{dica}. ({bruto[:160]})"
    return "não consegui baixar: " + bruto[:220]


def _limpar_pedacos(destino_pasta, job):
    """Apaga os pedaços meio baixados deste job (nome.*.part, nome.fNNN.mp4…)."""
    time.sleep(0.5)
    for n in os.listdir(destino_pasta):
        if n.endswith((".part", ".ytdl")) or re.search(r"\.f\d+\.\w+$", n) or ".part-Frag" in n:
            try:
                os.remove(os.path.join(destino_pasta, n))
            except OSError:
                pass


def estado(jid):
    job = _jobs.get(str(jid or ""))
    if not job:
        return None
    return {k: v for k, v in job.items() if not k.startswith("_")}


def cancelar(jid):
    job = _jobs.get(str(jid or ""))
    if not job or job["status"] != "rodando":
        return False
    job["_cancelado"] = True
    p = job.get("_proc")
    if p and p.poll() is None:
        if os.name == "nt":   # mata o yt-dlp e o ffmpeg filho dele
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True,
                           creationflags=proc.FLAGS_SEM_JANELA)
        else:
            p.kill()
    return True
