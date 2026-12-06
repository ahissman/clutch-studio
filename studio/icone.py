"""Ícone do Clutch Studio (.ico + PNGs) e atalho do Windows que dá para fixar na barra de tarefas.

POR QUE existe (pedido do usuário, 2026-12-05): o atalho antigo usava um ícone genérico do Windows
e apontava para um .bat — o Windows não deixa fixar .bat na barra de tarefas. Aqui:
  - `gerar(pasta)` desenha o logo (o mesmo SVG do favicon: quadrado verde arredondado, "C" e play)
    com Python puro (supersampling 4x4) e grava clutch.ico (16..256) + PNGs 192/512 para a janela;
  - `criar_atalhos()` cria "Clutch Studio.lnk" na Área de trabalho e no Menu Iniciar apontando
    direto para o pythonw.exe + app.py (fixável), com o ícone do logo.
Só stdlib. Rodar à mão: python -m studio.icone
"""
import math
import os
import struct
import subprocess
import sys
import zlib

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_ICONES = os.path.join(RAIZ, "web", "icones")
TAMANHOS_ICO = (16, 24, 32, 48, 64, 128, 256)

VERDE = (0xC8, 0xF0, 0x31)
ESCURO = (0x14, 0x1A, 0x05)
# Geometria no viewBox 0..64 do favicon (web/index.html)
_CX, _CY, _R, _MEIA = 43 - math.sqrt(16 ** 2 - 13 ** 2), 32.0, 16.0, 6.8 / 2
_TRI = ((29.0, 25.0), (29.0, 39.0), (40.0, 32.0))


def _no_quadrado(x, y):
    if not (2 <= x <= 62 and 2 <= y <= 62):
        return False
    cx = min(max(x, 18), 46)
    cy = min(max(y, 18), 46)
    return (x - cx) ** 2 + (y - cy) ** 2 <= 16 ** 2


def _no_c(x, y):
    # pontas arredondadas
    for px, py in ((43.0, 19.0), (43.0, 45.0)):
        if (x - px) ** 2 + (y - py) ** 2 <= _MEIA ** 2:
            return True
    d = math.hypot(x - _CX, y - _CY)
    if abs(d - _R) > _MEIA or d == 0:
        return False
    # o arco grande passa pela esquerda: o ponto projetado no círculo tem x <= 43
    return _CX + (x - _CX) * _R / d <= 43.0


def _no_triangulo(x, y):
    (x1, y1), (x2, y2), (x3, y3) = _TRI
    def s(ax, ay, bx, by):
        return (x - bx) * (ay - by) - (ax - bx) * (y - by)
    d1, d2, d3 = s(x1, y1, x2, y2), s(x2, y2, x3, y3), s(x3, y3, x1, y1)
    return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))


def desenhar(tam):
    """RGBA (bytes, linha a linha) do logo em tam x tam."""
    ss = 4
    linhas = []
    for py in range(tam):
        linha = bytearray([0])  # filtro PNG "None"
        for px in range(tam):
            r = g = b = a = 0.0
            for sy in range(ss):
                for sx in range(ss):
                    x = (px + (sx + 0.5) / ss) * 64.0 / tam
                    y = (py + (sy + 0.5) / ss) * 64.0 / tam
                    if not _no_quadrado(x, y):
                        continue
                    cor = ESCURO if (_no_c(x, y) or _no_triangulo(x, y)) else VERDE
                    r += cor[0]; g += cor[1]; b += cor[2]; a += 1
            n = ss * ss
            if a:
                linha += bytes((int(r / a), int(g / a), int(b / a), int(255 * a / n)))
            else:
                linha += b"\0\0\0\0"
        linhas.append(bytes(linha))
    return linhas


def png(tam):
    def bloco(tipo, dados):
        return (struct.pack(">I", len(dados)) + tipo + dados +
                struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF))
    cru = b"".join(desenhar(tam))
    return (b"\x89PNG\r\n\x1a\n" + bloco(b"IHDR", struct.pack(">IIBBBBB", tam, tam, 8, 6, 0, 0, 0)) +
            bloco(b"IDAT", zlib.compress(cru, 9)) + bloco(b"IEND", b""))


def ico(pngs):
    """ICO com entradas PNG (aceito desde o Windows Vista)."""
    cab = struct.pack("<HHH", 0, 1, len(pngs))
    desloc = 6 + 16 * len(pngs)
    entradas, dados = b"", b""
    for tam, conteudo in pngs:
        lado = 0 if tam >= 256 else tam
        entradas += struct.pack("<BBBBHHII", lado, lado, 0, 0, 1, 32, len(conteudo), desloc + len(dados))
        dados += conteudo
    return cab + entradas + dados


def gerar(pasta=PASTA_ICONES):
    os.makedirs(pasta, exist_ok=True)
    cache = {t: png(t) for t in sorted(set(TAMANHOS_ICO) | {192, 512})}
    with open(os.path.join(pasta, "clutch.ico"), "wb") as f:
        f.write(ico([(t, cache[t]) for t in TAMANHOS_ICO]))
    for t in (32, 192, 512):
        with open(os.path.join(pasta, f"clutch-{t}.png"), "wb") as f:
            f.write(cache[t])
    return os.path.join(pasta, "clutch.ico")


def caminho_ico():
    alvo = os.path.join(PASTA_ICONES, "clutch.ico")
    if not os.path.exists(alvo):
        gerar()
    return alvo


def _pythonw():
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return w if os.path.exists(w) else exe


def criar_atalhos():
    """Cria/atualiza 'Clutch Studio.lnk' na Área de trabalho e no Menu Iniciar.
    Retorna a lista de caminhos criados. Só Windows."""
    if os.name != "nt":
        raise RuntimeError("atalho só existe no Windows")
    icone = caminho_ico()
    alvo, app = _pythonw(), os.path.join(RAIZ, "app.py")
    ps = (
        "$w=New-Object -ComObject WScript.Shell;"
        "$destinos=@([Environment]::GetFolderPath('Desktop'),"
        "[IO.Path]::Combine([Environment]::GetFolderPath('Programs')));"
        # o atalho FIXADO na barra de tarefas é uma cópia nesta pasta: só atualiza se ele existir
        "$fix=[IO.Path]::Combine($env:APPDATA,'Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\TaskBar');"
        "if(Test-Path ([IO.Path]::Combine($fix,'Clutch Studio.lnk'))){$destinos+=$fix};"
        "foreach($d in $destinos){$s=$w.CreateShortcut([IO.Path]::Combine($d,'Clutch Studio.lnk'));"
        "$s.TargetPath=$env:CS_ALVO;$s.Arguments='\"'+$env:CS_APP+'\"';$s.WorkingDirectory=$env:CS_RAIZ;"
        "$s.IconLocation=$env:CS_ICONE+',0';$s.Description='Clutch Studio - cortes de games';$s.Save();"
        "Write-Output $s.FullName}"
    )
    amb = dict(os.environ, CS_ALVO=alvo, CS_APP=app, CS_RAIZ=RAIZ, CS_ICONE=icone)
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       capture_output=True, text=True, env=amb, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "falhou ao criar o atalho").strip()[:300])
    return [l.strip() for l in r.stdout.splitlines() if l.strip()]


MARCA_ATALHO = os.path.join(RAIZ, ".atalho_v1")


def atualizar_atalhos_uma_vez():
    """Cria/atualiza os atalhos (fixáveis, com o logo) no 1º boot E sempre que a pasta do app mudar de lugar
    ou de nome (a marca .atalho_v1 guarda "raiz=<pasta do app>"; se não bate, refaz). Erro vira só aviso."""
    if os.name != "nt":
        return
    try:
        with open(MARCA_ATALHO, encoding="utf-8") as f:
            if f.readline().strip() == "raiz=" + RAIZ:
                return
    except OSError:
        pass
    try:
        criados = criar_atalhos()
        with open(MARCA_ATALHO, "w", encoding="utf-8") as f:
            f.write("\n".join(["raiz=" + RAIZ] + criados))
        print("atalhos do Clutch Studio atualizados:", ", ".join(criados))
    except Exception as e:  # noqa: BLE001 — nunca derruba o boot por causa do atalho
        print("aviso: não consegui atualizar o atalho:", e)


if __name__ == "__main__":
    print(gerar())
