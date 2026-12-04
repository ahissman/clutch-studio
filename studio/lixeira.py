"""Lixeira com desfazer (aba Prontos). Ideia vista no reelsaw; código próprio.

Excluir um vídeo (execução) ou um Short MOVE os arquivos para <pastaBase>/_lixeira/<item>/ em vez de apagar.
"Desfazer" devolve tudo para o lugar. Itens com mais de DIAS dias saem sozinhos (só arquivos do app).
O que estava na fila de publicação não volta para a fila (é só guardar de novo em Prontos).
"""
import datetime as dt
import json
import os
import shutil
import uuid

DIAS = 30
PASTA = "_lixeira"


def _raiz(base):
    return os.path.join(base, PASTA)


def _novo_item(base, info):
    item_id = dt.datetime.now().strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
    destino = os.path.join(_raiz(base), item_id)
    os.makedirs(destino, exist_ok=True)
    info = dict(info, id=item_id, quando=dt.datetime.now().isoformat(timespec="seconds"))
    return item_id, destino, info


def _gravar_info(destino, info):
    with open(os.path.join(destino, "info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False)


def mover_execucao(base, alvo, titulo=""):
    """A pasta inteira da execução vai para a lixeira."""
    nome = os.path.basename(alvo)
    item_id, destino, info = _novo_item(base, {"tipo": "execucao", "pasta": nome, "titulo": titulo or nome})
    shutil.move(alvo, os.path.join(destino, nome))
    _gravar_info(destino, info)
    return item_id


def mover_corte(base, alvo, indice, st, titulo=""):
    """Os arquivos de UM Short (final, miniatura, versão sem música, youtube.txt) vão para a lixeira.
    Devolve o id do item; quem chama marca o corte como excluído no checkpoint."""
    nomes = [st.get(k) for k in ("final", "thumb", "semMusica", "youtubeTxt") if st.get(k)]
    item_id, destino, info = _novo_item(base, {"tipo": "corte", "pasta": os.path.basename(alvo), "index": int(indice),
                                               "titulo": titulo or f"Short #{indice}",
                                               "estado": {k: st.get(k) for k in ("final", "thumb", "semMusica", "youtubeTxt")}})
    movidos = []
    for n in nomes:
        origem = os.path.join(alvo, n)
        if os.path.exists(origem):
            shutil.move(origem, os.path.join(destino, n))
            movidos.append(n)
    info["arquivos"] = movidos
    _gravar_info(destino, info)
    return item_id


def listar(base):
    itens = []
    raiz = _raiz(base)
    try:
        nomes = sorted(os.listdir(raiz), reverse=True)
    except OSError:
        return []
    for n in nomes:
        try:
            with open(os.path.join(raiz, n, "info.json"), encoding="utf-8") as f:
                info = json.load(f)
        except (OSError, ValueError):
            continue
        tam = 0
        for r, _, fs in os.walk(os.path.join(raiz, n)):
            for x in fs:
                try:
                    tam += os.path.getsize(os.path.join(r, x))
                except OSError:
                    pass
        info["tamanhoMB"] = round(tam / 1048576)
        itens.append(info)
    return itens


def _item(base, item_id):
    item_id = os.path.basename(str(item_id or ""))
    destino = os.path.join(_raiz(base), item_id)
    try:
        with open(os.path.join(destino, "info.json"), encoding="utf-8") as f:
            return destino, json.load(f)
    except (OSError, ValueError):
        raise RuntimeError("esse item não está mais na lixeira")


def restaurar(base, item_id, ler_cp, salvar_cp):
    """Desfazer: devolve a execução (ou o Short) para o lugar de antes."""
    destino, info = _item(base, item_id)
    alvo = os.path.join(base, info["pasta"])
    if info["tipo"] == "execucao":
        if os.path.exists(alvo):
            raise RuntimeError("já existe uma pasta com esse nome — não dá para restaurar por cima")
        shutil.move(os.path.join(destino, info["pasta"]), alvo)
    else:
        if not os.path.isdir(alvo):
            raise RuntimeError("o vídeo desse Short também foi excluído — restaure o vídeo primeiro")
        for n in info.get("arquivos") or []:
            shutil.move(os.path.join(destino, n), os.path.join(alvo, n))
        cp = ler_cp(alvo)
        st = cp.setdefault("cortes", {}).setdefault(str(info["index"]), {})
        st.update({k: v for k, v in (info.get("estado") or {}).items() if v})
        st.pop("excluido", None)
        salvar_cp(alvo, cp)
    shutil.rmtree(destino, ignore_errors=True)
    return info


def apagar(base, item_id):
    """Apaga de vez (não dá para desfazer)."""
    destino, info = _item(base, item_id)
    shutil.rmtree(destino, ignore_errors=True)
    return info


def limpar_antigos(base, dias=DIAS):
    limite = dt.datetime.now() - dt.timedelta(days=dias)
    n = 0
    for info in listar(base):
        try:
            if dt.datetime.fromisoformat(info["quando"]) < limite:
                apagar(base, info["id"])
                n += 1
        except (KeyError, ValueError, RuntimeError):
            continue
    return n
